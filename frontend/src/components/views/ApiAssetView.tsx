import { AssetPin } from "../app/SessionLibrary.tsx";
import type { TFunction } from "i18next";
import { Trans, useTranslation } from "react-i18next";
import React from "react";

import type {
  ApiAssetParam,
  ApiAssetRelation,
  ApiAssetResponseField,
  MockApiAsset,
} from "../../data/apiAssets.ts";
import { useApiSystemPage, type ApiSystemChoices } from "../../hooks/useApiSystemPage.ts";
import { ApiSystemPager } from "../common/ApiSystemPager.tsx";
import type { ApiAssetRoute } from "../../routing/types.ts";
import type { ViewMode } from "../common/ViewModeSwitcher.tsx";
import type {
  IndicatorReference,
  TableReference,
} from "../common/AssetReferenceSelector.tsx";
import type { UseApiAssetModuleResult } from "../../hooks/useApiAssetModule.ts";
import {
  localizedApiAssetFieldLabel,
  apiAssetFormIssues,
  displayApiAssetIssues,
  type ApiAssetFieldIssues,
  type ApiAssetFieldErrors,
} from "../../api/apiAssetValidation.ts";
import {
  ActionErrorBanner,
  AssetReferenceSelector,
  AssetReferenceSummary,
  BinaryStatusToggle,
  CardGridView,
  EmptyState,
  ErrorState,
  GroupView,
  LoadingState,
  PageHeader,
  RowActions,
  StatusBadge,
  ViewModeSwitcher,
  WideTableScroll,
} from "../common/index.ts";
import { Button, Checkbox, Input, Select, TablePagination, Textarea } from "../../ui/index.ts";
import { RemoteDiagnosticError } from "../../api/http.ts";
import { remoteDiagnosticMessage } from "../../utils/remoteDiagnosticMessage.ts";
import { getErrorMessage } from "../../utils/ui.ts";

function referenceErrorMessage(error: unknown, t: TFunction<"apiAsset">): string {
  if (error instanceof RemoteDiagnosticError) {
    const fallback = remoteDiagnosticMessage(error, t);
    return "payload" in error ? getErrorMessage({ payload: error.payload }, fallback) : fallback;
  }
  if (!(error instanceof Error) || !error.message) return t("shared.referenceError", { ns: "common" });
  if ("status" in error || "payload" in error) return error.message;
  if (error instanceof TypeError && /^(failed to fetch|fetch failed|networkerror when attempting to fetch resource\.|network error|load failed)$/i.test(error.message)) {
    return t("failure.connection");
  }
  switch (error.message) {
    case "数据资产列表接口返回格式无效：预期数组或 items 数组": return t("error.invalidAssets", { ns: "indicator" });
    case "指标集合接口返回格式无效：预期数组或 items 数组": return t("error.invalidIndicators", { ns: "indicator" });
    case "Invalid indicator item": return t("error.invalidItem", { ns: "indicator" });
    default: return error.message;
  }
}

interface NormalizedRelations {
  tables: TableReference[];
  indicators: IndicatorReference[];
  others: ApiAssetRelation[];
}

const blank: ApiAssetFormData = {
  code: "",
  name: "",
  method: "GET",
  path: "",
  version: "v1",
  systemId: 0,
  downstreamSystemId: "",
  downstreamSystemName: "",
  downstreamSystemShortName: "",
  type: "",
  status: "enabled",
  ownerDept: "",
  ownerName: "",
  maintainerName: "",
  description: "",
  remark: "",
  params: [],
  responseFields: [],
  relations: [],
};

function normalizeRelations(
  relations: readonly ApiAssetRelation[] | null | undefined,
): NormalizedRelations {
  const tables: TableReference[] = [];
  const indicators: IndicatorReference[] = [];
  const others: ApiAssetRelation[] = [];
  (Array.isArray(relations) ? relations : []).forEach((relation) => {
    if (relation.type === "table") {
      tables.push({
        tableName: relation.targetCode,
        tableCn: relation.targetName || "",
        domain: "",
        layer: "",
      });
    } else if (relation.type === "indicator") {
      indicators.push({
        indicatorId: relation.targetCode,
        indicatorName: relation.targetName || "",
        dimension: "",
        path: "",
      });
    } else {
      others.push(relation);
    }
  });
  return { tables, indicators, others };
}

function relationRows(
  tables: readonly TableReference[],
  indicators: readonly IndicatorReference[],
  others: readonly ApiAssetRelation[],
): ApiAssetRelation[] {
  return [
    ...tables.map((item) => ({
      type: "table",
      targetCode: item.tableName,
      targetName: item.tableCn || "",
    })),
    ...indicators.map((item) => ({
      type: "indicator",
      targetCode: item.indicatorId,
      targetName: item.indicatorName || "",
    })),
    ...others,
  ];
}

