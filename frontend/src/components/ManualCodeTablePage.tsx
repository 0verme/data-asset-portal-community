import "./standardsWorkspace.css";
import { Table, Link, Clock, SealCheck, CheckCircle, MinusCircle, SquaresFour } from "@phosphor-icons/react";
import { useTranslation } from "react-i18next";
import { useLayoutEffect, useMemo, useRef, useState } from "react";

import { API_MODE } from "../config/apiMode.ts";
import { manualCodeTableOptions } from "../utils/manualCodeTableOptions.ts";
import { ReferenceCandidates } from "./ReferenceCandidates.tsx";
import { GovernanceDetail, GovernanceForm } from "./ManualGovernance.tsx";
import type { UseManualCodeTableModuleResult } from "../hooks/useManualCodeTableModule.ts";
import { formatDateTime } from "../utils/date.ts";
import { localizeManualFormErrors, manualCodeTableErrorMessage } from "../utils/manualCodeTableErrors.ts";
import {
  DangerZone,
  EmptyState,
  ErrorState,
  FormModal,
  FormSection,
  LoadingState,
  PageHeader,
  RowActions,
  StatusBadge,
  WideTableScroll,
} from "./common/index.ts";
import { Highlight, Icon } from "./ui.tsx";
import { Button, ConfirmDialog, IconButton, Input, Select, TablePagination, Textarea } from "../ui/index.ts";
import { FormErrorSummary, FormField } from "../ui/FormErrors.tsx";
import { focusFirstFormError } from "../ui/formErrors.ts";

const MANUAL_CODE_TABLE_FORM_ID = "manual-code-table-form";
interface CodeTableFormProps {
  module: UseManualCodeTableModuleResult;
}

