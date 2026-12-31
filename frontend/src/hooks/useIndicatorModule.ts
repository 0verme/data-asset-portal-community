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

import { useCatalogDetail, useCatalogPage, useCatalogViewRefresh, useCatalogVisit } from './useCatalogPage.ts';
import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  createIndicator,
  deleteIndicator,
  getIndicatorDimensions,
  getIndicatorDetail,
  getIndicatorSummaryPage,
  type IndicatorSummary,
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
  owner: string;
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
  readinessRevision: number;
  indicators: IndicatorSummary[];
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
  handleToggleIndicatorStatus: (indicator: IndicatorSummary) => Promise<void>;
  indicatorFacets: IndicatorFacets;
  indicatorDimensions: IndicatorDimensionOption[];
  filteredIndicators: IndicatorSummary[];
  currentIndicatorEdit: MockIndicatorItem | null;
  currentIndicatorDetail: MockIndicatorItem | null;
  canEdit: boolean;
}

export function useIndicatorModule({
  owner,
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
  const saveInFlight = useRef(false);
  const [indicatorPendingIds, setIndicatorPendingIds] = useState<string[]>([]);
  const [indicatorSaveBusy, setIndicatorSaveBusy] = useState(false);
  const [indicatorSaveError, setIndicatorSaveError] = useState<IndicatorFailure | string>('');
  const [indicatorActionError, setIndicatorActionError] = useState<IndicatorFailure | string>('');

  const [indicatorSort, setIndicatorSort] = useState('id:asc');
  const scope = active ? JSON.stringify([owner, canEdit]) : null;
  const [readinessRevision, refreshReadiness] = useState(0);
  const { isCurrent: isActive, isSelected } = useCatalogVisit(scope);
  const visit = active ? JSON.stringify([scope, indicatorRoute.page, indicatorRoute.id]) : null;
  const { isCurrent } = useCatalogVisit(visit);
  const directory = useRef<IndicatorDimensionCatalogEntry[] | null>(null);
  useLayoutEffect(() => { directory.current = null; }, [scope]);
  const {
    data: pageData, failure, loading, page: indicatorPage, pageSize: indicatorPageSize,
    setPage: setIndicatorPage, setPageSize: setIndicatorPageSize, reload,
  } = useCatalogPage(scope, JSON.stringify([readiness, query, indicatorFilter, indicatorSort]), async (page, pageSize, signal) => {
    const result = await getIndicatorSummaryPage({
      includeDimensions: directory.current === null || undefined,
      readiness, keyword: query, dimension: indicatorFilter.dimension || undefined,
      dimensionUnassigned: indicatorFilter.dimension === '',
      status: indicatorFilter.status === 'all' ? undefined : indicatorFilter.status,
      page, pageSize, sortKey: indicatorSort.split(':')[0], sortDirection: indicatorSort.split(':')[1],
    }, signal);
    // Servers predating includeDimensions and the mock catalog expose only
    // the separate dictionary. Never ask for it again on the next page.
    if (signal.aborted) return result;
    const dimensions = result.dimensions ?? directory.current ?? await getIndicatorDimensions(signal);
    if (!signal.aborted) directory.current = dimensions;
    return { ...result, dimensions };
  });
  const indicatorDimensionCatalog = pageData?.dimensions;
  const indicatorLoading = loading;
  const indicatorLoaded = pageData !== null;
  const indicators = pageData?.items ?? [];
  const loadIndicatorData = reload;
  const id = indicatorRoute.id;
  const needsDetail = ['view', 'edit'].includes(indicatorRoute.page) && id;
  const detail = useCatalogDetail(needsDetail ? visit : null, signal => getIndicatorDetail(id || '', signal));
  const refreshView = useCatalogViewRefresh(
    indicatorRoute.page === 'view' ? id : null, detail.data?.id, detail.retry,
  );
  const indicatorDetailLoading = detail.loading;
  const indicatorDetailError = detail.failure ? indicatorErrorMessage({ error: detail.failure.cause, fallback: "error.detail" }, t) : '';
  useLayoutEffect(() => { setIndicatorPendingIds([]); }, [scope]);
  useLayoutEffect(() => {
    saveInFlight.current = false;
    setIndicatorSaveBusy(false);
    setIndicatorSaveError('');
    setIndicatorActionError('');
  }, [visit]);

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
    if (!isCurrent()) return;
    if (!canEdit) {
      setAuthError('');
      setLoginOpen(true);
      return;
    }
    if (saveInFlight.current) return;
    saveInFlight.current = true;
    setIndicatorSaveError('');
    setIndicatorActionError('');
    setIndicatorSaveBusy(true);
    try {
      const previous = detail.data?.id;
      if (indicatorRoute.page === 'edit' && !previous) return;
      const saved = previous ? await updateIndicator(previous, payload) : await createIndicator(payload);
      if (!isSelected()) return;
      refreshView(previous, saved.id);
      refreshReadiness(value => value + 1);
      directory.current = null;
      await reload();
      if (!isCurrent()) return;
      setIndicatorSaveError('');
      setIndicatorRoute(listRoute);
      scrollMainToTop();
    } catch (error: unknown) {
      if (isCurrent() && !isUnauthorizedError(error)) {
        setIndicatorSaveError({ error, fallback: "error.save" });
      }
    } finally {
      if (isCurrent()) {
        saveInFlight.current = false;
        setIndicatorSaveBusy(false);
      }
    }
  };

  const handleDeleteIndicator = async (indicatorId?: string): Promise<void> => {
    if (!isCurrent() || !indicatorId || indicatorId !== detail.data?.id) return;
    if (!canEdit) {
      setAuthError('');
      setLoginOpen(true);
      return;
    }
    setIndicatorActionError('');
    try {
      await deleteIndicator(indicatorId);
      if (!isSelected()) return;
      if (!isCurrent()) refreshView(indicatorId);
      refreshReadiness(value => value + 1);
      directory.current = null;
      await reload();
      if (!isCurrent()) return;
      setIndicatorRoute(listRoute);
      scrollMainToTop();
    } catch (error: unknown) {
      if (isCurrent() && !isUnauthorizedError(error)) {
        setIndicatorSaveError({ error, fallback: "error.delete" });
      }
    }
  };

  const handleToggleIndicatorStatus = async (indicator: IndicatorSummary): Promise<void> => {
    if (!canEdit) {
      setAuthError('');
      setLoginOpen(true);
      return;
    }
    if (!isCurrent() || indicatorPendingIds.includes(indicator.id)) return;
    setIndicatorActionError('');
    const nextStatus = indicator.status === 'enabled' ? 'disabled' : 'enabled';
    setIndicatorPendingIds((prev) => [...prev, indicator.id]);
    try {
      await updateIndicatorStatus(indicator.id, nextStatus);
      if (!isSelected()) return;
      refreshReadiness(value => value + 1);
      refreshView(indicator.id);
      await reload();
    } catch (error: unknown) {
      if (isCurrent() && !isUnauthorizedError(error)) {
        setIndicatorActionError({ error, fallback: "error.status" });
      }
    } finally {
      if (isActive()) setIndicatorPendingIds((prev) => prev.filter((id) => id !== indicator.id));
    }
  };

  const indicatorFacets = pageData?.facets || { dimension: {}, status: {} };
  const indicatorDimensions = useMemo(
    () => buildIndicatorDimensionOptions(indicatorDimensionCatalog ?? [], indicatorFacets.dimension).map((option) =>
      option.value || indicatorDimensionCatalog?.some((entry) => !entry.code && entry.label?.trim())
        ? option
        : { ...option, label: t("list.unassigned") }),
    [indicatorDimensionCatalog, indicatorFacets.dimension, t],
  );
  const filteredIndicators = indicators;
  const current = detail.data;
  const currentIndicatorEdit = indicatorRoute.page === 'edit' ? current : null;
  const currentIndicatorDetail = indicatorRoute.page === 'view' ? current : null;

  return {
    readinessRevision,
    indicators,
    indicatorLoading,
    indicatorError: failure ? indicatorErrorMessage({ error: failure.cause, fallback: "error.list" }, t) : "",
    indicatorLoaded,
    indicatorTotal: pageData?.total || 0,
    indicatorCount: pageData?.stats.indicatorCount || 0,
    indicatorPage, setIndicatorPage, indicatorPageSize, setIndicatorPageSize,
    indicatorSort, setIndicatorSort, indicatorDetailLoading, indicatorDetailError,
    retryIndicatorDetail: detail.retry,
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
