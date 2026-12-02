import { useEffect, useState } from "react";
import type { ApiHttpError } from "../../api/http.ts";
import { queryImpact, type ImpactResult } from "../../api/lineageImpact.ts";

type State = { result: ImpactResult; error?: never } | { result?: never; error: "changed" | "noSnapshot" | "missingRoot" | "denied" | "failed" };
export function useLineageImpact(root: string, snapshot: string, depth: number, budget: number, attempt: number) {
  const [state, setState] = useState<{ key: string; value: State } | null>(null);
  const key = JSON.stringify([root, snapshot, depth, budget, attempt]);
  useEffect(() => {
    let controller: AbortController;
    const refresh = () => {
      controller?.abort();
      controller = new AbortController();
      const { signal } = controller;
      void queryImpact(root, snapshot, depth, budget, signal).then(result => {
        if (!signal.aborted) setState({ key, value: { result } });
      }).catch((error: ApiHttpError) => {
        if (signal.aborted) return;
        const code = (error.payload as { error?: { code?: string } } | undefined)?.error?.code;
        setState({ key, value: { error: code === "LINEAGE_SNAPSHOT_CHANGED" ? "changed" :
          code === "NO_ACTIVE_SNAPSHOT" ? "noSnapshot" : error.status === 404 ? "missingRoot" :
          error.status === 401 || error.status === 403 ? "denied" : "failed" } });
      });
    };
    refresh();
    const checkVisible = () => { if (document.visibilityState === "visible") refresh(); };
    window.addEventListener("focus", checkVisible);
    const timer = window.setInterval(checkVisible, 60_000);
    return () => { controller?.abort(); clearInterval(timer); window.removeEventListener("focus", checkVisible); };
  }, [key, root, snapshot, depth, budget]);
  return state?.key === key ? state.value : null;
}

