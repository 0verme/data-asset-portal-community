import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { i18n } from '../i18n/index.ts';
import { RemoteDiagnosticError } from '../api/http.ts';
import { remoteDiagnosticMessage } from '../utils/remoteDiagnosticMessage.ts';
import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import {
  deleteApiAsset,
  getApiAsset,
  getApiAssetPage,
  saveApiAsset,
  setApiAssetStatus,
} from '../api/apiAssets.ts';
import type { ApiAssetFacets } from '../api/apiAssets.ts';
import type { MockApiAsset } from '../data/apiAssets.ts';
import {
  apiAssetSaveIssues,
  displayApiAssetIssues,
  type ApiAssetFieldIssues,
  type ApiAssetFieldErrors,
} from '../api/apiAssetValidation.ts';
import { useApiSystemPage, type ApiSystemChoices } from './useApiSystemPage.ts';
import { DEFAULT_API_ASSET_ROUTE } from '../config/defaults.ts';
import { getErrorMessage, scrollMainToTop } from '../utils/ui.ts';
import { toast } from '../components/common/index.ts';
import { runOptimisticStatusMutation } from '../utils/statusMutation.ts';
import type { ApiAssetFilter, ApiAssetRoute } from '../routing/types.ts';

export interface UseApiAssetModuleProps {
  active?: boolean | undefined;
  query: string;
  route: ApiAssetRoute;
  setRoute: (route: ApiAssetRoute) => void;
  filter: ApiAssetFilter;
  canEdit: boolean;
  requireLogin: (action: () => void, permission?: string) => boolean;
  setAuthError: (error: string) => void;
  setLoginOpen: (open: boolean) => void;
}

export interface UseApiAssetModuleResult {
  items: MockApiAsset[];
  total: number;
  globalTotal: number;
  page: number;
  pageSize: number;
  setPage: React.Dispatch<React.SetStateAction<number>>;
  setPageSize: React.Dispatch<React.SetStateAction<number>>;
  systemFilter: ApiSystemChoices;
  readinessRevision: number;
  loading: boolean;
  detailLoading: boolean;
  detailError: string;
  error: string;
  load: () => void;
  loadDetail: () => void;
  filtered: MockApiAsset[];
  facets: ApiAssetFacets;
  current: MockApiAsset | null;
  saveError: string;
  saveFieldErrors: ApiAssetFieldErrors;
  saveFailureRevision: number;
  clearSaveErrors: (fieldPrefix?: string) => void;
  pendingIds: string[];
  create: () => void;
  edit: (code: string) => void;
  view: (code: string) => void;
  back: () => void;
  save: (payload: MockApiAsset) => Promise<void>;
  remove: (code: string) => Promise<void>;
  toggle: (item: MockApiAsset) => Promise<void>;
}

// Match the API key normalization used by the server on reads and writes.
const writeKey = (code: string) => code.trim().toUpperCase();

// Remote HTTP errors carry status/payload. Only plain errors from the local API
// adapter use these legacy strings as their error identifiers.
const clientErrorKeys = new Map<string, 'failure.invalidPage' | 'failure.invalidStats' | 'failure.invalidDetail' | 'state.missing'>([
  ['API 资产分页接口返回格式无效', 'failure.invalidPage'],
  ['API 资产分页统计返回格式无效', 'failure.invalidStats'],
  ['API 资产详情接口返回格式无效', 'failure.invalidDetail'],
  ['API asset not found', 'state.missing'],
]);

function apiAssetErrorMessage(
  error: unknown,
  fallback: 'failure.load' | 'failure.detail' | 'failure.status',
  t: TFunction<'apiAsset'>,
): string {
  if (fallback === 'failure.status' && error && typeof error === 'object' && 'payload' in error) {
    const detail = getErrorMessage({ payload: error.payload }, '');
    if (detail) return detail;
  }
  if (error instanceof RemoteDiagnosticError) {
    const message = remoteDiagnosticMessage(error, t);
    return 'payload' in error ? getErrorMessage({ payload: error.payload }, message) : message;
  }
  if (!(error instanceof Error) || !error.message) return t(fallback);
  if ('status' in error || 'payload' in error) return error.message;
  if (error instanceof TypeError && /failed to fetch|fetch failed|networkerror|network error|load failed/i.test(error.message)) {
    return t('failure.connection');
  }
  const key = clientErrorKeys.get(error.message);
  return key ? t(key) : error.message;
}

