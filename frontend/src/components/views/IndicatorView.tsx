import { useTranslation } from "react-i18next";
import { Activity, useLayoutEffect, useState, type Dispatch, type SetStateAction } from "react";

import type { UseIndicatorModuleResult } from "../../hooks/useIndicatorModule.ts";
import type { IndicatorFilter, IndicatorRoute } from "../../routing/types.ts";
import { DEFAULT_INDICATOR_FILTER } from "../../config/defaults.ts";
import {
  ConfirmDialog,
  EmptyState,
  ErrorState,
  LoadingState,
} from "../common/index.ts";
import { useDetailErrorReturn } from "../common/useDetailDrawer.ts";
import type { ViewMode } from "../common/ViewModeSwitcher.tsx";
import { IndicatorEditor } from "../IndicatorEditor.tsx";
import { IndicatorPage } from "../IndicatorPage.tsx";
import { Icon } from "../ui.tsx";
import { Select, TablePagination } from "../../ui/index.ts";

export interface IndicatorViewProps {
  indicator: UseIndicatorModuleResult;
  query: string;
  setQuery: (query: string) => void;
  indicatorRoute: IndicatorRoute;
  indicatorFilter: IndicatorFilter;
  setIndicatorFilter: Dispatch<SetStateAction<IndicatorFilter>>;
  indicatorView: ViewMode;
  setIndicatorView: Dispatch<SetStateAction<string>>;
}

