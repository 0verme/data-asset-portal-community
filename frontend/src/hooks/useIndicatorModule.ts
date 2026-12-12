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

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  createIndicator,
  deleteIndicator,
  getIndicatorDimensions,
  getIndicatorDetail,
  getIndicatorPage,
  type IndicatorPageResult,
  updateIndicator,
  updateIndicatorStatus,
} from '../api/indicator.ts';
import type { IndicatorDimensionOption, MockIndicatorItem } from '../data/indicators.ts';
import {
  buildIndicatorDimensionOptions,
  type IndicatorDimensionCatalogEntry,
} from '../data/indicatorDimensions.ts';
import { isUnauthorizedError } from '../api/http.ts';
import { DEFAULT_INDICATOR_ROUTE } from '../config/defaults.ts';
import { useTranslation } from "react-i18next";
import { indicatorErrorMessage, type IndicatorFailure } from "../components/indicatorFormErrors.ts";
import { scrollMainToTop } from '../utils/ui.ts';
import type { IndicatorFilter, IndicatorRoute } from '../routing/types.ts';

export interface IndicatorFacets {
  dimension: Record<string, number>;
  status: Record<string, number>;
}

export interface UseIndicatorModuleProps {
  active?: boolean | undefined;
  query: string;
  indicatorRoute: IndicatorRoute;
  setIndicatorRoute: (route: IndicatorRoute) => void;
  indicatorFilter: IndicatorFilter;
  canEdit: boolean;
  requireLogin: (action: () => void, permission?: string) => boolean;
  setAuthError: (error: string) => void;
  setLoginOpen: (open: boolean) => void;
}

export interface UseIndicatorModuleResult {
  indicators: MockIndicatorItem[];
  indicatorLoading: boolean;
  indicatorError: string;
  indicatorLoaded: boolean;
  indicatorTotal: number;
  indicatorCount: number;
  indicatorPage: number;
  setIndicatorPage: React.Dispatch<React.SetStateAction<number>>;
  indicatorPageSize: number;
  setIndicatorPageSize: React.Dispatch<React.SetStateAction<number>>;
  indicatorSort: string;
  setIndicatorSort: React.Dispatch<React.SetStateAction<string>>;
  indicatorDetailLoading: boolean;
  indicatorDetailError: string;
  retryIndicatorDetail: () => void;
  loadIndicatorData: () => Promise<void>;
  indicatorPendingIds: string[];
  indicatorSaveBusy: boolean;
  indicatorSaveError: string;
  setIndicatorSaveError: (message: string) => void;
  indicatorActionError: string;
  setIndicatorActionError: (message: string) => void;
  indicatorBack: () => void;
  indicatorCloseDetail: () => void;
  indicatorCreate: () => void;
  indicatorEdit: (indicatorId: string) => void;
  indicatorViewDetail: (indicatorId: string) => void;
  handleSaveIndicator: (payload: MockIndicatorItem) => Promise<void>;
  handleDeleteIndicator: (indicatorId?: string) => Promise<void>;
  handleToggleIndicatorStatus: (indicator: MockIndicatorItem) => Promise<void>;
  indicatorFacets: IndicatorFacets;
  indicatorDimensions: IndicatorDimensionOption[];
  filteredIndicators: MockIndicatorItem[];
  currentIndicatorEdit: MockIndicatorItem | null;
  currentIndicatorDetail: MockIndicatorItem | null;
  canEdit: boolean;
}

