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
import { upstreamErrorMessage } from "../upstream/upstreamFormErrors.ts";
import { BusinessOptionParseError, getUpstreamBusinessOptions } from "../../api/businessOptions.ts";
import type { UseUpstreamModuleResult } from "../../hooks/useUpstreamModule.ts";
import type { MappingRoute, UpstreamRoute } from "../../routing/types.ts";
import {
  normalizeDictOptions,
  type OptionInputItem,
} from "../../utils/optionUtils.ts";
import type { ViewMode } from "../common/ViewModeSwitcher.tsx";
import { useBusinessOptionCatalog } from "../../hooks/useBusinessOptionCatalog.ts";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "../common/index.ts";
import { UpstreamDetail } from "../upstream/UpstreamDetail.tsx";
import { UpstreamEditor } from "../upstream/UpstreamEditor.tsx";
import { UpstreamList } from "../upstream/UpstreamList.tsx";
import { Icon } from "../ui.tsx";
import { TablePagination } from "../../ui/index.ts";

type RequireLogin = (action?: () => void, permission?: string) => boolean;
// Keep the request independent of the locale. Format a failure on each render.
async function loadEditorOptions() {
  try {
    return { catalog: await getUpstreamBusinessOptions() };
  } catch (error) {
    return { catalog: null, error };
  }
}

export interface UpstreamViewProps {
  upstream: UseUpstreamModuleResult;
  query: string;
  statusOptions: readonly OptionInputItem[];
  requireLogin: RequireLogin;
  canEdit?: boolean | undefined;
  upRoute: UpstreamRoute;
  setUpRoute: (route: UpstreamRoute) => void;
  onViewTables?: ((route: Partial<MappingRoute>) => void) | undefined;
}

