import { formatDuration } from "../lib";
import type { VideoInfo } from "../types";

export function PreviewCard({ info }: { info: VideoInfo }) {
  return (
    <div className="flex flex-col gap-4 sm:flex-row">
      <div className="relative aspect-video w-full shrink-0 overflow-hidden rounded-xl bg-slate-200 sm:w-64 dark:bg-slate-800">
        {info.thumbnail && (
          <img
            src={info.thumbnail}
            alt=""
            referrerPolicy="no-referrer"
            loading="lazy"
            className="h-full w-full object-cover"
          />
        )}
        {info.duration != null && (
          <span className="absolute right-2 bottom-2 rounded bg-black/80 px-1.5 py-0.5 text-xs font-medium text-white">
            {formatDuration(info.duration)}
          </span>
        )}
      </div>
      <div className="min-w-0 flex-1">
        <h2 className="line-clamp-2 text-lg font-semibold break-words">{info.title}</h2>
        {info.channel && <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{info.channel}</p>}
        <dl className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-sm text-slate-600 dark:text-slate-400">
          <div>
            <dt className="inline">Duration: </dt>
            <dd className="inline font-medium text-slate-900 dark:text-slate-100">{formatDuration(info.duration)}</dd>
          </div>
          {info.video_qualities[0] && (
            <div>
              <dt className="inline">Best video: </dt>
              <dd className="inline font-medium text-slate-900 dark:text-slate-100">
                {info.video_qualities[0].label}
                {info.video_qualities[0].fps > 30 ? ` ${info.video_qualities[0].fps}fps` : ""}
                {info.video_qualities[0].hdr ? " HDR" : ""}
              </dd>
            </div>
          )}
          {info.audio.best_abr && (
            <div>
              <dt className="inline">Best audio: </dt>
              <dd className="inline font-medium text-slate-900 dark:text-slate-100">
                ~{info.audio.best_abr} kbps {info.audio.codecs.join("/")}
              </dd>
            </div>
          )}
        </dl>
      </div>
    </div>
  );
}
