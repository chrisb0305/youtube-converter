# YouTube Converter

A self-hosted web app that downloads YouTube videos and audio in the best available quality. Paste a link, preview the video, pick a format, and the file downloads with live progress.

- **Video:** MP4, MKV, WebM, from 144p up to 4K/8K (whatever YouTube offers). Separate video and audio streams are merged with ffmpeg (`bv*+ba/b`). An optional H.264/AAC MP4 mode makes files play everywhere.
- **Audio:** MP3 (up to 320 kbps), M4A/AAC, Opus, FLAC, WAV. Title, artist and cover art are embedded when the container supports it.
- **Stack:** FastAPI + yt-dlp + ffmpeg + Deno on the backend; React + Vite + Tailwind CSS on the frontend; one Docker image.

> **Use responsibly.** Only download content you own or have explicit permission to download. Downloading copyrighted material without permission may violate copyright law and YouTube's Terms of Service. You are responsible for how you use this tool.

## Quick start (Docker)

```bash
cp .env.example .env        # optional, every setting has a default
docker compose up -d --build
```

Open http://localhost:8000. Check dependencies at http://localhost:8000/api/health.

The image installs Python 3.12, the latest `yt-dlp[default]` (which includes the `yt-dlp-ejs` challenge solver and `mutagen`), `ffmpeg` + `ffprobe` from Debian, and Deno. The build fails if any of them is missing.

## Local development

Requirements: Python 3.11+, Node.js 22+, ffmpeg/ffprobe binaries, and Deno 2.3+ (or Node.js 22+, see `JS_RUNTIME`).

**ffmpeg must be the system binary.** `pip install ffmpeg` installs an unrelated Python package, not ffmpeg. Install it with:

| OS | Command |
| --- | --- |
| Debian/Ubuntu | `sudo apt install ffmpeg` |
| Fedora | `sudo dnf install ffmpeg` (RPM Fusion) |
| macOS | `brew install ffmpeg` |
| Windows | `winget install Gyan.FFmpeg` |

Verify with `ffmpeg -version` and `ffprobe -version`. If they aren't on `PATH`, set `FFMPEG_LOCATION` to the folder containing them.

Install Deno: `curl -fsSL https://deno.land/install.sh | sh` (or `brew install deno`, `winget install DenoLand.Deno`).

```bash
# Backend (terminal 1)
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
TEMP_DIR=/tmp/ytconv uvicorn app.main:app --reload --port 8000

# Frontend (terminal 2), proxies /api to :8000
cd frontend
npm install
npm run dev     # http://localhost:5173
```

Run the backend tests with `cd backend && pytest`. They use a fake `yt-dlp` binary, so they need no network access.

## Updating yt-dlp

YouTube changes often, and most failures ("Signature extraction failed", 403s, missing formats) are fixed by updating yt-dlp.

```bash
# Docker: rebuild with a fresh yt-dlp layer
docker compose build --build-arg YTDLP_CACHE_BUST=$(date +%s) && docker compose up -d

# Local
pip install -U "yt-dlp[default]"
```

## Configuration

Set these as environment variables (or in `.env` for Docker Compose).

| Variable | Default | Description |
| --- | --- | --- |
| `MAX_DURATION_SECONDS` | `10800` | Reject videos longer than this |
| `MAX_FILESIZE_MB` | `4096` | Reject downloads larger than this |
| `RATE_LIMIT_PER_MINUTE` | `5` | Per IP, applied separately to `/api/info` and `/api/download` |
| `MAX_CONCURRENT_DOWNLOADS` | `3` | Server-wide; extra jobs wait in a queue |
| `MAX_ACTIVE_JOBS_PER_IP` | `2` | Concurrent jobs per IP |
| `INFO_TIMEOUT_SECONDS` | `60` | Timeout for metadata lookups |
| `DOWNLOAD_TIMEOUT_SECONDS` | `1800` | Hard limit per download job; the process tree is killed |
| `FILE_TTL_SECONDS` | `600` | Finished files not fetched within this time are deleted |
| `ORPHAN_MAX_AGE_SECONDS` | `1800` | Background sweeper deletes stray temp dirs older than this |
| `SSE_DISCONNECT_GRACE_SECONDS` | `45` | Cancel a job when no browser has watched its progress for this long |
| `COOKIES_FILE` | | Path to a Netscape `cookies.txt` |
| `PROXY` | | `http://…` or `socks5://…` proxy for yt-dlp |
| `JS_RUNTIME` / `JS_RUNTIME_PATH` | `deno` | `deno`, `node`, `bun` or `quickjs`, plus an optional binary path |
| `YTDLP_REMOTE_COMPONENTS` | | e.g. `ejs:github`, only if `yt-dlp-ejs` isn't installed |
| `FFMPEG_LOCATION` | | Folder with ffmpeg/ffprobe (or the ffmpeg binary) |
| `TEMP_DIR` | `/tmp/ytconv` | Work directory for downloads |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Reverse proxy IPs trusted for `X-Forwarded-For` (Docker only) |
| `CORS_ORIGINS` | | Comma-separated origins, only needed if the UI is hosted elsewhere |

**Run a single worker.** Jobs, progress and rate limits are kept in memory, so the app must run as one uvicorn process. To scale, run multiple containers behind a load balancer with sticky sessions.

**Behind a reverse proxy** (nginx, Caddy, Traefik), set `FORWARDED_ALLOW_IPS` to the proxy's IP so rate limiting sees real client IPs, and disable response buffering for `/api/download/*/events` (nginx: the app already sends `X-Accel-Buffering: no`).