export function UpstreamView({
  upstream,
  query,
  statusOptions,
  requireLogin,
  canEdit = false,
  upRoute,
  setUpRoute,
  onViewTables,
}: UpstreamViewProps) {
  const { t } = useTranslation("upstream");
  const {
    upstreamDbTypes,
    upstreamDeptOptions,
    upstreamPage,
    upstreamPageSize,
    upstreamTotal,
    upstreamSort,
    setUpstreamPage,
    setUpstreamPageSize,
    setUpstreamSort,
    upstreamLoaded,
    currentUpstream,
    upstreamPendingIds,
    upstreamLoading,
    upstreamDetailLoading,
    upstreamError,
    upstreamSaveError,
    upstreamSaveFieldErrors,
    clearUpstreamSaveError,
    upstreamView,
    setUpstreamView,
    loadUpstreamData,
    loadUpstreamDetail,
    upBack,
    upGoList,
    upGoDetail,
    upGoEdit,
    upOpen,
    handleSaveUpstream,
    handleDeleteUpstream,
    handleToggleUpstream,
    filteredUpstreamSystems,
    currentUpstreamEdit,
  } = upstream;
  const normalizedStatusOptions = normalizeDictOptions(statusOptions);
  const needsBusinessOptions = ["new", "edit"].includes(upRoute.page);
  const optionLoad = useBusinessOptionCatalog(
    needsBusinessOptions,
    loadEditorOptions,
    upRoute.page,
    "",
  );
  const configuredOptions = optionLoad.catalog?.catalog;
  const editorDbTypeOptions = configuredOptions?.categories["UPSTREAM_DB_TYPE"] ?? upstreamDbTypes;
  const editorDeptOptions = configuredOptions?.categories["UPSTREAM_DEPT"] ?? upstreamDeptOptions;

  if (needsBusinessOptions && (optionLoad.loading || !optionLoad.catalog)) {
    return <div className="upstream-state-page"><LoadingState title={t("state.optionsLoading")} desc={t("state.optionsHint")} /></div>;
  }
  if (needsBusinessOptions && optionLoad.catalog && !configuredOptions) {
    const { error } = optionLoad.catalog;
    return (
      <div className="upstream-state-page">
        <ErrorState
          title={t("state.optionsFailed")}
          desc={error instanceof BusinessOptionParseError
            ? t(error.key, { ns: "common", code: error.categoryCode })
            : upstreamErrorMessage(error, t("state.optionsFailed"), t)}
          onRetry={() => { void optionLoad.reload(); }}
        />
      </div>
    );
  }
  if (
    upRoute.page === "new" && configuredOptions &&
    configuredOptions.categories["UPSTREAM_DB_TYPE"]?.length === 0
  ) {
    const categoryState = configuredOptions.missingCategories.includes("UPSTREAM_DB_TYPE")
      ? t("state.categoryMissing")
      : t("state.categoryEmpty");
    return (
      <div className="upstream-state-page">
        <ErrorState
          title={t("state.noDbType")}
          desc={categoryState}
          onRetry={() => { void optionLoad.reload(); }}
        />
      </div>
    );
  }

  if (upstreamLoading && !upstreamLoaded && !["detail", "edit"].includes(upRoute.page)) {
    return (
      <div className="upstream-state-page">
        <LoadingState
          title={t("state.listLoading")}
          desc={t("state.listHint")}
        />
        {upRoute.page === "list" ? (
          <TablePagination
            ariaLabel={t("list.pagination")}
            page={upstreamPage}
            pageSize={upstreamPageSize}
            total={upstreamTotal}
            loading
            className="upstream-pagination"
            onPageChange={setUpstreamPage}
            onPageSizeChange={setUpstreamPageSize}
          />
        ) : null}
      </div>
    );
  }
  if (upstreamError && !["detail", "edit"].includes(upRoute.page)) {
    return (
      <div className="upstream-state-page">
        <ErrorState
          title={t("state.listFailed")}
          desc={upstreamError}
          onRetry={loadUpstreamData}
        />
        {upRoute.page === "list" ? (
          <TablePagination
            ariaLabel={t("list.pagination")}
            page={upstreamPage}
            pageSize={upstreamPageSize}
            total={upstreamTotal}
            disabled
            className="upstream-pagination"
            onPageChange={setUpstreamPage}
            onPageSizeChange={setUpstreamPageSize}
          />
        ) : null}
      </div>
    );
  }
  if (!canEdit && ["new", "edit"].includes(upRoute.page)) {
    return (
      <div className="upstream-state-page">
        <EmptyState
          title={t("state.permission")}
          desc={t("state.permissionHint")}
        />
      </div>
    );
  }
  if (upRoute.page === "list") {
    return (
      <div aria-busy={upstreamLoading}>
        <UpstreamList
          systems={filteredUpstreamSystems}
          total={upstreamTotal}
          pendingIds={upstreamPendingIds}
          query={query}
          view={upstreamView as ViewMode}
          onChangeView={setUpstreamView}
          onOpen={upOpen}
          onEdit={
            canEdit
              ? (id) => requireLogin(() => upGoEdit(id), "upstream:write")
              : undefined
          }
          canEdit={canEdit}
          onNew={
            canEdit
              ? () =>
                  requireLogin(
                    () => setUpRoute({ page: "new", id: null }),
                    "upstream:write",
                  )
              : undefined
          }
          onToggle={handleToggleUpstream}
          onViewTables={onViewTables}
          sort={upstreamSort}
          onSortChange={setUpstreamSort}
        />
        <TablePagination
          ariaLabel={t("list.pagination")}
          page={upstreamPage}
          pageSize={upstreamPageSize}
          total={upstreamTotal}
          loading={upstreamLoading}
          className="upstream-pagination"
          onPageChange={setUpstreamPage}
          onPageSizeChange={(nextPageSize) => {
            setUpstreamPage(1);
            setUpstreamPageSize(nextPageSize);
          }}
        />
      </div>
    );
  }
  if (upRoute.page === "detail") {
    if (upstreamDetailLoading) {
      return (
        <div className="upstream-detail-page upstream-state-page">
          <LoadingState
            title={t("state.detailLoading")}
            desc={t("state.detailHint")}
          />
        </div>
      );
    }
    if (upstreamError) {
      return (
        <div className="upstream-detail-page upstream-state-page">
          <ErrorState
            title={t("state.detailFailed")}
            desc={upstreamError}
            onRetry={() => loadUpstreamDetail(upRoute.id || "")}
          />
        </div>
      );
    }
    if (!currentUpstream) {
      return (
        <div className="empty upstream-detail-page">
          <div className="ec">
            <Icon name="inbox" size={26} />
          </div>
          <h4>{t("state.noSystem")}</h4>
        </div>
      );
    }
    return (
      <UpstreamDetail
        system={currentUpstream}
        dbTypeOptions={upstreamDbTypes}
        deptOptions={upstreamDeptOptions}
        onBack={upGoList}
        onBackToList={upGoList}
        onEdit={
          canEdit
            ? () =>
                requireLogin(
                  () => upGoEdit(currentUpstream.id),
                  "upstream:write",
                )
            : undefined
        }
      />
    );
  }
  if (upRoute.page === "new") {
    return (
      <UpstreamEditor
        mode="new"
        dbTypeOptions={editorDbTypeOptions}
        deptOptions={editorDeptOptions}
        statusOptions={normalizedStatusOptions}
        onSave={handleSaveUpstream}
        onCancel={upBack}
        onBackToList={upGoList}
        saveError={upstreamSaveError}
        saveFieldErrors={upstreamSaveFieldErrors}
        onClearSaveError={clearUpstreamSaveError}
      />
    );
  }
  if (upRoute.page === "edit") {
    if (upstreamDetailLoading && !currentUpstreamEdit) {
      return (
        <div className="upstream-editor-page upstream-state-page">
          <LoadingState
            title={t("state.editLoading")}
            desc={t("state.editHint")}
          />
        </div>
      );
    }
    if (upstreamError && !currentUpstreamEdit) {
      return (
        <div className="upstream-editor-page upstream-state-page">
          <ErrorState
            title={t("state.editFailed")}
            desc={upstreamError}
            onRetry={() => loadUpstreamDetail(upRoute.id || "")}
          />
        </div>
      );
    }
    if (!currentUpstreamEdit) {
      return (
        <div className="empty upstream-editor-page">
          <div className="ec">
            <Icon name="inbox" size={26} />
          </div>
          <h4>{t("state.noSystem")}</h4>
        </div>
      );
    }
    return (
      <UpstreamEditor
        key={currentUpstreamEdit.id}
        mode="edit"
        initial={currentUpstreamEdit}
        dbTypeOptions={editorDbTypeOptions}
        deptOptions={editorDeptOptions}
        statusOptions={normalizedStatusOptions}
        onSave={handleSaveUpstream}
        onCancel={() => upGoDetail(currentUpstreamEdit.id)}
        onBackToList={upGoList}
        onBackToDetail={() => upGoDetail(currentUpstreamEdit.id)}
        onDelete={() => handleDeleteUpstream(currentUpstreamEdit.id)}
        saveError={upstreamSaveError}
        saveFieldErrors={upstreamSaveFieldErrors}
        onClearSaveError={clearUpstreamSaveError}
      />
    );
  }
  return (
    <div className="empty upstream-state-page">
      <div className="ec">
        <Icon name="inbox" size={26} />
      </div>
      <h4>{t("state.noPage")}</h4>
    </div>
  );
}
