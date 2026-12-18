/** Data-loading hook with optional polling, cancellation and manual refresh. */

import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, getErrorMessage } from '../api/client';

export interface ResourceState<T> {
  data: T | null;
  error: string | null;
  errorStatus: number | null;
  /** True while the first load is in flight and no data is available yet. */
  loading: boolean;
  /** True while a background or manual refresh is in flight. */
  refreshing: boolean;
  lastUpdatedAt: Date | null;
  refresh: () => void;
}

interface InternalState<T> {
  data: T | null;
  error: string | null;
  errorStatus: number | null;
  loading: boolean;
  refreshing: boolean;
  lastUpdatedAt: Date | null;
}

const initialState = <T,>(): InternalState<T> => ({
  data: null,
  error: null,
  errorStatus: null,
  loading: true,
  refreshing: false,
  lastUpdatedAt: null,
});

/**
 * Runs ``loader`` whenever ``deps`` change and repeats it every ``refreshMs``
 * milliseconds (0 disables polling). In-flight requests are aborted when the
 * component unmounts or the dependencies change, and stale responses are
 * ignored.
 */
export function useResource<T>(
  loader: (signal: AbortSignal) => Promise<T>,
  refreshMs: number,
  deps: readonly unknown[] = [],
): ResourceState<T> {
  const [state, setState] = useState<InternalState<T>>(initialState<T>);
  const loaderRef = useRef(loader);
  const requestIdRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const depsKey = JSON.stringify(deps);

  // Keep the latest loader closure without re-triggering loads on every render.
  useEffect(() => {
    loaderRef.current = loader;
  });

  const run = useCallback(async () => {
    const requestId = ++requestIdRef.current;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setState((previous) =>
      previous.data === null
        ? { ...previous, loading: true, refreshing: false, error: null, errorStatus: null }
        : { ...previous, refreshing: true, error: null, errorStatus: null },
    );

    try {
      const data = await loaderRef.current(controller.signal);
      if (requestId !== requestIdRef.current) return;
      setState({
        data,
        error: null,
        errorStatus: null,
        loading: false,
        refreshing: false,
        lastUpdatedAt: new Date(),
      });
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof DOMException && error.name === 'AbortError') return;
      if (requestId !== requestIdRef.current) return;
      const status = error instanceof ApiError ? error.status : null;
      setState((previous) => ({
        ...previous,
        loading: false,
        refreshing: false,
        error: getErrorMessage(error),
        errorStatus: status,
      }));
    }
  }, []);

  // Initial load + reload when the dependencies change.
  useEffect(() => {
    setState(initialState<T>());
    void run();
    return () => {
      requestIdRef.current += 1;
      abortRef.current?.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [depsKey, run]);

  // Polling. Skipped while the browser tab is hidden.
  useEffect(() => {
    if (!refreshMs || refreshMs <= 0) return;
    const timer = window.setInterval(() => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      void run();
    }, refreshMs);
    return () => window.clearInterval(timer);
  }, [refreshMs, depsKey, run]);

  const refresh = useCallback(() => {
    void run();
  }, [run]);

  return { ...state, refresh };
}
