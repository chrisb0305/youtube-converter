"""End-to-end job lifecycle tests against a fake yt-dlp binary (real subprocesses)."""

import asyncio
import json
from dataclasses import replace

import pytest

from app.errors import AppError
from app.formats import DownloadOptions
from app.jobs import JobManager
from app.ytdlp import fetch_info

URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
VID = "dQw4w9WgXcQ"


async def _wait_terminal(manager: JobManager, job, timeout: float = 10.0) -> list[tuple[str, dict]]:
    events = []

    async def consume():
        async for name, payload in manager.subscribe(job, poll_seconds=0.5):
            if name != "ping":
                events.append((name, payload))

    await asyncio.wait_for(consume(), timeout)
    return events


def _run(coro):
    return asyncio.run(coro)


def test_successful_video_job_and_single_use_file(settings, ytdlp_mode, argv_log):
    async def scenario():
        settings.temp_dir.mkdir(parents=True)
        manager = JobManager(settings)
        job = manager.create("1.2.3.4", VID, URL, DownloadOptions(mode="video", container="mkv", quality=1080))
        events = await _wait_terminal(manager, job)
        assert events[-1][0] == "done"
        percents = [p["percent"] for name, p in events if name == "progress"]
        assert percents == sorted(percents), "progress must never go backwards"
        assert any("Merging" in p["stage"] for _, p in events)
        assert events[-1][1]["filename"] == "Fake Title.mkv"

        path, _filename, mime, size = manager.claim_file(job)
        assert path.is_file() and mime == "video/x-matroska" and size == 1024
        with pytest.raises(AppError) as exc:
            manager.claim_file(job)
        assert exc.value.status_code == 410
        manager.release_file(job)
        assert not job.work_dir.exists()

        argv = json.loads(argv_log.read_text().splitlines()[-1])
        assert argv[-2:] == ["--", URL]
        assert "--ignore-config" in argv and "--no-playlist" in argv
        assert argv[argv.index("-S") + 1] == "res:1080"

    _run(scenario())


@pytest.mark.parametrize(
    "mode,code",
    [
        ("error403", "upstream_forbidden"),
        ("live_filter", "live_stream"),
        ("too_large", "too_large"),
        ("no_output", "postprocess_failed"),
    ],
)
def test_failed_jobs_report_error_and_clean_up(settings, ytdlp_mode, mode, code):
    ytdlp_mode(mode)

    async def scenario():
        settings.temp_dir.mkdir(parents=True)
        manager = JobManager(settings)
        job = manager.create("1.2.3.4", VID, URL, DownloadOptions(mode="audio", audio_format="mp3"))
        events = await _wait_terminal(manager, job)
        assert events[-1][0] == "failed"
        assert events[-1][1]["error"]["code"] == code
        assert list(settings.temp_dir.iterdir()) == []

    _run(scenario())


def test_cancel_kills_process_and_removes_files(settings, ytdlp_mode):
    ytdlp_mode("slow")

    async def scenario():
        settings.temp_dir.mkdir(parents=True)
        manager = JobManager(settings)
        job = manager.create("1.2.3.4", VID, URL, DownloadOptions(mode="video"))
        await asyncio.sleep(1.0)
        assert job.status == "downloading"
        assert any(settings.temp_dir.iterdir())
        await manager.cancel(job, "bye")
        assert job.status == "cancelled" and job.error.message == "bye"
        assert list(settings.temp_dir.iterdir()) == []

    _run(scenario())


def test_unwatched_job_is_cancelled(settings, ytdlp_mode):
    ytdlp_mode("slow")

    async def scenario():
        settings.temp_dir.mkdir(parents=True)
        manager = JobManager(settings)  # grace = 5s in the fixture
        job = manager.create("1.2.3.4", VID, URL, DownloadOptions(mode="video"))
        await asyncio.sleep(8)
        assert job.status == "cancelled"
        assert "disconnected" in job.error.message
        assert list(settings.temp_dir.iterdir()) == []

    _run(scenario())


def test_download_timeout(settings, ytdlp_mode):
    ytdlp_mode("slow")
    s = replace(settings, download_timeout_seconds=2)

    async def scenario():
        s.temp_dir.mkdir(parents=True)
        manager = JobManager(s)
        job = manager.create("1.2.3.4", VID, URL, DownloadOptions(mode="video"))
        events = await _wait_terminal(manager, job, timeout=15)
        assert events[-1][1]["error"]["code"] == "timeout"
        assert list(s.temp_dir.iterdir()) == []

    _run(scenario())


def test_per_ip_job_limit(settings, ytdlp_mode):
    ytdlp_mode("slow")
    s = replace(settings, max_active_jobs_per_ip=1)

    async def scenario():
        s.temp_dir.mkdir(parents=True)
        manager = JobManager(s)
        manager.create("1.2.3.4", VID, URL, DownloadOptions(mode="video"))
        with pytest.raises(AppError) as exc:
            manager.create("1.2.3.4", VID, URL, DownloadOptions(mode="video"))
        assert exc.value.status_code == 429
        manager.create("5.6.7.8", VID, URL, DownloadOptions(mode="video"))
        await manager.shutdown()
        assert list(s.temp_dir.iterdir()) == []

    _run(scenario())


def test_missing_ffmpeg_is_reported(settings, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    s = replace(settings, ffmpeg_location=str(empty))

    async def scenario():
        manager = JobManager(s)
        with pytest.raises(AppError) as exc:
            manager.create("1.2.3.4", VID, URL, DownloadOptions(mode="video"))
        assert exc.value.code == "ffmpeg_missing"

    _run(scenario())


def test_sweep_removes_only_our_old_dirs(settings):
    import os
    import time

    settings.temp_dir.mkdir(parents=True)
    old = settings.temp_dir / ("job-" + "a" * 32)
    fresh = settings.temp_dir / ("job-" + "b" * 32)
    foreign = settings.temp_dir / "keep-me"
    for d in (old, fresh, foreign):
        d.mkdir()
    past = time.time() - settings.orphan_max_age_seconds - 10
    os.utime(old, (past, past))
    os.utime(foreign, (past, past))
    JobManager(settings).sweep()
    assert not old.exists() and fresh.exists() and foreign.exists()


def test_fetch_info_and_errors(settings, ytdlp_mode):
    async def scenario():
        settings.temp_dir.mkdir(parents=True)
        data = await fetch_info(URL, settings)
        assert data["id"] == VID
        ytdlp_mode("private")
        with pytest.raises(AppError) as exc:
            await fetch_info(URL, settings)
        assert exc.value.code == "private_video"
        ytdlp_mode("slow")
        with pytest.raises(AppError) as exc:
            await fetch_info(URL, replace(settings, info_timeout_seconds=1))
        assert exc.value.code == "timeout"
        assert list(settings.temp_dir.iterdir()) == []

    _run(scenario())
