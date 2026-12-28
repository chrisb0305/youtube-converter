export type Mode = "video" | "audio";
export type VideoContainer = "mp4" | "mkv" | "webm";
export type AudioFormat = "mp3" | "m4a" | "opus" | "flac" | "wav";
export type Quality = "best" | number;

export interface VideoQuality {
  value: number;
  label: string;
  fps: number;
  hdr: boolean;
  codecs: string[];
  has_h264: boolean;
  filesize_approx: number | null;
  exceeds_limit: boolean;
  selectable: boolean;
}

export interface FormatRow {
  format_id: string;
  kind: "video" | "audio" | "video+audio";
  ext: string | null;
  quality: string | null;
  resolution: string | null;
  fps: number | null;
  vcodec: string | null;
  acodec: string | null;
  abr: number | null;
  tbr: number | null;
  filesize: number | null;
  hdr: boolean;
  note: string | null;
}

export interface VideoInfo {
  id: string;
  title: string;
  channel: string | null;
  duration: number | null;
  thumbnail: string | null;
  webpage_url: string | null;
  view_count: number | null;
  video_qualities: VideoQuality[];
  audio: { best_abr: number | null; codecs: string[]; filesize_approx: number | null };
  formats: FormatRow[];
  limits: { max_duration_seconds: number; max_filesize_mb: number };
}

export interface DownloadRequest {
  url: string;
  mode: Mode;
  container: VideoContainer;
  quality: Quality;
  compat: boolean;
  audio_format: AudioFormat;
  audio_bitrate: 320 | 256 | 192 | 128;
}

export interface JobCreated {
  job_id: string;
  events_url: string;
  file_url: string;
}

export type JobStatus = "queued" | "downloading" | "processing" | "done" | "error" | "cancelled";

export interface ApiErrorBody {
  code: string;
  message: string;
  retryable: boolean;
}

export interface JobSnapshot {
  job_id: string;
  status: JobStatus;
  stage: string;
  percent: number;
  speed: number | null;
  eta: number | null;
  downloaded_bytes: number | null;
  total_bytes: number | null;
  filename?: string;
  filesize?: number;
  error?: ApiErrorBody;
}
