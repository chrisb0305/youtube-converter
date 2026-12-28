#!/usr/bin/env python3
"""Stand-in for yt-dlp used by the test-suite. Behaviour is selected with FAKE_YTDLP_MODE."""

import json
import os
import sys
import time

args = sys.argv[1:]
mode = os.environ.get("FAKE_YTDLP_MODE", "ok")

# Record argv so tests can assert on the exact command line.
log_path = os.environ.get("FAKE_YTDLP_ARGV_LOG")
if log_path:
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(args) + "\n")

if "--version" in args:
    print("2099.01.01")
    sys.exit(0)


def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default


if "--dump-json" in args:
    if mode == "private":
        print("ERROR: [youtube] dQw4w9WgXcQ: Private video. Sign in if you've been granted access", file=sys.stderr)
        sys.exit(1)
    if mode == "slow":
        time.sleep(30)
    print(json.dumps({
        "id": "dQw4w9WgXcQ",
        "title": "Test / Video: \"Title\"",
        "channel": "Test Channel",
        "duration": 212,
        "live_status": "is_live" if mode == "live" else "not_live",
        "thumbnail": "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg",
        "formats": [
            {"format_id": "140", "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 129.5, "filesize": 3_000_000},
            {"format_id": "251", "ext": "webm", "vcodec": "none", "acodec": "opus", "abr": 135.0, "filesize": 3_200_000},
            {"format_id": "137", "ext": "mp4", "vcodec": "avc1.640028", "acodec": "none", "width": 1920, "height": 1080, "fps": 25, "format_note": "1080p", "filesize": 50_000_000},
            {"format_id": "248", "ext": "webm", "vcodec": "vp9", "acodec": "none", "width": 1920, "height": 1080, "fps": 25, "format_note": "1080p", "filesize": 40_000_000},
        ],
    }))
    sys.exit(0)

out_dir = opt("-P", ".")
if "-x" in args:
    ext = opt("--audio-format")
else:
    ext = opt("--merge-output-format", "mp4")

print("[youtube] Extracting URL: https://www.youtube.com/watch?v=dQw4w9WgXcQ", flush=True)
with open(os.path.join(out_dir, "meta.info.json"), "w", encoding="utf-8") as fh:
    json.dump({"title": "Fake: Title?"}, fh)

if mode == "error403":
    print("ERROR: unable to download video data: HTTP Error 403: Forbidden", file=sys.stderr)
    sys.exit(1)
if mode == "live_filter":
    print("[download] Fake does not pass filter (!is_live), skipping ..", flush=True)
    sys.exit(0)
if mode == "too_large":
    print("[download] File is larger than max-filesize (999 bytes > 10 bytes). Aborting.", flush=True)
    sys.exit(0)

print("[info] dQw4w9WgXcQ: Downloading 1 format(s): 137+140", flush=True)
for stream in ("f137.mp4", "f140.m4a"):
    print(f"[download] Destination: {out_dir}/media.{stream}", flush=True)
    for done in (0, 500, 1000):
        print(f"__YTC_DL__ {'finished' if done == 1000 else 'downloading'} {done} 1000 NA 2048.5 1", flush=True)
        if mode == "slow":
            time.sleep(10)
        else:
            time.sleep(0.05)

print("__YTC_PP__ started Merger", flush=True)
print(f'[Merger] Merging formats into "{out_dir}/media.{ext}"', flush=True)
if mode == "no_output":
    sys.exit(0)
with open(os.path.join(out_dir, f"media.{ext}"), "wb") as fh:
    fh.write(b"\0" * 1024)
print("__YTC_PP__ finished Merger", flush=True)
sys.exit(0)
