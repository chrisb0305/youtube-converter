"""Runtime configuration, read once from environment variables.

Kept dependency-free (no pydantic-settings) so the core modules can be imported
and unit-tested without the web stack installed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be an integer, got {raw!r}") from exc
    if value < minimum:
        raise ValueError(f"Environment variable {name} must be >= {minimum}, got {value}")
    return value


def _str(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _list(name: str) -> list[str]:
    return [item.strip() for item in os.environ.get(name, "").split(",") if item.strip()]


_SUPPORTED_JS_RUNTIMES = {"deno", "node", "bun", "quickjs"}


@dataclass(frozen=True)
class Settings:
    # Binaries
    ytdlp_path: str = "yt-dlp"
    ffmpeg_location: str = ""  # Empty = rely on PATH. Otherwise a dir or the ffmpeg binary.
    js_runtime: str = "deno"  # deno | node | bun | quickjs
    js_runtime_path: str = ""  # Optional explicit path to the runtime binary.
    remote_components: str = ""  # e.g. "ejs:github" if yt-dlp-ejs is not installed.

    # Network / anti-bot
    cookies_file: str = ""  # Path to a Netscape-format cookies.txt (optional).
    proxy: str = ""  # e.g. http://user:pass@host:port or socks5://host:port

    # Limits
    max_duration_seconds: int = 3 * 60 * 60
    max_filesize_mb: int = 4096
    rate_limit_per_minute: int = 5
    max_concurrent_downloads: int = 3
    max_active_jobs_per_ip: int = 2
    info_timeout_seconds: int = 60
    download_timeout_seconds: int = 30 * 60

    # Temp files / cleanup
    temp_dir: Path = Path("/tmp/ytconv")
    orphan_max_age_seconds: int = 30 * 60
    cleanup_interval_seconds: int = 5 * 60
    file_ttl_seconds: int = 10 * 60  # Finished but never fetched files are removed after this.
    sse_disconnect_grace_seconds: int = 45  # Cancel a job if nobody watches it for this long.

    # Web
    cors_origins: list[str] = field(default_factory=list)
    static_dir: str = ""
    log_level: str = "INFO"

    @property
    def max_filesize_bytes(self) -> int:
        return self.max_filesize_mb * 1024 * 1024

    @classmethod
    def from_env(cls) -> Settings:
        js_runtime = _str("JS_RUNTIME", "deno").lower()
        if js_runtime not in _SUPPORTED_JS_RUNTIMES:
            raise ValueError(
                f"JS_RUNTIME must be one of {sorted(_SUPPORTED_JS_RUNTIMES)}, got {js_runtime!r}"
            )
        return cls(
            ytdlp_path=_str("YTDLP_PATH", "yt-dlp"),
            ffmpeg_location=_str("FFMPEG_LOCATION"),
            js_runtime=js_runtime,
            js_runtime_path=_str("JS_RUNTIME_PATH"),
            remote_components=_str("YTDLP_REMOTE_COMPONENTS"),
            cookies_file=_str("COOKIES_FILE"),
            proxy=_str("PROXY"),
            max_duration_seconds=_int("MAX_DURATION_SECONDS", 3 * 60 * 60, 1),
            max_filesize_mb=_int("MAX_FILESIZE_MB", 4096, 1),
            rate_limit_per_minute=_int("RATE_LIMIT_PER_MINUTE", 5, 1),
            max_concurrent_downloads=_int("MAX_CONCURRENT_DOWNLOADS", 3, 1),
            max_active_jobs_per_ip=_int("MAX_ACTIVE_JOBS_PER_IP", 2, 1),
            info_timeout_seconds=_int("INFO_TIMEOUT_SECONDS", 60, 5),
            download_timeout_seconds=_int("DOWNLOAD_TIMEOUT_SECONDS", 30 * 60, 30),
            temp_dir=Path(_str("TEMP_DIR", "/tmp/ytconv")),
            orphan_max_age_seconds=_int("ORPHAN_MAX_AGE_SECONDS", 30 * 60, 60),
            cleanup_interval_seconds=_int("CLEANUP_INTERVAL_SECONDS", 5 * 60, 10),
            file_ttl_seconds=_int("FILE_TTL_SECONDS", 10 * 60, 30),
            sse_disconnect_grace_seconds=_int("SSE_DISCONNECT_GRACE_SECONDS", 45, 5),
            cors_origins=_list("CORS_ORIGINS"),
            static_dir=_str("STATIC_DIR"),
            log_level=_str("LOG_LEVEL", "INFO").upper(),
        )