type RowKind = "params" | "responseFields";
type RowItem = ApiAssetParam | ApiAssetResponseField;

function apiAssetErrorId(field: string): string {
  return `api-asset-error-${field.replace(/[^a-z0-9_-]/gi, "-")}`;
}

function focusApiAssetField(firstField: string | undefined): void {
  if (!firstField) return;
  const marker = Array.from(
    document.querySelectorAll<HTMLElement>("[data-api-asset-field]"),
  ).find((element) => element.dataset["apiAssetField"] === firstField);
  if (!marker) return;
  const focusableSelector = "input, select, textarea, button, [tabindex]";
  const target = marker.matches(focusableSelector)
    ? marker
    : marker.querySelector<HTMLElement>(focusableSelector) || marker;
  target.scrollIntoView({ behavior: "smooth", block: "center" });
  target.focus({ preventScroll: true });
}

function clearFieldErrors(
  current: ApiAssetFieldIssues,
  fieldPrefix?: string,
): ApiAssetFieldIssues {
  if (!fieldPrefix) return {};
  return Object.fromEntries(
    Object.entries(current).filter(
      ([field]) => field !== fieldPrefix && !field.startsWith(`${fieldPrefix}.`),
    ),
  );
}

interface RowsProps<T extends RowItem> {
  title: string;
  items: T[];
  onChange: (items: T[]) => void;
  kind: RowKind;
  fieldErrors: ApiAssetFieldErrors;
  clearErrors: (fieldPrefix?: string) => void;
}

