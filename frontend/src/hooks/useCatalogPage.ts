// Copyright 2025 Jearhe
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type SetStateAction } from 'react';

type Page = { page: number; pageSize: number; total: number };
type Position = Pick<Page, 'page' | 'pageSize'>;
type Failure = { cause: unknown };

function resolve(update: SetStateAction<number>, previous: number): number {
  return typeof update === 'function' ? update(previous) : update;
}

/** A fresh visit even for A → B → A. Writes may finish after their form has unmounted. */
export function useCatalogVisit(key: string | null) {
  const visit = useMemo(() => ({ key }), [key]);
  const current = useRef<typeof visit | null>(null);
  useLayoutEffect(() => {
    current.current = visit;
    return () => { current.current = null; };
  }, [visit]);
  return {
    // Only this visit owns navigation, drafts, confirmations and feedback.
    isCurrent: () => visit.key !== null && current.current === visit,
    // A write also invalidates a later visit to the same scope (A → B → A).
    isSelected: () => visit.key !== null && current.current?.key === visit.key,
  };
}

/** Invalidate a read-only view opened while an earlier write was in flight.
 * Keep unrelated views and all newer edit drafts intact. The route may use a
 * legacy alias until the pending response supplies its stored spelling.
 */
export function useCatalogViewRefresh(route: string | null, resolved: string | undefined, retry: () => void) {
  const current = useRef<{ route: string; resolved: string | undefined; retry: () => void } | null>(null);
  useLayoutEffect(() => {
    current.current = route ? { route, resolved, retry } : null;
    return () => { current.current = null; };
  });
  return (...affected: (string | undefined)[]) => {
    const view = current.current;
    if (!view) return;
    const matches = view.resolved !== undefined
      ? affected.includes(view.resolved)
      : affected.includes(view.route) || affected.includes(view.route.trim().toUpperCase());
    if (matches) view.retry();
  };
}

/** An independent detail or dictionary request. Never seed an editor from a list row. */
export function useCatalogDetail<T>(key: string | null, read: (signal: AbortSignal) => Promise<T>) {
  const [revision, setRevision] = useState(0);
  const visit = useMemo(() => ({ key, revision }), [key, revision]);
  const [result, setResult] = useState<{ visit: typeof visit; data: T | null; failure: Failure | null } | null>(null);
  const reader = useRef(read);
  useLayoutEffect(() => { reader.current = read; });
  // A nested detail can mount in an async update. Defer dispatch until the
  // passive effect so a discarded mount cancels before starting its GET.
  useEffect(() => {
    setResult(null);
    if (visit.key === null) return;
    const controller = new AbortController();
    const { signal } = controller;
    queueMicrotask(async () => {
      if (signal.aborted) return;
      try {
        const data = await reader.current(signal);
        if (!signal.aborted) setResult({ visit, data, failure: null });
      } catch (cause) {
        if (!signal.aborted) setResult({ visit, data: null, failure: { cause } });
      }
    });
    return () => controller.abort();
  }, [visit]);
  const visible = result?.visit === visit ? result : null;
  return {
    data: visible?.data ?? null,
    failure: visible?.failure ?? null,
    loading: key !== null && !visible,
    retry: () => setRevision(value => value + 1),
  };
}

/**
 * The server can cap pageSize or return a clamped page. Keep that response.
 * Only request another page when a deletion left us beyond the last page.
 * Writes always reload the latest committed filter and page.
 */
export function useCatalogPage<T extends Page>(
  scope: string | null,
  filters: string,
  read: (page: number, pageSize: number, signal: AbortSignal) => Promise<T>,
) {
  const query = useMemo(() => ({ scope, filters }), [scope, filters]);
  const [position, setPosition] = useState({ query, page: 1, pageSize: 20 });
  const page = position.query === query ? position.page : 1;
  const { pageSize } = position;
  const [data, setData] = useState<T | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [loading, setLoading] = useState(false);
  const reader = useRef(read);
  const received = useRef<(Position & { query: typeof query }) | null>(null);
  const latest = useRef<((first: boolean) => Promise<void>) | null>(null);
  useLayoutEffect(() => { reader.current = read; });
  useLayoutEffect(() => {
    setData(null);
    setFailure(null);
    setLoading(scope !== null);
  }, [scope]);

  useLayoutEffect(() => {
    if (query.scope === null) return;
    let request: AbortController | undefined;
    const fetchPage = async (first: boolean) => {
      request?.abort();
      request = new AbortController();
      const { signal } = request;
      setFailure(null);
      setLoading(true);
      try {
        let result = await reader.current(first ? 1 : page, pageSize, signal);
        if (signal.aborted) return;
        const last = Math.max(1, Math.ceil(result.total / result.pageSize));
        if (result.page > last) {
          result = await reader.current(last, result.pageSize, signal);
          if (signal.aborted) return;
          // Another deletion may have removed that last page between snapshots.
          // Bound recovery to one final read of the always valid first page.
          if (result.page > Math.max(1, Math.ceil(result.total / result.pageSize))) {
            result = await reader.current(1, result.pageSize, signal);
            if (signal.aborted) return;
          }
        }
        if (page !== result.page || pageSize !== result.pageSize) {
          received.current = { query, page: result.page, pageSize: result.pageSize };
          setPosition(received.current);
        }
        setData(result);
      } catch (cause) {
        if (!signal.aborted) setFailure({ cause });
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    };
    latest.current = fetchPage;
    const prior = received.current;
    received.current = null;
    if (prior?.query !== query || prior.page !== page || prior.pageSize !== pageSize) {
      queueMicrotask(() => {
        if (latest.current === fetchPage && !request) void fetchPage(false);
      });
    }
    return () => {
      latest.current = null;
      request?.abort();
    };
  }, [query, page, pageSize]);

  return {
    data, loading, failure, page, pageSize,
    setPage: (update: SetStateAction<number>) => setPosition(previous => ({
      query, page: resolve(update, previous.query === query ? previous.page : 1), pageSize: previous.pageSize,
    })),
    setPageSize: (update: SetStateAction<number>) => setPosition(previous => ({
      query, page: 1, pageSize: resolve(update, previous.pageSize),
    })),
    reload: useCallback(async () => { await latest.current?.(false); }, []),
    reloadFirst: useCallback(async () => { await latest.current?.(true); }, []),
  };
}
