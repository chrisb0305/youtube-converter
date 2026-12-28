"""Human-readable application errors and yt-dlp stderr classification."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class AppError(Exception):
    code: str
    message: str
    status_code: int = 400
    retryable: bool = False
    headers: dict[str, str] | None = None

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"{self.code}: {self.message}"

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "retryable": self.retryable}


_COOKIE_HINT = (
    " If you self-host this app, configure COOKIES_FILE (cookies.txt) or PROXY; see the README."
)

# Ordered: first match wins. Patterns are matched case-insensitively against stderr.
_RULES: list[tuple[re.Pattern[str], AppError]] = [
    (
        re.compile(r"no supported javascript runtime|js runtime|jsc|n challenge|signature extraction failed|nsig extraction failed", re.IGNORECASE),
        AppError(
            "extractor_outdated",
            "The server couldn't solve YouTube's player challenge. The server admin should update "
            "yt-dlp and check that a JavaScript runtime (Deno or Node.js) is installed.",
            502,
            True,
        ),
    ),
    (
        re.compile(r"sign in to confirm you.{0,3}re not a bot|confirm you are not a bot", re.IGNORECASE),
        AppError(
            "bot_check",
            "YouTube is asking this server to prove it isn't a bot. Try again later." + _COOKIE_HINT,
            503,
            True,
        ),
    ),
    (
        re.compile(r"sign in to confirm your age|age[- ]restricted|inappropriate for some users", re.IGNORECASE),
        AppError(
            "age_restricted",
            "This video is age-restricted and requires a signed-in account." + _COOKIE_HINT,
            403,
        ),
    ),
    (
        re.compile(r"private video|video is private", re.IGNORECASE),
        AppError("private_video", "This video is private.", 403),
    ),
    (
        re.compile(r"members[- ]only|join this channel", re.IGNORECASE),
        AppError("members_only", "This video is only available to channel members.", 403),
    ),
    (
        re.compile(r"not available in your country|blocked it in your country|geo.?restrict", re.IGNORECASE),
        AppError("geo_blocked", "This video isn't available in the server's region.", 451),
    ),
    (
        re.compile(r"this live event will begin|premieres in|is_upcoming", re.IGNORECASE),
        AppError("upcoming", "This is an upcoming live stream or premiere. Try again after it ends.", 422),
    ),
    (
        re.compile(r"is live|live stream|currently live|does not pass filter.*is_live", re.IGNORECASE),
        AppError("live_stream", "Live streams can't be downloaded. Try again after the stream ends.", 422),
    ),
    (
        re.compile(r"does not pass filter.*duration|duration.*does not pass filter", re.IGNORECASE),
        AppError("too_long", "This video is longer than the server allows.", 413),
    ),
    (
        re.compile(r"larger than max-filesize|file is larger than", re.IGNORECASE),
        AppError("too_large", "This file is larger than the server allows.", 413),
    ),
    (
        re.compile(r"http error 429|too many requests", re.IGNORECASE),
        AppError(
            "upstream_rate_limited",
            "YouTube is rate-limiting this server. Wait a few minutes and try again." + _COOKIE_HINT,
            503,
            True,
        ),
    ),
    (
        re.compile(r"http error 403|403: forbidden|forbidden", re.IGNORECASE),
        AppError(
            "upstream_forbidden",
            "YouTube refused the request (HTTP 403). Try again; if it keeps happening the server "
            "admin should update yt-dlp." + _COOKIE_HINT,
            502,
            True,
        ),
    ),
    (
        re.compile(r"requested format is not available|no video formats found", re.IGNORECASE),
        AppError(
            "format_unavailable",
            "That format/quality isn't available for this video. Pick a different option.",
            422,
        ),
    ),
    (
        re.compile(r"ffmpeg not found|ffprobe not found|ffprobe and ffmpeg not found|ffmpeg is not installed", re.IGNORECASE),
        AppError(
            "ffmpeg_missing",
            "The server is missing ffmpeg/ffprobe, which are required to merge and convert media.",
            500,
        ),
    ),
    (
        re.compile(r"postprocessing|conversion failed|error opening output|could not write header|merging", re.IGNORECASE),
        AppError(
            "postprocess_failed",
            "Converting or merging the media failed. Try a different format (MKV accepts every codec).",
            500,
            True,
        ),
    ),
    (
        re.compile(r"video unavailable|has been removed|no longer available|does not exist|account .* terminated|is not available", re.IGNORECASE),
        AppError("unavailable", "This video is unavailable. It may have been deleted or made private.", 404),
    ),
    (
        re.compile(r"unsupported url|incomplete youtube id|invalid url", re.IGNORECASE),
        AppError("invalid_url", "That link isn't a supported YouTube video.", 400),
    ),
    (
        re.compile(r"timed out|timeout|connection reset|temporary failure in name resolution|network is unreachable|unable to download", re.IGNORECASE),
        AppError(
            "network_error",
            "The server had trouble reaching YouTube. Please try again.",
            502,
            True,
        ),
    ),
]


def classify_ytdlp_error(stderr: str) -> AppError:
    """Map yt-dlp stderr output to a friendly AppError.

    Only lines starting with "ERROR:" are considered first, because yt-dlp prints
    plenty of harmless WARNING lines that would otherwise cause false matches.
    """
    error_lines = "\n".join(line for line in stderr.splitlines() if line.startswith("ERROR"))
    for haystack in (error_lines, stderr) if error_lines else (stderr,):
        for pattern, error in _RULES:
            if pattern.search(haystack):
                return AppError(error.code, error.message, error.status_code, error.retryable)
    return AppError(
        "download_failed",
        "Something went wrong while processing this video. Please try again.",
        502,
        True,
    )
