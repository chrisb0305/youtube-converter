"""Safe download filenames and Content-Disposition headers."""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import quote

MAX_FILENAME_BYTES = 180  # Well under the 255-byte limit of common filesystems.

_INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_WHITESPACE_RE = re.compile(r"\s+")
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def _truncate_utf8(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    # errors="ignore" drops a trailing partial multi-byte sequence.
    return encoded[:max_bytes].decode("utf-8", errors="ignore")


def sanitize_filename(title: str | None, ext: str, fallback: str = "download") -> str:
    """Return a filename that is valid on Windows, macOS and Linux."""
    ext = re.sub(r"[^A-Za-z0-9]", "", ext or "")[:10] or "bin"
    name = unicodedata.normalize("NFC", title or "")
    # Drop invisible format characters (bidi overrides, zero-width joiners, ...).
    name = "".join(ch for ch in name if unicodedata.category(ch) not in ("Cc", "Cf"))
    name = _INVALID_CHARS_RE.sub(" ", name)
    name = _WHITESPACE_RE.sub(" ", name).strip().strip(".").strip()
    if not name:
        name = fallback
    if name.split(".")[0].upper() in _WINDOWS_RESERVED:
        name = f"_{name}"
    name = _truncate_utf8(name, MAX_FILENAME_BYTES - len(ext) - 1).rstrip(" .") or fallback
    return f"{name}.{ext}"


def content_disposition(filename: str) -> str:
    """Build an RFC 6266 header with an ASCII fallback plus a UTF-8 filename*."""
    ascii_name = unicodedata.normalize("NFKD", filename).encode("ascii", "ignore").decode("ascii")
    ascii_name = re.sub(r'["\\\x00-\x1f\x7f]', "", ascii_name).strip() or "download"
    if ascii_name.startswith("."):
        ascii_name = "download" + ascii_name
    utf8_name = quote(filename, safe="")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{utf8_name}"
