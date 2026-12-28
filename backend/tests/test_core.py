"""Unit tests for the pure modules (no web stack required)."""

import pytest

from app.errors import classify_ytdlp_error
from app.filenames import content_disposition, sanitize_filename
from app.formats import DownloadOptions, build_format_args, summarize_info
from app.progress import ProgressTracker
from app.ratelimit import SlidingWindowLimiter
from app.validation import InvalidURLError, extract_video_id, normalize_url

VID = "dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "url",
    [
        f"https://www.youtube.com/watch?v={VID}",
        f"https://youtube.com/watch?v={VID}&list=PL123&t=42s",
        f"http://m.youtube.com/watch?v={VID}",
        f"https://music.youtube.com/watch?v={VID}",
        f"https://youtu.be/{VID}?si=abc",
        f"youtu.be/{VID}",
        f"https://www.youtube.com/shorts/{VID}",
        f"https://youtube.com/shorts/{VID}?feature=share",
        f"https://www.youtube.com/embed/{VID}",
        f"https://www.youtube.com/live/{VID}",
        f"  https://www.youtube.com/watch?v={VID}  ",
        f"https://WWW.YOUTUBE.COM/watch?v={VID}",
    ],
)
def test_valid_urls(url):
    assert extract_video_id(url) == VID


@pytest.mark.parametrize(
    "url",
    [
        "",
        "not a url",
        f"https://evil.com/watch?v={VID}",
        f"https://youtube.com.evil.com/watch?v={VID}",
        f"https://www.youtube.com/watch?v={VID};rm -rf /",
        f"https://www.youtube.com/watch?v={VID}$(id)",
        "https://www.youtube.com/watch?v=--exec=id",
        f"https://www.youtube.com/watch?v={VID}&v=aaaaaaaaaaa",
        "https://www.youtube.com/playlist?list=PL123",
        "https://www.youtube.com/@channel",
        f"ftp://youtube.com/watch?v={VID}",
        f"javascript://youtube.com/watch?v={VID}",
        f"https://user:pass@youtube.com/watch?v={VID}",
        f"https://youtube.com:8080/watch?v={VID}",
        f"https://www.youtube.com/watch?v={VID}\n--exec id",
        "https://youtu.be/short",
        "https://youtube.com/" + "a" * 3000,
    ],
)
def test_invalid_urls(url):
    with pytest.raises(InvalidURLError):
        extract_video_id(url)


def test_normalize_returns_canonical_url():
    assert normalize_url(f"youtu.be/{VID}?t=1") == (VID, f"https://www.youtube.com/watch?v={VID}")


def test_sanitize_filename():
    assert sanitize_filename('a/b\\c:d*e?f"g<h>i|j', "mp4") == "a b c d e f g h i j.mp4"
    assert sanitize_filename("   ...   ", "mp3") == "download.mp3"
    assert sanitize_filename("CON", "mp4") == "_CON.mp4"
    assert sanitize_filename("evil\u202eexe.mp4", "mp3") == "evilexe.mp4.mp3"
    long_name = sanitize_filename("日本語" * 200, "flac")
    assert long_name.endswith(".flac")
    assert len(long_name.encode("utf-8")) <= 180


def test_content_disposition_has_ascii_fallback_and_utf8():
    header = content_disposition("Café “quotes”.mp4")
    assert header.startswith('attachment; filename="Cafe quotes.mp4"')
    assert "filename*=UTF-8''Caf%C3%A9%20%E2%80%9Cquotes%E2%80%9D.mp4" in header
    assert "\n" not in content_disposition("a\nb\r.mp4")


def test_format_args_video_mp4_compat():
    args = build_format_args(DownloadOptions(mode="video", container="mp4", quality=1080, compat=True))
    selector = args[args.index("-f") + 1]
    assert selector.startswith("bv*[vcodec^=avc1]+ba[acodec^=mp4a]")
    assert args[args.index("-S") + 1] == "vcodec:h264,res:1080,acodec:aac"
    assert args[args.index("--merge-output-format") + 1] == "mp4"
    assert "--embed-thumbnail" in args


def test_format_args_video_best_mkv_has_no_sort():
    args = build_format_args(DownloadOptions(mode="video", container="mkv"))
    assert args[args.index("-f") + 1] == "bv*+ba/b"
    assert "-S" not in args


def test_format_args_webm_has_no_thumbnail():
    args = build_format_args(DownloadOptions(mode="video", container="webm", quality=2160))
    assert "--embed-thumbnail" not in args
    assert "[ext=webm]" in args[args.index("-f") + 1]


@pytest.mark.parametrize("fmt", ["mp3", "m4a", "opus", "flac", "wav"])
def test_format_args_audio(fmt):
    args = build_format_args(DownloadOptions(mode="audio", audio_format=fmt, audio_bitrate=192))
    assert "-x" in args
    assert args[args.index("--audio-format") + 1] == fmt
    assert args[args.index("--audio-quality") + 1] == ("192K" if fmt == "mp3" else "0")
    assert ("--embed-thumbnail" in args) == (fmt != "wav")


def test_download_options_reject_unknown_values():
    with pytest.raises(ValueError):
        DownloadOptions(mode="video", container="avi")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        DownloadOptions(mode="video", quality=1234)


