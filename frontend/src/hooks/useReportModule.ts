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

import { createReport, deleteReport, getReportDetail, getReportSummaryPage, updateReport, type ReportSummary } from '../api/report.ts';
import type { MockReportItem } from '../data/reports.ts';
import { isUnauthorizedError } from '../api/http.ts';
import { i18n } from '../i18n/index.ts';
import { useTranslation } from 'react-i18next';
import { reportLoadMessage, reportActionErrorMessage } from '../components/report/reportMessages.ts';
import { DEFAULT_REPORT_ROUTE } from '../config/defaults.ts';
import { scrollMainToTop } from '../utils/ui.ts';
import { toast } from '../ui/index.ts';
import { localizeReportFieldIssues, reportApiFieldIssues, type ReportFieldIssues } from '../components/report/reportFormErrors.ts';
import type { ReportFilter, ReportRoute } from '../routing/types.ts';
import type { FormFieldErrors } from '../ui/formErrors.ts';

export interface EnrichedReportItem extends MockReportItem {
  relatedTableCount: number;
  relatedIndicatorCount: number;
  relatedTableUnknownCount: number;
  relatedIndicatorUnknownCount: number;
}

function getRelatedTableCount(item: MockReportItem & { relatedTableCount?: number | undefined }): number {
  if (typeof item.relatedTableCount === 'number') return item.relatedTableCount;
  return Array.isArray(item.relatedTables) ? item.relatedTables.length : 0;
}

function getRelatedIndicatorCount(item: MockReportItem & { relatedIndicatorCount?: number | undefined }): number {
  if (typeof item.relatedIndicatorCount === 'number') return item.relatedIndicatorCount;
  return Array.isArray(item.relatedIndicators) ? item.relatedIndicators.length : 0;
}

function getUnknownCount(value: number | undefined): number {
  return Number.isSafeInteger(value) && Number(value) > 0 ? Number(value) : 0;
}

export interface ReportFacets {
  type: Record<string, number>;
  status: Record<string, number>;
  ownerDept: Record<string, number>;
}

export interface UseReportModuleProps {
  owner: string;
  active?: boolean | undefined;
  query: string;
  reportRoute: ReportRoute;
  setReportRoute: (route: ReportRoute) => void;
  reportFilter: ReportFilter;
  canEdit: boolean;
  requireLogin: (action: () => void, permission?: string) => boolean;
  setAuthError: (error: string) => void;
  setLoginOpen: (open: boolean) => void;
}

export interface UseReportModuleResult {
  readinessRevision: number;
  reports: ReportSummary[];
  reportLoading: boolean;
  reportError: string;
  reportLoaded: boolean;
  reportTotal: number;
  reportCount: number;
  reportPage: number;
  setReportPage: React.Dispatch<React.SetStateAction<number>>;
  reportPageSize: number;
  setReportPageSize: React.Dispatch<React.SetStateAction<number>>;
  reportSort: string;
  setReportSort: React.Dispatch<React.SetStateAction<string>>;
  reportDetailLoading: boolean;
  reportDetailError: string;
  retryReportDetail: () => void;
  loadReportData: () => Promise<void>;
  reportSaveBusy: boolean;
  reportSaveFieldErrors: FormFieldErrors;
  reportSaveFieldErrorFocusRequest: FormFieldErrors | null;
  clearReportSaveFieldError: (field: string) => void;
  reportBack: () => void;
  reportCloseDetail: () => void;
  reportCreate: () => void;
  reportEdit: (reportCode: string) => void;
  reportViewDetail: (reportCode: string) => void;
  handleSaveReport: (payload: MockReportItem) => Promise<void>;
  handleDeleteReport: (reportCode?: string) => Promise<void>;
  reportFacets: ReportFacets;
  filteredReports: ReportSummary[];
  currentReportEdit: MockReportItem | null;
  currentReportDetail: EnrichedReportItem | null;
}

