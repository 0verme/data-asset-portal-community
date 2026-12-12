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
  getApiDownstreamSystems,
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
import type { MockSystem } from '../data/systems.ts';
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
  systems: MockSystem[];
  loading: boolean;
  detailLoading: boolean;
  detailError: string;
  error: string;
  load: () => Promise<void>;
  loadDetail: () => Promise<void>;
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
  const [currentRecord, setCurrentRecord] = useState<{ code: string; item: MockApiAsset } | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<{ cause: unknown } | null>(null);
  const [systems, setSystems] = useState<MockSystem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<{ cause: unknown } | null>(null);
  const requestSequence = useRef(0);
  const detailSequence = useRef(0);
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
  const pendingRef = useRef(new Set<string>());

  const load = useCallback(async (): Promise<void> => {
    const sequence = ++requestSequence.current;
    setLoading(true);
    try {
      const [result, nextSystems] = await Promise.all([
        getApiAssetPage({
          readiness: route.readiness,
          keyword: query,
          status: filter.status || undefined,
          method: filter.method || undefined,
          downstreamSystemId: filter.downstreamSystemId || undefined,
          page,
          pageSize,
        }),
        getApiDownstreamSystems(),
      ]);
      if (sequence !== requestSequence.current) return;
      setItems(result.items);
      setTotal(result.total);
      setGlobalTotal(result.stats.total);
      setFacets(result.facets);
      setSystems(nextSystems);
      if (result.page !== page) setPage(result.page);
      if (result.pageSize !== pageSize) setPageSize(result.pageSize);
      setError(null);
    } catch (e: unknown) {
      if (sequence === requestSequence.current) {
        setError({ cause: e });
      }
    } finally {
      if (sequence === requestSequence.current) setLoading(false);
    }
  }, [filter.downstreamSystemId, filter.method, filter.status, page, pageSize, query, route.readiness]);

  const filterKey = JSON.stringify([route.readiness, query.trim(), filter.status || '', filter.method || '', filter.downstreamSystemId || '']);
  useLayoutEffect(() => {
    if (!active) return;
    if (previousFilterKey.current !== filterKey) {
      previousFilterKey.current = filterKey;
      if (page !== 1) {
        setPage(1);
        return;
      }
    }
    void load();
    return () => { requestSequence.current += 1; };
  }, [active, filterKey, load, page]);

  const loadDetail = useCallback(async (): Promise<void> => {
    const sequence = ++detailSequence.current;
    const code = route.code;
    if (!active || !['view', 'edit'].includes(route.page) || !code) {
      setCurrentRecord(null);
      setDetailError(null);
      setDetailLoading(false);
      return;
    }
    setCurrentRecord(null);
    setDetailLoading(true);
    setDetailError(null);
    try {
      const item = await getApiAsset(code);
      if (sequence === detailSequence.current) setCurrentRecord({ code, item });
    } catch (e: unknown) {
      if (sequence === detailSequence.current) setDetailError({ cause: e });
    } finally {
      if (sequence === detailSequence.current) setDetailLoading(false);
    }
  }, [active, route.code, route.page]);

  useLayoutEffect(() => {
    void loadDetail();
    return () => { detailSequence.current += 1; };
  }, [loadDetail]);

  const filtered = items;
  const current = currentRecord?.code === route.code ? currentRecord.item : null;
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
    try {
      await saveApiAsset(route.page === 'edit' ? route.code : null, payload);
      await load();
      clearSaveErrors();
      setRoute(listRoute);
      scrollMainToTop();
    } catch (e: unknown) {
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
    if (pendingRef.current.has(item.code)) return;
    pendingRef.current.add(item.code);
    const nextStatus = item.status === 'enabled' ? 'disabled' : 'enabled';
    setPendingIds((currentIds) => [...currentIds, item.code]);
    let updated = false;
    await runOptimisticStatusMutation({
      apply: () =>
        setItems((currentItems) =>
          currentItems.map((row) => (row.code === item.code ? { ...row, status: nextStatus } : row)),
        ),
      request: async () => {
        const result = await setApiAssetStatus(item.code, nextStatus);
        updated = true;
        return result;
      },
      rollback: () =>
        setItems((currentItems) => currentItems.map((row) => (row.code === item.code ? item : row))),
      onError: (e) => toast.localized('error', () =>
        apiAssetErrorMessage(e, 'failure.status', i18n.getFixedT(null, 'apiAsset')),
      ),
    });
    pendingRef.current.delete(item.code);
    setPendingIds((currentIds) => currentIds.filter((code) => code !== item.code));
    if (updated) await load();
  };

  return {
    items,
    total,
    globalTotal,
    page,
    pageSize,
    setPage,
    setPageSize,
    systems,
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
    pendingIds,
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
      await deleteApiAsset(code);
      await load();
      setRoute(listRoute);
    },
    toggle,
  };
}
