import type { ApiErrorBody, DownloadRequest, JobCreated, VideoInfo } from "./types";

// ---------------------------------------------------------------- validation

const VIDEO_ID_RE = /^[A-Za-z0-9_-]{11}$/;
const WATCH_HOSTS = new Set(["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"]);
const SHORT_HOSTS = new Set(["youtu.be", "www.youtu.be"]);
const PATH_PREFIXES = new Set(["shorts", "embed", "live", "v"]);

/** Mirrors backend/app/validation.py. Returns the video ID or an error message. */
export function validateYouTubeUrl(raw: string): { id: string } | { error: string } {
  const input = raw.trim();
  if (!input) return { error: "Please paste a YouTube link." };
  if (input.length > 2048) return { error: "That URL is too long." };
  // eslint-disable-next-line no-control-regex
  if (/[\s\x00-\x1f\x7f]/.test(input)) return { error: "That URL contains invalid characters." };

  let url: URL;
  try {
    url = new URL(input.includes("://") ? input : `https://${input}`);
  } catch {
    return { error: "That doesn't look like a valid URL." };
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") {
    return { error: "Only http(s) YouTube links are supported." };
  }
  if (url.username || url.password || (url.port && url.port !== "80" && url.port !== "443")) {
    return { error: "That doesn't look like a valid YouTube link." };
  }

  const host = url.hostname.toLowerCase().replace(/\.$/, "");
  const segments = url.pathname.split("/").filter(Boolean);
  let candidate: string | null = null;

  if (SHORT_HOSTS.has(host)) {
    candidate = segments[0] ?? null;
  } else if (WATCH_HOSTS.has(host)) {
    if (segments.length === 1 && segments[0] === "watch") {
      const values = url.searchParams.getAll("v");
      candidate = values.length === 1 ? values[0] : null;
    } else if (segments.length >= 2 && PATH_PREFIXES.has(segments[0])) {
      candidate = segments[1];
    }
  } else {
    return { error: "Only YouTube links (youtube.com, youtu.be) are supported." };
  }

  if (!candidate || !VIDEO_ID_RE.test(candidate)) {
    return { error: "Unsupported YouTube link. Use a video, youtu.be or Shorts link." };
  }
  return { id: candidate };
}

// ---------------------------------------------------------------- api client

export class ApiError extends Error {
  code: string;
  retryable: boolean;
  status: number;

  constructor(body: ApiErrorBody, status: number) {
    super(body.message);
    this.code = body.code;
    this.retryable = body.retryable;
    this.status = status;
  }
}

async function request<T>(path: string, init: RequestInit, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      signal,
      headers: { "Content-Type": "application/json", ...(init.headers ?? {}) },
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(
      { code: "network", message: "Couldn't reach the server. Check your connection and try again.", retryable: true },
      0,
    );
  }
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  if (!response.ok) {
    const error = (body as { error?: ApiErrorBody } | null)?.error;
    throw new ApiError(
      error ?? { code: "http_" + response.status, message: `Request failed (HTTP ${response.status}).`, retryable: response.status >= 500 },
      response.status,
    );
  }
  return body as T;
}

export function fetchInfo(url: string, signal?: AbortSignal): Promise<VideoInfo> {
  return request<VideoInfo>("/api/info", { method: "POST", body: JSON.stringify({ url }) }, signal);
}

export function startDownload(payload: DownloadRequest): Promise<JobCreated> {
  return request<JobCreated>("/api/download", { method: "POST", body: JSON.stringify(payload) });
}

export function cancelDownload(jobId: string): Promise<unknown> {
  return request(`/api/download/${encodeURIComponent(jobId)}`, { method: "DELETE" }).catch(() => null);
}

// ---------------------------------------------------------------- formatting

export function formatDuration(totalSeconds: number | null | undefined): string {
  if (totalSeconds == null || !Number.isFinite(totalSeconds)) return "--:--";
  const s = Math.max(0, Math.round(totalSeconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const mm = h ? String(m).padStart(2, "0") : String(m);
  return `${h ? `${h}:` : ""}${mm}:${String(sec).padStart(2, "0")}`;
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes) || bytes <= 0) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(value >= 100 || unit === 0 ? 0 : 1)} ${units[unit]}`;
}

export function formatSpeed(bytesPerSecond: number | null | undefined): string {
  return bytesPerSecond ? `${formatBytes(bytesPerSecond)}/s` : "—";
}

export function formatEta(seconds: number | null | undefined): string {
  return seconds == null ? "—" : formatDuration(seconds);
}

/** Trigger a native browser download (streams straight to disk, no blob in memory). */
export function triggerBrowserDownload(href: string): void {
  const a = document.createElement("a");
  a.href = href;
  a.rel = "noopener";
  a.download = "";
  document.body.appendChild(a);
  a.click();
  a.remove();
}