export function useReportModule({
  owner,
  active,
  query,
  reportRoute,
  setReportRoute,
  reportFilter,
  canEdit,
  requireLogin,
  setAuthError,
  setLoginOpen,
}: UseReportModuleProps): UseReportModuleResult {
  const { t } = useTranslation("report");
  const readiness = reportRoute.readiness;
  const listRoute = readiness ? { ...DEFAULT_REPORT_ROUTE, readiness } : DEFAULT_REPORT_ROUTE;
  const [reportSaveBusy, setReportSaveBusy] = useState(false);
  const [fieldIssues, setFieldIssues] = useState<ReportFieldIssues>({});
  const reportSaveFieldErrors = useMemo(() => localizeReportFieldIssues(fieldIssues, t), [fieldIssues, t]);
  const [reportSaveFieldErrorFocusRequest, setReportSaveFieldErrorFocusRequest] =
    useState<FormFieldErrors | null>(null);
  const reportSaveInFlight = useRef(false);

  const [reportSort, setReportSort] = useState('code:asc');
  const scope = active ? JSON.stringify([owner, canEdit]) : null;
  const [readinessRevision, refreshReadiness] = useState(0);
  const { isSelected } = useCatalogVisit(scope);
  const visit = active ? JSON.stringify([scope, reportRoute.page, reportRoute.code]) : null;
  const { isCurrent } = useCatalogVisit(visit);
  const {
    data: pageData, failure, loading: reportLoading, page: reportPage, pageSize: reportPageSize,
    setPage: setReportPage, setPageSize: setReportPageSize, reload: loadReportData,
  } = useCatalogPage(scope, JSON.stringify([readiness, query, reportFilter, reportSort]), (page, pageSize, signal) =>
    getReportSummaryPage({
      readiness, keyword: query, type: reportFilter.type || undefined,
      status: reportFilter.status || undefined, ownerDept: reportFilter.ownerDept || undefined,
      page, pageSize, sortKey: reportSort.split(':')[0], sortDirection: reportSort.split(':')[1],
    }, signal));
  const reports = pageData?.items ?? [];
  const reportLoaded = pageData !== null;
  const reportError = failure ? reportLoadMessage(failure.cause, 'list', t) : '';
  const code = reportRoute.code;
  const needsDetail = ['view', 'edit'].includes(reportRoute.page) && code;
  const detail = useCatalogDetail(needsDetail ? visit : null, signal => getReportDetail(code || '', signal));
  const refreshView = useCatalogViewRefresh(
    reportRoute.page === 'view' ? code : null, detail.data?.code, detail.retry,
  );
  const reportDetailLoading = detail.loading;
  const reportDetailError = detail.failure ? reportLoadMessage(detail.failure.cause, 'detail', t, code) : '';

  useLayoutEffect(() => {
    reportSaveInFlight.current = false;
    setReportSaveBusy(false);
    setFieldIssues({});
    setReportSaveFieldErrorFocusRequest(null);
  }, [visit]);

  const clearReportSaveFieldError = (field: string): void => {
    setFieldIssues((current) => {
      const remaining = { ...current };
      delete remaining[field];
      return remaining;
    });
  };

  const reportBack = (): void => {
    setFieldIssues({});
    setReportSaveFieldErrorFocusRequest(null);
    setReportRoute(listRoute);
    scrollMainToTop();
  };

  const reportCloseDetail = (): void => {
    setReportRoute(listRoute);
  };

  const reportCreate = (): void => {
    requireLogin(() => {
      setFieldIssues({});
      setReportSaveFieldErrorFocusRequest(null);
      setReportRoute({ readiness, page: 'new', code: null });
      scrollMainToTop();
    }, 'report:write');
  };

  const reportEdit = (reportCode: string): void => {
    requireLogin(() => {
      setFieldIssues({});
      setReportSaveFieldErrorFocusRequest(null);
      setReportRoute({ readiness, page: 'edit', code: reportCode });
      scrollMainToTop();
    }, 'report:write');
  };

  const reportViewDetail = (reportCode: string): void => {
    setReportRoute({ readiness, page: 'view', code: reportCode });
  };

  const handleSaveReport = async (payload: MockReportItem): Promise<void> => {
    if (!isCurrent()) return;
    if (!canEdit) {
      setAuthError('');
      setLoginOpen(true);
      return;
    }
    if (reportSaveInFlight.current) return;
    reportSaveInFlight.current = true;
    const isEditing = reportRoute.page === 'edit' && Boolean(reportRoute.code);
    setFieldIssues({});
    setReportSaveFieldErrorFocusRequest(null);
    setReportSaveBusy(true);
    try {
      const previous = detail.data?.code;
      if (reportRoute.page === 'edit' && !previous) return;
      const saved = previous ? await updateReport(previous, payload) : await createReport(payload);
      if (!isSelected()) return;
      refreshView(previous, saved.code);
      refreshReadiness(value => value + 1);
      await loadReportData();
      if (!isCurrent()) return;
      toast.localized('success', () => i18n.t(isEditing ? 'report:feedback.updated' : 'report:feedback.created'));
      setFieldIssues({});
      setReportSaveFieldErrorFocusRequest(null);
      setReportRoute(listRoute);
      scrollMainToTop();
    } catch (error: unknown) {
      if (!isCurrent() || isUnauthorizedError(error)) return;
      const mappedErrors = reportApiFieldIssues(error);
      const hasFieldErrors = Object.keys(mappedErrors.fieldIssues).length > 0;
      if (hasFieldErrors) {
        setFieldIssues(mappedErrors.fieldIssues);
        setReportSaveFieldErrorFocusRequest(mappedErrors.fieldIssues);
      }
      if (!hasFieldErrors || mappedErrors.hasUnmappedErrors) {
        toast.localized('error', () => reportActionErrorMessage(error, i18n.getFixedT(null, 'report')));
      }
    } finally {
      if (isCurrent()) {
        reportSaveInFlight.current = false;
        setReportSaveBusy(false);
      }
    }
  };

  const handleDeleteReport = async (reportCode?: string): Promise<void> => {
    if (!isCurrent() || !reportCode || reportCode !== detail.data?.code) return;
    if (!canEdit) {
      setAuthError('');
      setLoginOpen(true);
      return;
    }
    try {
      await deleteReport(reportCode);
      if (!isSelected()) return;
      if (!isCurrent()) refreshView(reportCode);
      refreshReadiness(value => value + 1);
      await loadReportData();
      if (!isCurrent()) return;
      setReportRoute(listRoute);
      toast.localized('success', () => i18n.t('report:feedback.deleted'));
      scrollMainToTop();
    } catch (error: unknown) {
      if (isCurrent() && !isUnauthorizedError(error)) toast.localized('error', () => reportActionErrorMessage(error, i18n.getFixedT(null, 'report')));
    }
  };

  const reportFacets = pageData?.facets || { type: {}, status: {}, ownerDept: {} };
  const filteredReports = reports;
  const current = detail.data;
  const currentReportEdit = reportRoute.page === 'edit' ? current : null;
  const currentReportDetail: EnrichedReportItem | null = reportRoute.page === 'view' && current ? {
    ...current,
    relatedTableCount: getRelatedTableCount(current),
    relatedIndicatorCount: getRelatedIndicatorCount(current),
    relatedTableUnknownCount: getUnknownCount(current.relatedTableUnknownCount),
    relatedIndicatorUnknownCount: getUnknownCount(current.relatedIndicatorUnknownCount),
  } : null;

  return {
    readinessRevision,
    reports,
    reportLoading,
    reportError,
    reportLoaded,
    reportTotal: pageData?.total || 0, reportCount: pageData?.stats.reportCount || 0,
    reportPage, setReportPage, reportPageSize, setReportPageSize, reportSort, setReportSort,
    reportDetailLoading, reportDetailError, retryReportDetail: detail.retry,
    loadReportData,
    reportSaveBusy,
    reportSaveFieldErrors,
    reportSaveFieldErrorFocusRequest,
    clearReportSaveFieldError,
    reportBack,
    reportCloseDetail,
    reportCreate,
    reportEdit,
    reportViewDetail,
    handleSaveReport,
    handleDeleteReport,
    reportFacets,
    filteredReports,
    currentReportEdit,
    currentReportDetail,
  };
}