function CodeTableForm({ module }: CodeTableFormProps) {
  const { t } = useTranslation("dictionary");
  const { styles } = manualCodeTableOptions(t);
  const fieldLabels: Readonly<Record<string, string>> = {
    tableCode: t("manualCodeTable.fields.tableCode"),
    tableName: t("manualCodeTable.fields.tableName"),
    style: t("manualCodeTable.fields.style"),
    owner: t("manualCodeTable.fields.owner"),
    status: t("shared.status", { ns: "common" }),
    remark: t("manualCodeTable.fields.remark"),
  };
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const { form, setForm, formErrors, formModal, errorFocusRevision, clearFieldError } = module;
  const fieldErrors = useMemo(() => localizeManualFormErrors(formErrors, t), [formErrors, t]);
  const formRef = useRef<HTMLDivElement>(null);
  const previousFocusRevision = useRef(errorFocusRevision);
  useLayoutEffect(() => {
    if (previousFocusRevision.current === errorFocusRevision) return;
    previousFocusRevision.current = errorFocusRevision;
    focusFirstFormError(formRef.current, fieldErrors, "auto");
  }, [errorFocusRevision, fieldErrors]);

  return (
    <div id={MANUAL_CODE_TABLE_FORM_ID} ref={formRef}>
      <FormErrorSummary
        formId={MANUAL_CODE_TABLE_FORM_ID}
        errors={fieldErrors}
        getFieldLabel={(field) => fieldLabels[field] || t("manualCodeTable.fields.form")}
      />
      <FormSection title={t("manualCodeTable.form.info")}>
        <div className="form-grid">
          <FormField className="fl" formId={MANUAL_CODE_TABLE_FORM_ID} name="tableCode" label={t("manualCodeTable.fields.tableCode")} error={fieldErrors["tableCode"]}>
            <Input aria-label={t("manualCodeTable.fields.tableCode")} className={`inp mono${fieldErrors["tableCode"] ? " invalid" : ""}`} value={form.tableCode} onChange={(event) => {
              clearFieldError("tableCode");
              setForm((current) => ({ ...current, tableCode: event.target.value.toUpperCase() }));
            }} placeholder={t("manualCodeTable.form.codeHint")} maxLength={64} />
          </FormField>
          <FormField className="fl" formId={MANUAL_CODE_TABLE_FORM_ID} name="tableName" label={t("manualCodeTable.fields.tableName")} error={fieldErrors["tableName"]}>
            <Input aria-label={t("manualCodeTable.fields.tableName")} className={`inp${fieldErrors["tableName"] ? " invalid" : ""}`} value={form.tableName} onChange={(event) => {
              clearFieldError("tableName");
              setForm((current) => ({ ...current, tableName: event.target.value }));
            }} placeholder={t("manualCodeTable.form.nameHint")} maxLength={128} />
          </FormField>
          <FormField className="fl" formId={MANUAL_CODE_TABLE_FORM_ID} name="style" label={t("manualCodeTable.fields.style")} error={fieldErrors["style"]}>
            <Select<string> aria-label={t("manualCodeTable.fields.style")} placeholder={t("manualCodeTable.form.chooseStyle")} className={`inp${fieldErrors["style"] ? " invalid" : ""}`} items={[{ label: t("manualCodeTable.form.chooseStyle"), value: "" }, ...styles]} value={form.style || null} onValueChange={(value) => {
              clearFieldError("style");
              setForm((current) => ({ ...current, style: value || "" }));
            }} />
          </FormField>
          <FormField className="fl" formId={MANUAL_CODE_TABLE_FORM_ID} name="owner" label={t("manualCodeTable.fields.owner")} error={fieldErrors["owner"]}>
            <Input aria-label={t("manualCodeTable.fields.owner")} className={`inp${fieldErrors["owner"] ? " invalid" : ""}`} value={form.owner} onChange={(event) => {
              clearFieldError("owner");
              setForm((current) => ({ ...current, owner: event.target.value }));
            }} placeholder={t("manualCodeTable.form.ownerHint")} maxLength={64} />
          </FormField>
          <FormField className="fl full" formId={MANUAL_CODE_TABLE_FORM_ID} name="status" label={t("shared.status", { ns: "common" })} error={fieldErrors["status"]}>
            <Select<string> aria-label={t("shared.status", { ns: "common" })} className={`inp${fieldErrors["status"] ? " invalid" : ""}`} items={[{ label: t("shared.enabled", { ns: "common" }), value: "enabled" }, { label: t("shared.disabled", { ns: "common" }), value: "disabled" }]} value={form.status || null} onValueChange={(value) => {
              clearFieldError("status");
              setForm((current) => ({ ...current, status: value || current.status }));
            }} />
          </FormField>
          <FormField className="fl full" formId={MANUAL_CODE_TABLE_FORM_ID} name="remark" label={t("manualCodeTable.fields.remark")} error={fieldErrors["remark"]}>
            <Textarea aria-label={t("manualCodeTable.fields.remark")} className={`ta${fieldErrors["remark"] ? " invalid" : ""}`} value={form.remark} onChange={(event) => {
              clearFieldError("remark");
              setForm((current) => ({ ...current, remark: event.target.value }));
            }} placeholder={t("manualCodeTable.form.remarkHint")} maxLength={1000} />
          </FormField>
        </div>
      </FormSection>
      {formModal.mode === "edit" && formModal.initial ? (
        <DangerZone
          description={t("manualCodeTable.form.deleteHint")}
          actions={[{
            key: "delete-code-table", label: t("manualCodeTable.form.delete"), icon: "trash", danger: true,
            onClick: () => setConfirmingDelete(true),
          }]}
        />
      ) : null}
      {formModal.initial && <ConfirmDialog open={confirmingDelete} danger content={t("manualCodeTable.form.deleteImpact")}
        confirmKeyword={formModal.initial.tableCode} confirmKeywordLabel={t("manualCodeTable.form.deleteKeyword")}
        onCancel={() => setConfirmingDelete(false)} onConfirm={() => {
          setConfirmingDelete(false);
          if (formModal.initial) module.remove(formModal.initial);
        }} />}
    </div>
  );
}

interface CodeItemFormProps {
  module: UseManualCodeTableModuleResult;
}

