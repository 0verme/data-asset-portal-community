import { useEffect, useMemo, useState } from "react";
import { lookupRoots, ROOT_LOOKUP_LIMIT, type SanitizedWordRoot } from "../api/root.ts";
import { isValidRootAbbr } from "../utils/rootValidation.ts";

type Matches = ReadonlyMap<string, SanitizedWordRoot>;
const empty: Matches = new Map();

type Result = { request: object } & ({ matches: Matches } | { failure: { cause: unknown; retry: () => void } });

export function useRootImportLookup(items: readonly { abbr: string }[]) {
  // The grammar excludes commas. Editing a description or switching language
  // keeps the same selection, even when the parsed rows are new objects.
  const key = [...new Set(items.map(row => row.abbr).filter(isValidRootAbbr))].join(",");
  const request = useMemo(() => ({ key }), [key]);
  const [result, setResult] = useState<Result>();

  useEffect(() => {
    if (!request.key) return;
    const controller = new AbortController();
    const { signal } = controller;
    const codes = request.key.split(",");
    const matches = new Map<string, SanitizedWordRoot>();
    let start = 0;
    let loading = false;
    async function load() {
      if (loading || signal.aborted) return;
      loading = true;
      try {
        while (start < codes.length) {
          const batch = await lookupRoots(codes.slice(start, start + ROOT_LOOKUP_LIMIT), signal);
          if (signal.aborted) return;
          for (const item of batch) matches.set(item.abbr, item);
          start += ROOT_LOOKUP_LIMIT;
        }
        setResult({ request, matches });
      } catch (cause) {
        // Keep completed batches private until the entire selection is known.
        const retry = () => {
          setResult(undefined);
          void load();
        };
        if (!signal.aborted) setResult({ request, failure: { cause, retry } });
      } finally {
        loading = false;
      }
    }
    const timer = setTimeout(load, 180);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [request]);

  const current = result?.request === request ? result : undefined;
  return {
    matches: !key ? empty : current && "matches" in current ? current.matches : undefined,
    failure: current && "failure" in current ? current.failure : undefined,
  };
}
