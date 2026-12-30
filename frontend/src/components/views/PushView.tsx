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

import { DEFAULT_PUSH_FILTER } from "../../config/defaults.ts";
import { Trans, useTranslation } from "react-i18next";
import { BusinessOptionParseError, getPushBusinessOptions } from "../../api/businessOptions.ts";
import { pushErrorMessage, type UsePushModuleResult } from "../../hooks/usePushModule.ts";
import { useBusinessOptionCatalog } from "../../hooks/useBusinessOptionCatalog.ts";
import type { PushRoute } from "../../routing/types.ts";
import type { OptionInputItem } from "../../utils/optionUtils.ts";
import type { ViewMode } from "../common/ViewModeSwitcher.tsx";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  ViewModeSwitcher,
} from "../common/index.ts";
import { JobEditor } from "../push/JobEditor.tsx";
import { PushJobDetail } from "../push/PushJobDetail.tsx";
import { PushJobList } from "../push/PushJobList.tsx";
import { PushSystemList } from "../push/PushSystemList.tsx";
import { SystemEditor } from "../push/SystemEditor.tsx";
import { Icon } from "../ui.tsx";
import { Button, Select, TablePagination } from "../../ui/index.ts";

async function loadPushOptions() {
  try {
    return { ok: true, catalog: await getPushBusinessOptions() } as const;
  } catch (cause) {
    return { ok: false, cause } as const;
  }
}

type RequireLogin = (action?: () => void, permission?: string) => boolean;

export interface PushViewProps {
  push: UsePushModuleResult;
  query: string;
  statusOptions: readonly OptionInputItem[];
  requireLogin: RequireLogin;
  canEdit: boolean;
  pushRoute: PushRoute;
}

