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

import { Trans, useTranslation } from "react-i18next";

import React from "react";

import {
  getOperationLogDetail,
  getOperationLogList,
} from "../../api/operationLogs.ts";
import type { OperationLogItem, OperationLogSummary } from "../../data/operationLogs.ts";
import { Icon } from "../ui.tsx";
import { Button, TablePagination } from "../../ui/index.ts";
import { OperationLogDetail } from "./OperationLogDetail.tsx";
import { OperationLogFilter } from "./OperationLogFilter.tsx";
import { OperationLogTable } from "./OperationLogTable.tsx";
import {
  createOperationLogQueryState,
  hasReversedLogRange,
  resolveOperationLogPageSize,
  resolveOperationLogRequestPage,
  withOperationLogFilter,
  type OperationLogQueryState,
} from "./operationLogQuery.ts";

const DEFAULT_PAGE_SIZE = 20;
const PAGE_SIZE_OPTIONS: readonly number[] = [10, 20, 50, 100];

interface OperationLogDetailState {
  id: OperationLogItem["id"] | null;
  log: OperationLogItem | null;
  loading: boolean;
  error: string | null;
}

function getErrorMessage(error: unknown): string {
  return error instanceof Error && error.message ? error.message : "";
}

/**
 * 操作日志页面容器：负责数据加载、筛选状态与详情弹窗。
 * 关键词来自顶部全局搜索（query）。
 */
export interface OperationLogPageProps {
  query: string;
  canViewAll?: boolean | undefined;
}

