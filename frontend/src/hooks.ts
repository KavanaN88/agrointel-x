import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { Job } from "./types";

/** Queues a monitoring job and polls it until it finishes. The API call returns immediately (HTTP 202). */
export function useMonitorJob(farmId: string | undefined, onDone: () => void, endpoint: (id: string) => string = (id) => `/monitoring/farms/${id}/run`) {
  const [job, setJob] = useState<Job | null>(null);
  const [err, setErr] = useState("");
  const timer = useRef<number | undefined>(undefined);
  const stop = () => window.clearTimeout(timer.current);
  useEffect(() => stop, []);
  const poll = useCallback((id: string) => {
    api<Job>(`/monitoring/jobs/${id}`).then((j) => {
      setJob(j);
      if (j.status === "queued" || j.status === "running") timer.current = window.setTimeout(() => poll(id), 1500);
      else onDone();
    }).catch((e) => setErr(e.message));
  }, [onDone]);
  const start = useCallback(async (mode: "live" | "synthetic", scenario?: string) => {
    setErr(""); stop();
    try {
      const r = await api<{ job_id: string }>(endpoint(farmId as string), { json: { mode, scenario } });
      setJob({ id: r.job_id, status: "queued", attempts: 0, max_attempts: 3, error: null, run_after: "", result: null });
      poll(r.job_id);
    } catch (e) { setErr((e as Error).message); }
  }, [farmId, poll, endpoint]);
  const busy = job?.status === "queued" || job?.status === "running";
  return { job, err, start, busy };
}

/** Loads a path with loading/error state, a retry function and optional light polling (only while the tab is visible).
 *  `validate` rejects responses of the wrong shape, so an unexpected API reply becomes an error message, not a crash. */
export function useLoad<T>(path: string | null, opts: { refreshMs?: number; validate?: (x: unknown) => boolean } = {}) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(!!path);
  const [tick, setTick] = useState(0);
  const { refreshMs, validate } = opts;
  useEffect(() => {
    if (!path) { setData(null); setLoading(false); return; }
    let live = true;
    const go = (first: boolean) => {
      if (first) setLoading(true);
      api<unknown>(path).then((x) => {
        if (!live) return;
        if (validate && !validate(x)) { setError("The server returned an unexpected response."); setData(null); }
        else { setData(x as T); setError(""); }
      }).catch((e) => { if (live) setError((e as Error).message || "Request failed"); }).finally(() => { if (live && first) setLoading(false); });
    };
    go(true);
    const id = refreshMs ? window.setInterval(() => { if (document.visibilityState === "visible") go(false); }, refreshMs) : undefined;
    return () => { live = false; if (id) window.clearInterval(id); };
  }, [path, tick, refreshMs]);   // eslint-disable-line react-hooks/exhaustive-deps
  return { data, error, loading, reload: () => setTick((t) => t + 1) };
}
