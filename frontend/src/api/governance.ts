import { useEffect, useState } from "react";
import { requestRemote, type ApiHttpError } from "./http.ts";

type Outcome<T> =
  | { data: T; error?: never }
  | { data?: never; error: "changed" | "denied" | "failed" };

export function useGovernanceQuery<T>(
  path: string | null,
  params: Record<string, unknown>,
  attempt: number,
) {
  const query = JSON.stringify(params);
  const key = JSON.stringify([path, query, attempt]);
  const [state, setState] = useState<{
    key: string;
    outcome: Outcome<T>;
  } | null>(null);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    void requestRemote<{ data: T }>("/lineage/" + path, {
      params: JSON.parse(query),
      signal: controller.signal,
      cache: "no-store",
    })
      .then(({ data }) => {
        if (!controller.signal.aborted) setState({ key, outcome: { data } });
      })
      .catch((err: ApiHttpError) => {
        if (!controller.signal.aborted)
          setState({
            key,
            outcome: {
              error:
                err.status === 409
                  ? "changed"
                  : err.status === 403 || err.status === 401
                    ? "denied"
                    : "failed",
            },
          });
      });
    return () => controller.abort();
  }, [path, query, key]);
  return state?.key === key ? state.outcome : null;
}
