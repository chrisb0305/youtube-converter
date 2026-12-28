"""Download jobs: lifecycle, progress fan-out, and guaranteed temp-file cleanup.

State is in-memory, so the app must run as a single process (one uvicorn worker).
All state mutations happen on the event loop thread without awaiting in between,
so check-and-set operations (e.g. claiming a finished file) are atomic.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from .config import Settings
from .errors import AppError, classify_ytdlp_error
from .filenames import sanitize_filename
from .formats import MIME_TYPES, DownloadOptions, build_format_args
from .progress import PROGRESS_TEMPLATE_ARGS, ProgressTracker
from .ytdlp import base_args, copy_cookies, ffmpeg_paths, new_work_dir, remove_tree, run_streaming

log = logging.getLogger("ytconv.jobs")

Status = Literal["queued", "downloading", "processing", "done", "error", "cancelled"]
TERMINAL: frozenset[str] = frozenset({"done", "error", "cancelled"})
_WORK_DIR_RE = re.compile(r"^(job|info)-[0-9a-f]{32}$")


@dataclass
class Job:
    id: str
    ip: str
    video_id: str
    url: str
    options: DownloadOptions
    title_hint: str | None = None
    status: Status = "queued"
    tracker: ProgressTracker = field(default_factory=ProgressTracker)
    error: AppError | None = None
    work_dir: Path | None = None
    file_path: Path | None = None
    filename: str | None = None
    filesize: int | None = None
    claimed: bool = False
    created_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None
    subscribers: int = 0
    unobserved_since: float | None = field(default_factory=time.monotonic)
    cancel_reason: str = "Download cancelled."
    version: int = 0
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    watchdog: asyncio.Task | None = None

    @property
    def terminal(self) -> bool:
        return self.status in TERMINAL

    def snapshot(self) -> dict:
        data = {
            "job_id": self.id,
            "status": self.status,
            **self.tracker.snapshot(),
        }
        if self.status == "queued":
            data["stage"] = "Waiting for a free download slot"
        if self.status == "done":
            data.update(percent=100.0, stage="Ready", filename=self.filename, filesize=self.filesize)
        if self.error is not None:
            data["error"] = self.error.to_dict()
        return data


class JobManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.jobs: dict[str, Job] = {}
        self._slots = asyncio.Semaphore(settings.max_concurrent_downloads)
        self._title_cache: dict[str, tuple[float, str]] = {}

    # ------------------------------------------------------------------ public

    def remember_title(self, video_id: str, title: str) -> None:
        self._title_cache[video_id] = (time.monotonic(), title)

    def active_jobs_for(self, ip: str) -> int:
        return sum(1 for j in self.jobs.values() if j.ip == ip and not j.terminal)

    def create(self, ip: str, video_id: str, url: str, options: DownloadOptions) -> Job:
        if self.active_jobs_for(ip) >= self.settings.max_active_jobs_per_ip:
            raise AppError(
                "too_many_jobs",
                f"You already have {self.settings.max_active_jobs_per_ip} download(s) in progress. "
                "Wait for them to finish.",
                429,
                True,
            )
        ffmpeg, ffprobe = ffmpeg_paths(self.settings)
        if not ffmpeg or not ffprobe:
            raise AppError(
                "ffmpeg_missing",
                "The server is missing ffmpeg/ffprobe, which are required to merge and convert media.",
                500,
            )
        cached = self._title_cache.get(video_id)
        job = Job(
            id=uuid.uuid4().hex,
            ip=ip,
            video_id=video_id,
            url=url,
            options=options,
            title_hint=cached[1] if cached else None,
        )
        self.jobs[job.id] = job
        job.task = asyncio.create_task(self._run(job), name=f"job-{job.id}")
        # If no client ever subscribes to progress, cancel after the grace period.
        job.watchdog = asyncio.create_task(self._watch_unobserved(job))
        log.info("job %s created video=%s ip=%s opts=%s", job.id, video_id, ip, options)
        return job

    def get(self, job_id: str) -> Job:
        job = self.jobs.get(job_id) if re.fullmatch(r"[0-9a-f]{32}", job_id or "") else None
        if job is None:
            raise AppError("job_not_found", "This download no longer exists. Please start again.", 404)
        return job

    async def cancel(self, job: Job, reason: str = "Download cancelled.") -> None:
        if job.terminal:
            return
        job.cancel_reason = reason
        if job.task is not None and not job.task.done():
            job.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await job.task
        if not job.terminal:
            # Task never got to run its own cleanup.
            self._finish(job, "cancelled", AppError("cancelled", reason, 499))
            remove_tree(job.work_dir)

    def claim_file(self, job: Job) -> tuple[Path, str, str, int]:
        """Atomically hand out the finished file exactly once."""
        if job.status != "done" or job.file_path is None:
            if job.status == "error" and job.error:
                raise job.error
            raise AppError("not_ready", "The file isn't ready yet.", 409, True)
        if job.claimed:
            raise AppError(
                "already_downloaded",
                "This file was already downloaded and removed from the server. Start a new download.",
                410,
            )
        if not job.file_path.is_file():
            raise AppError("expired", "This file expired. Please start the download again.", 410)
        job.claimed = True
        mime = MIME_TYPES.get(job.options.output_ext, "application/octet-stream")
        return job.file_path, job.filename or job.file_path.name, mime, job.filesize or 0

    def release_file(self, job: Job) -> None:
        """Called when the file response ends (success, error or disconnect)."""
        remove_tree(job.work_dir)
        job.file_path = None
        log.info("job %s file served and removed", job.id)

    # ------------------------------------------------------- SSE subscription

    async def subscribe(self, job: Job, poll_seconds: float = 15.0):
        """Async generator yielding (event_name, payload) until the job is terminal.

        Events: "progress", then exactly one of "done" or "failed". (Not "error":
        EventSource reserves that name for transport errors.)

        Yields ("ping", None) on idle so the caller can send keep-alives.
        """
        job.subscribers += 1
        job.unobserved_since = None
        seen = -1
        try:
            while True:
                changed = job.changed  # Captured before comparing versions (no await in between).
                if job.version != seen:
                    seen = job.version
                    snap = job.snapshot()
                    if job.status == "done":
                        yield "done", snap
                        return
                    if job.status in ("error", "cancelled"):
                        yield "failed", snap
                        return
                    yield "progress", snap
                    continue
                try:
                    await asyncio.wait_for(changed.wait(), timeout=poll_seconds)
                except TimeoutError:
                    yield "ping", None
        finally:
            job.subscribers -= 1
            if job.subscribers <= 0:
                job.subscribers = 0
                job.unobserved_since = time.monotonic()

    # ------------------------------------------------------------- cleanup

    def purge_all_work_dirs(self) -> None:
        """Remove leftovers from a previous run (startup only)."""
        root = self.settings.temp_dir
        if not root.is_dir():
            return
        for entry in root.iterdir():
            if _WORK_DIR_RE.fullmatch(entry.name) and entry.is_dir():
                remove_tree(entry)

    def sweep(self) -> None:
        """Expire finished jobs and delete orphaned temp dirs."""
        now = time.monotonic()
        ttl = self.settings.file_ttl_seconds
        for job_id, job in list(self.jobs.items()):
            streaming = job.claimed and job.file_path is not None  # release_file() not called yet
            if job.terminal and not streaming and job.finished_at is not None and now - job.finished_at > ttl:
                remove_tree(job.work_dir)
                self.jobs.pop(job_id, None)
                if job.status == "done" and not job.claimed:
                    log.info("job %s expired without being downloaded", job_id)
        for vid, (ts, _) in list(self._title_cache.items()):
            if now - ts > 3600:
                self._title_cache.pop(vid, None)

        # Any dir still owned by a job record is managed by that job's lifecycle.
        live_dirs = {j.work_dir.resolve() for j in self.jobs.values() if j.work_dir}
        root = self.settings.temp_dir
        if not root.is_dir():
            return
        cutoff = time.time() - self.settings.orphan_max_age_seconds
        for entry in root.iterdir():
            if not _WORK_DIR_RE.fullmatch(entry.name):
                continue  # Never touch anything we didn't create.
            try:
                if entry.resolve() in live_dirs or entry.stat().st_mtime > cutoff:
                    continue
            except FileNotFoundError:
                continue
            log.info("removing orphaned temp dir %s", entry)
            remove_tree(entry)

    async def shutdown(self) -> None:
        for job in list(self.jobs.values()):
            if job.watchdog:
                job.watchdog.cancel()
            await self.cancel(job, "Server is shutting down.")
            remove_tree(job.work_dir)
        self.jobs.clear()

    # ------------------------------------------------------------ internals

    def _notify(self, job: Job) -> None:
        """Wake every SSE subscriber. Synchronous, so it is safe to call from anywhere."""
        job.version += 1
        previous, job.changed = job.changed, asyncio.Event()
        previous.set()

    def _finish(self, job: Job, status: Status, error: AppError | None = None) -> None:
        job.status = status
        job.error = error
        job.finished_at = time.monotonic()
        self._notify(job)

    async def _watch_unobserved(self, job: Job) -> None:
        """Cancel the job once no browser has watched its progress for the grace period.

        EventSource reconnects automatically, so short network blips are tolerated.
        """
        grace = self.settings.sse_disconnect_grace_seconds
        while not job.terminal:
            await asyncio.sleep(min(2.0, grace))
            since = job.unobserved_since
            if job.subscribers <= 0 and since is not None and time.monotonic() - since >= grace:
                log.info("job %s cancelled: no client watching for %ss", job.id, grace)
                await self.cancel(job, "Download cancelled because the browser disconnected.")
                return

    async def _run(self, job: Job) -> None:
        try:
            async with self._slots:
                job.status = "downloading"
                job.tracker.stage = "Starting"
                self._notify(job)
                job.work_dir = new_work_dir(self.settings, "job")
                await self._download(job)
        except asyncio.CancelledError:
            remove_tree(job.work_dir)
            if not job.terminal:
                self._finish(job, "cancelled", AppError("cancelled", job.cancel_reason, 499))
            raise
        except AppError as exc:
            remove_tree(job.work_dir)
            self._finish(job, "error", exc)
        except Exception:
            log.exception("job %s crashed", job.id)
            remove_tree(job.work_dir)
            self._finish(
                job, "error",
                AppError("internal_error", "Something went wrong on the server. Please try again.", 500, True),
            )

    async def _download(self, job: Job) -> None:
        s = self.settings
        assert job.work_dir is not None
        opts = job.options
        cookies = copy_cookies(s, job.work_dir)
        args = base_args(s, cookies) + [
            "--newline",
            "--progress",
            *PROGRESS_TEMPLATE_ARGS,
            "--max-filesize", f"{s.max_filesize_mb}M",
            "--match-filters", f"!is_live & duration<=?{s.max_duration_seconds}",
            "--write-info-json",
            "--no-write-playlist-metafiles",
            "--no-mtime",
            "-P", str(job.work_dir),
            "-o", "media.%(ext)s",
            "-o", "infojson:meta",
            *build_format_args(opts),
            "--",
            job.url,
        ]
        tracker = job.tracker
        last_emit = 0.0

        def on_line(line: str) -> None:
            nonlocal last_emit
            if tracker.feed(line):
                if tracker.processing and job.status != "processing":
                    job.status = "processing"
                    self._notify(job)
                    last_emit = time.monotonic()
                    return
                now = time.monotonic()
                if now - last_emit >= 0.4:  # Throttle SSE updates.
                    last_emit = now
                    self._notify(job)

        rc, stderr = await run_streaming(args, on_line, timeout=s.download_timeout_seconds)

        output = job.work_dir / f"media.{opts.output_ext}"
        if tracker.filter_rejected == "live":
            raise AppError("live_stream", "Live streams can't be downloaded. Try again after the stream ends.", 422)
        if tracker.filter_rejected == "duration":
            raise AppError(
                "too_long",
                f"This video is longer than the {s.max_duration_seconds // 60}-minute limit.",
                413,
            )
        if tracker.too_large:
            raise AppError("too_large", f"This file is larger than the {s.max_filesize_mb} MB limit.", 413)
        if rc != 0 or not output.is_file():
            log.warning("job %s yt-dlp failed rc=%s output_exists=%s\n%s",
                        job.id, rc, output.is_file(), stderr[-4000:])
            if rc == 0:
                # yt-dlp "succeeded" but produced nothing usable (e.g. post-processing skipped).
                raise AppError(
                    "postprocess_failed",
                    "The media was downloaded but couldn't be converted. Try MKV or a different format.",
                    500,
                    True,
                )
            raise classify_ytdlp_error(stderr)

        size = output.stat().st_size
        if size == 0:
            raise AppError("postprocess_failed", "The converted file is empty. Please try again.", 500, True)
        if size > s.max_filesize_bytes:
            raise AppError("too_large", f"This file is larger than the {s.max_filesize_mb} MB limit.", 413)

        title = self._read_title(job.work_dir) or job.title_hint or job.video_id
        job.file_path = output
        job.filesize = size
        job.filename = sanitize_filename(title, opts.output_ext, fallback=job.video_id)
        self._finish(job, "done")
        log.info("job %s done: %s (%d bytes)", job.id, job.filename, size)

    @staticmethod
    def _read_title(work_dir: Path) -> str | None:
        metas = sorted(work_dir.glob("meta*.json"))
        if not metas:
            return None
        try:
            with metas[0].open("r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return None
        title = data.get("title") if isinstance(data, dict) else None
        return title if isinstance(title, str) and title.strip() else None
