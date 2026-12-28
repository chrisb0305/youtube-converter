import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, cancelDownload, startDownload, triggerBrowserDownload } from "../lib";
import type { DownloadRequest, JobCreated, JobSnapshot } from "../types";

export type JobPhase = "idle" | "starting" | "running" | "done" | "error";

export interface JobState {
  phase: JobPhase;
  snapshot: JobSnapshot | null;
  error: string | null;
  retryable: boolean;
  reconnecting: boolean;
}

const INITIAL: JobState = {
  phase: "idle",
  snapshot: null,
  error: null,
  retryable: false,
  reconnecting: false,
};

/** Starts a server-side download job and follows its progress over Server-Sent Events. */
export function useDownloadJob() {
  const [state, setState] = useState<JobState>(INITIAL);
  const sourceRef = useRef<EventSource | null>(null);
  const jobRef = useRef<JobCreated | null>(null);
  const lastRequestRef = useRef<DownloadRequest | null>(null);

  const closeStream = useCallback(() => {
    sourceRef.current?.close();
    sourceRef.current = null;
  }, []);

  // Close the stream when the component unmounts. The server cancels
  // unobserved jobs on its own after a short grace period.
  useEffect(() => closeStream, [closeStream]);

  const fail = useCallback(
    (message: string, retryable: boolean) => {
      closeStream();
      jobRef.current = null;
      setState((s) => ({ ...s, phase: "error", error: message, retryable, reconnecting: false }));
    },
    [closeStream],
  );

  const follow = useCallback(
    (job: JobCreated) => {
      closeStream();
      const source = new EventSource(job.events_url);
      sourceRef.current = source;

      const parse = (event: MessageEvent): JobSnapshot | null => {
        try {
          return JSON.parse(event.data) as JobSnapshot;
        } catch {
          return null;
        }
      };

      source.addEventListener("progress", (event) => {
        const snap = parse(event as MessageEvent);
        if (snap) setState((s) => ({ ...s, phase: "running", snapshot: snap, reconnecting: false }));
      });

      source.addEventListener("done", (event) => {
        const snap = parse(event as MessageEvent);
        closeStream();
        jobRef.current = null;
        setState((s) => ({ ...s, phase: "done", snapshot: snap ?? s.snapshot, reconnecting: false }));
        triggerBrowserDownload(job.file_url);
      });

      source.addEventListener("failed", (event) => {
        const snap = parse(event as MessageEvent);
        fail(snap?.error?.message ?? "The download failed. Please try again.", snap?.error?.retryable ?? true);
      });

      // Transport-level errors. EventSource reconnects by itself unless CLOSED.
      source.onerror = () => {
        if (sourceRef.current !== source) return;
        if (source.readyState === EventSource.CLOSED) {
          fail("Lost connection to the server. Please try again.", true);
        } else {
          setState((s) => ({ ...s, reconnecting: true }));
        }
      };
    },
    [closeStream, fail],
  );

  const start = useCallback(
    async (payload: DownloadRequest) => {
      lastRequestRef.current = payload;
      closeStream();
      setState({ ...INITIAL, phase: "starting" });
      try {
        const job = await startDownload(payload);
        jobRef.current = job;
        setState((s) => ({ ...s, phase: "running" }));
        follow(job);
      } catch (err) {
        const apiErr = err instanceof ApiError ? err : null;
        fail(apiErr?.message ?? "Couldn't start the download.", apiErr?.retryable ?? true);
      }
    },
    [closeStream, fail, follow],
  );

  const cancel = useCallback(async () => {
    const job = jobRef.current;
    closeStream();
    jobRef.current = null;
    setState(INITIAL);
    if (job) await cancelDownload(job.job_id);
  }, [closeStream]);

  const retry = useCallback(() => {
    if (lastRequestRef.current) void start(lastRequestRef.current);
  }, [start]);

  const reset = useCallback(() => {
    closeStream();
    jobRef.current = null;
    setState(INITIAL);
  }, [closeStream]);

  return { state, start, cancel, retry, reset };
}