function CodeItemForm({ module }: CodeItemFormProps) {
  const { t } = useTranslation("dictionary");
  const { codeItemForm: form, setCodeItemForm: setForm, codeItemFormErrors: formErrors,
    codeItemErrorFocusRevision, clearCodeItemFormError: clearFieldError } = module;
  const fieldErrors = useMemo(() => localizeManualFormErrors(formErrors, t), [formErrors, t]);
  const formRef = useRef<HTMLDivElement>(null);
  const previousFocusRevision = useRef(codeItemErrorFocusRevision);
  const formId = "manual-code-value-form";
  useLayoutEffect(() => {
    if (previousFocusRevision.current === codeItemErrorFocusRevision) return;
    previousFocusRevision.current = codeItemErrorFocusRevision;
    focusFirstFormError(formRef.current, fieldErrors, "auto");
  }, [codeItemErrorFocusRevision, fieldErrors]);

  return (
    <div id={formId} ref={formRef}>
      <FormSection title={t("manualCodeTable.entries.info")}>
        <FormErrorSummary formId={formId} errors={fieldErrors} getFieldLabel={(field) => ({ code: t("manualCodeTable.entries.code"), label: t("manualCodeTable.entries.name"), description: t("manualCodeTable.fields.remark"), status: t("shared.status", { ns: "common" }) }[field] || t("manualCodeTable.fields.form"))} />
        <div className="form-grid">
          <FormField className="fl" formId={formId} name="code" label={t("manualCodeTable.entries.code")} error={fieldErrors["code"]}>
            <Input aria-label={t("manualCodeTable.entries.code")} className={`inp mono${fieldErrors["code"] ? " invalid" : ""}`} value={form.code} maxLength={64} onChange={(event) => { clearFieldError("code"); setForm((current) => ({ ...current, code: event.target.value.toUpperCase() })); }} placeholder={t("manualCodeTable.entries.codeHint")} />
          </FormField>
          <FormField className="fl" formId={formId} name="label" label={t("manualCodeTable.entries.name")} error={fieldErrors["label"]}>
            <Input aria-label={t("manualCodeTable.entries.name")} className={`inp${fieldErrors["label"] ? " invalid" : ""}`} value={form.label} maxLength={128} onChange={(event) => { clearFieldError("label"); setForm((current) => ({ ...current, label: event.target.value })); }} placeholder={t("manualCodeTable.entries.nameHint")} />
          </FormField>
          <FormField className="fl full" formId={formId} name="description" label={t("manualCodeTable.fields.remark")} error={fieldErrors["description"]}>
            <Textarea aria-label={t("manualCodeTable.entries.description")} className={`ta${fieldErrors["description"] ? " invalid" : ""}`} value={form.description} maxLength={512} onChange={(event) => { clearFieldError("description"); setForm((current) => ({ ...current, description: event.target.value })); }} placeholder={t("manualCodeTable.entries.descriptionHint")} />
          </FormField>
          <FormField className="fl full" formId={formId} name="status" label={t("shared.status", { ns: "common" })} error={fieldErrors["status"]}>
            <Select<string> aria-label={t("manualCodeTable.entries.status")} className={`inp${fieldErrors["status"] ? " invalid" : ""}`} items={[{ label: t("shared.enabled", { ns: "common" }), value: "enabled" }, { label: t("shared.disabled", { ns: "common" }), value: "disabled" }]} value={form.status} onValueChange={(value) => { clearFieldError("status"); setForm((current) => ({ ...current, status: value || current.status })); }} />
          </FormField>
        </div>
      </FormSection>
      <div className="page-sub">{t("manualCodeTable.entries.saveHint")}</div>
    </div>
  );
}

interface CodeValueDetailModalProps {
  item: UseManualCodeTableModuleResult["codeItemDetail"];
  module: UseManualCodeTableModuleResult;
  canEdit: boolean;
}

