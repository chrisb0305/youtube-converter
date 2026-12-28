import { useCallback, useRef, useState, type FormEvent } from "react";
import { FormatsTable } from "./components/FormatsTable";
import { DEFAULT_OPTIONS, OptionsPanel, type Options } from "./components/OptionsPanel";
import { PreviewCard } from "./components/PreviewCard";
import { ProgressPanel } from "./components/ProgressPanel";
import { ErrorBanner, Spinner, ThemeToggle } from "./components/ui";
import { useDownloadJob } from "./hooks/useDownloadJob";
import { ApiError, fetchInfo, validateYouTubeUrl } from "./lib";
import type { VideoInfo } from "./types";

interface InfoError {
  message: string;
  retryable: boolean;
}

export default function App() {
  const [url, setUrl] = useState("");
  const [submittedUrl, setSubmittedUrl] = useState("");
  const [info, setInfo] = useState<VideoInfo | null>(null);
  const [loadingInfo, setLoadingInfo] = useState(false);
  const [inputError, setInputError] = useState<string | null>(null);
  const [infoError, setInfoError] = useState<InfoError | null>(null);
  const [options, setOptions] = useState<Options>(DEFAULT_OPTIONS);
  const abortRef = useRef<AbortController | null>(null);
  const job = useDownloadJob();
  const resetJob = job.reset;

  const jobBusy = job.state.phase === "starting" || job.state.phase === "running";
  const busy = loadingInfo || jobBusy;

  const loadInfo = useCallback(
    async (target: string) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      setLoadingInfo(true);
      setInfoError(null);
      setInfo(null);
      resetJob();
      try {
        const data = await fetchInfo(target, controller.signal);
        if (controller.signal.aborted) return;
        setInfo(data);
        setSubmittedUrl(target);
        setOptions((prev) => ({ ...DEFAULT_OPTIONS, mode: prev.mode }));
      } catch (err) {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError) {
          setInfoError({ message: err.message, retryable: err.retryable || err.status === 0 });
        } else {
          setInfoError({ message: "Something went wrong. Please try again.", retryable: true });
        }
      } finally {
        if (abortRef.current === controller) {
          abortRef.current = null;
          setLoadingInfo(false);
        }
      }
    },
    [resetJob],
  );

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const result = validateYouTubeUrl(url);
    if ("error" in result) {
      setInputError(result.error);
      return;
    }
    setInputError(null);
    void loadInfo(url.trim());
  };

  const onDownload = () => {
    if (!info || busy) return;
    void job.start({ url: submittedUrl, ...options });
  };

  return (
    <div className="mx-auto flex min-h-screen max-w-3xl flex-col px-4 py-6 sm:py-10">
      <header className="mb-8 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <img src="/favicon.svg" alt="" className="h-9 w-9" />
          <div>
            <h1 className="text-xl font-bold tracking-tight">YouTube Converter</h1>
            <p className="text-sm text-slate-600 dark:text-slate-400">Video & audio in the best available quality</p>
          </div>
        </div>
        <ThemeToggle />
      </header>

      <main className="flex-1 space-y-6">
        <form onSubmit={onSubmit} className="space-y-2" noValidate>
          <label htmlFor="url" className="text-sm font-medium">
            YouTube link
          </label>
          <div className="flex flex-col gap-2 sm:flex-row">
            <input
              id="url"
              type="url"
              inputMode="url"
              autoComplete="off"
              spellCheck={false}
              placeholder="https://www.youtube.com/watch?v=…"
              value={url}
              disabled={busy}
              onChange={(e) => {
                setUrl(e.target.value);
                if (inputError) setInputError(null);
              }}
              aria-invalid={inputError ? true : undefined}
              aria-describedby={inputError ? "url-error" : undefined}
              className="min-w-0 flex-1 rounded-xl border border-slate-300 bg-white px-4 py-3 text-base shadow-sm outline-none placeholder:text-slate-400 focus:border-red-500 focus:ring-2 focus:ring-red-500/30 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900"
            />
            <button
              type="submit"
              disabled={busy || !url.trim()}
              className="flex items-center justify-center gap-2 rounded-xl bg-slate-900 px-5 py-3 font-semibold text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200"
            >
              {loadingInfo && <Spinner />}
              {loadingInfo ? "Fetching…" : "Fetch"}
            </button>
          </div>
          {inputError && (
            <p id="url-error" className="text-sm text-red-600 dark:text-red-400">
              {inputError}
            </p>
          )}
        </form>

        {infoError && (
          <ErrorBanner
            message={infoError.message}
            onRetry={infoError.retryable ? () => void loadInfo(url.trim()) : undefined}
            onDismiss={() => setInfoError(null)}
          />
        )}

        {loadingInfo && (
          <div className="flex animate-pulse flex-col gap-4 sm:flex-row" aria-hidden="true">
            <div className="aspect-video w-full rounded-xl bg-slate-200 sm:w-64 dark:bg-slate-800" />
            <div className="flex-1 space-y-3">
              <div className="h-5 w-3/4 rounded bg-slate-200 dark:bg-slate-800" />
              <div className="h-4 w-1/3 rounded bg-slate-200 dark:bg-slate-800" />
            </div>
          </div>
        )}

        {info && (
          <section className="space-y-6 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-6 dark:border-slate-800 dark:bg-slate-900/60">
            <PreviewCard info={info} />
            <OptionsPanel info={info} options={options} onChange={setOptions} disabled={jobBusy} />

            {job.state.phase === "error" && job.state.error && (
              <ErrorBanner
                message={job.state.error}
                onRetry={job.state.retryable ? job.retry : undefined}
                onDismiss={job.reset}
              />
            )}

            {job.state.phase === "idle" || job.state.phase === "error" ? (
              <button
                type="button"
                onClick={onDownload}
                disabled={busy}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-red-600 px-5 py-3.5 text-base font-semibold text-white shadow-sm hover:bg-red-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <svg className="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                  <path d="M12 3v12m0 0 4-4m-4 4-4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" />
                </svg>
                Download {options.mode === "video" ? options.container.toUpperCase() : options.audio_format.toUpperCase()}
              </button>
            ) : (
              <ProgressPanel state={job.state} onCancel={() => void job.cancel()} onReset={job.reset} />
            )}

            {info.formats.length > 0 && <FormatsTable formats={info.formats} />}
          </section>
        )}
      </main>

      <footer className="mt-10 text-center text-xs text-slate-500 dark:text-slate-500">
        Only download content you own or have permission to download. Respect copyright and YouTube's Terms of Service.
      </footer>
    </div>
  );
}