function Rows<T extends RowItem>({
  title,
  items,
  onChange,
  kind,
  fieldErrors,
  clearErrors,
}: RowsProps<T>) {
  const { t } = useTranslation("apiAsset");
  const add = (): void => {
    const row: RowItem =
      kind === "params"
        ? {
            name: "",
            in: "query",
            dataType: "string",
            required: false,
            description: "",
            example: "",
          }
        : { name: "", dataType: "string", description: "", example: "" };
    clearErrors(kind);
    onChange([...items, row as T]);
  };
  const update = (index: number, patch: Partial<RowItem>): void => {
    clearErrors(`${kind}.${index}`);
    onChange(
      items.map((item, current) =>
        current === index ? ({ ...item, ...patch } as T) : item,
      ),
    );
  };
  return (
    <div className="form-card">
      <h3>{title}</h3>
      <div className="tbl-wrap">
        <table className="dt mobile-edit-table">
          <thead>
            <tr>
              <th>{t("rows.name")}</th>
              {kind === "params" ? <th>{t("rows.in")}</th> : null}
              <th>{t("rows.dataType")}</th>
              <th>{t("fields.description")}</th>
              {kind === "params" ? <th>{t("rows.required")}</th> : null}
              <th>{t("rows.example")}</th>
              <th>{t("rows.actions")}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((row, index) => {
              const prefix = `${kind}.${index}`;
              const nameField = `${prefix}.name`;
              const locationField = `${prefix}.in`;
              const typeField = `${prefix}.dataType`;
              const nameError = fieldErrors[nameField];
              const locationError = fieldErrors[locationField];
              const typeError = fieldErrors[typeField];
              const rowError = fieldErrors[prefix];
              return (
                <React.Fragment key={index}>
                  <tr>
                    <td data-label={t("rows.name")}>
                      <Input
                        aria-label={t("rows.label", { row: index + 1, field: t("rows.name") })}
                        aria-invalid={Boolean(nameError || rowError) || undefined}
                        aria-describedby={[
                          nameError ? apiAssetErrorId(nameField) : "",
                          rowError ? apiAssetErrorId(prefix) : "",
                        ].filter(Boolean).join(" ") || undefined}
                        data-api-asset-field={rowError && !nameError ? prefix : nameField}
                        className={`inp mono${nameError || rowError ? " invalid" : ""}`}
                        value={row.name}
                        onChange={(event) => update(index, { name: event.target.value })}
                      />
                      {nameError ? <small id={apiAssetErrorId(nameField)} className="api-asset-field-error">{nameError}</small> : null}
                    </td>
                    {kind === "params" ? (
                      <td data-label={t("rows.in")}>
                        <Select<string>
                          aria-label={t("rows.label", { row: index + 1, field: t("rows.in") })}
                          aria-invalid={Boolean(locationError) || undefined}
                          aria-describedby={locationError ? apiAssetErrorId(locationField) : undefined}
                          data-api-asset-field={locationField}
                          className={`sel${locationError ? " invalid" : ""}`}
                          items={(["query", "path", "header", "body"] as const).map((value) => ({ label: t(`location.${value}`), value }))}
                          value={(row as ApiAssetParam).in}
                          onValueChange={(value) => update(index, { in: value || "query" })}
                        />
                        {locationError ? <small id={apiAssetErrorId(locationField)} className="api-asset-field-error">{locationError}</small> : null}
                      </td>
                    ) : null}
                    <td data-label={t("rows.dataType")}>
                      <Input
                        aria-label={t("rows.label", { row: index + 1, field: t("rows.dataType") })}
                        aria-invalid={Boolean(typeError) || undefined}
                        aria-describedby={typeError ? apiAssetErrorId(typeField) : undefined}
                        data-api-asset-field={typeField}
                        className={`inp${typeError ? " invalid" : ""}`}
                        value={row.dataType}
                        onChange={(event) => update(index, { dataType: event.target.value })}
                      />
                      {typeError ? <small id={apiAssetErrorId(typeField)} className="api-asset-field-error">{typeError}</small> : null}
                    </td>
                    <td data-label={t("fields.description")}>
                      <Input
                        aria-label={t("rows.label", { row: index + 1, field: t("fields.description") })}
                        className="inp"
                        value={row.description || ""}
                        onChange={(event) => update(index, { description: event.target.value })}
                      />
                    </td>
                    {kind === "params" ? (
                      <td data-label={t("rows.required")}>
                        <Checkbox
                          aria-label={t("rows.label", { row: index + 1, field: t("rows.required") })}
                          checked={(row as ApiAssetParam).required}
                          onCheckedChange={(required) => update(index, { required })}
                        />
                      </td>
                    ) : null}
                    <td data-label={t("rows.example")}>
                      <Input
                        aria-label={t("rows.label", { row: index + 1, field: t("rows.example") })}
                        value={row.example || ""}
                        onChange={(event) => update(index, { example: event.target.value })}
                      />
                    </td>
                    <td data-label="">
                      <Button
                        className="btn ghost-danger"
                        variant="danger"
                        type="button"
                        onClick={() => {
                          clearErrors(kind);
                          onChange(items.filter((_, current) => current !== index));
                        }}
                      >
                        {t("rows.remove")}
                      </Button>
                    </td>
                  </tr>
                  {rowError ? (
                    <tr className="api-asset-error-row">
                      <td colSpan={kind === "params" ? 7 : 5}>
                        <div
                          id={apiAssetErrorId(prefix)}
                          className="api-asset-field-error"
                        >
                          {rowError}
                        </div>
                      </td>
                    </tr>
                  ) : null}
                </React.Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
      <Button className="btn" variant="secondary" type="button" onClick={add}>
        {t("rows.add")}
      </Button>
    </div>
  );
}

interface SystemPickerProps {
  choices: ApiSystemChoices;
  disabled: boolean;
  value: string;
  error?: string | undefined;
  onChange: (value: string) => void;
}

function SystemPicker({ choices, disabled, value, error, onChange }: SystemPickerProps) {
  const { t } = useTranslation("apiAsset");
  return (
    <div className="system-picker api-system-picker">
      <Input
        aria-label={t("system.search")}
        className="inp"
        value={choices.keyword}
        disabled={disabled}
        onChange={(event) => choices.search(event.target.value)}
        placeholder={t("system.search")}
      />
      {/* System <select> intentionally remains native: per-option disabled semantics are not expressible in the frozen DAP Select items API. */}
      <select
        aria-label={t("fields.systemId")}
        aria-invalid={Boolean(error) || undefined}
        aria-describedby={error ? apiAssetErrorId("systemId") : undefined}
        data-api-asset-field="systemId"
        className={`sel${error ? " invalid" : ""}`}
        value={value || ""}
        disabled={disabled || choices.loading || choices.failed}
        onChange={(event) => onChange(event.target.value)}
        required
      >
        <option value="">{t("system.choose")}</option>
        {choices.items.map((system) => (
          <option
            key={system.id}
            value={system.id}
            disabled={system.status !== "enabled"}
          >
            {t(system.status === "enabled" ? "system.option" : "system.disabledOption", { name: system.name, shortName: system.short_name })}
          </option>
        ))}
      </select>
      <ApiSystemPager choices={choices} disabled={disabled} />
    </div>
  );
}

type ApiAssetFormData = Omit<MockApiAsset, "downstreamSystemId"> & {
  downstreamSystemId: string;
};
type ApiTextFieldKey =
  | "code"
  | "name"
  | "path"
  | "version"
  | "type"
  | "ownerDept"
  | "ownerName"
  | "maintainerName";
const API_TEXT_FIELDS: readonly ApiTextFieldKey[] = [
  "code", "name", "path", "version", "type", "ownerDept", "ownerName", "maintainerName",
];

function toFormData(item: MockApiAsset | null | undefined): ApiAssetFormData {
  if (!item) return { ...blank, params: [], responseFields: [], relations: [] };
  return { ...item, downstreamSystemId: String(item.systemId ?? item.downstreamSystemId ?? "") };
}

interface EditorProps {
  item: MockApiAsset | null;
  onSave: (payload: MockApiAsset) => void | Promise<unknown>;
  onCancel: () => void;
  error: string;
  fieldErrors: ApiAssetFieldErrors;
  saveFailureRevision: number;
  clearSaveErrors: (fieldPrefix?: string) => void;
}

function Editor({
  item,
  onSave,
  onCancel,
  error,
  fieldErrors: serverFieldErrors,
  saveFailureRevision,
  clearSaveErrors: clearServerErrors,
}: EditorProps) {
  const { t } = useTranslation("apiAsset");
  const [form, setForm] = React.useState<ApiAssetFormData>(() =>
    toFormData(item),
  );
  const choices = useApiSystemPage(true, form.downstreamSystemId);
  const initial = React.useMemo(
    () => normalizeRelations(item?.relations),
    [item],
  );
  const [tables, setTables] = React.useState<TableReference[]>(initial.tables);
  const [indicators, setIndicators] = React.useState<IndicatorReference[]>(
    initial.indicators,
  );
  const [localFieldErrors, setLocalFieldErrors] = React.useState<ApiAssetFieldIssues>({});
  const [saving, setSaving] = React.useState(false);
  const savingRef = React.useRef(false);
  const fieldErrors = { ...serverFieldErrors, ...displayApiAssetIssues(localFieldErrors, t) };
  const clearErrors = (fieldPrefix?: string): void => {
    clearServerErrors(fieldPrefix);
    setLocalFieldErrors((current) => clearFieldErrors(current, fieldPrefix));
  };
  const set = <K extends keyof ApiAssetFormData>(
    key: K,
    value: ApiAssetFormData[K],
  ): void => {
    clearErrors(key === "downstreamSystemId" ? "systemId" : String(key));
    setForm((current) => ({ ...current, [key]: value }));
  };
  const firstServerField = Object.keys(serverFieldErrors)[0];
  React.useEffect(() => {
    if (saveFailureRevision > 0) focusApiAssetField(firstServerField);
  }, [saveFailureRevision, firstServerField]);
  const submit = async (): Promise<void> => {
    if (savingRef.current) return;
    clearErrors();
    const selected = choices.items.find((item) => String(item.id) === form.downstreamSystemId);
    const payload: MockApiAsset = {
      ...form,
      systemId: selected?.id ?? "",
      downstreamSystemId: selected?.id ?? "",
      code: form.code.trim().toUpperCase(),
      relations: relationRows(tables, indicators, initial.others),
    };
    const validationErrors = apiAssetFormIssues(
      { ...payload, downstreamSystemId: form.downstreamSystemId },
      choices.items,
    );
    setLocalFieldErrors(validationErrors);
    const firstInvalidField = Object.keys(validationErrors)[0];
    if (firstInvalidField) {
      focusApiAssetField(firstInvalidField);
      return;
    }
    savingRef.current = true;
    setSaving(true);
    try {
      await onSave(payload);
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  };
  const relationErrors = Object.entries(fieldErrors).filter(([field]) =>
    /^relations\.\d+$/.test(field),
  );
  const firstRelationError = relationErrors[0];
  const fieldSummary = Object.keys(fieldErrors).length
    ? t("editor.summary", { fields: Object.keys(fieldErrors).map((field) => localizedApiAssetFieldLabel(field, t)).join(t("editor.separator")) })
    : "";
  const bannerMessages = [
    ...(error ? [error] : []),
    ...(fieldSummary ? [fieldSummary] : []),
  ];
  return (
    <>
      <PageHeader
        breadcrumbs={[
          { label: t("title"), onClick: onCancel },
          { label: t(item ? "editor.edit" : "editor.create") },
        ]}
        icon={item ? "edit" : "plus"}
        title={t(item ? "editor.edit" : "editor.create")}
        subtitle={t("editor.subtitle")}
      />
      <ActionErrorBanner
        title={t(error ? "editor.saveFailed" : "editor.check")}
        messages={bannerMessages}
      />
      <div className="form-card">
        <h3>{t("editor.basic")}</h3>
        <div className="form-grid">
          {API_TEXT_FIELDS.map((key) => {
            const label = t(`fields.${key}`);
            const fieldError = fieldErrors[key];
            return (
              <div className="fl" key={key}>
                <label>{label}</label>
                <Input
                  aria-label={label}
                  aria-invalid={Boolean(fieldError) || undefined}
                  aria-describedby={fieldError ? apiAssetErrorId(key) : undefined}
                  data-api-asset-field={key}
                  className={`inp${key === "code" || key === "path" ? " mono" : ""}${fieldError ? " invalid" : ""}`}
                  value={form[key]}
                  disabled={Boolean(item) && key === "code"}
                  onChange={(event) => set(key, event.target.value)}
                />
                {fieldError ? <small id={apiAssetErrorId(key)} className="api-asset-field-error">{fieldError}</small> : null}
              </div>
            );
          })}
          <div className="fl">
            <label>{t("fields.systemId")}</label>
            <SystemPicker
              choices={choices}
              disabled={saving}
              value={form.downstreamSystemId}
              error={fieldErrors["systemId"]}
              onChange={(value) => set("downstreamSystemId", value)}
            />
            {fieldErrors["systemId"] ? <small id={apiAssetErrorId("systemId")} className="api-asset-field-error">{fieldErrors["systemId"]}</small> : null}
          </div>
          <div className="fl">
            <label>{t("fields.method")}</label>
            <Select<string>
              aria-label={t("fields.method")}
              aria-invalid={Boolean(fieldErrors["method"]) || undefined}
              aria-describedby={fieldErrors["method"] ? apiAssetErrorId("method") : undefined}
              data-api-asset-field="method"
              className={`sel${fieldErrors["method"] ? " invalid" : ""}`}
              items={["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"].map((value) => ({ label: value, value }))}
              value={form.method}
              onValueChange={(value) => set("method", value || "GET")}
            />
            {fieldErrors["method"] ? <small id={apiAssetErrorId("method")} className="api-asset-field-error">{fieldErrors["method"]}</small> : null}
          </div>
          <div className="fl">
            <label>{t("fields.status")}</label>
            <div
              role="group"
              aria-label={t("fields.status")}
              aria-invalid={Boolean(fieldErrors["status"]) || undefined}
              data-api-asset-field="status"
              tabIndex={fieldErrors["status"] ? -1 : undefined}
              aria-describedby={fieldErrors["status"] ? apiAssetErrorId("status") : undefined}
            >
              {!["enabled", "disabled"].includes(form.status) ? (
                <>
                  <p role="status">{t("editor.legacyStatus", { status: form.status || t("editor.emptyValue") })}</p>
                  <Select<string>
                    aria-label={t("editor.validStatus")}
                    value={form.status}
                    items={[
                      { value: form.status, label: t("editor.unknownStatus", { status: form.status || t("editor.emptyValue") }) },
                      { value: "enabled", label: t("editor.enabled") },
                      { value: "disabled", label: t("editor.disabled") },
                    ]}
                    onValueChange={(value) => { if (value) set("status", value); }}
                  />
                </>
              ) : <BinaryStatusToggle
                mode="status"
                name="status"
                value={form.status}
                className={fieldErrors["status"] ? "invalid" : ""}
                onChange={(value) =>
                  set(
                    "status",
                    typeof value === "boolean"
                      ? value
                        ? "enabled"
                        : "disabled"
                      : value,
                  )
                }
              />}
            </div>
            {fieldErrors["status"] ? <small id={apiAssetErrorId("status")} className="api-asset-field-error">{fieldErrors["status"]}</small> : null}
          </div>
          <div className="fl full">
            <label>{t("fields.description")}</label>
            <Textarea
              aria-label={t("fields.description")}
              data-api-asset-field="description"
              aria-invalid={Boolean(fieldErrors["description"]) || undefined}
              aria-describedby={fieldErrors["description"] ? apiAssetErrorId("description") : undefined}
              className="ta"
              value={form.description}
              onChange={(event) => set("description", event.target.value)}
            />
            {fieldErrors["description"] ? <small id={apiAssetErrorId("description")} className="api-asset-field-error">{fieldErrors["description"]}</small> : null}
          </div>
          <div className="fl full">
            <label>{t("fields.remark")}</label>
            <Textarea
              aria-label={t("fields.remark")}
              data-api-asset-field="remark"
              aria-invalid={Boolean(fieldErrors["remark"]) || undefined}
              aria-describedby={fieldErrors["remark"] ? apiAssetErrorId("remark") : undefined}
              className="ta"
              value={form.remark}
              onChange={(event) => set("remark", event.target.value)}
            />
            {fieldErrors["remark"] ? <small id={apiAssetErrorId("remark")} className="api-asset-field-error">{fieldErrors["remark"]}</small> : null}
          </div>
        </div>
      </div>
      <Rows<ApiAssetParam>
        title={t("rows.params")}
        items={form.params}
        onChange={(value) => set("params", value)}
        kind="params"
        fieldErrors={fieldErrors}
        clearErrors={clearErrors}
      />
      <Rows<ApiAssetResponseField>
        title={t("rows.responseFields")}
        items={form.responseFields}
        onChange={(value) => set("responseFields", value)}
        kind="responseFields"
        fieldErrors={fieldErrors}
        clearErrors={clearErrors}
      />
      <div className="form-card">
        <h3>{t("editor.relations")}</h3>
        <div
          role="group"
          aria-label={t("editor.relations")}
          aria-invalid={relationErrors.length ? true : undefined}
          aria-describedby={firstRelationError ? apiAssetErrorId(firstRelationError[0]) : undefined}
          data-api-asset-field={firstRelationError?.[0]}
          tabIndex={firstRelationError ? -1 : undefined}
        >
          <AssetReferenceSelector
            disabled={saving}
            selectedTables={tables}
            selectedIndicators={indicators}
            formatError={(error) => referenceErrorMessage(error, t)}
            onTablesChange={(value) => {
              clearErrors("relations");
              setTables(value);
            }}
            onIndicatorsChange={(value) => {
              clearErrors("relations");
              setIndicators(value);
            }}
          />
        </div>
        {relationErrors.map(([field, message]) => (
          <small key={field} id={apiAssetErrorId(field)} className="api-asset-field-error">
            {message}
          </small>
        ))}
      </div>
      <div className="form-actions">
        <Button className="btn" variant="secondary" type="button" onClick={onCancel} disabled={saving}>
          {t("editor.cancel")}
        </Button>
        <Button
          className="btn primary"
          variant="primary"
          type="button"
          onClick={submit}
          disabled={saving}
        >
          {t(saving ? "editor.saving" : "editor.save")}
        </Button>
      </div>
    </>
  );
}

interface ApiEmptyStateProps {
  query: string;
}
function ApiEmptyState({ query }: ApiEmptyStateProps) {
  const { t } = useTranslation("apiAsset");
  return (
    <EmptyState title={t(query ? "list.noMatches" : "list.empty")} />
  );
}
function SystemLabel({ item }: { item: MockApiAsset }) {
  const { t } = useTranslation("apiAsset");
  const name = item.downstreamSystemName || t("system.unlinked");
  return item.downstreamSystemShortName
    ? t("system.option", { name, shortName: item.downstreamSystemShortName })
    : name;
}

interface ApiCardsProps {
  items: readonly MockApiAsset[];
  onView: (code: string) => void;
  onEdit: (code: string) => void;
  onToggle: (item: MockApiAsset) => void | Promise<unknown>;
  pendingIds: readonly string[];
  canEdit: boolean;
}

function ApiCards({
  items,
  onView,
  onEdit,
  onToggle,
  pendingIds,
  canEdit,
}: ApiCardsProps) {
  const { t } = useTranslation("apiAsset");
  return (
    <CardGridView
      icon="code" titleButton
      items={items}
      getKey={(item) => item.code}
      onItemClick={(item) => onView(item.code)}
      renderBadges={(item) => (
        <>
          <span className="tag tag-neutral">{item.method}</span>
          <StatusBadge status={item.status} />
        </>
      )}
      renderTitle={(item) => item.name}
      renderSubtitle={(item) => item.code}
      renderDesc={(item) => (
        <span className="mono" title={item.path}>
          {item.path}
        </span>
      )}
      renderFootLeft={(item) => (
        <span className="t-owner">
          <SystemLabel item={item} />
        </span>
      )}
      renderFootMeta={(item) => (
        <span className="m">
          {t("fields.ownerName")} <b>{item.ownerName || t("list.noOwner")}</b>
        </span>
      )}
      renderFootActions={(item) => (
        <RowActions
          disabled={pendingIds.includes(item.code)}
          onView={() => onView(item.code)}
          onEdit={canEdit ? () => onEdit(item.code) : undefined}
          toggle={
            canEdit
              ? {
                  enabled: item.status === "enabled",
                  label: item.name,
                  onToggle: () => onToggle(item),
                }
              : undefined
          }
        />
      )}
    />
  );
}

interface ApiGroupsProps {
  items: readonly MockApiAsset[];
  onView: (code: string) => void;
}
function ApiGroups({ items, onView }: ApiGroupsProps) {
  const { t } = useTranslation("apiAsset");
  const groupKey = (item: MockApiAsset): string =>
    item.downstreamSystemId == null || !item.downstreamSystemName
      ? "__unlinked__"
      : String(item.downstreamSystemId);
  return (
    <GroupView
      nameButton
      items={items}
      getKey={(item) => item.code}
      onItemClick={(item) => onView(item.code)}
      groupBy={groupKey}
      groupOrder={["__unlinked__"]}
      renderGroupLabel={(key) => {
        const item = items.find((entry) => groupKey(entry) === key);
        return item && key !== "__unlinked__" ? <SystemLabel item={item} /> : t("system.unlinked");
      }}
      renderGroupCount={(count) => t("list.groupCount", { count })}
      renderCardName={(item) => item.code}
      renderCardBody={(item) => (
        <>
          <span>{item.name}</span>
          <span className="gc-owner mono">
            {item.method} {item.path}
          </span>
        </>
      )}
    />
  );
}

interface ApiListProps {
  items: readonly MockApiAsset[];
  query: string;
  view: ViewMode;
  onChangeView: (view: ViewMode) => void;
  apiAsset: UseApiAssetModuleResult;
  canEdit: boolean;
}

function ApiList({
  items,
  query,
  view,
  onChangeView,
  apiAsset,
  canEdit,
}: ApiListProps) {
  const { t } = useTranslation("apiAsset");
  return (
    <>
      <div className="page-head">
        <div>
          <div className="page-title">
            <span className="pt-code">{t("list.api")}</span>{t("title")}
          </div>
          <div className="page-sub">
            <Trans t={t} i18nKey="list.matches" count={apiAsset.total} components={{ strong: <b /> }} />
          </div>
        </div>
        <div className="head-actions">
          <ViewModeSwitcher value={view} onChange={onChangeView} />
          {canEdit ? (
            <Button
              className="btn primary"
              variant="primary"
              type="button"
              onClick={apiAsset.create}
            >
              {t("editor.create")}
            </Button>
          ) : null}
        </div>
      </div>
      {!items.length ? (
        <ApiEmptyState query={query} />
      ) : view === "list" ? (
        <div className="tbl-wrap">
          <WideTableScroll ariaLabel={t("list.table")} className="api-assets-wide-scroll">
            <table className="dt mobile-card-table api-assets-wide-table">
            <thead>
              <tr>
                <th>{t("list.api")}</th>
                <th>{t("list.request")}</th>
                <th>{t("fields.systemId")}</th>
                <th>{t("fields.ownerName")}</th>
                <th>{t("fields.status")}</th>
                <th>{t("rows.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.code}>
                  <td data-label="">
                    <button type="button" className="catalog-open api-list-open" onClick={() => apiAsset.view(item.code)}>
                      <b>{item.name}</b>
                      <span className="mono">{item.code}</span>
                    </button>
                  </td>
                  <td data-label={t("list.request")}>
                    <span className="mono">
                      <span className="catalog-method" data-method={item.method}>{item.method}</span> {item.path}
                    </span>
                  </td>
                  <td data-label={t("list.downstream")}>
                    <SystemLabel item={item} />
                  </td>
                  <td data-label={t("fields.ownerName")}>{item.ownerName}</td>
                  <td data-label={t("fields.status")}>
                    <StatusBadge status={item.status} />
                  </td>
                  <td data-label="" className="mobile-card-actions">
                    <RowActions
                      disabled={apiAsset.pendingIds.includes(item.code)}
                      onView={() => apiAsset.view(item.code)}
                      onEdit={
                        canEdit ? () => apiAsset.edit(item.code) : undefined
                      }
                      toggle={
                        canEdit
                          ? {
                              enabled: item.status === "enabled",
                              label: item.name,
                              onToggle: () => apiAsset.toggle(item),
                            }
                          : undefined
                      }
                    />
                  </td>
                </tr>
              ))}
            </tbody>
            </table>
          </WideTableScroll>
        </div>
      ) : view === "card" ? (
        <ApiCards
          items={items}
          onView={apiAsset.view}
          onEdit={apiAsset.edit}
          onToggle={apiAsset.toggle}
          pendingIds={apiAsset.pendingIds}
          canEdit={canEdit}
        />
      ) : (
        <ApiGroups items={items} onView={apiAsset.view} />
      )}
      <TablePagination
        page={apiAsset.page}
        pageSize={apiAsset.pageSize}
        total={apiAsset.total}
        onPageChange={apiAsset.setPage}
        onPageSizeChange={apiAsset.setPageSize}
        loading={apiAsset.loading}
        ariaLabel={t("list.pagination")}
      />
    </>
  );
}

export interface ApiAssetViewProps {
  apiAsset: UseApiAssetModuleResult;
  query: string;
  route: ApiAssetRoute;
  view: ViewMode;
  onChangeView: (view: ViewMode) => void;
  canEdit?: boolean | undefined;
}

export function ApiAssetView({
  apiAsset,
  query,
  route,
  view,
  onChangeView,
  canEdit = false,
}: ApiAssetViewProps) {
  const { t } = useTranslation("apiAsset");
  if (route.page === "list" && apiAsset.loading)
    return (
      <LoadingState title={t("state.loading")} desc={t("state.loadingDesc")} />
    );
  if (route.page === "list" && apiAsset.error)
    return (
      <ErrorState
        title={t("state.loadFailed")}
        desc={apiAsset.error}
        onRetry={apiAsset.load}
      />
    );
  if (!canEdit && ["new", "edit"].includes(route.page)) {
    return (
      <EmptyState
        title={t("state.restricted")}
        desc={t("state.restrictedDesc")}
      />
    );
  }
  if (["view", "edit"].includes(route.page) && apiAsset.detailLoading)
    return <LoadingState title={t("state.detailLoading")} desc={t("state.detailLoadingDesc")} />;
  if (["view", "edit"].includes(route.page) && apiAsset.detailError)
    return <ErrorState title={t("state.detailFailed")} desc={apiAsset.detailError} onRetry={apiAsset.loadDetail} />;
  if (["view", "edit"].includes(route.page) && !apiAsset.current)
    return <EmptyState title={t("state.missing")} desc={t("state.missingDesc")} actionText={t("state.back")} onAction={apiAsset.back} />;
  if (route.page === "new" || route.page === "edit")
    return (
      <Editor
        key={route.page === "edit" ? route.code : "new"}
        item={route.page === "edit" ? apiAsset.current : null}
        onSave={apiAsset.save}
        onCancel={apiAsset.back}
        error={apiAsset.saveError}
        fieldErrors={apiAsset.saveFieldErrors}
        saveFailureRevision={apiAsset.saveFailureRevision}
        clearSaveErrors={apiAsset.clearSaveErrors}
      />
    );
  if (route.page === "view" && apiAsset.current) {
    const item = apiAsset.current;
    const relations = normalizeRelations(item.relations);
    return (
      <>
        <PageHeader
          breadcrumbs={[
            { label: t("title"), onClick: apiAsset.back },
            { label: item.name },
          ]}
          icon="api"
          title={item.name}
          subtitle={item.code}
          status={<AssetPin kind="apiAsset" code={item.code} title={item.name} />}
        />
        <div className="detail-head">
          <div className="indicator-detail-grid">
            <div className="indicator-detail-item">
              <div className="indicator-detail-label">{t("list.request")}</div>
              <div className="indicator-detail-value mono">
                {item.method} {item.path}
              </div>
            </div>
            <div className="indicator-detail-item">
              <div className="indicator-detail-label">{t("fields.systemId")}</div>
              <div className="indicator-detail-value">
                <SystemLabel item={item} />
              </div>
            </div>
            <div className="indicator-detail-item">
              <div className="indicator-detail-label">{t("fields.status")}</div>
              <div className="indicator-detail-value">
                <StatusBadge status={item.status} />
              </div>
            </div>
            <div className="indicator-detail-item">
              <div className="indicator-detail-label">{t("detail.ownership")}</div>
              <div className="indicator-detail-value">
                {item.ownerDept} / {item.ownerName}
              </div>
            </div>
            <div className="indicator-detail-item full">
              <div className="indicator-detail-label">{t("fields.description")}</div>
              <div className="indicator-detail-value">
                {item.description || "-"}
              </div>
            </div>
          </div>
        </div>
        <div className="form-card">
          <h3>{t("editor.relations")}</h3>
          <AssetReferenceSummary selectedTables={relations.tables} selectedIndicators={relations.indicators} />
        </div>
        {canEdit ? (
          <Button
            className="btn"
            variant="secondary"
            type="button"
            onClick={() => apiAsset.edit(item.code)}
          >
            {t("detail.edit")}
          </Button>
        ) : null}
      </>
    );
  }
  return (
    <ApiList
      items={apiAsset.filtered}
      query={query}
      view={view}
      onChangeView={onChangeView}
      apiAsset={apiAsset}
      canEdit={canEdit}
    />
  );
}