export function IndicatorView({
  indicator,
  query,
  setQuery,
  indicatorRoute,
  indicatorFilter,
  setIndicatorFilter,
  indicatorView,
  setIndicatorView,
}: IndicatorViewProps) {
  const { t } = useTranslation("indicator");
  const [deleteId, setDeleteId] = useState<string | null>(null);
  useLayoutEffect(() => { setDeleteId(null); }, [indicatorRoute.page, indicatorRoute.id]);
  const {
    indicators,
    indicatorLoading,
    indicatorError,
    indicatorTotal, indicatorCount, indicatorPage, setIndicatorPage,
    indicatorPageSize, setIndicatorPageSize, indicatorSort, setIndicatorSort,
    indicatorDetailLoading, indicatorDetailError, retryIndicatorDetail,
    loadIndicatorData,
    indicatorPendingIds,
    indicatorSaveBusy,
    indicatorSaveError,
    setIndicatorSaveError,
    indicatorActionError,
    setIndicatorActionError,
    indicatorBack,
    indicatorCloseDetail,
    indicatorCreate,
    indicatorEdit,
    indicatorViewDetail,
    handleSaveIndicator,
    handleDeleteIndicator,
    handleToggleIndicatorStatus,
    filteredIndicators,
    indicatorDimensions,
    currentIndicatorEdit,
    currentIndicatorDetail,
    canEdit,
  } = indicator;

  const openDetail = useDetailErrorReturn(
    indicatorRoute.page, indicatorRoute.id, indicatorDetailError, indicatorViewDetail,
  );
  const loading = indicatorDetailLoading || (indicatorRoute.page === 'list' && indicatorLoading) ? (
    <LoadingState
      title={indicatorDetailLoading ? t("view.loadingDetail") : t("view.loadingList")}
      desc={t("view.preparing")}
    />
  ) : null;
  if (loading && indicatorRoute.page === "edit") return loading;
  if (indicatorDetailError || (indicatorRoute.page === 'list' && indicatorError)) {
    return (
      <ErrorState
        title={t("view.loadFailed")}
        desc={indicatorDetailError || indicatorError}
        onRetry={indicatorDetailError ? retryIndicatorDetail : loadIndicatorData}
      />
    );
  }
  if (!canEdit && ["new", "edit"].includes(indicatorRoute.page)) {
    return (
      <EmptyState
        title={t("view.permission")}
        desc={t("view.permissionHint")}
      />
    );
  }
  if (indicatorRoute.page === "new") {
    return (
      <IndicatorEditor
        mode="new"
        initial={null}
        onSave={handleSaveIndicator}
        onCancel={indicatorBack}
        onDelete={() => undefined}
        saveBusy={indicatorSaveBusy}
        saveError={indicatorSaveError}
        onClearSaveError={() => setIndicatorSaveError("")}
      />
    );
  }
  if (indicatorRoute.page === "edit") {
    if (!currentIndicatorEdit) {
      return (
        <div className="empty">
          <div className="ec">
            <Icon name="inbox" size={26} />
          </div>
          <h4>{t("view.missing")}</h4>
        </div>
      );
    }
    return (
      <>
        <IndicatorEditor
          key={currentIndicatorEdit.id}
          mode="edit"
          initial={currentIndicatorEdit}
          onSave={handleSaveIndicator}
          onCancel={indicatorBack}
          onDelete={() => setDeleteId(currentIndicatorEdit.id)}
          saveBusy={indicatorSaveBusy}
          saveError={indicatorSaveError}
          onClearSaveError={() => setIndicatorSaveError("")}
        />
        <ConfirmDialog
          open={deleteId === currentIndicatorEdit.id}
          danger
          content={t("delete.impact")}
          details={[t("delete.checkReferences"), t("delete.reason")]}
          confirmKeyword={currentIndicatorEdit.id}
          confirmKeywordLabel={t("delete.confirmId")}
          onCancel={() => setDeleteId(null)}
          onConfirm={() => {
            setDeleteId(null);
            return handleDeleteIndicator(currentIndicatorEdit.id);
          }}
        />
      </>
    );
  }
  const list = (
    <>
    <IndicatorPage
      indicators={filteredIndicators}
      allIndicators={indicators}
      total={indicatorTotal}
      overallCount={indicatorCount}
      query={query}
      actionError={indicatorActionError}
      filter={indicatorFilter}
      view={indicatorView}
      pendingIds={indicatorPendingIds}
      dimensionOptions={indicatorDimensions}
      canEdit={canEdit}
      detailIndicator={currentIndicatorDetail}
      onChangeView={setIndicatorView}
      onNew={indicatorCreate}
      onView={openDetail}
      onCloseDetail={indicatorCloseDetail}
      onEdit={indicatorEdit}
      onToggleStatus={handleToggleIndicatorStatus}
      onClearActionError={() => setIndicatorActionError("")}
      onClearDimension={() =>
        setIndicatorFilter((prev) => ({ ...prev, dimension: null }))
      }
      onClearStatus={() =>
        setIndicatorFilter((prev) => ({ ...prev, status: "all" }))
      }
      onClearQuery={() => setQuery("")}
      onResetFilters={() => {
        setIndicatorFilter(DEFAULT_INDICATOR_FILTER);
        setQuery("");
      }}
    />
    <div className="catalog-pagination-footer">
      <label className="catalog-list-sort">
        <span>{t("list.sort")}</span>
        <Select<string>
          aria-label={t("list.sortLabel")}
          className="table-list-sort"
          value={indicatorSort}
          onValueChange={(value) => setIndicatorSort(value || 'id:asc')}
          items={[
            { label: t("list.idAsc"), value: 'id:asc' },
            { label: t("list.idDesc"), value: 'id:desc' },
            { label: t("list.nameAsc"), value: 'name:asc' },
            { label: t("list.nameDesc"), value: 'name:desc' },
          ]}
        />
      </label>
      <TablePagination
        page={indicatorPage}
        pageSize={indicatorPageSize}
        total={indicatorTotal}
        onPageChange={setIndicatorPage}
        onPageSizeChange={setIndicatorPageSize}
        ariaLabel={t("list.pagination")}
      />
    </div>
    </>
  );
  // Keep the actual opener while the detail request replaces the visible list.
  return (
    <>
      {loading}
      <Activity mode={loading ? "hidden" : "visible"}>{list}</Activity>
    </>
  );
}
