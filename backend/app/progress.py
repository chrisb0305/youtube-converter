"""Parse yt-dlp's stdout into a progress snapshot."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

DOWNLOAD_MARKER = "__YTC_DL__"
POSTPROCESS_MARKER = "__YTC_PP__"

# Passed to yt-dlp via --progress-template. "NA" is printed for missing fields.
PROGRESS_TEMPLATE_ARGS = [
    "--progress-template",
    "download:" + DOWNLOAD_MARKER
    + " %(progress.status)s %(progress.downloaded_bytes)s %(progress.total_bytes)s"
    + " %(progress.total_bytes_estimate)s %(progress.speed)s %(progress.eta)s",
    "--progress-template",
    "postprocess:" + POSTPROCESS_MARKER + " %(progress.status)s %(progress.postprocessor)s",
]

_FORMATS_RE = re.compile(r"^\[info\] [^:]+: Downloading \d+ format\(s\): (\S+)")
_DESTINATION_RE = re.compile(r"^\[download\] Destination: ")
_BRACKET_RE = re.compile(r"^\[(\w+)\]")

# Share of the progress bar given to downloading; the rest is post-processing.
DOWNLOAD_SHARE = 92.0

_STAGE_LABELS = {
    "Merger": "Merging video and audio",
    "FFmpegMerger": "Merging video and audio",
    "ExtractAudio": "Converting audio",
    "FFmpegExtractAudio": "Converting audio",
    "VideoRemuxer": "Remuxing video",
    "FFmpegVideoRemuxer": "Remuxing video",
    "VideoConvertor": "Converting video",
    "FFmpegVideoConvertor": "Converting video",
    "EmbedThumbnail": "Embedding thumbnail",
    "ThumbnailsConvertor": "Preparing thumbnail",
    "FFmpegThumbnailsConvertor": "Preparing thumbnail",
    "Metadata": "Writing metadata",
    "FFmpegMetadata": "Writing metadata",
    "FixupM4a": "Fixing container",
    "FixupM3u8": "Fixing container",
    "FixupStretched": "Fixing container",
    "FixupDuplicateMoov": "Fixing container",
    "FixupTimestamp": "Fixing container",
    "MoveFiles": "Finalizing",
    "MoveFilesAfterDownload": "Finalizing",
}


def _to_float(token: str) -> float | None:
    if token in ("NA", "None", ""):
        return None
    try:
        value = float(token)
    except ValueError:
        return None
    return value if value >= 0 else None


@dataclass
class ProgressTracker:
    stage: str = "Starting"
    percent: float = 0.0
    speed: float | None = None  # bytes/second
    eta: int | None = None  # seconds
    downloaded_bytes: int | None = None
    total_bytes: int | None = None
    stream_count: int = 1
    stream_index: int = -1
    processing: bool = False
    filter_rejected: str | None = None  # "live" | "duration" | "other"
    too_large: bool = False
    _stream_weights: list[float] = field(default_factory=lambda: [1.0])

    def _set_stream_count(self, count: int) -> None:
        self.stream_count = max(1, count)
        if self.stream_count == 2:
            # Video is first and usually far larger than audio.
            self._stream_weights = [0.85, 0.15]
        else:
            self._stream_weights = [1.0 / self.stream_count] * self.stream_count

    def _stream_label(self) -> str:
        if self.stream_count == 2:
            return "Downloading video stream" if self.stream_index <= 0 else "Downloading audio stream"
        return "Downloading"

    def _bump(self, value: float) -> None:
        self.percent = round(min(100.0, max(self.percent, value)), 1)

    def feed(self, line: str) -> bool:
        """Consume one stdout line. Returns True when the snapshot changed."""
        line = line.rstrip("\r\n")
        if not line:
            return False

        if line.startswith(DOWNLOAD_MARKER):
            parts = line.split()
            if len(parts) < 7:
                return False
            _, status, done, total, estimate, speed, eta = parts[:7]
            done_f = _to_float(done)
            total_f = _to_float(total) or _to_float(estimate)
            self.downloaded_bytes = int(done_f) if done_f is not None else self.downloaded_bytes
            self.total_bytes = int(total_f) if total_f else self.total_bytes
            self.speed = _to_float(speed)
            eta_f = _to_float(eta)
            self.eta = int(eta_f) if eta_f is not None else None
            self.stream_index = max(self.stream_index, 0)
            idx = min(self.stream_index, self.stream_count - 1)
            fraction = 1.0 if status == "finished" else (
                (done_f / total_f) if done_f is not None and total_f else 0.0
            )
            fraction = min(1.0, max(0.0, fraction))
            base = sum(self._stream_weights[:idx])
            self._bump((base + self._stream_weights[idx] * fraction) * DOWNLOAD_SHARE)
            if not self.processing:
                self.stage = self._stream_label()
            return True

        if line.startswith(POSTPROCESS_MARKER):
            parts = line.split()
            if len(parts) >= 3:
                self._enter_processing(parts[2])
                return True
            return False

        if "does not pass filter" in line:
            if "is_live" in line:
                self.filter_rejected = "live"
            elif "duration" in line:
                self.filter_rejected = "duration"
            else:
                self.filter_rejected = "other"
            return False

        if "larger than max-filesize" in line:
            self.too_large = True
            return False

        match = _FORMATS_RE.match(line)
        if match:
            self._set_stream_count(match.group(1).count("+") + 1)
            return False

        if _DESTINATION_RE.match(line):
            if not self.processing:
                self.stream_index = min(self.stream_index + 1, self.stream_count - 1)
                self.stage = self._stream_label()
                return True
            return False

        bracket = _BRACKET_RE.match(line)
        if bracket and bracket.group(1) in _STAGE_LABELS:
            self._enter_processing(bracket.group(1))
            return True
        return False

    def _enter_processing(self, name: str) -> None:
        label = _STAGE_LABELS.get(name)
        if label is None:
            return
        self.processing = True
        self.stage = label
        self.speed = None
        self.eta = None
        self._bump(DOWNLOAD_SHARE)
        # Creep forward a little per post-processing step so the bar keeps moving.
        self._bump(min(99.0, self.percent + 1.5))

    def snapshot(self) -> dict:
        return {
            "stage": self.stage,
            "percent": self.percent,
            "speed": self.speed,
            "eta": self.eta,
            "downloaded_bytes": self.downloaded_bytes,
            "total_bytes": self.total_bytes,
        }
