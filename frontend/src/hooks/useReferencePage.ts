import { useEffect, useMemo, useState } from "react";
import type { ReferencePage, ReferenceQuery } from "../api/referenceOptions.ts";

type LoadPage<T> = (query: ReferenceQuery, signal: AbortSignal) => Promise<ReferencePage<T>>;

interface Response<T> {
  visit: { load: LoadPage<T> | null; query: ReferenceQuery };
  page?: ReferencePage<T>;
  error?: unknown;
}

/** Keep only the requested page. Selection belongs to the form, independently of this request. */
export function useReferencePage<T>(load: LoadPage<T> | null, beforeCommit?: () => void, paused = false) {
  const [query, setQuery] = useState<ReferenceQuery>({ page: 1, pageSize: 20, keyword: "" });
  const [response, setResponse] = useState<Response<T>>();
  const visit = useMemo(() => ({ load, query }), [load, query]);
  const current = response?.visit === visit ? response : undefined;

  useEffect(() => {
    if (!load) {
      setResponse(undefined);
      return;
    }
    // Pausing cancels in-flight reads (including last-page recovery), while
    // a completed page still belongs to this exact loader and query on resume.
    if (paused || current) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = window.setTimeout(async () => {
      try {
        const page = await load({ ...query, keyword: query.keyword.trim() }, signal);
        if (signal.aborted) return;
        // A deletion may have removed the last page between two requests.
        const lastPage = Math.max(1, Math.ceil(page.total / page.pageSize));
        if (query.page > lastPage) {
          setQuery(prev => prev === query ? { ...prev, page: lastPage } : prev);
          return;
        }
        beforeCommit?.();
        setResponse({ visit, page });
      } catch (error) {
        if (signal.aborted) return;
        beforeCommit?.();
        setResponse({ visit, error });
      }
    }, query.keyword && query.page === 1 ? 220 : 0);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [load, query, beforeCommit, paused, current, visit]);

  return {
    items: current?.page?.items ?? [],
    keyword: query.keyword,
    setKeyword: (keyword: string) => setQuery(prev => ({ ...prev, keyword, page: 1 })),
    loading: load !== null && !current,
    error: current?.error,
    retry: () => setQuery(prev => ({ ...prev })),
    page: query.page,
    pageSize: current?.page?.pageSize ?? query.pageSize,
    total: current?.page?.total ?? null,
    onPageChange: (page: number) => setQuery(prev => ({ ...prev, page })),
    onPageSizeChange: (pageSize: number) => setQuery(prev => ({ ...prev, page: 1, pageSize })),
  };
}
