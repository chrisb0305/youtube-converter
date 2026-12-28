"""Request models. Every option is a closed set; free text is limited to the URL."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .formats import QUALITY_STEPS


class InfoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=2048)


class DownloadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=2048)
    mode: Literal["video", "audio"]
    container: Literal["mp4", "mkv", "webm"] = "mp4"
    quality: Literal["best"] | int = "best"
    compat: bool = False
    audio_format: Literal["mp3", "m4a", "opus", "flac", "wav"] = "mp3"
    audio_bitrate: Literal[320, 256, 192, 128] = 320

    @field_validator("quality")
    @classmethod
    def _check_quality(cls, value: str | int) -> str | int:
        if value != "best" and value not in QUALITY_STEPS:
            raise ValueError(f"quality must be 'best' or one of {list(QUALITY_STEPS)}")
        return value
