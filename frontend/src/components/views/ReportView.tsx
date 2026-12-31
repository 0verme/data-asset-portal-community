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

import { useTranslation } from "react-i18next";
import { Activity, useLayoutEffect, useState } from "react";
import type { UseReportModuleResult } from "../../hooks/useReportModule.ts";
import type { ReportRoute } from "../../routing/types.ts";
import { useDetailErrorReturn } from "../common/useDetailDrawer.ts";
import type { ViewMode } from "../common/ViewModeSwitcher.tsx";
import { Select, TablePagination } from "../../ui/index.ts";
import {
    ConfirmDialog,
    EmptyState,
    ErrorState,
    LoadingState,
} from "../common/index.ts";
import { ReportDetailDrawer } from "../report/ReportDetailDrawer.tsx";
import { ReportEditor } from "../report/ReportEditor.tsx";
import { ReportList } from "../report/ReportList.tsx";

export interface ReportViewProps {
    report: UseReportModuleResult;
    query: string;
    reportRoute: ReportRoute;
    view: ViewMode;
    onChangeView: (view: ViewMode) => void;
    canEdit?: boolean | undefined;
}

export function ReportView({
    report,
    query,
    reportRoute,
    view,
    onChangeView,
    canEdit = false,
}: ReportViewProps) {
    const { t } = useTranslation("report");
    const [deleteCode, setDeleteCode] = useState<string | null>(null);
    useLayoutEffect(() => { setDeleteCode(null); }, [reportRoute.page, reportRoute.code]);
    const {
        reportLoading,
        reportError,
        reportTotal, reportPage, setReportPage, reportPageSize, setReportPageSize,
        reportSort, setReportSort, reportDetailLoading, reportDetailError, retryReportDetail,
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
        filteredReports,
        currentReportEdit,
        currentReportDetail,
    } = report;

    const openDetail = useDetailErrorReturn(
        reportRoute.page, reportRoute.code, reportDetailError, reportViewDetail,
    );
    const loading = reportDetailLoading || (reportRoute.page === 'list' && reportLoading) ? (
        <LoadingState
            title={reportDetailLoading ? t("view.loadingDetail") : t("view.loadingList")}
            desc={t("view.loadingDescription")}
        />
    ) : null;
    if (loading && reportRoute.page === "edit") return loading;

    if (reportDetailError || (reportRoute.page === 'list' && reportError)) {
        return (
            <ErrorState
                title={t("view.loadError")}
                desc={reportDetailError || reportError}
                onRetry={reportDetailError ? retryReportDetail : loadReportData}
            />
        );
    }
    if (!canEdit && ["new", "edit"].includes(reportRoute.page)) {
        return (
            <EmptyState
                title={t("view.permissionTitle")}
                desc={t("view.permissionDescription")}
            />
        );
    }

    const deleteDialog = deleteCode && canEdit ? (
        <ConfirmDialog
            open
            danger
            content={t("delete.impact")}
            details={reportRoute.page === "edit"
                ? [t("delete.referenceChecks"), t("delete.reason")]
                : [t("delete.checks"), t("delete.retain")]}
            confirmKeyword={deleteCode}
            confirmKeywordLabel={t("delete.keyword")}
            onCancel={() => setDeleteCode(null)}
            onConfirm={() => {
                setDeleteCode(null);
                void handleDeleteReport(deleteCode);
            }}
        />
    ) : null;

    if (reportRoute.page === "new") {
        return (
            <ReportEditor
                mode="new"
                initial={null}
                onSave={handleSaveReport}
                onCancel={reportBack}
                onDelete={() => undefined}
                saveBusy={reportSaveBusy}
                serverFieldErrors={reportSaveFieldErrors}
                serverFieldErrorFocusRequest={reportSaveFieldErrorFocusRequest}
                onClearServerFieldError={clearReportSaveFieldError}
            />
        );
    }

    if (reportRoute.page === "edit") {
        if (!currentReportEdit) {
            return <EmptyState title={t("view.notFound")} />;
        }

        return (
            <>
                <ReportEditor
                    mode="edit"
                    initial={currentReportEdit}
                    onSave={handleSaveReport}
                    onCancel={reportBack}
                    onDelete={setDeleteCode}
                    saveBusy={reportSaveBusy}
                    serverFieldErrors={reportSaveFieldErrors}
                    serverFieldErrorFocusRequest={reportSaveFieldErrorFocusRequest}
                    onClearServerFieldError={clearReportSaveFieldError}
                />
                {deleteDialog}
            </>
        );
    }

    const list = (
        <>
            <ReportList
                reports={filteredReports}
                total={reportTotal}
                query={query}
                view={view}
                onChangeView={onChangeView}
                onView={openDetail}
                onEdit={reportEdit}
                onNew={reportCreate}
                canEdit={canEdit}
            />

            <div className="catalog-pagination-footer">
                <label className="catalog-list-sort">
                    <span>{t("list.sort")}</span>
                    <Select<string>
                        aria-label={t("list.sortLabel")}
                        className="table-list-sort"
                        value={reportSort}
                        onValueChange={(value) => setReportSort(value || 'code:asc')}
                        items={[
                            { label: t("list.codeAsc"), value: 'code:asc' },
                            { label: t("list.codeDesc"), value: 'code:desc' },
                            { label: t("list.nameAsc"), value: 'name:asc' },
                            { label: t("list.nameDesc"), value: 'name:desc' },
                        ]}
                    />
                </label>
                <TablePagination
                    page={reportPage}
                    pageSize={reportPageSize}
                    total={reportTotal}
                    onPageChange={setReportPage}
                    onPageSizeChange={setReportPageSize}
                    ariaLabel={t("list.pagination")}
                />
            </div>

            <ReportDetailDrawer
                open={Boolean(currentReportDetail)}
                report={currentReportDetail}
                onClose={reportCloseDetail}
                canEdit={canEdit}
                onEdit={reportEdit}
                onDelete={setDeleteCode}
            />
            {deleteDialog}
        </>
    );
    return (
        <>
            {loading}
            <Activity mode={loading ? "hidden" : "visible"}>{list}</Activity>
        </>
    );
}
