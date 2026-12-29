import { useEffectEvent, useLayoutEffect, useRef, useState } from "react";
import { todoProblem, type TodoProblem } from "../components/governanceTodos/model.ts";

type Loader<T> = (signal: AbortSignal) => Promise<T>;

// Callers memoize the loader with all of its query arguments. Never expose a
// result for a previous filter, asset type, history page or detail request.
export function useTodoResource<T>(load: Loader<T>, onUnavailable?: () => void, delay = 0) {
  const [retry, setRetry] = useState(0);
  const [result, setResult] = useState<{
    load: Loader<T>; retry: number; data?: T; error?: TodoProblem;
  } | null>(null);

  useLayoutEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const run = async () => {
      try {
        const data = await load(signal);
        if (!signal.aborted) setResult({ load, retry, data });
      } catch (error) {
        if (!signal.aborted) setResult({ load, retry, error: todoProblem(error) });
      }
    };
    const timer = window.setTimeout(run, delay);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [load, retry, delay]);

  const current = result?.load === load && result.retry === retry ? result : null;
  const unavailable = useEffectEvent(() => onUnavailable?.());
  useLayoutEffect(() => {
    if (current?.error === "unavailable") unavailable();
  }, [current?.error]);
  return {
    data: current?.data, error: current?.error, loading: !current,
    reload: () => setRetry(value => value + 1),
  };
}

export function useTodoMutation(onUnavailable: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<TodoProblem>();
  const pending = useRef<AbortController | null>(null);
  useLayoutEffect(() => () => { pending.current?.abort(); }, []);

  async function run<T>(send: (signal: AbortSignal) => Promise<T>, done: (data: T) => void) {
    if (pending.current) return;
    const session = new AbortController();
    pending.current = session;
    setBusy(true);
    setError(undefined);
    try {
      const result = await send(session.signal);
      if (!session.signal.aborted) done(result);
    } catch (cause) {
      if (session.signal.aborted) return;
      const problem = todoProblem(cause);
      if (problem === "unavailable") onUnavailable();
      else setError(problem);
    } finally {
      pending.current = null;
      if (!session.signal.aborted) setBusy(false);
    }
  }

  return { busy, error, run };
}