export function PushView({
  push,
  query,
  statusOptions,
  requireLogin,
  canEdit,
  pushRoute,
}: PushViewProps) {
  const { t } = useTranslation("push");
  const {
    pushFilter,
    setPushFilter,
    pushProtocolOptions,
    pushPage,
    pushPageSize,
    pushTotal,
    pushSort,
    setPushPage,
    setPushPageSize,
    setPushSort,
    pushLoaded,
    pushDetailLoading,
    jobPagination,
    pushAuthOptions,
    pushDelimiterOptions,
    pushEncodingOptions,
    pushFreqTypeOptions,
    pushLoading,
    pushError,
    loadPushData,
    pushView,
    setPushView,
    pushGoList,
    pushGoSystem,
    pushGoJob,
    pushGoSystemEdit,
    pushGoJobEdit,
    pushOpenSystem,
    handleSavePushSystem,
    handleDeletePushSystem,
    handleSavePushJob,
    handleDeletePushJob,
    filteredPushSystems,
    currentSystem,
    currentJob,
    pushAdminDetail,
    pushAdminDetailLoading,
    pushDepts,
  } = push;
  const needsBusinessOptions = ["sysNew", "sysEdit", "jobNew", "jobEdit"].includes(pushRoute.page);
  const optionLoad = useBusinessOptionCatalog(
    needsBusinessOptions,
    loadPushOptions,
    pushRoute.page,
    "",
  );
  const result = optionLoad.catalog;
  const configuredOptions = result?.ok ? result.catalog : null;
  const editorCategories = configuredOptions?.categories;
  const editorDepts = editorCategories?.["UPSTREAM_DEPT"] ?? pushDepts;
  const editorProtocols = editorCategories?.["PUSH_PROTOCOL"] ?? pushProtocolOptions;
  const editorAuthTypes = editorCategories?.["PUSH_AUTH_TYPE"] ?? pushAuthOptions;
  const editorDelimiters = editorCategories?.["PUSH_DELIMITER"] ?? pushDelimiterOptions;
  const editorEncodings = editorCategories?.["FILE_ENCODING"] ?? pushEncodingOptions;
  const editorFrequencies = editorCategories?.["FREQ_TYPE"] ?? pushFreqTypeOptions;
  const requiredOptionCategories = pushRoute.page === "sysNew"
    ? ["PUSH_PROTOCOL", "PUSH_AUTH_TYPE"]
    : pushRoute.page === "jobNew"
      ? ["PUSH_DELIMITER", "FILE_ENCODING", "FREQ_TYPE"]
      : [];
  const emptyRequiredCategories = configuredOptions
    ? requiredOptionCategories.filter((code) => configuredOptions.categories[code]?.length === 0)
    : [];
  const optionConfigMessage = emptyRequiredCategories.map((code) => (
    configuredOptions?.missingCategories.includes(code) ? t("view.missingCategory", { code }) : t("view.emptyCategory", { code })
  )).join(t("view.separator"));

  if (needsBusinessOptions && (optionLoad.loading || !result)) {
    return <LoadingState title={t("view.loadOptions")} desc={t("view.loadOptionsHint")} />;
  }
  if (needsBusinessOptions && result && !result.ok) {
    return (
      <ErrorState
        title={t("view.optionsFailed")}
        desc={result.cause instanceof BusinessOptionParseError
          ? t(result.cause.key, { ns: "common", code: result.cause.categoryCode })
          : pushErrorMessage(result.cause, "error.options", t)}
        onRetry={() => { void optionLoad.reload(); }}
      />
    );
  }
  if (requiredOptionCategories.length && emptyRequiredCategories.length) {
    return (
      <ErrorState
        title={t("view.optionsMissing")}
        desc={t("view.optionsHint", { reason: optionConfigMessage })}
        onRetry={() => { void optionLoad.reload(); }}
      />
    );
  }

  if ((pushLoading && !pushLoaded && ["systems", "sysNew"].includes(pushRoute.page)) || pushDetailLoading) {
    return (
      <>
        <LoadingState
          title={t("view.loadSystems")}
          desc={t("view.loadSystemsHint")}
        />
        {pushRoute.page === "systems" ? (
          <TablePagination
            ariaLabel={t("view.pagination")}
            page={pushPage}
            pageSize={pushPageSize}
            total={pushTotal}
            loading
            onPageChange={setPushPage}
            onPageSizeChange={setPushPageSize}
          />
        ) : null}
      </>
    );
  }
  if (pushError) {
    return (
      <>
        <ErrorState
          title={t("view.loadFailed")}
          desc={pushError}
          onRetry={() => { void loadPushData(); }}
        />
        {pushRoute.page === "systems" ? (
          <TablePagination
            ariaLabel={t("view.pagination")}
            page={pushPage}
            pageSize={pushPageSize}
            total={pushTotal}
            disabled
            onPageChange={setPushPage}
            onPageSizeChange={setPushPageSize}
          />
        ) : null}
      </>
    );
  }
  if (
    !canEdit &&
    ["sysNew", "sysEdit", "jobNew", "jobEdit"].includes(pushRoute.page)
  ) {
    return (
      <EmptyState
        title={t("view.permission")}
        desc={t("view.permissionHint")}
      />
    );
  }
  if (pushRoute.page === "systems") {
    const departments = pushDepts.map(({ name, value }) => ({ label: name, value }));
    if (pushFilter.dept && !departments.some(item => item.value === pushFilter.dept)) {
      departments.push({ value: pushFilter.dept, label: pushFilter.dept });
    }
    return (
      <div className="push-directory" aria-busy={pushLoading}>
        <div className="page-head">
          <div>
            <div className="page-title">
              <Icon name="upload" size={21} color="var(--ink-2)" />
              {t("system.title")}
            </div>
            <div className="page-sub">
              <Trans t={t} i18nKey="system.total" count={pushTotal} components={{ strong: <b /> }} />
            </div>
          </div>
          <div className="head-actions">
            {Object.values(pushFilter).some(Boolean) ? (
              <Button type="button" variant="tertiary" size="sm" onClick={() => setPushFilter(DEFAULT_PUSH_FILTER)}>
                {t("system.reset")}
              </Button>
            ) : null}
            {departments.length ? (
              <Select<string>
                aria-label={t("system.dept")}
                className="push-department"
                size="sm"
                value={pushFilter.dept || ""}
                onValueChange={(value) => setPushFilter(previous => ({ ...previous, dept: value || null }))}
                items={[{ label: t("system.allDepartments"), value: "" }, ...departments]}
              />
            ) : null}
            <Select<string>
              aria-label={t("sort.label")}
              className="table-list-sort"
              size="sm"
              value={pushSort}
              onValueChange={(value) => setPushSort(value || "importanceLevel:asc")}
              items={[
                { label: t("sort.importance"), value: "importanceLevel:asc" },
                { label: t("sort.name"), value: "name:asc" },
                { label: t("sort.idAsc"), value: "id:asc" },
                { label: t("sort.idDesc"), value: "id:desc" },
              ]}
            />
            <ViewModeSwitcher
              value={pushView as ViewMode}
              onChange={setPushView}
              modes={["card", "list"] as const}
            />
            {canEdit ? (
              <Button
                className="btn primary"
                variant="primary"
                type="button"
                onClick={() =>
                  requireLogin(() => pushGoSystemEdit(null), "push:write")
                }
              >
                <Icon name="plus" size={15} />
                {t("system.create")}
              </Button>
            ) : null}
          </div>
        </div>
        <PushSystemList
          systems={filteredPushSystems}
          query={query}
          view={pushView}
          onOpen={pushOpenSystem}
        />
        <TablePagination
          ariaLabel={t("view.pagination")}
          page={pushPage}
          pageSize={pushPageSize}
          total={pushTotal}
          loading={pushLoading}
          onPageChange={setPushPage}
          onPageSizeChange={(nextPageSize) => {
            setPushPage(1);
            setPushPageSize(nextPageSize);
          }}
        />
      </div>
    );
  }
  if (pushRoute.page === "jobs" && currentSystem) {
    return (
      <PushJobList
        {...jobPagination}
        system={currentSystem}
        onBack={pushGoList}
        onOpen={(jobId) => pushGoJob(currentSystem.id, jobId)}
        onEditSystem={
          canEdit
            ? () =>
                requireLogin(
                  () => pushGoSystemEdit(currentSystem.id),
                  "push:write",
                )
            : undefined
        }
        onNewJob={
          canEdit
            ? () =>
                requireLogin(
                  () => pushGoJobEdit(currentSystem.id, null),
                  "push:write",
                )
            : undefined
        }
        onEditJob={
          canEdit
            ? (jobId) =>
                requireLogin(
                  () => pushGoJobEdit(currentSystem.id, jobId),
                  "push:write",
                )
            : undefined
        }
        canEdit={canEdit}
      />
    );
  }
  if (pushRoute.page === "fields" && currentSystem && currentJob) {
    if (canEdit && pushAdminDetailLoading) {
      return (
        <LoadingState
          title={t("view.loadJob")}
          desc={t("view.loadJobHint")}
        />
      );
    }
    const detailSystem = canEdit ? pushAdminDetail : null;
    const detailJob =
      detailSystem?.jobs?.find((job) => job.id === currentJob.id) || null;
    return (
      <PushJobDetail
        system={detailSystem || currentSystem}
        job={detailJob || currentJob}
        showDetails={Boolean(detailJob) || Array.isArray(currentJob.fields)}
        onBackSystems={pushGoList}
        onBackJobs={() => pushGoSystem(currentSystem.id)}
        onEdit={
          canEdit
            ? () =>
                requireLogin(
                  () => pushGoJobEdit(currentSystem.id, currentJob.id),
                  "push:write",
                )
            : undefined
        }
      />
    );
  }
  if (pushRoute.page === "sysNew") {
    return (
      <SystemEditor
        mode="new"
        depts={editorDepts}
        protocolOptions={editorProtocols}
        authOptions={editorAuthTypes}
        statusOptions={statusOptions}
        onSave={handleSavePushSystem}
        onCancel={pushGoList}
        onBackToList={pushGoList}
      />
    );
  }
  if (pushRoute.page === "sysEdit" && currentSystem) {
    if (pushAdminDetailLoading)
      return (
        <LoadingState title={t("view.systemEditor")} desc={t("view.adminHint")} />
      );
    if (!pushAdminDetail)
      return (
        <ErrorState
          title={t("view.noSystemEditor")}
          desc={pushError || t("view.noAdmin")}
          onRetry={loadPushData}
        />
      );
    return (
      <SystemEditor
        mode="edit"
        initial={pushAdminDetail}
        depts={editorDepts}
        protocolOptions={editorProtocols}
        authOptions={editorAuthTypes}
        statusOptions={statusOptions}
        onSave={handleSavePushSystem}
        onCancel={() => pushGoSystem(currentSystem.id)}
        onBackToList={pushGoList}
        onBackToDetail={() => pushGoSystem(currentSystem.id)}
        onDelete={handleDeletePushSystem}
      />
    );
  }
  if (pushRoute.page === "jobNew" && currentSystem) {
    return (
      <JobEditor
        mode="new"
        system={currentSystem}
        delimiterOptions={editorDelimiters}
        encodingOptions={editorEncodings}
        freqTypeOptions={editorFrequencies}
        onSave={handleSavePushJob}
        onCancel={() => pushGoSystem(currentSystem.id)}
        onBackToList={pushGoList}
        onBackToSystem={() => pushGoSystem(currentSystem.id)}
      />
    );
  }
  if (pushRoute.page === "jobEdit" && currentSystem && currentJob) {
    if (pushAdminDetailLoading)
      return (
        <LoadingState title={t("view.jobEditor")} desc={t("view.adminHint")} />
      );
    if (!pushAdminDetail)
      return (
        <ErrorState
          title={t("view.noJobEditor")}
          desc={pushError || t("view.noAdmin")}
          onRetry={loadPushData}
        />
      );
    const adminJob = pushAdminDetail.jobs.find(
      (job) => job.id === currentJob.id,
    );
    if (!adminJob)
      return (
        <ErrorState
          title={t("view.noJobEditor")}
          desc={pushError || t("view.noAdmin")}
          onRetry={loadPushData}
        />
      );
    return (
      <JobEditor
        mode="edit"
        system={pushAdminDetail}
        initial={adminJob}
        delimiterOptions={editorDelimiters}
        encodingOptions={editorEncodings}
        freqTypeOptions={editorFrequencies}
        onSave={handleSavePushJob}
        onCancel={() => pushGoJob(currentSystem.id, currentJob.id)}
        onBackToList={pushGoList}
        onBackToSystem={() => pushGoSystem(currentSystem.id)}
        onBackToJob={() => pushGoJob(currentSystem.id, currentJob.id)}
        onDelete={handleDeletePushJob}
      />
    );
  }
  return <EmptyState title={t("view.notFound")} />;
}