export function OperationLogPage({ query, canViewAll = true }: OperationLogPageProps) {
  const { t } = useTranslation("common");
  const [listQuery, setListQuery] = React.useState<OperationLogQueryState>(
    createOperationLogQueryState,
  );
  const { filter, page } = listQuery;
  const invalidRange = hasReversedLogRange(filter);
  const [logs, setLogs] = React.useState<OperationLogSummary[]>([]);
  const [total, setTotal] = React.useState(0);
  // A server cap changes the pager, not the request we just completed.
  const [requestedSize, setRequestedSize] = React.useState(DEFAULT_PAGE_SIZE);
  const [pageSize, setPageSize] = React.useState(DEFAULT_PAGE_SIZE);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  const [detail, setDetail] = React.useState<OperationLogDetailState>({
    id: null,
    log: null,
    loading: false,
    error: null,
  });
  const detailRequestSeq = React.useRef(0);
  const requestSeq = React.useRef(0);
  const previousQueryRef = React.useRef(query);
  const requestPage = resolveOperationLogRequestPage(
    page,
    query,
    previousQueryRef.current,
  );

  const queryFilter = React.useMemo(
    () => ({
      ...filter,
      keyword: query,
      page: requestPage,
      pageSize: requestedSize,
      summary: true,
    }),
    [filter, requestedSize, query, requestPage],
  );

  const load = React.useCallback(async () => {
    const seq = ++requestSeq.current;
    setLoading(true);
    setError(null);
    try {
      const result = await getOperationLogList(queryFilter);
      if (seq !== requestSeq.current) return;
      const { items, total: nextTotal } = result;
      setLogs(items);
      setTotal(nextTotal);
      const effectivePageSize = resolveOperationLogPageSize(requestPage, requestedSize, result);
      setPageSize(effectivePageSize);
      const lastPage = Math.max(1, Math.ceil(nextTotal / effectivePageSize));
      const normalizedPage = Math.min(result.page ?? requestPage, lastPage);
      if (normalizedPage !== requestPage) {
        setListQuery((current) => current.page === normalizedPage ? current : { ...current, page: normalizedPage });
      }
    } catch (nextError) {
      if (seq !== requestSeq.current) return;
      setError(getErrorMessage(nextError));
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  }, [requestedSize, queryFilter, requestPage]);

  // Invalidate previous results before paint, but dispatch from a passive
  // effect. A fast GET can finish between layout and StrictMode replay.
  const activeQuery = React.useRef(queryFilter);
  React.useLayoutEffect(() => {
    if (activeQuery.current === queryFilter) return;
    activeQuery.current = queryFilter;
    requestSeq.current += 1;
    setLoading(true);
    setError(null);
  }, [queryFilter]);

  React.useEffect(() => {
    if (!invalidRange) void load();
    return () => { requestSeq.current += 1; };
  }, [invalidRange, load]);

  // 筛选或关键词变化时回到第一页
  React.useEffect(() => {
    previousQueryRef.current = query;
    setListQuery((current) =>
      current.page === 1 ? current : { ...current, page: 1 },
    );
  }, [query]);

  const openDetail = React.useCallback(async (id: OperationLogItem["id"]) => {
    const seq = ++detailRequestSeq.current;
    setDetail({ id, log: null, loading: true, error: null });
    try {
      const full = await getOperationLogDetail(id);
      if (seq !== detailRequestSeq.current) return;
      setDetail({ id, log: full, loading: false, error: null });
    } catch (nextError) {
      if (seq !== detailRequestSeq.current) return;
      setDetail({
        id,
        log: null,
        loading: false,
        error: getErrorMessage(nextError),
      });
    }
  }, []);

  const closeDetail = React.useCallback(() => {
    detailRequestSeq.current += 1;
    setDetail({ id: null, log: null, loading: false, error: null });
  }, []);


  return (
    <div className="system-page admin-directory-page operation-log-page">
      <div className="page-head">
        <div>
          <div className="page-title">
            <span className="pt-code">{t("operationLogUi.code")}</span>{t("operationLogUi.title")}
          </div>
          {!invalidRange && !loading && error === null ? (
            <div className="page-sub">
              {!canViewAll ? t("operationLogUi.own") : null}
              <Trans t={t} i18nKey="operationLogUi.count" count={total} components={{ b: <b /> }} />
              {query ? t("operationLogUi.matched", { query }) : null}
            </div>
          ) : null}
        </div>
      </div>

      <OperationLogFilter
        filter={filter}
        onChange={(nextFilter) => {
          setListQuery((current) =>
            withOperationLogFilter(current, nextFilter),
          );
        }}
        onReset={() => {
          setListQuery(() => createOperationLogQueryState());
        }}
      />

      {!invalidRange && (
        <>
          {loading ? (
            <div className="state-card" role="status" aria-live="polite">
              <div className="state-spinner" aria-hidden="true"></div>
              <h4>{t("operationLogUi.loadingList")}</h4>
              <p>{t("operationLogUi.preparing")}</p>
            </div>
          ) : error !== null ? (
            <div className="state-card state-card-error" role="alert">
              <div className="ec">
                <Icon name="inbox" size={24} />
              </div>
              <h4>{t("operationLogUi.listError")}</h4>
              <p>{error || t("operationLogUi.listFallback")}</p>
              <Button
                className="btn state-btn"
                variant="secondary"
                type="button"
                onClick={() => void load()}
              >
                {t("operationLogUi.retry")}
              </Button>
            </div>
          ) : !logs.length ? (
            <div className="empty">
              <div className="ec">
                <Icon name="inbox" size={26} />
              </div>
              <h4>{t("operationLogUi.empty")}</h4>
              <p>{t("operationLogUi.emptyHint")}</p>
            </div>
          ) : (
            <OperationLogTable logs={logs} query={query} onView={openDetail} />
          )}

          <TablePagination
            ariaLabel={t("operationLogUi.pagination")}
            page={page}
            pageSize={pageSize}
            total={error !== null ? null : total}
            pageSizeOptions={PAGE_SIZE_OPTIONS}
            loading={loading}
            disabled={error !== null || (loading && requestedSize !== pageSize)}
            onPageChange={(nextPage) => {
              setRequestedSize(pageSize);
              setListQuery((current) => ({ ...current, page: nextPage }));
            }}
            onPageSizeChange={(nextPageSize) => {
              setRequestedSize(nextPageSize);
              setListQuery((current) => ({ ...current, page: 1 }));
            }}
          />
        </>
      )}

      <OperationLogDetail
        recordId={detail.id}
        log={detail.log}
        loading={detail.loading}
        error={detail.error === null ? "" : detail.error || t("operationLogUi.detailFallback")}
        onClose={closeDetail}
        onRetry={() => { if (detail.id !== null) void openDetail(detail.id); }}
      />
    </div>
  );
}
