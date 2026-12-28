"""Format selection (what we ask yt-dlp for) and format summaries (what we show users)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

VideoContainer = Literal["mp4", "mkv", "webm"]
AudioFormat = Literal["mp3", "m4a", "opus", "flac", "wav"]
Mode = Literal["video", "audio"]

VIDEO_CONTAINERS: tuple[str, ...] = ("mp4", "mkv", "webm")
AUDIO_FORMATS: tuple[str, ...] = ("mp3", "m4a", "opus", "flac", "wav")
MP3_BITRATES: tuple[int, ...] = (320, 256, 192, 128)
# Quality is the YouTube "p" value (short side of the frame), so it works for
# vertical Shorts too.
QUALITY_STEPS: tuple[int, ...] = (4320, 2160, 1440, 1080, 720, 480, 360, 240, 144)

MIME_TYPES = {
    "mp4": "video/mp4",
    "mkv": "video/x-matroska",
    "webm": "video/webm",
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "opus": "audio/ogg",
    "flac": "audio/flac",
    "wav": "audio/wav",
}

# Containers in which yt-dlp can embed a cover image.
_THUMBNAIL_CONTAINERS = {"mp4", "mkv", "mp3", "m4a", "opus", "flac"}


@dataclass(frozen=True)
class DownloadOptions:
    mode: Mode
    container: VideoContainer = "mp4"
    quality: int | None = None  # None = best available
    compat: bool = False  # H.264/AAC in MP4 for maximum device compatibility
    audio_format: AudioFormat = "mp3"
    audio_bitrate: int = 320

    def __post_init__(self) -> None:
        if self.mode not in ("video", "audio"):
            raise ValueError("mode must be 'video' or 'audio'")
        if self.container not in VIDEO_CONTAINERS:
            raise ValueError("unsupported container")
        if self.audio_format not in AUDIO_FORMATS:
            raise ValueError("unsupported audio format")
        if self.quality is not None and self.quality not in QUALITY_STEPS:
            raise ValueError("unsupported quality")
        if self.audio_bitrate not in MP3_BITRATES:
            raise ValueError("unsupported audio bitrate")

    @property
    def output_ext(self) -> str:
        return self.container if self.mode == "video" else self.audio_format


def build_format_args(opts: DownloadOptions) -> list[str]:
    """Return yt-dlp arguments selecting and post-processing the requested format.

    Every value comes from a closed set validated in DownloadOptions, never from
    free-form user input.
    """
    args: list[str] = []
    if opts.mode == "video":
        sort: list[str] = []
        if opts.container == "mp4" and opts.compat:
            # Prefer H.264 + AAC (plays everywhere). YouTube rarely offers H.264
            # above 1080p, so this caps quality there for most videos.
            selector = "bv*[vcodec^=avc1]+ba[acodec^=mp4a]/b[vcodec^=avc1]/bv*+ba[acodec^=mp4a]/bv*+ba/b"
            sort.append("vcodec:h264")
            if opts.quality:
                sort.append(f"res:{opts.quality}")
            sort.append("acodec:aac")
        elif opts.container == "mp4":
            # Best video stream; prefer AAC audio so the MP4 stays widely playable.
            selector = "bv*+ba[ext=m4a]/bv*+ba/b"
            if opts.quality:
                sort.append(f"res:{opts.quality}")
        elif opts.container == "webm":
            # WebM only allows VP8/VP9/AV1 video with Vorbis/Opus audio.
            selector = (
                "bv*[ext=webm]+ba[ext=webm]"
                "/bv*[vcodec^=av01]+ba[acodec=opus]"
                "/b[ext=webm]"
            )
            if opts.quality:
                sort.append(f"res:{opts.quality}")
        else:  # mkv accepts every codec
            selector = "bv*+ba/b"
            if opts.quality:
                sort.append(f"res:{opts.quality}")

        args += ["-f", selector]
        if sort:
            args += ["-S", ",".join(sort)]
        args += [
            "--merge-output-format", opts.container,
            # If yt-dlp picks a single pre-merged file, remux it so the final
            # container always matches what the user asked for.
            "--remux-video", opts.container,
            "--embed-metadata",
            "--embed-chapters",
        ]
    else:
        fmt = opts.audio_format
        if fmt == "m4a":
            selector = "ba[ext=m4a]/ba/b"  # AAC source = no re-encode
        elif fmt == "opus":
            selector = "ba[acodec=opus]/ba/b"  # Opus source = no re-encode
        else:
            selector = "ba/b"
        quality = f"{opts.audio_bitrate}K" if fmt == "mp3" else "0"
        args += [
            "-f", selector,
            "-x",
            "--audio-format", fmt,
            "--audio-quality", quality,
            "--embed-metadata",
        ]

    if opts.output_ext in _THUMBNAIL_CONTAINERS:
        args += ["--embed-thumbnail", "--convert-thumbnails", "jpg"]
    return args


# --------------------------------------------------------------------------- #
# Info summaries
# --------------------------------------------------------------------------- #

_NOTE_RE = re.compile(r"^(\d{3,4})p")


def _codec_family(codec: str | None) -> str | None:
    if not codec or codec == "none":
        return None
    c = codec.lower()
    for prefix, name in (
        ("avc1", "H.264"), ("h264", "H.264"), ("av01", "AV1"), ("vp09", "VP9"), ("vp9", "VP9"),
        ("vp8", "VP8"), ("hev1", "H.265"), ("hvc1", "H.265"), ("h265", "H.265"),
        ("mp4a", "AAC"), ("aac", "AAC"), ("opus", "Opus"), ("vorbis", "Vorbis"),
        ("mp3", "MP3"), ("flac", "FLAC"), ("ac-3", "AC-3"), ("ec-3", "E-AC-3"),
    ):
        if c.startswith(prefix):
            return name
    return codec.split(".")[0]


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and value > 0:
        return float(value)
    return None


def _size(fmt: dict, duration: float | None) -> int | None:
    size = _num(fmt.get("filesize")) or _num(fmt.get("filesize_approx"))
    if size:
        return int(size)
    tbr = _num(fmt.get("tbr"))
    if tbr and duration:
        return int(tbr * 1000 / 8 * duration)
    return None


def _quality_p(fmt: dict) -> int | None:
    """YouTube's quality label (1080p, 2160p...) based on the frame's short side."""
    match = _NOTE_RE.match(str(fmt.get("format_note") or ""))
    if match:
        return int(match.group(1))
    width, height = fmt.get("width"), fmt.get("height")
    if isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0:
        return min(width, height)
    if isinstance(height, int) and height > 0:
        return height
    return None


def quality_label(p: int) -> str:
    names = {4320: "8K", 2160: "4K", 1440: "2K"}
    return f"{names[p]} ({p}p)" if p in names else f"{p}p"


def _is_usable(fmt: dict) -> bool:
    if not isinstance(fmt, dict) or not fmt.get("format_id"):
        return False
    if fmt.get("ext") == "mhtml" or "storyboard" in str(fmt.get("format_note") or "").lower():
        return False
    if str(fmt.get("protocol") or "").startswith("mhtml"):
        return False
    if fmt.get("has_drm"):
        return False
    vcodec, acodec = fmt.get("vcodec"), fmt.get("acodec")
    return not (vcodec in (None, "none") and acodec in (None, "none"))


def _safe_thumbnail(url: Any) -> str | None:
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme == "https" and (host.endswith(".ytimg.com") or host.endswith(".ggpht.com") or host == "ytimg.com"):
        return url
    return None


def summarize_info(data: dict, max_filesize_bytes: int) -> dict:
    """Turn yt-dlp's --dump-json output into a compact, deduplicated, sorted summary."""
    duration = _num(data.get("duration"))
    raw_formats = [f for f in data.get("formats") or [] if _is_usable(f)]

    video_fmts = [f for f in raw_formats if f.get("vcodec") not in (None, "none")]
    audio_only = [
        f for f in raw_formats
        if f.get("vcodec") in (None, "none") and f.get("acodec") not in (None, "none")
    ]

    best_audio = max(audio_only, key=lambda f: _num(f.get("abr")) or _num(f.get("tbr")) or 0, default=None)
    best_audio_size = _size(best_audio, duration) if best_audio else None

    # Video qualities, deduplicated by quality step.
    qualities: dict[int, dict] = {}
    for f in video_fmts:
        p = _quality_p(f)
        if not p:
            continue
        entry = qualities.setdefault(
            p, {"value": p, "label": quality_label(p), "fps": 0, "hdr": False,
                "codecs": set(), "has_h264": False, "_size": 0}
        )
        fps = _num(f.get("fps")) or 0
        entry["fps"] = max(entry["fps"], int(round(fps)))
        if str(f.get("dynamic_range") or "SDR").upper() not in ("SDR", "NONE"):
            entry["hdr"] = True
        family = _codec_family(f.get("vcodec"))
        if family:
            entry["codecs"].add(family)
            if family == "H.264":
                entry["has_h264"] = True
        size = _size(f, duration) or 0
        if f.get("acodec") in (None, "none"):
            size += best_audio_size or 0
        entry["_size"] = max(entry["_size"], size)

    video_qualities = []
    for p in sorted(qualities, reverse=True):
        e = qualities.pop(p)
        size = e.pop("_size") or None
        e["codecs"] = sorted(e["codecs"])
        e["filesize_approx"] = size
        e["exceeds_limit"] = bool(size and size > max_filesize_bytes)
        e["selectable"] = p in QUALITY_STEPS
        video_qualities.append(e)

    # Deduplicated format table for the "inspect formats" view.
    table: dict[tuple, dict] = {}
    for f in raw_formats:
        has_video = f.get("vcodec") not in (None, "none")
        has_audio = f.get("acodec") not in (None, "none")
        kind = "video+audio" if has_video and has_audio else ("video" if has_video else "audio")
        abr = _num(f.get("abr"))
        row = {
            "format_id": str(f.get("format_id")),
            "kind": kind,
            "ext": f.get("ext"),
            "quality": quality_label(_quality_p(f)) if has_video and _quality_p(f) else None,
            "resolution": f"{f['width']}x{f['height']}" if f.get("width") and f.get("height") else None,
            "fps": int(round(_num(f.get("fps")) or 0)) or None,
            "vcodec": _codec_family(f.get("vcodec")),
            "acodec": _codec_family(f.get("acodec")),
            "abr": int(round(abr)) if abr else None,
            "tbr": int(round(_num(f.get("tbr")) or 0)) or None,
            "filesize": _size(f, duration),
            "hdr": str(f.get("dynamic_range") or "SDR").upper() not in ("SDR", "NONE"),
            "note": str(f.get("format_note") or "") or None,
        }
        key = (kind, row["ext"], row["resolution"], row["fps"], row["vcodec"], row["acodec"],
               row["abr"] if kind == "audio" else None, row["hdr"], row["note"])
        existing = table.get(key)
        if existing is None or (row["tbr"] or 0) > (existing["tbr"] or 0):
            table[key] = row

    kind_order = {"video": 0, "video+audio": 1, "audio": 2}

    def sort_key(row: dict) -> tuple:
        res = 0
        if row["resolution"]:
            w, h = (int(x) for x in row["resolution"].split("x"))
            res = min(w, h)
        return (kind_order[row["kind"]], -res, -(row["fps"] or 0), -(row["abr"] or 0), -(row["tbr"] or 0))

    formats = sorted(table.values(), key=sort_key)

    audio_codecs = sorted({c for c in (_codec_family(f.get("acodec")) for f in audio_only) if c})
    best_abr = _num(best_audio.get("abr")) if best_audio else None

    return {
        "id": data.get("id"),
        "title": data.get("title") or data.get("id") or "Untitled",
        "channel": data.get("channel") or data.get("uploader") or None,
        "duration": int(duration) if duration else None,
        "thumbnail": _safe_thumbnail(data.get("thumbnail")),
        "webpage_url": data.get("webpage_url"),
        "view_count": data.get("view_count") if isinstance(data.get("view_count"), int) else None,
        "video_qualities": video_qualities,
        "audio": {
            "best_abr": int(round(best_abr)) if best_abr else None,
            "codecs": audio_codecs,
            "filesize_approx": best_audio_size,
        },
        "formats": formats,
    }
