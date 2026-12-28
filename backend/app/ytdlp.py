"""Safe subprocess wrappers around yt-dlp, ffmpeg and the JS runtime.

Every command is an argument list executed with asyncio.create_subprocess_exec.
Nothing is ever run through a shell.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import signal
import uuid
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

from .config import Settings
from .errors import AppError, classify_ytdlp_error
from .validation import VIDEO_ID_RE

log = logging.getLogger("ytconv.ytdlp")

STDERR_TAIL_LINES = 200
_KILL_GRACE_SECONDS = 5


def _subprocess_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env.setdefault("LANG", "C.UTF-8")
    return env


def ffmpeg_paths(settings: Settings) -> tuple[str | None, str | None]:
    """Resolve ffmpeg and ffprobe, honoring FFMPEG_LOCATION (a dir or the ffmpeg binary)."""
    loc = settings.ffmpeg_location
    if loc:
        p = Path(loc)
        directory = p if p.is_dir() else p.parent
        ffmpeg = p if p.is_file() else directory / "ffmpeg"
        ffprobe = directory / "ffprobe"
        return (
            str(ffmpeg) if ffmpeg.is_file() and os.access(ffmpeg, os.X_OK) else None,
            str(ffprobe) if ffprobe.is_file() and os.access(ffprobe, os.X_OK) else None,
        )
    return shutil.which("ffmpeg"), shutil.which("ffprobe")


def js_runtime_binary(settings: Settings) -> str | None:
    if settings.js_runtime_path:
        path = Path(settings.js_runtime_path)
        return str(path) if path.is_file() and os.access(path, os.X_OK) else None
    name = {"quickjs": "qjs"}.get(settings.js_runtime, settings.js_runtime)
    return shutil.which(name)


def base_args(settings: Settings, cookies_copy: Path | None) -> list[str]:
    args = [
        settings.ytdlp_path,
        "--ignore-config",  # Never pick up user/system config files.
        "--no-playlist",
        "--color", "never",
        "--socket-timeout", "30",
        "--retries", "3",
        "--fragment-retries", "3",
        "--extractor-retries", "2",
    ]
    runtime = settings.js_runtime
    if settings.js_runtime_path:
        runtime = f"{runtime}:{settings.js_runtime_path}"
    args += ["--js-runtimes", runtime]
    if settings.remote_components:
        args += ["--remote-components", settings.remote_components]
    if settings.ffmpeg_location:
        args += ["--ffmpeg-location", settings.ffmpeg_location]
    if settings.proxy:
        args += ["--proxy", settings.proxy]
    if cookies_copy is not None:
        args += ["--cookies", str(cookies_copy)]
    return args


def copy_cookies(settings: Settings, work_dir: Path) -> Path | None:
    """Give each yt-dlp process its own copy of cookies.txt.

    yt-dlp writes the cookie jar back on exit; sharing one file between
    concurrent processes would race, and a read-only mount would fail.
    """
    if not settings.cookies_file:
        return None
    src = Path(settings.cookies_file)
    if not src.is_file():
        log.warning("COOKIES_FILE=%s does not exist; continuing without cookies", src)
        return None
    dst = work_dir / "cookies.txt"
    shutil.copyfile(src, dst)
    os.chmod(dst, 0o600)
    return dst


def new_work_dir(settings: Settings, prefix: str) -> Path:
    path = settings.temp_dir / f"{prefix}-{uuid.uuid4().hex}"
    path.mkdir(mode=0o700, parents=True, exist_ok=False)
    return path


def remove_tree(path: Path | None) -> None:
    if path is None:
        return
    shutil.rmtree(path, ignore_errors=True)


async def kill_process_tree(proc: asyncio.subprocess.Process) -> None:
    """Terminate yt-dlp and any ffmpeg children (they share a process group)."""
    if proc.returncode is not None:
        return
    for sig, wait in ((signal.SIGTERM, _KILL_GRACE_SECONDS), (signal.SIGKILL, _KILL_GRACE_SECONDS)):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, sig)
        try:
            await asyncio.wait_for(asyncio.shield(proc.wait()), timeout=wait)
            return
        except TimeoutError:
            continue
        except asyncio.CancelledError:
            # Make sure the group is gone even if we are being cancelled.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
            raise


async def _spawn(args: list[str]) -> asyncio.subprocess.Process:
    log.debug("exec: %s", args)
    try:
        return await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=_subprocess_env(),
            start_new_session=True,  # Own process group so we can kill ffmpeg children too.
            limit=1024 * 1024,
        )
    except FileNotFoundError as exc:
        raise AppError(
            "ytdlp_missing",
            "The server is missing yt-dlp. The server admin should install it (see README).",
            500,
        ) from exc


async def _iter_lines(stream: asyncio.StreamReader) -> AsyncIterator[str]:
    while True:
        try:
            raw = await stream.readline()
        except ValueError:
            # Line longer than the buffer limit: drain what is there and continue.
            raw = await stream.read(64 * 1024)
        if not raw:
            return
        yield raw.decode("utf-8", errors="replace")


async def fetch_info(url: str, settings: Settings) -> dict:
    """Run `yt-dlp --dump-json` (no download) and return the parsed JSON."""
    work_dir = new_work_dir(settings, "info")
    proc: asyncio.subprocess.Process | None = None
    try:
        args = base_args(settings, copy_cookies(settings, work_dir)) + [
            "--dump-json",
            "--skip-download",
            "--",
            url,
        ]
        proc = await _spawn(args)
        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=settings.info_timeout_seconds
            )
        except TimeoutError as exc:
            raise AppError(
                "timeout",
                "YouTube took too long to respond. Please try again.",
                504,
                True,
            ) from exc
        err_text = stderr.decode("utf-8", errors="replace")
        if proc.returncode != 0:
            log.warning("yt-dlp info failed (rc=%s) for %s:\n%s", proc.returncode, url, err_text[-4000:])
            raise classify_ytdlp_error(err_text)
        # --dump-json prints one JSON object per line; we only ever ask for one video.
        first_line = stdout.decode("utf-8", errors="replace").strip().splitlines()[:1]
        if not first_line:
            log.warning("yt-dlp info returned no JSON for %s:\n%s", url, err_text[-4000:])
            raise classify_ytdlp_error(err_text)
        try:
            data = json.loads(first_line[0])
        except json.JSONDecodeError as exc:
            log.error("yt-dlp returned invalid JSON for %s", url)
            raise AppError("download_failed", "Couldn't read video details. Please try again.", 502, True) from exc
        if not isinstance(data, dict) or not VIDEO_ID_RE.fullmatch(str(data.get("id", ""))):
            raise AppError("invalid_url", "That link isn't a single YouTube video.", 400)
        return data
    finally:
        if proc is not None:
            await kill_process_tree(proc)
        remove_tree(work_dir)


async def run_streaming(
    args: list[str],
    on_stdout_line: Callable[[str], Awaitable[None] | None],
    timeout: float,
) -> tuple[int, str]:
    """Run a command, feeding stdout lines to a callback. Returns (returncode, stderr tail).

    The process tree is killed on timeout or cancellation.
    """
    proc = await _spawn(args)
    stderr_tail: deque[str] = deque(maxlen=STDERR_TAIL_LINES)

    async def pump_stdout() -> None:
        assert proc.stdout is not None
        async for line in _iter_lines(proc.stdout):
            result = on_stdout_line(line)
            if asyncio.iscoroutine(result):
                await result

    async def pump_stderr() -> None:
        assert proc.stderr is not None
        async for line in _iter_lines(proc.stderr):
            stderr_tail.append(line.rstrip("\n"))

    try:
        await asyncio.wait_for(
            asyncio.gather(pump_stdout(), pump_stderr(), proc.wait()),
            timeout=timeout,
        )
    except TimeoutError as exc:
        raise AppError(
            "timeout",
            "The download took too long and was stopped. Try a lower quality or a shorter video.",
            504,
            True,
        ) from exc
    finally:
        await kill_process_tree(proc)
    return proc.returncode if proc.returncode is not None else -1, "\n".join(stderr_tail)


async def tool_version(args: list[str], timeout: float = 10) -> str | None:
    """Return the first output line of `<tool> --version`, or None if unavailable."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=_subprocess_env(),
            start_new_session=True,
        )
    except (FileNotFoundError, PermissionError, OSError):
        return None
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        await kill_process_tree(proc)
        return None
    if proc.returncode != 0:
        return None
    text = out.decode("utf-8", errors="replace").strip()
    return text.splitlines()[0][:200] if text else None
