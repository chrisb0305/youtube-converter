import { formatBytes } from "../lib";
import type { AudioFormat, DownloadRequest, Mode, Quality, VideoContainer, VideoInfo } from "../types";
import { Segmented, cx } from "./ui";

export type Options = Omit<DownloadRequest, "url">;

export const DEFAULT_OPTIONS: Options = {
  mode: "video",
  container: "mp4",
  quality: "best",
  compat: false,
  audio_format: "mp3",
  audio_bitrate: 320,
};

const CONTAINERS: Array<{ value: VideoContainer; label: string; hint: string }> = [
  { value: "mp4", label: "MP4", hint: "Most compatible container" },
  { value: "mkv", label: "MKV", hint: "Accepts every codec; best for archiving" },
  { value: "webm", label: "WebM", hint: "VP9/AV1 + Opus, great for the web" },
];

const AUDIO_FORMATS: Array<{ value: AudioFormat; label: string; description: string }> = [
  { value: "mp3", label: "MP3", description: "Plays everywhere. Choose up to 320 kbps." },
  { value: "m4a", label: "M4A / AAC", description: "Apple-friendly. Copied without re-encoding when possible." },
  { value: "opus", label: "Opus", description: "YouTube's original audio, no quality loss." },
  { value: "flac", label: "FLAC", description: "Lossless container. Can't add quality the source lacks." },
  { value: "wav", label: "WAV", description: "Uncompressed PCM. Large files, no cover art." },
];

const BITRATES = [320, 256, 192, 128] as const;

