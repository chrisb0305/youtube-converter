"""FastAPI application: routes, error handling, static frontend, background cleanup."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import Settings
from .errors import AppError
from .filenames import content_disposition
from .formats import DownloadOptions, summarize_info
from .health import HealthChecker
from .jobs import JobManager
from .ratelimit import SlidingWindowLimiter
from .schemas import DownloadRequest, InfoRequest
from .validation import InvalidURLError, normalize_url
from .ytdlp import fetch_info

log = logging.getLogger("ytconv")

_BLOCKED_LIVE_STATUS = {
    "is_live": ("live_stream", "Live streams can't be downloaded. Try again after the stream ends."),
    "is_upcoming": ("upcoming", "This is an upcoming live stream or premiere. Try again after it ends."),
    "post_live": ("post_live", "This stream just ended and YouTube is still processing it. Try again later."),
}


class CleanupFileResponse(FileResponse):
    """FileResponse that always runs `on_close` once the response is over.

    Runs on success, on error and when the client disconnects (the ASGI call is
    cancelled or raises). The callback is synchronous on purpose: awaiting inside a
    cancelled scope could be interrupted before cleanup completes.
    """

    def __init__(self, *args, on_close: Callable[[], None], **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._on_close = on_close

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._on_close()


class SecurityHeadersMiddleware:
    """Pure ASGI middleware (BaseHTTPMiddleware interferes with streaming responses)."""

    HEADERS = [
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"DENY"),
        (b"referrer-policy", b"no-referrer"),
        (
            b"content-security-policy",
            b"default-src 'self'; img-src 'self' data: https://i.ytimg.com https://*.ytimg.com "
            b"https://*.ggpht.com; style-src 'self' 'unsafe-inline'; script-src 'self'; "
            b"connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        ),
    ]

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                existing = {k.lower() for k, _ in message.get("headers", [])}
                message.setdefault("headers", [])
                message["headers"] = list(message["headers"]) + [
                    (k, v) for k, v in self.HEADERS if k not in existing
                ]
            await send(message)

        await self.app(scope, receive, send_with_headers)


def _error_response(error: AppError, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"error": error.to_dict()}, status_code=error.status_code, headers=headers)


def _client_ip(request: Request) -> str:
    # uvicorn rewrites request.client from X-Forwarded-For only for trusted
    # proxies (FORWARDED_ALLOW_IPS), so this can't be spoofed by clients.
    return request.client.host if request.client else "unknown"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    jobs = JobManager(settings)
    health = HealthChecker(settings)
    info_limiter = SlidingWindowLimiter(settings.rate_limit_per_minute)
    download_limiter = SlidingWindowLimiter(settings.rate_limit_per_minute)
    # yt-dlp extraction is CPU/network heavy; cap concurrent info lookups globally.
    info_slots = asyncio.Semaphore(max(2, settings.max_concurrent_downloads * 2))

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        settings.temp_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        jobs.purge_all_work_dirs()

        async def sweeper() -> None:
            while True:
                await asyncio.sleep(settings.cleanup_interval_seconds)
                try:
                    jobs.sweep()
                    info_limiter.prune()
                    download_limiter.prune()
                except Exception:
                    log.exception("cleanup sweep failed")

        task = asyncio.create_task(sweeper(), name="temp-sweeper")
        status = await health.check()
        if status["status"] != "ok":
            log.warning("dependency check: %s", json.dumps(status["components"]))
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            await jobs.shutdown()

    app = FastAPI(
        title="YouTube Converter",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings
    app.state.jobs = jobs

    app.add_middleware(SecurityHeadersMiddleware)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST", "DELETE"],
            allow_headers=["Content-Type"],
        )

    # ------------------------------------------------------------ errors

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return _error_response(exc, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # loc looks like ("body", "quality", ...); report the top-level field name.
        fields = sorted({
            str(loc[1] if len(loc) > 1 and loc[0] == "body" else loc[-1])
            for loc in (tuple(err.get("loc") or ("input",)) for err in exc.errors())
        })
        return _error_response(
            AppError("invalid_request", f"Invalid request: check {', '.join(fields) or 'the input'}.", 422)
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        messages = {404: "Not found.", 405: "Method not allowed."}
        return _error_response(
            AppError("http_error", messages.get(exc.status_code, "Request failed."), exc.status_code)
        )

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error", exc_info=exc)
        return _error_response(
            AppError("internal_error", "Something went wrong on the server. Please try again.", 500, True)
        )

    def _rate_limit(limiter: SlidingWindowLimiter, request: Request) -> None:
        allowed, retry_after = limiter.check(_client_ip(request))
        if not allowed:
            raise AppError(
                "rate_limited",
                f"Too many requests. Please wait {retry_after} seconds and try again.",
                429,
                True,
                headers={"Retry-After": str(retry_after)},
            )

    def _validate_url(raw: str) -> tuple[str, str]:
        try:
            return normalize_url(raw)
        except InvalidURLError as exc:
            raise AppError("invalid_url", str(exc), 400) from exc

    # ------------------------------------------------------------ routes

    @app.get("/api/health")
    async def get_health() -> JSONResponse:
        result = await health.check()
        return JSONResponse(result, status_code=200 if result["status"] == "ok" else 503)

    @app.post("/api/info")
    async def post_info(body: InfoRequest, request: Request) -> dict:
        _rate_limit(info_limiter, request)
        video_id, url = _validate_url(body.url)
        async with info_slots:
            data = await fetch_info(url, settings)

        live_status = data.get("live_status")
        if data.get("is_live") and live_status not in _BLOCKED_LIVE_STATUS:
            live_status = "is_live"
        if live_status in _BLOCKED_LIVE_STATUS:
            code, message = _BLOCKED_LIVE_STATUS[live_status]
            raise AppError(code, message, 422)

        duration = data.get("duration")
        if isinstance(duration, (int, float)) and duration > settings.max_duration_seconds:
            raise AppError(
                "too_long",
                f"This video is longer than the {settings.max_duration_seconds // 60}-minute limit.",
                413,
            )

        summary = summarize_info(data, settings.max_filesize_bytes)
        jobs.remember_title(video_id, summary["title"])
        summary["limits"] = {
            "max_duration_seconds": settings.max_duration_seconds,
            "max_filesize_mb": settings.max_filesize_mb,
        }
        return summary

    @app.post("/api/download", status_code=202)
    async def post_download(body: DownloadRequest, request: Request) -> dict:
        _rate_limit(download_limiter, request)
        video_id, url = _validate_url(body.url)
        options = DownloadOptions(
            mode=body.mode,
            container=body.container,
            quality=None if body.quality == "best" else int(body.quality),
            compat=body.compat,
            audio_format=body.audio_format,
            audio_bitrate=body.audio_bitrate,
        )
        job = jobs.create(_client_ip(request), video_id, url, options)
        return {
            "job_id": job.id,
            "events_url": f"/api/download/{job.id}/events",
            "file_url": f"/api/download/{job.id}/file",
        }

    @app.get("/api/download/{job_id}/events")
    async def get_events(job_id: str) -> StreamingResponse:
        job = jobs.get(job_id)

        async def stream() -> AsyncIterator[str]:
            yield "retry: 3000\n\n"
            async for event, payload in jobs.subscribe(job):
                if event == "ping":
                    yield ": ping\n\n"
                else:
                    yield f"event: {event}\ndata: {json.dumps(payload)}\n\n"

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/download/{job_id}/file")
    async def get_file(job_id: str) -> FileResponse:
        job = jobs.get(job_id)
        path, filename, mime, _size = jobs.claim_file(job)
        return CleanupFileResponse(
            path,
            media_type=mime,
            headers={
                "Content-Disposition": content_disposition(filename),
                "Cache-Control": "no-store",
            },
            on_close=lambda: jobs.release_file(job),
        )

    @app.delete("/api/download/{job_id}")
    async def delete_job(job_id: str) -> dict:
        job = jobs.get(job_id)
        await jobs.cancel(job, "Download cancelled.")
        if job.status == "done" and not job.claimed:
            job.claimed = True
            jobs.release_file(job)
        return {"job_id": job.id, "status": job.status}

    # ------------------------------------------------------------ frontend

    static_dir = Path(settings.static_dir) if settings.static_dir else None
    if static_dir and static_dir.is_dir():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="frontend")
    else:
        @app.get("/")
        async def root() -> dict:
            return {"name": "YouTube Converter API", "docs": "/api/docs", "health": "/api/health"}

    return app


app = create_app()
