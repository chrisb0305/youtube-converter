import os
import stat
import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings

FAKE_YTDLP = Path(__file__).with_name("fake_ytdlp.py")


def _executable(path: Path, body: str) -> Path:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


@pytest.fixture
def fake_bin(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _executable(bin_dir / "yt-dlp", f"#!/bin/sh\nexec {sys.executable} {FAKE_YTDLP} \"$@\"\n")
    _executable(bin_dir / "ffmpeg", "#!/bin/sh\necho 'ffmpeg version 7.0-test'\n")
    _executable(bin_dir / "ffprobe", "#!/bin/sh\necho 'ffprobe version 7.0-test'\n")
    _executable(bin_dir / "deno", "#!/bin/sh\necho 'deno 2.5.0-test'\n")
    return bin_dir


@pytest.fixture
def settings(tmp_path: Path, fake_bin: Path) -> Settings:
    return replace(
        Settings(),
        ytdlp_path=str(fake_bin / "yt-dlp"),
        ffmpeg_location=str(fake_bin),
        js_runtime_path=str(fake_bin / "deno"),
        temp_dir=tmp_path / "work",
        sse_disconnect_grace_seconds=5,
        rate_limit_per_minute=100,
    )


@pytest.fixture
def ytdlp_mode(monkeypatch):
    def set_mode(mode: str) -> None:
        monkeypatch.setenv("FAKE_YTDLP_MODE", mode)

    set_mode("ok")
    return set_mode


@pytest.fixture
def argv_log(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "argv.log"
    monkeypatch.setenv("FAKE_YTDLP_ARGV_LOG", str(path))
    return path


os.environ.setdefault("LOG_LEVEL", "WARNING")
