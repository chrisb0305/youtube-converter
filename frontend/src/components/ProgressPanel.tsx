import { formatBytes, formatEta, formatSpeed } from "../lib";
import type { JobState } from "../hooks/useDownloadJob";
import { Spinner } from "./ui";

export function ProgressPanel({
  state,
  onCancel,
  onReset,
}: {
  state: JobState;
  onCancel: () => void;
  onReset: () => void;
}) {
  const snap = state.snapshot;
  const done = state.phase === "done";
  const percent = done ? 100 : Math.max(0, Math.min(100, snap?.percent ?? 0));
  const indeterminate = !done && (state.phase === "starting" || snap?.status === "queued" || !snap);
  const stage = done
    ? "Download ready"
    : state.reconnecting
      ? "Reconnecting…"
      : state.phase === "starting"
        ? "Starting…"
        : (snap?.stage ?? "Starting…");

  return (
    <div className="rounded-xl border border-slate-200 p-4 dark:border-slate-800" aria-live="polite">
      <div className="mb-2 flex items-center justify-between gap-3 text-sm">
        <span className="flex items-center gap-2 font-medium">
          {!done && <Spinner />}
          {stage}
        </span>
        <span className="tabular-nums">{indeterminate ? "" : `${percent.toFixed(0)}%`}</span>
      </div>

      <div
        className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={indeterminate ? undefined : Math.round(percent)}
        aria-label="Download progress"
      >
        <div
          className={
            indeterminate
              ? "h-full w-1/3 animate-pulse rounded-full bg-red-600/70"
              : "h-full rounded-full bg-red-600 transition-[width] duration-300 ease-out"
          }
          style={indeterminate ? undefined : { width: `${percent}%` }}
        />
      </div>

      {!done && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-600 dark:text-slate-400">
          <div className="flex flex-wrap gap-x-4 gap-y-1 tabular-nums">
            <span>Speed: {formatSpeed(snap?.speed)}</span>
            <span>ETA: {formatEta(snap?.eta)}</span>
            {snap?.total_bytes ? (
              <span>
                {formatBytes(snap.downloaded_bytes)} / {formatBytes(snap.total_bytes)}
              </span>
            ) : null}
          </div>
          <button
            type="button"
            onClick={onCancel}
            className="rounded-lg border border-slate-300 px-3 py-1 font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
          >
            Cancel
          </button>
        </div>
      )}

      {done && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-sm">
          <p className="min-w-0 text-slate-700 dark:text-slate-300">
            Your download should start automatically:{" "}
            <span className="font-medium break-all">{snap?.filename}</span>
            {snap?.filesize ? ` (${formatBytes(snap.filesize)})` : ""}. Files are deleted from the server right
            after they are sent, so check your browser's downloads list.
          </p>
          <button
            type="button"
            onClick={onReset}
            className="rounded-lg border border-slate-300 px-3 py-1.5 font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
          >
            Download another format
          </button>
        </div>
      )}
    </div>
  );
}
