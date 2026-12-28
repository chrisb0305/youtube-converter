"""Strict YouTube URL validation.

User input never reaches yt-dlp directly. We extract the 11-character video ID
and rebuild a canonical URL, so nothing the user typed (extra query params,
playlist IDs, option-looking strings, shell metacharacters) can influence the
command line.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
MAX_URL_LENGTH = 2048

_WATCH_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
}
_SHORT_HOSTS = {"youtu.be", "www.youtu.be"}
# Path prefixes on youtube.com that are followed by the video ID.
_PATH_PREFIXES = ("shorts", "embed", "live", "v")


class InvalidURLError(ValueError):
    """Raised when the input is not a supported YouTube video URL."""


def extract_video_id(raw: str) -> str:
    """Return the video ID from a supported YouTube URL or raise InvalidURLError."""
    if not isinstance(raw, str):
        raise InvalidURLError("URL must be a string.")
    url = raw.strip()
    if not url:
        raise InvalidURLError("Please paste a YouTube link.")
    if len(url) > MAX_URL_LENGTH:
        raise InvalidURLError("That URL is too long.")
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in url):
        raise InvalidURLError("That URL contains invalid characters.")

    # Allow users to paste links without a scheme ("youtu.be/abc...").
    if "://" not in url:
        url = "https://" + url

    try:
        parts = urlsplit(url)
        port = parts.port  # Raises ValueError for garbage ports.
    except ValueError as exc:
        raise InvalidURLError("That doesn't look like a valid URL.") from exc

    if parts.scheme.lower() not in ("http", "https"):
        raise InvalidURLError("Only http(s) YouTube links are supported.")
    if parts.username or parts.password or port not in (None, 80, 443):
        raise InvalidURLError("That doesn't look like a valid YouTube link.")

    host = (parts.hostname or "").lower().rstrip(".")
    segments = [s for s in parts.path.split("/") if s]
    candidate: str | None = None

    if host in _SHORT_HOSTS:
        if segments:
            candidate = segments[0]
    elif host in _WATCH_HOSTS:
        if segments == ["watch"]:
            values = parse_qs(parts.query).get("v", [])
            candidate = values[0] if len(values) == 1 else None
        elif len(segments) >= 2 and segments[0] in _PATH_PREFIXES:
            candidate = segments[1]
    else:
        raise InvalidURLError("Only YouTube links (youtube.com, youtu.be) are supported.")

    if not candidate or not VIDEO_ID_RE.fullmatch(candidate):
        raise InvalidURLError(
            "Unsupported YouTube link. Use a video link such as "
            "https://www.youtube.com/watch?v=..., https://youtu.be/... or a Shorts link."
        )
    return candidate


def canonical_url(video_id: str) -> str:
    if not VIDEO_ID_RE.fullmatch(video_id):
        raise InvalidURLError("Invalid video ID.")
    return f"https://www.youtube.com/watch?v={video_id}"


def normalize_url(raw: str) -> tuple[str, str]:
    """Validate user input and return (video_id, canonical_url)."""
    video_id = extract_video_id(raw)
    return video_id, canonical_url(video_id)
