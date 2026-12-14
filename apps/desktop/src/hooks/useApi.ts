import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";

export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(Boolean(path));
  // Monotonic request id: only the latest request may write state, so a
  // slow earlier response (or reload) can never overwrite fresher data
  // after the path changed.
  const requestSeq = useRef(0);

  const reload = useCallback(async () => {
    if (!path) return;
    const seq = ++requestSeq.current;
    setLoading(true);
    setError(null);
    try {
      const value = await api<T>(path);
      if (seq === requestSeq.current) setData(value);
    } catch (err) {
      if (seq === requestSeq.current) {
        setError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  }, [path]);

  useEffect(() => {
    const seq = ++requestSeq.current;
    if (!path) {
      setData(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    api<T>(path)
      .then((value) => {
        if (seq === requestSeq.current) setData(value);
      })
      .catch((err) => {
        if (seq === requestSeq.current) {
          setError(err instanceof Error ? err.message : String(err));
        }
      })
      .finally(() => {
        if (seq === requestSeq.current) setLoading(false);
      });
    return () => {
      requestSeq.current += 1;
    };
  }, [path]);

  return { data, error, loading, reload, setData };
}

export function usePolling<T>(path: string | null, intervalMs: number, enabled = true) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!path || !enabled) return;
    let cancelled = false;
    let timer: number | undefined;
    let inFlight = false;

    const load = async () => {
      if (inFlight) return;
      inFlight = true;
      if (timer) window.clearTimeout(timer);
      timer = undefined;
      try {
        if (!document.hidden) {
          const value = await api<T>(path);
          if (!cancelled) {
            setData(value);
            setError(null);
          }
        }
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      } finally {
        inFlight = false;
        // Exactly one pending timer per chain: clear before rescheduling.
        // (Previously a visibilitychange resume started a second chain
        // without clearing the pending one, multiplying polling loops.)
        if (!cancelled) {
          if (timer) window.clearTimeout(timer);
          timer = window.setTimeout(load, intervalMs);
        }
      }
    };
    const resume = () => {
      if (!document.hidden) void load();
    };
    document.addEventListener("visibilitychange", resume);
    void load();
    return () => {
      cancelled = true;
      document.removeEventListener("visibilitychange", resume);
      if (timer) window.clearTimeout(timer);
    };
  }, [path, intervalMs, enabled]);

  return { data, error };
}
