import { useEffect, useState } from 'react';

export interface OptionQuery {
  page: number;
  pageSize: number;
  keyword: string;
  selectedId: string;
}

interface OptionPage<T> {
  items: T[];
  selected: T | null;
  total: number;
  pageSize: number;
}

interface Options<T> {
  active: boolean;
  selectedId: string;
  scope?: string;
  load: (query: OptionQuery, signal: AbortSignal) => Promise<OptionPage<T>>;
  identify: (item: T) => string;
}

interface Response<T> {
  key: string;
  scope: string;
  keyword: string;
  requestedId: string;
  data: OptionPage<T>;
}

/** Keep the selection across pages and reject late responses from a previous search. */
export function usePagedOptions<T>({ active, selectedId, scope = '', load, identify }: Options<T>) {
  const [keyword, setKeyword] = useState('');
  const [page, setPage] = useState(1);
  const [retry, setRetry] = useState(0);
  const [response, setResponse] = useState<Response<T> | null>(null);
  const [failure, setFailure] = useState<{ key: string; error: Error } | null>(null);
  const key = JSON.stringify([scope, keyword, page, retry]);
  const data = response?.data;
  // Selecting a row we already have needs no second GET. Keep it visible
  // while the next page/search is pending, including a disabled historical ID.
  const chosen = data?.items.find(row => identify(row) === selectedId)
    ?? (data?.selected && identify(data.selected) === selectedId ? data.selected : null);
  const ready = active && response?.key === key && (!selectedId || response.requestedId === selectedId || !!chosen);
  const requestKey = JSON.stringify([key, selectedId]);
  const error = active && failure?.key === requestKey ? failure.error : null;
  const failed = error !== null;
  const loading = active && !ready && !failed;

  useEffect(() => {
    if (!active) {
      setResponse(null);
      setFailure(null);
      setPage(1);
      setKeyword('');
      return;
    }
    if (!loading) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = window.setTimeout(() => {
      void load({ page, pageSize: 20, keyword, selectedId }, signal)
        .then(next => {
          if (signal.aborted) return;
          const lastPage = Math.max(1, Math.ceil(next.total / next.pageSize));
          if (page > lastPage) {
            // The former last page may still be in response with a stale total.
            setRetry(n => n + 1);
            setPage(lastPage);
            return;
          }
          setResponse({ key, scope, keyword, requestedId: selectedId, data: next });
          setFailure(null);
        })
        .catch((reason: unknown) => {
          if (!signal.aborted) setFailure({ key: requestKey, error: reason instanceof Error ? reason : new Error() });
        });
    }, keyword && page === 1 ? 180 : 0);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [active, loading, key, requestKey, page, keyword, selectedId, load, scope]);

  // Navigators can keep paging controls mounted while the next page is
  // pending or failed. Never carry counts across searches or access scopes.
  const lastTotal = active && response?.scope === scope && response.keyword === keyword
    ? response.data.total : 0;
  const pageItems = ready ? response.data.items : [];
  const items = active && chosen && !pageItems.includes(chosen) ? [chosen, ...pageItems] : pageItems;
  return {
    keyword,
    search: (value: string) => { setFailure(null); setKeyword(value); setPage(1); },
    items,
    chosen: active ? chosen : null,
    page,
    lastTotal,
    lastPages: lastTotal && data ? Math.ceil(lastTotal / data.pageSize) : 1,
    total: ready ? response.data.total : 0,
    pages: ready ? Math.max(1, Math.ceil(response.data.total / response.data.pageSize)) : 1,
    setPage: (value: number) => { setFailure(null); setPage(value); },
    loading,
    failed,
    error,
    retry: () => setRetry(n => n + 1),
  };
}
