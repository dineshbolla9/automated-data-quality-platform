"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

/** Load data when `deps` change (compared by value). Keeps the previous data while reloading. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[]) {
  const [tick, setTick] = useState(0);
  const key = `${JSON.stringify(deps)}#${tick}`;
  const loadRef = useRef(load);
  useEffect(() => {
    loadRef.current = load;
  });
  const [state, setState] = useState<{ key?: string; data?: T; error: string | null }>({ error: null });
  useEffect(() => {
    let live = true;
    loadRef.current().then(
      (data) => live && setState({ key, data, error: null }),
      (e: Error) => live && setState((s) => ({ ...s, key, error: e.message })),
    );
    return () => {
      live = false;
    };
  }, [key]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data: state.data, error: state.error, loading: state.key !== key, reload };
}

/** Run an action, exposing busy/error state for the button that triggered it. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError((e as Error).message);
      return undefined;
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run, setError };
}

const noSubscribe = () => () => {};

/** A query parameter of the current URL; `undefined` while rendering on the server. */
export function useQueryParam(name: string): string | null | undefined {
  return useSyncExternalStore(
    noSubscribe,
    () => new URLSearchParams(window.location.search).get(name),
    () => undefined,
  );
}
