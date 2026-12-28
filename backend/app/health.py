"""Dependency checks for /api/health."""

from __future__ import annotations

import asyncio
import importlib.util
import time

from .config import Settings
from .ytdlp import ffmpeg_paths, js_runtime_binary, tool_version

_CACHE_SECONDS = 30.0


class HealthChecker:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._cached: tuple[float, dict] | None = None
        self._lock = asyncio.Lock()

    async def check(self) -> dict:
        # Cached + locked so the endpoint can't be used to spawn processes in bulk.
        async with self._lock:
            now = time.monotonic()
            if self._cached and now - self._cached[0] < _CACHE_SECONDS:
                return self._cached[1]
            result = await self._run_checks()
            self._cached = (now, result)
            return result

    async def _run_checks(self) -> dict:
        s = self.settings
        ffmpeg, ffprobe = ffmpeg_paths(s)
        js_bin = js_runtime_binary(s)

        async def version(binary: str | None, flag: str) -> str | None:
            return await tool_version([binary, flag]) if binary else None

        ytdlp_v, ffmpeg_v, ffprobe_v, js_v = await asyncio.gather(
            tool_version([s.ytdlp_path, "--version"]),
            version(ffmpeg, "-version"),
            version(ffprobe, "-version"),
            version(js_bin, "--version"),
        )
        ejs_installed = importlib.util.find_spec("yt_dlp_ejs") is not None
        components = {
            "yt_dlp": {"ok": ytdlp_v is not None, "version": ytdlp_v},
            "ffmpeg": {"ok": ffmpeg_v is not None, "version": ffmpeg_v, "path": ffmpeg},
            "ffprobe": {"ok": ffprobe_v is not None, "version": ffprobe_v, "path": ffprobe},
            "js_runtime": {"ok": js_v is not None, "name": s.js_runtime, "version": js_v, "path": js_bin},
            # The challenge-solver scripts yt-dlp runs inside the JS runtime.
            "yt_dlp_ejs": {
                "ok": ejs_installed or bool(s.remote_components),
                "installed": ejs_installed,
                "remote_components": s.remote_components or None,
            },
        }
        return {
            "status": "ok" if all(c["ok"] for c in components.values()) else "degraded",
            "components": components,
            "cookies_configured": bool(s.cookies_file),
            "proxy_configured": bool(s.proxy),
            "limits": {
                "max_duration_seconds": s.max_duration_seconds,
                "max_filesize_mb": s.max_filesize_mb,
                "rate_limit_per_minute": s.rate_limit_per_minute,
                "max_concurrent_downloads": s.max_concurrent_downloads,
            },
        }