function CodeValueDetailModal({ item, module, canEdit }: CodeValueDetailModalProps) {
  const { t } = useTranslation("dictionary");
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  if (!item) return null;
  return (
    <FormModal open title={t("manualCodeTable.entries.detail")} subtitle={item.code} icon="table" onClose={() => module.setCodeItemDetail(null)} onSubmit={() => module.openEditCodeItem(item)} submitText={t("shared.edit", { ns: "common" })} cancelText={t("action.close", { ns: "common" })} busy={false} showSubmit={canEdit}>
      <div className="indicator-detail-grid">
        <div className="indicator-detail-item"><div className="indicator-detail-label">{t("manualCodeTable.entries.code")}</div><div className="indicator-detail-value mono">{item.code}</div></div>
        <div className="indicator-detail-item"><div className="indicator-detail-label">{t("manualCodeTable.entries.name")}</div><div className="indicator-detail-value">{item.label}</div></div>
        <div className="indicator-detail-item"><div className="indicator-detail-label">{t("shared.status", { ns: "common" })}</div><div className="indicator-detail-value"><StatusBadge status={item.status} /></div></div>
        <div className="indicator-detail-item"><div className="indicator-detail-label">{t("manualCodeTable.fields.updated")}</div><div className="indicator-detail-value mono">{formatDateTime(item.updatedAt)}</div></div>
        <div className="indicator-detail-item full"><div className="indicator-detail-label">{t("manualCodeTable.fields.remark")}</div><div className="indicator-detail-value">{item.description || "-"}</div></div>
      </div>
      {!canEdit ? <div className="page-sub">{t("manualCodeTable.entries.readOnly")}</div> : null}
      {canEdit ? <DangerZone description={t("manualCodeTable.entries.deleteHint")} actions={[{
        key: "delete-code-value", label: t("manualCodeTable.entries.delete"), icon: "trash", danger: true,
        onClick: () => setConfirmingDelete(true),
      }]} /> : null}
      {canEdit && <ConfirmDialog open={confirmingDelete} danger content={t("manualCodeTable.entries.deleteImpact")}
        confirmKeyword={item.code} confirmKeywordLabel={t("manualCodeTable.entries.deleteKeyword")}
        onCancel={() => setConfirmingDelete(false)} onConfirm={() => { setConfirmingDelete(false); module.removeCodeItem(item); }} />}
    </FormModal>
  );
}

