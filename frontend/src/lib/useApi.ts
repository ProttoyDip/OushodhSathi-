"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, SLEEPING } from "./api";

export type LoadState<T> = {
  data: T | undefined;
  error: ApiError | undefined;
  loading: boolean;
  reload: () => void;
  setData: (d: T) => void;
};

/** Minimal fetch-on-mount hook with optional polling. */
export function useApi<T>(fn: () => Promise<T>, deps: unknown[], pollMs?: number): LoadState<T> {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<ApiError>();
  const [loading, setLoading] = useState(true);
  const fnRef = useRef(fn);
  fnRef.current = fn;

  const load = useCallback(async (quiet = false) => {
    if (!quiet) setLoading(true);
    try {
      setData(await fnRef.current());
      setError(undefined);
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, String(e)));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
    if (!pollMs) return;
    const id = setInterval(() => load(true), pollMs);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  // the server woke after this request had given up: load now, without a manual reload
  const asleep = !!error && SLEEPING.has(error.status);
  useEffect(() => {
    if (!asleep) return;
    const again = () => load();
    window.addEventListener("api:awake", again);
    return () => window.removeEventListener("api:awake", again);
  }, [asleep, load]);

  return { data, error, loading, reload: () => load(), setData };
}
