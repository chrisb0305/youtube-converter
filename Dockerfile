# syntax=docker/dockerfile:1

# Deno is the JS runtime yt-dlp uses to solve YouTube's player challenges.
# Pin a specific tag (e.g. denoland/deno:bin-2.5.6) for fully reproducible builds.
ARG DENO_IMAGE=denoland/deno:bin
FROM ${DENO_IMAGE} AS deno

# ---------------------------------------------------------------- frontend build
FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi
COPY frontend/ ./
RUN npm run build

# ---------------------------------------------------------------- runtime
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# ffmpeg package ships both the ffmpeg and ffprobe binaries. tini reaps zombie
# ffmpeg/yt-dlp children and forwards signals.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg ca-certificates tini \
 && rm -rf /var/lib/apt/lists/*

COPY --from=deno /deno /usr/local/bin/deno

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin app

WORKDIR /app
COPY backend/requirements.txt ./
# Change YTDLP_CACHE_BUST to force a fresh yt-dlp install without --no-cache:
#   docker compose build --build-arg YTDLP_CACHE_BUST=$(date +%s)
ARG YTDLP_CACHE_BUST=0
RUN pip install -r requirements.txt \
 && pip install --upgrade "yt-dlp[default]"

COPY backend/app ./app
COPY --from=frontend /build/dist ./static

ENV STATIC_DIR=/app/static \
    TEMP_DIR=/tmp/ytconv \
    JS_RUNTIME=deno \
    XDG_CACHE_HOME=/home/app/.cache \
    DENO_DIR=/home/app/.cache/deno \
    FORWARDED_ALLOW_IPS=127.0.0.1

# Fail the build early if any required binary is missing.
RUN yt-dlp --version && deno --version && ffmpeg -hide_banner -version | head -n1 && ffprobe -hide_banner -version | head -n1

USER app
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=15s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=10).status == 200 else 1)"

ENTRYPOINT ["/usr/bin/tini", "--"]
# One worker on purpose: jobs, progress and rate limits live in process memory.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips \"$FORWARDED_ALLOW_IPS\" --timeout-graceful-shutdown 10"]