### Cookies and proxies (self-hosted only)

If YouTube responds with "Sign in to confirm you're not a bot", HTTP 403/429, or age restrictions:

1. Export cookies from a browser where you are signed in to YouTube, using a "cookies.txt" extension, or `yt-dlp --cookies-from-browser firefox --cookies cookies.txt --skip-download <url>`. Use a throwaway account; heavy use can get it flagged.
2. Save the file as `./cookies/cookies.txt` and make it readable (`chmod 644`).
3. Set `COOKIES_FILE=/cookies/cookies.txt` in `.env` and run `docker compose up -d`.

The app copies the file per request, so the original is never modified. Alternatively, set `PROXY` to route yt-dlp through a residential proxy.

## API

All errors use the shape `{"error": {"code": "...", "message": "...", "retryable": bool}}`.

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Versions of yt-dlp, ffmpeg, ffprobe, JS runtime; `503` if any is missing |
| `POST` | `/api/info` | `{"url"}` → title, channel, duration, thumbnail, quality options, deduplicated stream table |
| `POST` | `/api/download` | Starts a job and returns `202 {job_id, events_url, file_url}` |
| `GET` | `/api/download/{id}/events` | Server-Sent Events: `progress` (percent, speed, ETA, stage), then `done` or `failed` |
| `GET` | `/api/download/{id}/file` | Streams the finished file once with `Content-Disposition: attachment`, then deletes it |
| `DELETE` | `/api/download/{id}` | Cancels a job and deletes its files |

`POST /api/download` body: `{"url", "mode": "video"|"audio", "container": "mp4"|"mkv"|"webm", "quality": "best"|2160|1440|1080|720|480|360|240|144, "compat": bool, "audio_format": "mp3"|"m4a"|"opus"|"flac"|"wav", "audio_bitrate": 320|256|192|128}`.

The download is split into "start job" and "fetch file" so the browser can show live progress and then save the file straight to disk through a normal download, without buffering it in memory.

## How it works

1. The URL is validated on both sides. The backend extracts the 11-character video ID and rebuilds a canonical `https://www.youtube.com/watch?v=<id>`. Raw user input never reaches the command line, and every command runs as an argument list (no shell). Option values come from fixed lists.
2. `yt-dlp --dump-json` fetches metadata. Live, upcoming and too-long videos are rejected with clear messages.
3. Each download runs in its own `TEMP_DIR/job-<uuid>/` folder. yt-dlp writes to disk and ffmpeg merges there; nothing is piped through stdout. Progress lines are parsed from a custom `--progress-template` and pushed over SSE.
4. After the file is sent, or the transfer fails or the client disconnects, the folder is deleted. Cancelled, failed and timed-out jobs kill the whole yt-dlp/ffmpeg process group and delete their folder. A background sweeper removes anything left over, and the startup routine clears leftovers from a previous crash.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `/api/health` shows `degraded` | A component is missing; the JSON shows which. Rebuild the image, or install ffmpeg/Deno locally. |
| "player challenge" / "Signature extraction failed" | Update yt-dlp. Check that `js_runtime` and `yt_dlp_ejs` are `ok` in `/api/health`. |
| "prove it isn't a bot", HTTP 403 or 429 | Common on datacenter IPs. Update yt-dlp, then configure cookies or a proxy (see above). |
| "age-restricted" | Requires cookies from a signed-in, age-verified account. |
| "That format/quality isn't available" | Choose another quality, or MKV, which accepts every codec. WebM needs VP9/AV1 streams. |
| MP4 won't play on an older device | Enable "Maximum compatibility (H.264 + AAC)". |
| Merging/conversion failed | Check the server logs for the ffmpeg error. Try MKV. Make sure ffmpeg is a real binary, not the pip package. |
| Progress stays at 0% behind nginx | Disable proxy buffering for the events endpoint (`proxy_buffering off;`). |
| "Too many requests" | Wait for the `Retry-After` period, or raise `RATE_LIMIT_PER_MINUTE`. |

## Project structure

```
.
├── Dockerfile                 # Multi-stage: Vite build + Python/ffmpeg/Deno runtime
├── docker-compose.yml
├── .env.example
├── cookies/                   # Optional cookies.txt (git-ignored)
├── backend/
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   ├── app/
│   │   ├── main.py            # FastAPI routes, error handlers, SSE, static files
│   │   ├── config.py          # Environment settings
│   │   ├── validation.py      # Strict YouTube URL parsing
│   │   ├── ytdlp.py           # Safe subprocess wrappers, process-group kill
│   │   ├── jobs.py            # Job lifecycle, progress fan-out, cleanup
│   │   ├── formats.py         # Format selectors and info summaries
│   │   ├── progress.py        # yt-dlp progress parsing
│   │   ├── errors.py          # Human-readable errors from yt-dlp output
│   │   ├── filenames.py       # Filename sanitizing, Content-Disposition
│   │   ├── ratelimit.py       # Sliding-window limiter
│   │   └── health.py          # Dependency checks
│   └── tests/                 # pytest suite with a fake yt-dlp binary
└── frontend/
    ├── index.html
    ├── public/                # favicon, theme bootstrap script
    └── src/
        ├── App.tsx
        ├── lib.ts             # URL validation, API client, formatting
        ├── types.ts
        ├── hooks/useDownloadJob.ts   # Job start + SSE progress
        └── components/        # Preview, options, progress, formats table, UI bits
```
