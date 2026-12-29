import { useEffect, useState } from 'react';
import { getApiSystemPage, type ApiSystemPage } from '../api/apiAssets.ts';

type Response = {
  key: string;
  requestedId: string;
  data: ApiSystemPage;
};

export function useApiSystemPage(active: boolean, selectedId: string, usedOnly = false, revision = 0) {
  const [keyword, setKeyword] = useState('');
  const [page, setPage] = useState(1);
  const [retry, setRetry] = useState(0);
  const [response, setResponse] = useState<Response | null>(null);
  const [failedKey, setFailedKey] = useState<string | null>(null);
  const key = JSON.stringify([usedOnly, keyword, page, revision, retry]);
  const data = response?.data;
  // Selecting a row we already have needs no second GET. Keep it visible
  // while the next page/search is pending, including a disabled historical ID.
  const chosen = data?.items.find(row => String(row.id) === selectedId)
    ?? (data?.selected && String(data.selected.id) === selectedId ? data.selected : null);
  const ready = active && response?.key === key && (!selectedId || response.requestedId === selectedId || !!chosen);
  const requestKey = JSON.stringify([key, selectedId]);
  const failed = active && failedKey === requestKey;
  const loading = active && !ready && !failed;

  useEffect(() => {
    if (!active) {
      setResponse(null);
      setFailedKey(null);
      setPage(1);
      setKeyword('');
      return;
    }
    if (!loading) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = window.setTimeout(() => {
      void getApiSystemPage({ page, pageSize: 20, keyword, selectedId, usedOnly }, signal)
        .then(next => {
          if (signal.aborted) return;
          const lastPage = Math.max(1, Math.ceil(next.total / next.pageSize));
          if (page > lastPage) {
            setPage(lastPage);
            return;
          }
          setResponse({ key, requestedId: selectedId, data: next });
          setFailedKey(null);
        })
        .catch(() => {
          if (!signal.aborted) setFailedKey(requestKey);
        });
    }, keyword && page === 1 ? 180 : 0);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [active, loading, key, requestKey, page, keyword, selectedId, usedOnly]);

  const pageItems = ready ? response.data.items : [];
  const items = active && chosen && !pageItems.includes(chosen) ? [chosen, ...pageItems] : pageItems;
  return {
    keyword,
    search: (value: string) => { setKeyword(value); setPage(1); },
    items,
    page,
    total: ready ? response.data.total : 0,
    pages: ready ? Math.max(1, Math.ceil(response.data.total / response.data.pageSize)) : 1,
    setPage,
    loading,
    failed,
    retry: () => setRetry(n => n + 1),
  };
}

export type ApiSystemChoices = ReturnType<typeof useApiSystemPage>;