export function useApiAssetModule({
  active,
  query,
  route,
  setRoute,
  filter,
  canEdit,
  requireLogin,
  setAuthError,
  setLoginOpen,
}: UseApiAssetModuleProps): UseApiAssetModuleResult {
  const { t } = useTranslation('apiAsset');
  const readiness = route.readiness;
  const listRoute = readiness ? { ...DEFAULT_API_ASSET_ROUTE, readiness } : DEFAULT_API_ASSET_ROUTE;
  const [items, setItems] = useState<MockApiAsset[]>([]);
  const [total, setTotal] = useState(0);
  const [globalTotal, setGlobalTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [facets, setFacets] = useState<ApiAssetFacets>({ status: {}, method: {}, downstreamSystemId: {} });
  const [currentRecord, setCurrentRecord] = useState<{ code: string; mode: string; item: MockApiAsset } | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<{ cause: unknown } | null>(null);
  const [readinessRevision, setReadinessRevision] = useState(0);
  const [systemsRevision, setSystemsRevision] = useState(0);
  const systemFilter = useApiSystemPage(Boolean(active), filter.downstreamSystemId || '', true, systemsRevision);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<{ cause: unknown } | null>(null);
  const [listRetry, setListRetry] = useState(0);
  const [detailRetry, setDetailRetry] = useState(0);
  const navigationRevision = useRef<number | null>(null);
  const clampedPage = useRef<string | null>(null);
  const screen = useRef<object | null>(null);
  const writes = useRef(new Map<string, Promise<unknown>>());
  const previousFilterKey = useRef<string | null>(null);
  const [saveError, setSaveError] = useState<ReturnType<typeof apiAssetSaveIssues>['summary'] | null>(null);
  const [saveFieldErrors, setSaveFieldErrors] = useState<ApiAssetFieldIssues>({});
  const [saveFailureRevision, setSaveFailureRevision] = useState(0);
  const clearSaveErrors = (fieldPrefix?: string): void => {
    setSaveError(null);
    setSaveFailureRevision(0);
    setSaveFieldErrors((current) => {
      if (!fieldPrefix) return {};
      return Object.fromEntries(
        Object.entries(current).filter(
          ([field]) => field !== fieldPrefix && !field.startsWith(`${fieldPrefix}.`),
        ),
      );
    });
  };
  const [pendingIds, setPendingIds] = useState<string[]>([]);

  const list = route.page === 'list';
  const filterKey = JSON.stringify([readiness, query, filter.status, filter.method, filter.downstreamSystemId]);
  const load = useCallback(() => {
    navigationRevision.current = null;
    setListRetry(n => n + 1);
  }, []);
  useLayoutEffect(() => {
    if (!active) {
      navigationRevision.current = null;
      clampedPage.current = null;
      setLoading(false);
      return;
    }
    if (!list && navigationRevision.current === readinessRevision) {
      setLoading(false);
      setError(null);
      return;
    }
    if (list && previousFilterKey.current !== filterKey) {
      previousFilterKey.current = filterKey;
      if (page !== 1) {
        setPage(1);
        return;
      }
    }
    // Synchronizing a server-clamped page or size should not request that page twice.
    const key = JSON.stringify([filterKey, page, pageSize, readinessRevision, listRetry]);
    const synced = clampedPage.current;
    clampedPage.current = null;
    if (list && synced === key) {
      setLoading(false);
      return;
    }

    const controller = new AbortController();
    const { signal } = controller;
    setLoading(true);
    setError(null);
    queueMicrotask(() => {
      if (signal.aborted) return;
      void getApiAssetPage(list ? {
        readiness, keyword: query, status: filter.status || undefined, method: filter.method || undefined,
        downstreamSystemId: filter.downstreamSystemId || undefined, page, pageSize,
        view: 'summary', includeSystemFacets: false,
      } : { view: 'navigation', includeSystemFacets: false }, signal).then(result => {
        if (signal.aborted) return;
        setGlobalTotal(result.stats.total);
        setFacets(result.facets);
        navigationRevision.current = readinessRevision;
        if (list) {
          setItems(result.items);
          setTotal(result.total);
          if (result.page !== page || result.pageSize !== pageSize) {
            clampedPage.current = JSON.stringify([filterKey, result.page, result.pageSize, readinessRevision, listRetry]);
            setPage(result.page);
            setPageSize(result.pageSize);
          }
        }
      }).catch((cause: unknown) => {
        if (!signal.aborted) setError({ cause });
      }).finally(() => {
        if (!signal.aborted) setLoading(false);
      });
    });
    return () => controller.abort();
  }, [active, list, filterKey, filter.method, filter.status, filter.downstreamSystemId,
    page, pageSize, query, readiness, readinessRevision, listRetry]);

  const loadDetail = useCallback(() => setDetailRetry(n => n + 1), []);
  useLayoutEffect(() => {
    screen.current = active ? {} : null;
    return () => { screen.current = null; };
  }, [active, route.code, route.page]);

  useLayoutEffect(() => {
    const code = route.code;
    setCurrentRecord(null);
    setDetailError(null);
    if (!active || !['view', 'edit'].includes(route.page) || !code) {
      setDetailLoading(false);
      return;
    }
    const controller = new AbortController();
    const { signal } = controller;
    const mode = route.page;
    setDetailLoading(true);
    const read = async () => {
      try {
        // A user can reopen the same record before the prior PUT completes.
        const key = writeKey(code);
        while (!signal.aborted && writes.current.has(key)) {
          await Promise.allSettled([writes.current.get(key)]);
        }
        if (signal.aborted) return;
        const item = await getApiAsset(code, { reader: mode === 'view', signal });
        if (!signal.aborted) setCurrentRecord({ code, mode, item });
      } catch (cause: unknown) {
        if (!signal.aborted) setDetailError({ cause });
      } finally {
        if (!signal.aborted) setDetailLoading(false);
      }
    };
    queueMicrotask(() => { void read(); });
    return () => controller.abort();
  }, [active, route.code, route.page, detailRetry]);

  const filtered = items;
  const current = currentRecord?.code === route.code && currentRecord.mode === route.page ? currentRecord.item : null;
  const refreshDirectory = () => {
    setSystemsRevision(n => n + 1);
    setReadinessRevision(n => n + 1);
  };
  const trackWrite = async <T>(code: string, start: () => Promise<T>): Promise<T> => {
    const key = writeKey(code);
    const prior = writes.current.get(key);
    // Reopening the same record (including through history) must wait for all
    // writes, even if an earlier request failed. Other records remain usable.
    const operation = (prior ? Promise.allSettled([prior]) : Promise.resolve()).then(start);
    writes.current.set(key, operation);
    setPendingIds([...writes.current.keys()]);
    try {
      return await operation;
    } finally {
      if (writes.current.get(key) === operation) {
        writes.current.delete(key);
        setPendingIds([...writes.current.keys()]);
      }
    }
  };
  const guard = (fn: () => void): void => {
    requireLogin(() => fn());
  };

  const save = async (payload: MockApiAsset): Promise<void> => {
    if (!canEdit) {
      setAuthError('');
      setLoginOpen(true);
      return;
    }
    clearSaveErrors();
    const origin = screen.current;
    try {
      const code = route.page === 'edit' ? route.code : null;
      await trackWrite(code || payload.code, () => saveApiAsset(code, payload));
      refreshDirectory();
      if (origin !== screen.current) return;
      clearSaveErrors();
      setRoute(listRoute);
      scrollMainToTop();
    } catch (e: unknown) {
      if (origin !== screen.current) return;
      const failure = apiAssetSaveIssues(e, payload);
      setSaveError(() => failure.summary);
      setSaveFieldErrors(failure.fieldErrors);
      setSaveFailureRevision((revision) => revision + 1);
    }
  };

  const toggle = async (item: MockApiAsset): Promise<void> => {
    if (!canEdit) {
      setAuthError('');
      setLoginOpen(true);
      return;
    }
    if (writes.current.has(writeKey(item.code))) return;
    const nextStatus = item.status === 'enabled' ? 'disabled' : 'enabled';
    let updated = false;
    await runOptimisticStatusMutation({
      apply: () =>
        setItems((currentItems) =>
          currentItems.map((row) => (row.code === item.code ? { ...row, status: nextStatus } : row)),
        ),
      request: async () => {
        const result = await trackWrite(item.code, () => setApiAssetStatus(item.code, nextStatus));
        updated = true;
        return result;
      },
      rollback: () =>
        setItems((currentItems) => currentItems.map((row) => (row.code === item.code ? item : row))),
      onError: (e) => toast.localized('error', () =>
        apiAssetErrorMessage(e, 'failure.status', i18n.getFixedT(null, 'apiAsset')),
      ),
    });
    if (updated) setReadinessRevision(n => n + 1);
  };

  return {
    items,
    total,
    globalTotal,
    page,
    pageSize,
    setPage,
    setPageSize,
    systemFilter,
    readinessRevision,
    loading,
    detailLoading,
    detailError: detailError ? apiAssetErrorMessage(detailError.cause, 'failure.detail', t) : '',
    error: error ? apiAssetErrorMessage(error.cause, 'failure.load', t) : '',
    load,
    loadDetail,
    filtered,
    facets,
    current,
    saveError: saveError?.(t) || '',
    saveFieldErrors: displayApiAssetIssues(saveFieldErrors, t),
    saveFailureRevision,
    clearSaveErrors,
    pendingIds: pendingIds.length ? items.filter(row => pendingIds.includes(writeKey(row.code))).map(row => row.code) : [],
    create: () => guard(() => {
      clearSaveErrors();
      setRoute({ readiness, page: 'new', code: null });
    }),
    edit: (code: string) => guard(() => {
      clearSaveErrors();
      setRoute({ readiness, page: 'edit', code });
    }),
    view: (code: string) => setRoute({ readiness, page: 'view', code }),
    back: () => {
      clearSaveErrors();
      setRoute(listRoute);
      scrollMainToTop();
    },
    save,
    remove: async (code: string) => {
      const origin = screen.current;
      await trackWrite(code, () => deleteApiAsset(code));
      refreshDirectory();
      if (origin === screen.current) setRoute(listRoute);
    },
    toggle,
  };
}