def test_summarize_info_dedupes_and_sorts():
    data = {
        "id": VID,
        "title": "T",
        "duration": 100,
        "thumbnail": "https://evil.example/x.jpg",
        "formats": [
            {"format_id": "sb0", "ext": "mhtml", "vcodec": "none", "acodec": "none", "format_note": "storyboard"},
            {"format_id": "140", "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 129, "filesize": 1000},
            {"format_id": "251", "ext": "webm", "vcodec": "none", "acodec": "opus", "abr": 140, "filesize": 1100},
            {"format_id": "137", "ext": "mp4", "vcodec": "avc1.64", "acodec": "none", "width": 1920, "height": 1080, "fps": 30, "format_note": "1080p", "tbr": 4000},
            {"format_id": "137b", "ext": "mp4", "vcodec": "avc1.64", "acodec": "none", "width": 1920, "height": 1080, "fps": 30, "format_note": "1080p", "tbr": 3000},
            {"format_id": "313", "ext": "webm", "vcodec": "vp9", "acodec": "none", "width": 3840, "height": 2160, "fps": 60, "format_note": "2160p60", "filesize": 10**10},
            {"format_id": "s1", "ext": "mp4", "vcodec": "avc1", "acodec": "none", "width": 1080, "height": 1920, "fps": 30, "format_note": "1080p"},
        ],
    }
    summary = summarize_info(data, max_filesize_bytes=10**9)
    assert summary["thumbnail"] is None
    assert [q["value"] for q in summary["video_qualities"]] == [2160, 1080]
    assert summary["video_qualities"][0]["label"] == "4K (2160p)"
    assert summary["video_qualities"][0]["exceeds_limit"] is True
    assert summary["video_qualities"][1]["has_h264"] is True
    assert summary["audio"]["best_abr"] == 140
    ids = [f["format_id"] for f in summary["formats"]]
    assert "sb0" not in ids and "137b" not in ids
    assert summary["formats"][0]["format_id"] == "313"
    assert summary["formats"][-1]["kind"] == "audio"


def test_progress_tracker_two_streams_and_postprocessing():
    t = ProgressTracker()
    t.feed("[info] x: Downloading 1 format(s): 137+140")
    t.feed("[download] Destination: /tmp/media.f137.mp4")
    assert t.stage == "Downloading video stream"
    t.feed("__YTC_DL__ downloading 500 1000 NA 1024.0 3")
    assert 38 < t.percent < 40
    assert t.speed == 1024.0 and t.eta == 3
    t.feed("__YTC_DL__ finished 1000 1000 NA NA NA")
    t.feed("[download] Destination: /tmp/media.f140.m4a")
    assert t.stage == "Downloading audio stream"
    t.feed("__YTC_DL__ downloading 10 NA 100 NA NA")
    assert t.total_bytes == 100
    t.feed("__YTC_PP__ started Merger")
    assert t.processing and t.stage == "Merging video and audio"
    assert 92 <= t.percent < 100
    before = t.percent
    t.feed("__YTC_DL__ downloading 0 1000 NA NA NA")  # never goes backwards
    assert t.percent >= before


def test_progress_tracker_flags():
    t = ProgressTracker()
    t.feed("[download] Some title does not pass filter (!is_live), skipping ..")
    assert t.filter_rejected == "live"
    t2 = ProgressTracker()
    t2.feed("[download] File is larger than max-filesize (1 bytes > 0 bytes). Aborting.")
    assert t2.too_large


@pytest.mark.parametrize(
    "stderr,code",
    [
        ("ERROR: [youtube] x: Private video. Sign in if you've been granted access", "private_video"),
        ("ERROR: [youtube] x: Video unavailable. This video has been removed by the uploader", "unavailable"),
        ("ERROR: [youtube] x: Sign in to confirm your age. This video may be inappropriate for some users.", "age_restricted"),
        ("ERROR: [youtube] x: Sign in to confirm you’re not a bot. Use --cookies", "bot_check"),
        ("ERROR: unable to download video data: HTTP Error 403: Forbidden", "upstream_forbidden"),
        ("ERROR: Unable to download webpage: HTTP Error 429: Too Many Requests", "upstream_rate_limited"),
        ("ERROR: [youtube] x: Requested format is not available. Use --list-formats", "format_unavailable"),
        ("ERROR: You have requested merging of multiple formats but ffmpeg is not installed", "ffmpeg_missing"),
        ("ERROR: Postprocessing: Conversion failed!", "postprocess_failed"),
        ("ERROR: [youtube] x: This live event will begin in 3 hours.", "upcoming"),
        ("WARNING: [youtube] something is not available\nERROR: Postprocessing: Conversion failed!", "postprocess_failed"),
        ("something totally unknown", "download_failed"),
    ],
)
def test_classify_errors(stderr, code):
    assert classify_ytdlp_error(stderr).code == code


def test_rate_limiter():
    limiter = SlidingWindowLimiter(limit=2, window_seconds=60)
    assert limiter.check("ip", now=0)[0]
    assert limiter.check("ip", now=1)[0]
    allowed, retry = limiter.check("ip", now=2)
    assert not allowed and retry == 58
    assert limiter.check("other", now=2)[0]
    assert limiter.check("ip", now=61)[0]
    limiter.prune(now=1000)
    assert limiter._hits == {}