export function useIndicatorModule({
  active,
  query,
  indicatorRoute,
  setIndicatorRoute,
  indicatorFilter,
  canEdit,
  requireLogin,
  setAuthError,
  setLoginOpen,
}: UseIndicatorModuleProps): UseIndicatorModuleResult {
  const { t } = useTranslation("indicator");
  const readiness = indicatorRoute.readiness;
  const listRoute = readiness ? { ...DEFAULT_INDICATOR_ROUTE, readiness } : DEFAULT_INDICATOR_ROUTE;
  const [indicators, setIndicators] = useState<MockIndicatorItem[]>([]);
  const [indicatorDimensionCatalog, setIndicatorDimensionCatalog] = useState<
    IndicatorDimensionCatalogEntry[]
  >([]);
  const [indicatorLoading, setIndicatorLoading] = useState(false);
  const [listFailure, setListFailure] = useState<IndicatorFailure | null>(null);
  const [indicatorLoaded, setIndicatorLoaded] = useState(false);
  const [indicatorPendingIds, setIndicatorPendingIds] = useState<string[]>([]);
  const [indicatorSaveBusy, setIndicatorSaveBusy] = useState(false);
  const [indicatorSaveError, setIndicatorSaveError] = useState<IndicatorFailure | string>('');
  const [indicatorActionError, setIndicatorActionError] = useState<IndicatorFailure | string>('');

  const [indicatorPage, setIndicatorPage] = useState(1);
  const [indicatorPageSize, setIndicatorPageSize] = useState(20);
  const [indicatorSort, setIndicatorSort] = useState('id:asc');
  const [pageData, setPageData] = useState<IndicatorPageResult | null>(null);
  const listSequence = useRef(0);
  const listKey = JSON.stringify([active, indicatorRoute.readiness, query, indicatorFilter, indicatorPage, indicatorPageSize, indicatorSort, canEdit]);
  const latestListKey = useRef(listKey);
  latestListKey.current = listKey;
  const [detail, setDetail] = useState<{ key: string; item: MockIndicatorItem | null; failure: IndicatorFailure | null }>({ key: '', item: null, failure: null });
  const [detailVersion, setDetailVersion] = useState(0);
  const detailKey = JSON.stringify([active, indicatorRoute.page, indicatorRoute.id, canEdit, detailVersion]);
  const latestDetailKey = useRef(detailKey);
  latestDetailKey.current = detailKey;
  const needsDetail = ['view', 'edit'].includes(indicatorRoute.page) && Boolean(indicatorRoute.id);
  const indicatorDetailLoading = needsDetail && detail.key !== detailKey;
  const indicatorDetailError = needsDetail && detail.key === detailKey ? indicatorErrorMessage(detail.failure, t) : '';

  const loadIndicatorData = useCallback(async (): Promise<void> => {
    const sequence = ++listSequence.current;
    setIndicatorLoading(true);
    setListFailure(null);
    try {
      const [result, dimensionCatalog] = await Promise.all([
        getIndicatorPage({
          readiness: indicatorRoute.readiness,
          keyword: query,
          dimension: indicatorFilter.dimension === 'all' || indicatorFilter.dimension === ''
            ? undefined
            : indicatorFilter.dimension,
          dimensionUnassigned: indicatorFilter.dimension === '',
          status: indicatorFilter.status === 'all' ? undefined : indicatorFilter.status,
          page: indicatorPage,
          pageSize: indicatorPageSize,
          sortKey: indicatorSort.split(':')[0],
          sortDirection: indicatorSort.split(':')[1],
        }),
        getIndicatorDimensions(),
      ]);
      if (sequence !== listSequence.current || latestListKey.current !== listKey) return;
      if (result.pageSize !== indicatorPageSize) setIndicatorPageSize(result.pageSize);
      const lastPage = Math.max(1, Math.ceil(result.total / result.pageSize));
      if (indicatorPage > lastPage) {
        setIndicators([]);
        setPageData(result);
        setIndicatorPage(lastPage);
        return;
      }
      setIndicators(result.items);
      setPageData(result);
      setIndicatorDimensionCatalog(dimensionCatalog);
      setIndicatorLoaded(true);
    } catch (error: unknown) {
      if (sequence === listSequence.current && latestListKey.current === listKey) {
        setListFailure({ error, fallback: "error.list" });
      }
    } finally {
      if (sequence === listSequence.current && latestListKey.current === listKey) setIndicatorLoading(false);
    }
  }, [indicatorRoute.readiness, query, indicatorFilter, indicatorPage, indicatorPageSize, indicatorSort, listKey]);
  const reloadRef = useRef(loadIndicatorData);
  reloadRef.current = loadIndicatorData;

  useLayoutEffect(() => {
    if (active) void loadIndicatorData();
    return () => { listSequence.current += 1; };
  }, [active, loadIndicatorData]);

  useEffect(() => {
    setIndicatorPage(1);
  }, [indicatorRoute.readiness, query, indicatorFilter, indicatorPageSize, indicatorSort]);

  useEffect(() => {
    if (!active || !needsDetail || !indicatorRoute.id) return;
    let cancelled = false;
    void getIndicatorDetail(indicatorRoute.id).then((item) => {
      if (!cancelled && latestDetailKey.current === detailKey) {
        setDetail({ key: detailKey, item, failure: null });
      }
    }).catch((error: unknown) => {
      if (!cancelled && latestDetailKey.current === detailKey) {
        setDetail({ key: detailKey, item: null, failure: { error, fallback: "error.detail" } });
      }
    });
    return () => { cancelled = true; };
  }, [active, needsDetail, indicatorRoute.id, detailKey]);

  const indicatorBack = (): void => {
    setIndicatorRoute(listRoute);
    scrollMainToTop();
  };

  const indicatorCloseDetail = (): void => {
    setIndicatorRoute(listRoute);
  };

  const indicatorCreate = (): void => {
    requireLogin(() => {
      setIndicatorRoute({ readiness, page: 'new', id: null });
      scrollMainToTop();
    }, 'indicator:write');
  };

  const indicatorEdit = (indicatorId: string): void => {
    requireLogin(() => {
      setIndicatorRoute({ readiness, page: 'edit', id: indicatorId });
      scrollMainToTop();
    }, 'indicator:write');
  };

  const indicatorViewDetail = (indicatorId: string): void => {
    setIndicatorRoute({ readiness, page: 'view', id: indicatorId });
  };

  const handleSaveIndicator = async (payload: MockIndicatorItem): Promise<void> => {
    if (!canEdit) {
      setAuthError('');
      setLoginOpen(true);
      return;
    }
    if (indicatorSaveBusy) return;
    setIndicatorSaveError('');
    setIndicatorActionError('');
    setIndicatorSaveBusy(true);
    try {
      if (indicatorRoute.page === 'edit' && indicatorRoute.id) {
        await updateIndicator(indicatorRoute.id, payload);
      } else {
        await createIndicator(payload);
      }
      await reloadRef.current();
      setIndicatorSaveError('');
      setIndicatorRoute(listRoute);
      scrollMainToTop();
    } catch (error: unknown) {
      if (!isUnauthorizedError(error)) {
        setIndicatorSaveError({ error, fallback: "error.save" });
      }
    } finally {
      setIndicatorSaveBusy(false);
    }
  };

  const handleDeleteIndicator = async (indicatorId?: string): Promise<void> => {
    if (!indicatorId) return;
    if (!canEdit) {
      setAuthError('');
      setLoginOpen(true);
      return;
    }
    setIndicatorActionError('');
    try {
      await deleteIndicator(indicatorId);
      await reloadRef.current();
      if (indicatorRoute.id === indicatorId) {
        setIndicatorRoute(listRoute);
      }
      scrollMainToTop();
    } catch (error: unknown) {
      if (!isUnauthorizedError(error)) {
        setIndicatorActionError({ error, fallback: "error.delete" });
      }
    }
  };

  const handleToggleIndicatorStatus = async (indicator: MockIndicatorItem): Promise<void> => {
    if (!canEdit) {
      setAuthError('');
      setLoginOpen(true);
      return;
    }
    setIndicatorActionError('');
    const nextStatus = indicator.status === 'enabled' ? 'disabled' : 'enabled';
    setIndicatorPendingIds((prev) => (prev.includes(indicator.id) ? prev : [...prev, indicator.id]));
    setIndicators((prev) => prev.map((item) => (item.id === indicator.id ? { ...item, status: nextStatus } : item)));

    try {
      const updated = await updateIndicatorStatus(indicator.id, nextStatus);
      setDetail((previous) => previous.item?.id === indicator.id ? { ...previous, item: updated } : previous);
      await reloadRef.current();
    } catch (error: unknown) {
      if (!isUnauthorizedError(error)) {
        setIndicatorActionError({ error, fallback: "error.status" });
      }
      setIndicators((prev) => prev.map((item) => (item.id === indicator.id ? indicator : item)));
    } finally {
      setIndicatorPendingIds((prev) => prev.filter((id) => id !== indicator.id));
    }
  };

  const indicatorFacets = pageData?.facets || { dimension: {}, status: {} };
  const indicatorDimensions = useMemo(
    () => buildIndicatorDimensionOptions(indicatorDimensionCatalog, indicatorFacets.dimension).map((option) =>
      option.value || indicatorDimensionCatalog.some((entry) => !entry.code && entry.label?.trim())
        ? option
        : { ...option, label: t("list.unassigned") }),
    [indicatorDimensionCatalog, indicatorFacets.dimension, t],
  );
  const filteredIndicators = indicators;
  const current = detail.key === detailKey ? detail.item : null;
  const currentIndicatorEdit = indicatorRoute.page === 'edit' ? current : null;
  const currentIndicatorDetail = indicatorRoute.page === 'view' ? current : null;

  return {
    indicators,
    indicatorLoading,
    indicatorError: indicatorErrorMessage(listFailure, t),
    indicatorLoaded,
    indicatorTotal: pageData?.total || 0,
    indicatorCount: pageData?.stats.indicatorCount || 0,
    indicatorPage, setIndicatorPage, indicatorPageSize, setIndicatorPageSize,
    indicatorSort, setIndicatorSort, indicatorDetailLoading, indicatorDetailError,
    retryIndicatorDetail: () => setDetailVersion((version) => version + 1),
    loadIndicatorData,
    indicatorPendingIds,
    indicatorSaveBusy,
    indicatorSaveError: typeof indicatorSaveError === "string" ? indicatorSaveError : indicatorErrorMessage(indicatorSaveError, t),
    setIndicatorSaveError,
    indicatorActionError: typeof indicatorActionError === "string" ? indicatorActionError : indicatorErrorMessage(indicatorActionError, t),
    setIndicatorActionError,
    indicatorBack,
    indicatorCloseDetail,
    indicatorCreate,
    indicatorEdit,
    indicatorViewDetail,
    handleSaveIndicator,
    handleDeleteIndicator,
    handleToggleIndicatorStatus,
    indicatorFacets,
    indicatorDimensions,
    filteredIndicators,
    currentIndicatorEdit,
    currentIndicatorDetail,
    canEdit,
  };
}