export function OptionsPanel({
  info,
  options,
  onChange,
  disabled,
}: {
  info: VideoInfo;
  options: Options;
  onChange: (next: Options) => void;
  disabled: boolean;
}) {
  const set = <K extends keyof Options>(key: K, value: Options[K]) => onChange({ ...options, [key]: value });
  const maxBytes = info.limits.max_filesize_mb * 1024 * 1024;
  const qualities = info.video_qualities.filter((q) => q.selectable);
  const selected = qualities.find((q) => q.value === options.quality);
  const compatCapped =
    options.container === "mp4" && options.compat && (selected ? !selected.has_h264 : !qualities[0]?.has_h264);

  return (
    <div className="space-y-5">
      <div role="tablist" aria-label="Download type" className="grid grid-cols-2 rounded-xl bg-slate-200 p-1 dark:bg-slate-800">
        {(["video", "audio"] as Mode[]).map((mode) => (
          <button
            key={mode}
            type="button"
            role="tab"
            aria-selected={options.mode === mode}
            disabled={disabled}
            onClick={() => set("mode", mode)}
            className={cx(
              "rounded-lg py-2 text-sm font-semibold capitalize transition disabled:cursor-not-allowed",
              options.mode === mode
                ? "bg-white shadow-sm dark:bg-slate-950"
                : "text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-100",
            )}
          >
            {mode}
          </button>
        ))}
      </div>

      {options.mode === "video" ? (
        <div className="space-y-5" role="tabpanel">
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">Format</legend>
            <Segmented
              label="Video container"
              options={CONTAINERS}
              value={options.container}
              onChange={(v) => onChange({ ...options, container: v, compat: v === "mp4" ? options.compat : false })}
              disabled={disabled}
            />
          </fieldset>

          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">Quality</legend>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              <QualityButton
                active={options.quality === "best"}
                disabled={disabled}
                onClick={() => set("quality", "best")}
                title="Best available"
                subtitle={qualities[0] ? qualities[0].label : "Highest quality"}
              />
              {qualities.map((q) => (
                <QualityButton
                  key={q.value}
                  active={options.quality === q.value}
                  disabled={disabled || q.exceeds_limit}
                  onClick={() => set("quality", q.value as Quality)}
                  title={`${q.label}${q.fps > 30 ? ` ${q.fps}fps` : ""}${q.hdr ? " HDR" : ""}`}
                  subtitle={
                    q.exceeds_limit
                      ? `Over ${info.limits.max_filesize_mb} MB limit`
                      : q.filesize_approx
                        ? `≈ ${formatBytes(q.filesize_approx)} · ${q.codecs.join("/")}`
                        : q.codecs.join("/")
                  }
                />
              ))}
            </div>
          </fieldset>

          {options.container === "mp4" && (
            <label className="flex cursor-pointer items-start gap-3 text-sm">
              <input
                type="checkbox"
                className="mt-0.5 h-4 w-4 accent-red-600"
                checked={options.compat}
                disabled={disabled}
                onChange={(e) => set("compat", e.target.checked)}
              />
              <span>
                <span className="font-medium">Maximum compatibility (H.264 + AAC)</span>
                <span className="block text-slate-600 dark:text-slate-400">
                  Plays on Windows, macOS, iOS, TVs and editors without extra codecs. YouTube usually offers H.264 only
                  up to 1080p.
                </span>
                {compatCapped && (
                  <span className="mt-1 block text-amber-700 dark:text-amber-400">
                    H.264 isn't available at this quality, so you'll get the closest H.264 version (or VP9/AV1 if none
                    exists).
                  </span>
                )}
              </span>
            </label>
          )}
        </div>
      ) : (
        <div className="space-y-5" role="tabpanel">
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">Format</legend>
            <div className="grid gap-2 sm:grid-cols-2">
              {AUDIO_FORMATS.map((f) => (
                <button
                  key={f.value}
                  type="button"
                  role="radio"
                  aria-checked={options.audio_format === f.value}
                  disabled={disabled}
                  onClick={() => set("audio_format", f.value)}
                  className={cx(
                    "rounded-xl border p-3 text-left transition disabled:cursor-not-allowed disabled:opacity-50",
                    options.audio_format === f.value
                      ? "border-red-600 ring-1 ring-red-600"
                      : "border-slate-300 hover:border-slate-400 dark:border-slate-700 dark:hover:border-slate-500",
                  )}
                >
                  <span className="block text-sm font-semibold">{f.label}</span>
                  <span className="block text-xs text-slate-600 dark:text-slate-400">{f.description}</span>
                </button>
              ))}
            </div>
          </fieldset>

          {options.audio_format === "mp3" && (
            <fieldset className="space-y-2">
              <legend className="text-sm font-medium">Bitrate</legend>
              <Segmented
                label="MP3 bitrate"
                options={BITRATES.map((b) => ({ value: String(b), label: `${b} kbps` }))}
                value={String(options.audio_bitrate)}
                onChange={(v) => set("audio_bitrate", Number(v) as Options["audio_bitrate"])}
                disabled={disabled}
              />
            </fieldset>
          )}

          <p className="text-xs text-slate-600 dark:text-slate-400">
            Source audio: {info.audio.best_abr ? `~${info.audio.best_abr} kbps` : "best available"}
            {info.audio.codecs.length ? ` (${info.audio.codecs.join(", ")})` : ""}
            {info.audio.filesize_approx && info.audio.filesize_approx > maxBytes ? " · exceeds server size limit" : ""}.
            Title, artist and cover art are embedded when the format supports it.
          </p>
        </div>
      )}
    </div>
  );
}

function QualityButton({
  active,
  disabled,
  onClick,
  title,
  subtitle,
}: {
  active: boolean;
  disabled: boolean;
  onClick: () => void;
  title: string;
  subtitle: string;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={active}
      disabled={disabled}
      onClick={onClick}
      className={cx(
        "rounded-xl border p-3 text-left transition disabled:cursor-not-allowed disabled:opacity-50",
        active
          ? "border-red-600 ring-1 ring-red-600"
          : "border-slate-300 hover:border-slate-400 dark:border-slate-700 dark:hover:border-slate-500",
      )}
    >
      <span className="block text-sm font-semibold">{title}</span>
      <span className="block truncate text-xs text-slate-600 dark:text-slate-400">{subtitle}</span>
    </button>
  );
}