function CodeTableDetailPage({ module, canEdit, canGovern, canReadMappings, canReadLineage }: { canReadMappings: boolean; canReadLineage: boolean; module: UseManualCodeTableModuleResult; canEdit: boolean; canGovern: boolean }) {
  const { t } = useTranslation("dictionary");
  const { styleLabel } = manualCodeTableOptions(t);
  const item = module.detailItem;
  if (!item) return null;
  const canEditItems = canEdit && !canGovern && (!item.bindingState || item.bindingState === "LEGACY");
  const countsReady = !module.codeItemLoading && !module.codeItemError;
  const current = canGovern ? module.registrationDetail.data : null;
  const subtitle = current?.identity
    ? t("manualCodeTable.detail.registration", { name: current.identity.tableName, id: item.id })
    : current?.tableCode ?? item.tableCode;
  return (
    <div className="asset-page code-table-page">
      <PageHeader back={{ onClick: module.closeDetail, text: t("manualCodeTable.detail.back") }} title={current?.tableName ?? item.tableName} subtitle={subtitle} icon="table" />
      {canGovern ? <GovernanceDetail key={item.id} id={item.id} detail={module.registrationDetail} revision={module.registrationRevision} canEdit={canEdit} canReadMappings={canReadMappings} canReadLineage={canReadLineage}
        onChanged={() => { void module.afterRegistrationWrite(); }} /> : null}
      <details hidden={canGovern && !current} open={module.expandCodeItems} onToggle={event => {
        if (event.currentTarget.open) module.requestCodeItems();
      }}><summary>{t("manualCodeTable.detail.history")}</summary>
      <div className="indicator-detail-grid">
        <div className="indicator-detail-item"><div className="indicator-detail-label">{t("manualCodeTable.detail.code")}</div><div className="indicator-detail-value mono">{current?.tableCode ?? item.tableCode}</div></div>
        <div className="indicator-detail-item"><div className="indicator-detail-label">{t("manualCodeTable.detail.status")}</div><div className="indicator-detail-value"><StatusBadge status={current?.status ?? item.status} /></div></div>
        <div className="indicator-detail-item"><div className="indicator-detail-label">{t("manualCodeTable.detail.total")}</div><div className="indicator-detail-value">{countsReady ? module.codeItemGroupTotal : "—"}</div></div>
        <div className="indicator-detail-item"><div className="indicator-detail-label">{t("manualCodeTable.fields.style")}</div><div className="indicator-detail-value"><span className="tag tag-neutral">{styleLabel(item.style)}</span></div></div>
      </div>
      <div className="page-head">
        <div><div className="page-title">{t("manualCodeTable.entries.title")}</div>{countsReady ? <div className="page-sub">{t("manualCodeTable.entries.summary", { matched: module.codeItemTotal, total: module.codeItemGroupTotal })}</div> : null}</div>
        {canEditItems ? <div className="head-actions"><Button className="btn primary" variant="primary" type="button" onClick={module.openNewCodeItem}><Icon name="plus" size={15} />{t("manualCodeTable.entries.add")}</Button></div> : null}
      </div>
      <div className="tbl-wrap code-table-list">
        <div className="field-toolbar">
          <Input aria-label={t("manualCodeTable.entries.search")} className="inp" value={module.codeItemQuery} onChange={(event) => module.setCodeItemQuery(event.target.value)} placeholder={t("manualCodeTable.entries.searchHint")} />
          <Select<string> aria-label={t("manualCodeTable.entries.statusFilter")} className="inp" items={[{ label: t("shared.allStatus", { ns: "common" }), value: "" }, { label: t("shared.enabled", { ns: "common" }), value: "enabled" }, { label: t("shared.disabled", { ns: "common" }), value: "disabled" }]} value={module.codeItemStatus} onValueChange={(value) => module.setCodeItemStatus(value || "")} />
          {(module.codeItemQuery || module.codeItemStatus) && <Button type="button" variant="tertiary" size="sm"
            onClick={() => { module.setCodeItemQuery(""); module.setCodeItemStatus(""); }}>{t("workspace.clearEntries")}</Button>}
          {countsReady ? <div className="ft-info" aria-live="polite">{t("manualCodeTable.entries.matches", { total: module.codeItemTotal })}</div> : null}
        </div>
        {module.codeItemLoading ? <LoadingState title={t("manualCodeTable.entries.loading")} desc={t("manualCodeTable.entries.loadingHint")} /> : null}
        {!module.codeItemLoading && module.codeItemError ? <ErrorState title={t("manualCodeTable.entries.loadFailed")} desc={manualCodeTableErrorMessage(module.codeItemError.cause, "loadEntries", t)} onRetry={module.loadCodeItems} /> : null}
        {!module.codeItemLoading && !module.codeItemError && !module.codeItems.length ? (
          <EmptyState
            title={module.codeItemGroupTotal === 0 ? t("manualCodeTable.entries.empty") : t("manualCodeTable.entries.noMatches")}
            desc={module.codeItemGroupTotal === 0 ? t("manualCodeTable.entries.emptyHint") : t("manualCodeTable.entries.noMatchesHint")}
            actionText={canEditItems && module.codeItemGroupTotal === 0 ? t("manualCodeTable.entries.add") : ""}
            onAction={canEditItems && module.codeItemGroupTotal === 0 ? module.openNewCodeItem : undefined}
          />
        ) : null}
        {!module.codeItemLoading && !module.codeItemError && module.codeItems.length ? (
          <WideTableScroll ariaLabel={t("manualCodeTable.entries.list")} className="manual-code-wide-scroll">
            <table className="dt mobile-card-table manual-code-wide-table">
              <thead><tr><th>{t("manualCodeTable.entries.code")}</th><th>{t("manualCodeTable.entries.name")}</th><th>{t("manualCodeTable.fields.remark")}</th><th>{t("shared.status", { ns: "common" })}</th><th>{t("manualCodeTable.fields.actions")}</th></tr></thead>
              <tbody>{module.codeItems.map((codeItem) => (
                <tr key={codeItem.id}>
                  <td data-label={t("manualCodeTable.entries.code")} className="mono"><Highlight text={codeItem.code} q={module.codeItemQuery} /></td>
                  <td data-label={t("manualCodeTable.entries.name")}><Highlight text={codeItem.label} q={module.codeItemQuery} /></td>
                  <td data-label={t("manualCodeTable.fields.remark")}><Highlight text={codeItem.description || "-"} q={module.codeItemQuery} /></td>
                  <td data-label={t("shared.status", { ns: "common" })}><StatusBadge status={codeItem.status} /></td>
                  <td data-label="" className="mobile-card-actions"><RowActions
                    onView={() => { void module.openCodeItemDetail(codeItem); }}
                    onEdit={canEditItems ? () => module.openEditCodeItem(codeItem) : undefined}
                    toggle={canEditItems ? { enabled: codeItem.status === "enabled", label: codeItem.code, onToggle: () => module.changeCodeItemStatus(codeItem, codeItem.status === "enabled" ? "disabled" : "enabled") } : undefined}
                  /></td>
                </tr>
              ))}</tbody>
            </table>
          </WideTableScroll>
        ) : null}
        <TablePagination page={module.codeItemPage} pageSize={module.codeItemPageSize} total={module.codeItemError ? null : module.codeItemTotal} disabled={Boolean(module.codeItemError)} onPageChange={module.setCodeItemPage} onPageSizeChange={module.setCodeItemPageSize} loading={module.codeItemLoading} ariaLabel={t("manualCodeTable.entries.pagination")} />
      </div>
      </details>
      <CodeValueDetailModal item={module.codeItemDetail} module={module} canEdit={canEditItems} />
      <FormModal open={module.codeItemFormModal.open} title={module.codeItemFormModal.mode === "edit" ? t("manualCodeTable.entries.edit") : t("manualCodeTable.entries.new")} subtitle={item.tableCode} icon="table" onClose={module.closeCodeItemForm} onSubmit={module.submitCodeItem} submitText={module.codeItemFormModal.mode === "edit" ? t("shared.saveChanges", { ns: "common" }) : t("manualCodeTable.entries.create")} cancelText={t("action.cancel", { ns: "common" })} busy={module.codeItemFormModal.busy}>
        <CodeItemForm module={module} />
      </FormModal>
    </div>
  );
}

export interface ManualCodeTablePageProps {
  module: UseManualCodeTableModuleResult;
  query: string;
  canEdit: boolean;
  canExport: boolean;
  canReadAssets: boolean;
  canReadCandidates: boolean;
  canReadMappings: boolean;
  canReadLineage: boolean;
  canReadCandidateHistory: boolean;
}

export function ManualCodeTablePage({ module, query, canEdit, canExport, canReadAssets, canReadCandidates, canReadCandidateHistory, canReadMappings, canReadLineage }: ManualCodeTablePageProps) {
  const { t } = useTranslation("dictionary");
  const { styleLabel, kindLabelFor } = manualCodeTableOptions(t);
  const remote = API_MODE === "remote";
  const registrationContext = JSON.stringify([query, module.styleFilter, module.statusFilter]);
  const [candidateContext, setCandidateContext] = useState<string | null>(null);
  const canStayOnCandidates = remote && canReadCandidates && !module.formModal.open && !module.detailItem
    && candidateContext === registrationContext;
  if (candidateContext !== null && !canStayOnCandidates) setCandidateContext(null);
  const canGovern = API_MODE === "remote" && canReadAssets;
  const canCreate = canEdit && (!remote || canGovern);
  const codeLabel = canGovern ? t("manualCodeTable.list.physicalName") : t("manualCodeTable.fields.tableCode");
  const nameLabel = canGovern ? t("manualCodeTable.list.registeredName") : t("manualCodeTable.fields.tableName");
  const kindLabel = canGovern ? t("manualCodeTable.list.kind") : t("manualCodeTable.fields.style");
  if (canStayOnCandidates) {
    return <ReferenceCandidates canEdit={canEdit} canReadHistory={canReadCandidateHistory} back={() => setCandidateContext(null)} />;
  }
  if (module.detailItem) return <CodeTableDetailPage canReadMappings={canReadMappings} canReadLineage={canReadLineage} module={module} canGovern={canGovern} canEdit={canEdit} />;
  if (!module.formModal.open && module.loading) return <LoadingState title={t("manualCodeTable.list.loading")} desc={t("manualCodeTable.list.loadingHint")} />;
  if (!module.formModal.open && module.error) return <ErrorState title={t("manualCodeTable.list.loadFailed")} desc={manualCodeTableErrorMessage(module.error.cause, "loadTables", t)} onRetry={module.load} />;

  const symbols = canGovern ? [Link, Clock, SealCheck] : [Table, CheckCircle, MinusCircle, SquaresFour];
  const stats: Array<[string, number]> = canGovern ? [
    [t("manualCodeTable.stats.bound"), module.stats.bound ?? 0], [t("manualCodeTable.stats.legacy"), module.stats.legacy ?? 0], [t("manualCodeTable.stats.standards"), module.stats.standards ?? 0],
  ] : [
    [t("manualCodeTable.stats.total"), module.stats.total],
    [t("shared.enabled", { ns: "common" }), module.stats.enabled],
    [t("shared.disabled", { ns: "common" }), module.stats.disabled],
    [t("manualCodeTable.stats.styles"), module.stats.styleCount],
  ];
  const activeStyleLabel = canGovern ? kindLabelFor(module.styleFilter) : styleLabel(module.styleFilter);
  const activeStatusLabel = module.statusFilter === "enabled" ? t("shared.enabled", { ns: "common" }) : module.statusFilter === "disabled" ? t("shared.disabled", { ns: "common" }) : "";

  return (
    <div className="asset-page code-table-page">
      <div className="page-head">
        <div>
          <div className="page-title"><span className="pt-code">{t("manualCodeTable.list.badge")}</span>{t("manualCodeTable.list.title")}</div>
          <div className="page-sub">{t("manualCodeTable.list.description")}</div>
        </div>
        <div className="head-actions">
          {remote && canReadCandidates ? <Button className="btn" variant="secondary"
            type="button" onClick={() => setCandidateContext(registrationContext)}>{t("manualCodeTable.candidates.title")}</Button> : null}
          {canExport ? <Button className="btn" variant="secondary" type="button" onClick={module.exportCsv}><Icon name="download" size={15} />{t("manualCodeTable.list.export")}</Button> : null}
          {canCreate ? <Button className="btn primary" variant="primary" type="button" onClick={module.openNew}><Icon name="plus" size={15} />{canGovern ? t("manualCodeTable.list.register") : t("manualCodeTable.list.new")}</Button> : null}
        </div>
      </div>

      {canGovern && module.formModal.open && module.formModal.mode === "new" ? <GovernanceForm action="register" onClose={module.closeForm} onSaved={() => {module.closeForm(); void module.afterRegistrationWrite();}} /> : null}
      <div className="stat-row std-code-stats">{stats.map(([label, value], index) => {
        const Symbol = symbols[index];
        return <div className="stat-card" key={label}>
          {Symbol && <Symbol className="std-symbol" size={19} aria-hidden />}
          <div className="sv">{value}</div><div className="sl">{label}</div>
        </div>;
      })}</div>

      <div className="tbl-wrap code-table-list">
        <div className="field-toolbar">
          {activeStyleLabel || activeStatusLabel ? (
            <div className="code-table-active-filters" aria-live="polite">
              {activeStyleLabel ? (
                <span className="chip-active">
                  {t(canGovern ? "manualCodeTable.list.categoryFilter" : "manualCodeTable.list.styleFilter", { label: activeStyleLabel })}
                  <IconButton
                    type="button"
                    className="code-table-filter-clear"
                    size="sm"
                    variant="tertiary"
                    aria-label={t("manualCodeTable.list.clearStyle", { label: activeStyleLabel })}
                    icon={<Icon name="close" size={12} />}
                    onClick={() => module.setStyleFilter("")}
                  />
                </span>
              ) : null}
              {activeStatusLabel ? (
                <span className="chip-active">
                  {t("manualCodeTable.list.statusFilter", { label: activeStatusLabel })}
                  <IconButton
                    type="button"
                    className="code-table-filter-clear"
                    size="sm"
                    variant="tertiary"
                    aria-label={t("manualCodeTable.list.clearStatus", { label: activeStatusLabel })}
                    icon={<Icon name="close" size={12} />}
                    onClick={() => module.setStatusFilter("")}
                  />
                </span>
              ) : null}
              {activeStyleLabel && activeStatusLabel && <Button type="button" variant="tertiary" size="sm"
                onClick={() => { module.setStyleFilter(""); module.setStatusFilter(""); }}>{t("workspace.clearTables")}</Button>}
            </div>
          ) : null}
          <div className="ft-info">{query ? t("manualCodeTable.list.queryMatches", { query, total: module.total }) : t("manualCodeTable.list.matches", { total: module.total })}</div>
        </div>
        {!module.filteredItems.length ? (
          <EmptyState title={t("manualCodeTable.list.noMatches")} desc={t("manualCodeTable.list.noMatchesHint")} actionText={canCreate ? (canGovern ? t("manualCodeTable.list.register") : t("manualCodeTable.list.new")) : ""} onAction={canCreate ? module.openNew : undefined} />
        ) : (
          <WideTableScroll ariaLabel={t("manualCodeTable.list.table")} className="manual-code-wide-scroll">
            <table className={canGovern ? "dt mobile-card-table governance-table" : "dt mobile-card-table manual-code-wide-table"}>
            <thead><tr><th>{codeLabel}</th><th>{nameLabel}</th>{canGovern && <th>{t("manualCodeTable.list.binding")}</th>}<th>{kindLabel}</th><th>{t("manualCodeTable.fields.owner")}</th><th>{t("shared.status", { ns: "common" })}</th>{!canGovern && <th>{t("manualCodeTable.fields.updated")}</th>}{!canGovern && <th>{t("manualCodeTable.fields.remark")}</th>}<th>{t("manualCodeTable.fields.actions")}</th></tr></thead>
            <tbody>{module.filteredItems.map((item) => {
              const gov = canGovern ? item.governance : undefined;
              return (
              <tr key={item.id}>
                <td data-label={codeLabel} className="mono"><Highlight text={gov?.identity?.tableName || item.tableCode} q={query} /></td>
                <td data-label={nameLabel}>
                  <Button type="button" size="sm" variant="tertiary" className="std-table-name" onClick={() => module.openDetail(item)}>
                    <Highlight text={item.tableName} q={query} />
                  </Button>
                </td>
                {canGovern && <td data-label={t("manualCodeTable.list.binding")}><span className="tag tag-neutral">{gov?.bindingState === "UNAVAILABLE" ? t("manualCodeTable.binding.unavailable") : item.bindingState === "BOUND" ? t("manualCodeTable.binding.bound") : item.bindingState === "UNBOUND" ? t("manualCodeTable.binding.unbound") : t("manualCodeTable.binding.legacy")}</span></td>}
                <td data-label={kindLabel}><span className="tag tag-neutral">{gov?.governanceKind ? kindLabelFor(gov.governanceKind) : styleLabel(item.style)}</span></td>
                <td data-label={t("manualCodeTable.fields.owner")}><Highlight text={gov?.maintainer || item.owner || "-"} q={query} /></td>
                <td data-label={t("shared.status", { ns: "common" })}><StatusBadge status={item.status} /></td>
                {!canGovern && <td data-label={t("manualCodeTable.fields.updated")} className="mono">{formatDateTime(item.updatedAt)}</td>}
                {!canGovern && <td data-label={t("manualCodeTable.fields.remark")}><span className="system-line-clamp"><Highlight text={item.remark || "-"} q={query} /></span></td>}
                <td data-label="" className="mobile-card-actions">
                  <RowActions
                    onView={() => module.openDetail(item)}
                    onEdit={canEdit && (!item.bindingState || item.bindingState === "LEGACY") ? () => module.openEdit(item) : undefined}
                    toggle={canEdit && (!item.bindingState || item.bindingState === "LEGACY") ? { enabled: item.status === "enabled", label: item.tableName, onToggle: () => module.changeStatus(item, item.status === "enabled" ? "disabled" : "enabled") } : undefined}
                  />
                </td>
              </tr>
            );})}</tbody>
            </table>
          </WideTableScroll>
        )}
        <TablePagination
          page={module.page}
          pageSize={module.pageSize}
          total={module.total}
          onPageChange={module.setPage}
          onPageSizeChange={module.setPageSize}
          loading={module.loading}
          ariaLabel={t("manualCodeTable.list.pagination")}
        />
      </div>

      <FormModal open={module.formModal.open && (!remote || module.formModal.mode === "edit")} title={module.formModal.mode === "edit" ? t("manualCodeTable.form.edit") : t("manualCodeTable.list.new")} subtitle={module.formModal.mode === "edit" ? t("manualCodeTable.form.editing", { code: module.formModal.initial?.tableCode }) : t("manualCodeTable.form.subtitle")} icon="table" onClose={module.closeForm} onSubmit={module.submit} submitText={module.formModal.mode === "edit" ? t("shared.saveChanges", { ns: "common" }) : t("manualCodeTable.form.create")} busy={module.formModal.busy}>
        <CodeTableForm module={module} />
      </FormModal>
    </div>
  );
}
