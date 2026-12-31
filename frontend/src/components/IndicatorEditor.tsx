import React from "react";
import { Database, Function as Formula, Eye, CaretDown } from "@phosphor-icons/react";
import "./metricMaintenance.css";

import type { FieldOption, TableOption } from "../api/assets.ts";
import { type CatalogId, positiveCatalogId } from "../utils/catalogId.ts";
import { isRedactedReference } from "../api/referenceOptions.ts";
import { useIndicatorSources } from "../hooks/useIndicatorSources.ts";
import { IndicatorSourceSearch, SourceRetry } from "./IndicatorSourceSearch.tsx";
import { getIndicatorPathTree } from "../api/indicator.ts";
import { useTranslation } from "react-i18next";
import {
  getIndicatorDimensionFromPath,
  normalizeIndicatorDimension,
  type IndicatorPathOptionNode,
} from "../data/indicatorPathOptions.ts";
import { INDICATOR_AGGREGATION_OPTIONS, type IndicatorAggregation, type IndicatorSource, type MockIndicatorItem } from "../data/indicators.ts";
import { ActionErrorBanner, BinaryStatusToggle, ConfirmDialog, DangerZone, FormActionBar, PageHeader } from "./common/index.ts";
import IndicatorPathCascader, { type IndicatorPathChangeMeta } from "./IndicatorPathCascader.tsx";
import { Icon } from "./ui.tsx";
import {
  Button,
  FormErrorSummary,
  FormField,
  focusFirstFormError,
  formFieldElementId,
  Input,
  Select,
  Textarea,
  type FormFieldErrors,
} from "../ui/index.ts";
import { indicatorErrorMessage, type IndicatorFailure, invalidIndicatorSource, validateIndicatorForm } from "./indicatorFormErrors.ts";

const INDICATOR_FORM_ID = "indicator-editor-form";
const SEMANTIC_STATE_OPTIONS = ["candidate", "certified", "deprecated"] as const;

interface IndicatorFormData {
  id: string;
  name: string;
  meaning: string;
  resultTableName: string;
  resultFieldName: string;
  sourceAssetId: CatalogId | null;
  sourceAssetName: string;
  sourceAssetQualifiedName: string;
  resultFieldId: CatalogId | null;
  sources: IndicatorSource[];
  aggregation: string;
  semanticState: string;
  dimension: string;
  caliber: string;
  caliberFormula: string;
  caliberSql: string;
  path: string;
  status: string;
  registrar: string;
  registeredAt: string;
}

function assetLabel(asset: TableOption): string {
  const schema = asset.schemaName || asset.qualifiedName.split(".").slice(0, -1).join(".");
  return [asset.tableCn, schema, asset.tableName].filter(Boolean).join(" · ");
}

function fieldLabel(field: FieldOption<CatalogId>): string {
  return [field.cn, field.name].filter(Boolean).join(" · ");
}

function tableSelectable(table: TableOption) {
  return ![table.tableName, table.schemaName, table.qualifiedName].some(isRedactedReference);
}

function createDefaultForm(): IndicatorFormData {
  return {
    id: "",
    name: "",
    meaning: "",
    resultTableName: "",
    resultFieldName: "",
    sourceAssetId: null,
    sourceAssetName: "",
    sourceAssetQualifiedName: "",
    resultFieldId: null,
    sources: [],
    aggregation: "",
    semanticState: "candidate",
    dimension: "",
    caliber: "",
    caliberFormula: "",
    caliberSql: "",
    path: "",
    status: "enabled",
    registrar: "",
    registeredAt: new Date().toISOString().slice(0, 10),
  };
}

function createFormState(initial: MockIndicatorItem | null | undefined): IndicatorFormData {
  const initialSources = Array.isArray(initial?.sources) && initial.sources.length
    ? initial.sources
    : initial?.sourceAssetId != null || initial?.resultFieldId != null
      ? [{
        assetId: initial.sourceAssetId ?? null,
        fieldId: initial.resultFieldId ?? null,
        tableName: String(initial.resultTableName || ""),
        schemaName: "",
        qualifiedName: String(initial.sourceAssetQualifiedName || ""),
        fieldName: String(initial.resultFieldName || ""),
        availability: "unknown" as const,
      }]
      : [];
  const next: IndicatorFormData = {
    ...createDefaultForm(),
    ...(initial || {}),
    sourceAssetId: positiveCatalogId(initial?.sourceAssetId),
    sourceAssetName: String(initial?.sourceAssetName || ""),
    sourceAssetQualifiedName: String(initial?.sourceAssetQualifiedName || ""),
    resultFieldId: positiveCatalogId(initial?.resultFieldId),
    sources: initialSources.map((source) => ({ ...source })),
    aggregation: String(initial?.aggregation || "").trim().toUpperCase(),
    semanticState: String(initial?.semanticState || "candidate").trim().toLowerCase() || "candidate",
  };
  const normalizedDimension = normalizeIndicatorDimension(next.dimension);
  const normalizedPath = String(next.path || "").trim();

  return {
    ...next,
    resultTableName: String(next.resultTableName || "").trim(),
    resultFieldName: String(next.resultFieldName || "").trim(),
    dimension: initial?.dimension === undefined ? getIndicatorDimensionFromPath(normalizedPath) : normalizedDimension,
    // A path root may default to the upper-cased dimension code; the operator
    // can always pick a different root from the configured path tree.
    path: normalizedPath || (normalizedDimension ? normalizedDimension.toUpperCase() : ""),
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function parseIndicatorPathOptions(items: readonly unknown[]): IndicatorPathOptionNode[] {
  return items.flatMap((item) => {
    if (!isRecord(item) || typeof item["label"] !== "string" || typeof item["value"] !== "string") return [];
    const children = Array.isArray(item["children"])
      ? parseIndicatorPathOptions(item["children"])
      : [];
    return [{
      label: item["label"],
      value: item["value"],
      ...(typeof item["pathLabel"] === "string" ? { pathLabel: item["pathLabel"] } : {}),
      ...(typeof item["dimension"] === "string" ? { dimension: item["dimension"] } : {}),
      ...(children.length ? { children } : {}),
    }];
  });
}

function normalizeStatus(value: string | boolean): string {
  return typeof value === "boolean" ? (value ? "enabled" : "disabled") : value;
}

export interface IndicatorEditorProps {
  mode: "new" | "edit";
  initial: MockIndicatorItem | null;
  onSave: (payload: MockIndicatorItem) => void | Promise<unknown>;
  onCancel: () => void;
  onDelete: (indicatorId?: string) => void | Promise<unknown>;
  saveBusy?: boolean | undefined;
  saveError?: string | undefined;
  onClearSaveError: () => void;
}

export function IndicatorEditor({
  mode,
  initial,
  onSave,
  onCancel,
  onDelete,
  saveBusy = false,
  saveError = "",
  onClearSaveError,
}: IndicatorEditorProps) {
  const { t } = useTranslation("indicator");
  const fieldLabels: Record<string, string> = {
    id: t("fields.id"),
    name: t("fields.name"),
    registrar: t("fields.registrar"),
    registeredAt: t("fields.registeredAt"),
    path: t("fields.path"),
    sources: t("fields.sourceReferences"),
  };
  const [confirmDiscard, setConfirmDiscard] = React.useState(false);
  const isEdit = mode === "edit";
  const initialForm = React.useMemo(() => createFormState(initial), [initial]);
  const [form, setForm] = React.useState(initialForm);
  const options = useIndicatorSources(initialForm.sources, form.sources);
  const { tables, fields } = options;
  const [touched, setTouched] = React.useState(false);
  const formRef = React.useRef<HTMLDivElement>(null);
  const [validationFocusRequest, setValidationFocusRequest] = React.useState(0);
  const handledFocusRequestRef = React.useRef(0);
  const [pathOptions, setPathOptions] = React.useState<IndicatorPathOptionNode[]>([]);
  const [pathLoading, setPathLoading] = React.useState(false);
  const [pathFailure, setPathFailure] = React.useState<IndicatorFailure | null>(null);
  const pathError = indicatorErrorMessage(pathFailure, t);
  const [pathRetryRevision, setPathRetryRevision] = React.useState(0);
  const initialSnapshotRef = React.useRef(JSON.stringify(form));
  const isDirty = initialSnapshotRef.current !== JSON.stringify(form);

  React.useEffect(() => {
    setForm(initialForm);
    setTouched(false);
    initialSnapshotRef.current = JSON.stringify(initialForm);
  }, [initialForm]);

  React.useEffect(() => {
    let cancelled = false;

    async function loadPathOptions(): Promise<void> {
      setPathLoading(true);
      setPathFailure(null);
      try {
        const items = await getIndicatorPathTree();
        if (!cancelled) setPathOptions(parseIndicatorPathOptions(items));
      } catch (error: unknown) {
        if (!cancelled) {
          setPathFailure({ error, fallback: "error.path" });
        }
      } finally {
        if (!cancelled) setPathLoading(false);
      }
    }

    void loadPathOptions();
    return () => {
      cancelled = true;
    };
  }, [pathRetryRevision]);

  const errors: FormFieldErrors = React.useMemo(
    () => touched ? validateIndicatorForm(form, t) : {},
    [form, touched, t],
  );

  React.useLayoutEffect(() => {
    if (!validationFocusRequest || handledFocusRequestRef.current === validationFocusRequest) return;
    handledFocusRequestRef.current = validationFocusRequest;
    focusFirstFormError(formRef.current, errors, "auto");
  }, [errors, validationFocusRequest]);

  const setValues = (nextValues: Partial<IndicatorFormData>) => {
    if (saveError) onClearSaveError();
    setForm((prev) => ({ ...prev, ...nextValues }));
  };

  const setValue = <K extends keyof IndicatorFormData>(key: K, value: IndicatorFormData[K]) => {
    setValues({ [key]: value });
  };

  const handlePathChange = (path: string, meta: IndicatorPathChangeMeta) => {
    setValues({
      path,
      dimension: meta.rootDimension || getIndicatorDimensionFromPath(path) || form.dimension,
    });
  };

  // The Select can restore its initial value when an off-page item disappears.
  // Remount on a changed ID, returning focus only after a user selection.
  const invalidSource = errors["sources"] ? invalidIndicatorSource(form.sources) : undefined;
  const sourceMarker = { id: formFieldElementId(INDICATOR_FORM_ID, "sources"), "data-form-field": "sources" };
  const sourceFocus = React.useRef("");
  React.useLayoutEffect(() => {
    if (!sourceFocus.current) return;
    document.getElementById(sourceFocus.current)?.focus({ preventScroll: true });
    sourceFocus.current = "";
  }, [form.sources]);

  const handleSourceAssetChange = (index: number, value: string) => {
    const assetId = positiveCatalogId(value);
    if (form.sources[index]?.assetId === assetId) return;
    const selectedAsset = tables.items.find(item => item.assetId === assetId && tableSelectable(item));
    if (assetId && (!selectedAsset || options.tableRow !== index)) return;
    sourceFocus.current = `indicator-source-table-${index}`;
    options.chooseTable(index, selectedAsset);
    const sources = form.sources.map((source, sourceIndex) => sourceIndex === index ? {
      ...source,
      assetId,
      fieldId: null,
      tableName: selectedAsset?.tableName || "",
      schemaName: selectedAsset?.schemaName || "",
      qualifiedName: selectedAsset?.qualifiedName || "",
      fieldName: "",
      fieldCn: "",
      availability: assetId ? "available" as const : "unknown" as const,
    } : source);
    const first = sources[0];
    setValues({
      sources,
      ...(index === 0 ? {
        sourceAssetId: first?.assetId || null,
        resultFieldId: first?.fieldId || null,
        resultTableName: first?.tableName || form.resultTableName,
        resultFieldName: first?.fieldName || "",
        sourceAssetName: first?.tableName || "",
        sourceAssetQualifiedName: first?.qualifiedName || "",
      } : {}),
    });
  };

  const handleSourceFieldChange = (index: number, value: string) => {
    const fieldId = positiveCatalogId(value);
    const current = form.sources[index];
    if (!current || current.fieldId === fieldId) return;
    const selectedField = fields.items.find(item => item.fieldId === fieldId && item.assetId === current.assetId && !isRedactedReference(item.name));
    if (fieldId && (!selectedField || options.fieldRow?.index !== index)) return;
    sourceFocus.current = `indicator-source-field-${index}`;
    const sources = form.sources.map((source, sourceIndex) => sourceIndex === index ? {
      ...source,
      fieldId,
      fieldName: selectedField?.name || "",
      fieldCn: selectedField?.cn || "",
      availability: source.assetId ? "available" as const : "unknown" as const,
    } : source);
    const first = sources[0];
    setValues({
      sources,
      ...(index === 0 ? {
        sourceAssetId: first?.assetId || null,
        resultFieldId: first?.fieldId || null,
        resultTableName: first?.tableName || form.resultTableName,
        resultFieldName: first?.fieldName || "",
      } : {}),
    });
  };

  const pathFieldMarkerId = formFieldElementId(INDICATOR_FORM_ID, "path");
  const pathValidationErrorId = `${pathFieldMarkerId}-error`;
  const pathConfigErrorId = `${pathFieldMarkerId}-config-error`;
  const pathDescribedBy = [
    errors["path"] ? pathValidationErrorId : "",
    pathError ? pathConfigErrorId : "",
  ].filter(Boolean).join(" ") || undefined;

  const submit = () => {
    const nextErrors = validateIndicatorForm(form, t);
    setTouched(true);
    if (saveBusy) return;
    if (Object.keys(nextErrors).length) {
      setValidationFocusRequest((request) => request + 1);
      return;
    }

    const normalizedPath = form.path.trim();
    const derivedDimension = normalizeIndicatorDimension(form.dimension);
    const aggregation = INDICATOR_AGGREGATION_OPTIONS.includes(form.aggregation as IndicatorAggregation)
      ? form.aggregation
      : null;

    void onSave({
      id: initial && initial.id === form.id ? initial.id : form.id.trim().toUpperCase(),
      name: form.name.trim(),
      meaning: form.meaning.trim(),
      resultTableName: form.resultTableName.trim(),
      resultFieldName: form.resultFieldName.trim(),
      sourceAssetId: form.sourceAssetId,
      sourceAssetName: form.sourceAssetName || null,
      sourceAssetQualifiedName: form.sourceAssetQualifiedName || null,
      resultFieldId: form.resultFieldId,
      sources: form.sources,
      aggregation,
      semanticState: form.semanticState || "candidate",
      dimension: derivedDimension,
      caliber: form.caliber.trim(),
      caliberFormula: form.caliberFormula.trim(),
      caliberSql: form.caliberSql.trim(),
      path: normalizedPath,
      status: form.status,
      registrar: form.registrar.trim(),
      registeredAt: form.registeredAt.trim(),
    });
  };

  return (
    <div id={INDICATOR_FORM_ID} ref={formRef}>
      <PageHeader
        back={{ onClick: onCancel, text: isEdit ? t("editor.back") : t("editor.backToList") }}
        breadcrumbs={[
          { label: t("menus.indicator", { ns: "navigation" }), onClick: onCancel },
          { label: isEdit ? t("editor.edit") : t("editor.create") },
        ]}
        icon={isEdit ? "edit" : "plus"}
        title={isEdit ? t("editor.edit") : t("editor.create")}
        subtitle={isEdit ? form.id : t("editor.subtitle")}
      />

      <ActionErrorBanner title={t("editor.saveFailed")} message={saveError} />
      <FormErrorSummary
        formId={INDICATOR_FORM_ID}
        errors={errors}
        getFieldLabel={(field) => fieldLabels[field] || t("editor.fieldFallback")}
      />

      <div className="metric-editor-jump" role="group" aria-label={t("workspace.toSection")}>
        {([
          ["metric-basic", t("section.basic")], ["metric-definition", t("section.definition")],
          ["metric-source", t("workspace.references")], ["metric-rules", t("workspace.rules")],
        ] as const).map(([id, label], index) => (
          <Button key={id} variant="tertiary" size="sm" type="button" onClick={() => {
            const section = document.getElementById(id);
            section?.scrollIntoView({ block: "start" });
            section?.focus({ preventScroll: true });
          }}><span>{index + 1}</span>{label}</Button>
        ))}
      </div>
      <div className="form-card" tabIndex={-1} id="metric-basic">
        <h3><Icon name="hash" size={14} />{t("section.basic")}</h3>
        <div className="form-grid">
          <FormField className="fl" formId={INDICATOR_FORM_ID} name="id" label={t("fields.id")} error={errors["id"]}>
            <Input aria-label={t("fields.id")} className={`inp mono${errors["id"] ? " invalid" : ""}`} value={form.id} onChange={(event) => setValue("id", event.target.value)} placeholder={t("placeholder.id")} />
          </FormField>
          <FormField className="fl" formId={INDICATOR_FORM_ID} name="name" label={t("fields.name")} error={errors["name"]}>
            <Input aria-label={t("fields.name")} className={`inp${errors["name"] ? " invalid" : ""}`} value={form.name} onChange={(event) => setValue("name", event.target.value)} placeholder={t("placeholder.name")} />
          </FormField>
          <FormField className="fl" formId={INDICATOR_FORM_ID} name="registrar" label={t("fields.registrar")} error={errors["registrar"]}>
            <Input aria-label={t("fields.registrar")} className={`inp${errors["registrar"] ? " invalid" : ""}`} value={form.registrar} onChange={(event) => setValue("registrar", event.target.value)} placeholder={t("placeholder.registrar")} />
          </FormField>
          <FormField className="fl" formId={INDICATOR_FORM_ID} name="registeredAt" label={t("fields.registeredAt")} error={errors["registeredAt"]}>
            <Input aria-label={t("fields.registeredAt")} className={`inp mono${errors["registeredAt"] ? " invalid" : ""}`} value={form.registeredAt} onChange={(event) => setValue("registeredAt", event.target.value)} placeholder={t("placeholder.date")} />
          </FormField>
          <div className="fl">
            <label>{t("fields.status")}</label>
            <BinaryStatusToggle mode="status" value={form.status} onChange={(value) => setValue("status", normalizeStatus(value))} />
          </div>
        </div>
      </div>

      <div className="form-card" tabIndex={-1} id="metric-definition">
        <h3><Icon name="info" size={14} />{t("section.definition")}</h3>
        <div className="form-grid">
          <div className="fl full">
            <label>{t("fields.meaning")}</label>
            <Textarea aria-label={t("fields.meaning")} className="ta" value={form.meaning} onChange={(event) => setValue("meaning", event.target.value)} placeholder={t("placeholder.meaning")} />
          </div>
        </div>
      </div>

      <div className="form-card" tabIndex={-1} id="metric-source">
        <h3><Database size={16} aria-hidden />{t("workspace.references")}</h3>
        <div className="form-grid">
          <div className="fl full">
            <label>{t("fields.sourceReferences")}</label>
            {form.sources.length > 0 && <div className="match-hint">{t("source.searchHint")}</div>}
            {form.sources.map((source, index) => {
              const tableTitle = t("source.tableNumber", { number: index + 1 });
              const fieldTitle = t("source.fieldNumber", { number: index + 1 });
              const invalidTable = invalidSource?.index === index && invalidSource.table;
              const invalidField = invalidSource?.index === index && !invalidSource.table;
              const showTables = options.tableRow === index;
              const showFields = options.fieldRow?.index === index && options.fieldRow.assetId === source.assetId;
              const tableItems = showTables ? tables.items.filter(tableSelectable) : [];
              const fieldItems = showFields ? fields.items.filter(f => !isRedactedReference(f.name)) : [];
              const selectedTable = options.picked.get(index) ?? options.tableLabels.get(source.assetId ?? 0);
              const selectedField = options.selectedField(source);
              const tableSnapshot = source.qualifiedName || [source.schemaName, source.tableName].filter(Boolean).join(".") || t("source.unknown");
              const savedTableLabel = selectedTable ? assetLabel(selectedTable)
                : !options.selectedTables.resolved?.has(source.assetId ?? 0) && source.availability === "available" ? tableSnapshot
                : t("source.unresolved", { name: tableSnapshot });
              const extraAsset = source.assetId != null && !tableItems.some(item => item.assetId === source.assetId)
                ? [{ label: savedTableLabel, value: source.assetId }]
                : [];
              const extraField = source.fieldId != null && !fieldItems.some(item => item.fieldId === source.fieldId)
                ? [{ label: selectedField ? fieldLabel(selectedField)
                  : source.availability === "available" && source.fieldName && !options.missingField(source)
                    ? [source.fieldCn, source.fieldName].filter(Boolean).join(" · ")
                  : t("source.unresolved", { name: source.fieldName || t("source.currentField") }), value: source.fieldId }]
                : [];
              return (
                <div className="form-grid" key={index}>
                  <div className="fl" {...(invalidTable ? sourceMarker : {})}>
                    <label htmlFor={`indicator-source-table-${index}`}>{tableTitle}</label>
                    <Select<string | number>
                      key={source.assetId ?? "none"}
                      id={`indicator-source-table-${index}`}
                      aria-label={tableTitle}
                      aria-invalid={invalidTable || undefined}
                      className="inp"
                      onOpenChange={open => { if (open) options.showTables(index); }}
                      items={[
                        { label: t("source.selectTable"), value: "" },
                        ...extraAsset,
                        ...tableItems.map(asset => ({ label: assetLabel(asset), value: asset.assetId })),
                      ]}
                      value={source.assetId ?? ""}
                      placeholder={t("source.selectTable")}
                      onValueChange={value => { if (value !== null) handleSourceAssetChange(index, String(value)); }}
                    />
                    {showTables && <IndicatorSourceSearch title={tableTitle} kind="assets" page={tables}
                      masked={tableItems.length !== tables.items.length} />}
                  </div>
                  <div className="fl" {...(invalidField ? sourceMarker : {})}>
                    <label htmlFor={`indicator-source-field-${index}`}>{t("source.optionalField")}</label>
                    <Select<string | number>
                      key={`${source.assetId}-${source.fieldId}`}
                      id={`indicator-source-field-${index}`}
                      aria-label={fieldTitle}
                      aria-invalid={invalidField || undefined}
                      className="inp"
                      disabled={!positiveCatalogId(source.assetId)}
                      onOpenChange={open => { if (open) options.showFields(index, positiveCatalogId(source.assetId)); }}
                      items={[
                        { label: t("source.wholeTable"), value: "" },
                        ...extraField,
                        ...fieldItems.map(field => ({ label: fieldLabel(field), value: field.fieldId })),
                      ]}
                      value={source.fieldId ?? ""}
                      placeholder={t("source.wholeTable")}
                      onValueChange={value => { if (value !== null) handleSourceFieldChange(index, String(value)); }}
                    />
                    {showFields && <IndicatorSourceSearch title={fieldTitle} kind="fields" page={fields}
                      masked={fieldItems.length !== fields.items.length} />}
                  </div>
                  {source.assetId == null && source.fieldId == null && (source.relationId != null || source.tableName || source.qualifiedName || source.fieldName) && (
                    <div className="fl full match-hint">
                      {t("source.unresolved", { name: [tableSnapshot, source.fieldName].filter(Boolean).join(" · ") })}
                    </div>
                  )}
                  {invalidSource?.index === index && (
                    <div className="fl full match-hint" role="alert" style={{ color: "var(--danger)" }}>{errors["sources"]}</div>
                  )}
                  <div className="fl full">
                    <button
                      className="btn"
                      type="button"
                      onClick={() => {
                        options.remove(index);
                        const sources = form.sources.filter((_, sourceIndex) => sourceIndex !== index);
                        const first = sources[0];
                        setValues({
                          sources,
                          sourceAssetId: first?.assetId || null,
                          resultFieldId: first?.fieldId || null,
                          resultTableName: first?.tableName || (sources.length ? "" : form.resultTableName),
                          resultFieldName: first?.fieldName || (sources.length ? "" : form.resultFieldName),
                          sourceAssetName: first?.tableName || "",
                          sourceAssetQualifiedName: first?.qualifiedName || "",
                        });
                      }}
                    >{t("source.remove")}</button>
                  </div>
                </div>
              );
            })}
            <button
              className="btn"
              type="button"
              onClick={() => {
                options.showTables(form.sources.length);
                setValues({ sources: [...form.sources, {
                  assetId: null, fieldId: null, tableName: "", schemaName: "", qualifiedName: "",
                  fieldName: "", availability: "unknown",
                }] });
              }}
            >{t("source.add")}</button>
            {form.sources.length > 0 && <>
              <SourceRetry kind="assets" error={options.selectedTables.error} retry={options.selectedTables.retry} />
              <SourceRetry kind="fields" error={options.selectedFields.error} retry={options.selectedFields.retry} />
            </>}
          </div>
          {!form.sources.length ? <>
            <div className="fl">
              <label>{t("fields.tableSnapshot")}</label>
              <Input aria-label={t("fields.tableSnapshot")} className="inp mono" value={form.resultTableName} onChange={(event) => setValue("resultTableName", event.target.value)} placeholder={t("placeholder.table")} />
            </div>
            <div className="fl">
              <label>{t("fields.fieldSnapshot")}</label>
              <Input aria-label={t("fields.fieldSnapshot")} className="inp mono" value={form.resultFieldName} onChange={(event) => setValue("resultFieldName", event.target.value)} placeholder={t("placeholder.field")} />
            </div>
          </> : null}
        </div>
      </div>

      <div className="form-card" tabIndex={-1} id="metric-rules">
        <h3><Formula size={16} aria-hidden />{t("workspace.rules")}</h3>
        <div className="form-grid">
          <div className="fl">
            <label>{t("fields.aggregation")}</label>
            <Select<string> aria-label={t("fields.aggregation")} className="inp mono" placeholder={t("placeholder.aggregation")} items={[{ label: t("placeholder.aggregation"), value: "" }, ...INDICATOR_AGGREGATION_OPTIONS.map((value) => ({ label: value, value }))]} value={form.aggregation || ""} onValueChange={(value) => setValue("aggregation", value || "")} />
          </div>
          <div className="fl">
            <label>{t("fields.lifecycle")}</label>
            <Select<string> aria-label={t("fields.lifecycle")} className="inp" items={SEMANTIC_STATE_OPTIONS.map((value) => ({ label: t(`catalog.indicator.lifecycle.${value}`, { ns: "common" }), value }))} value={form.semanticState || null} onValueChange={(value) => setValue("semanticState", value || form.semanticState)} />
          </div>
          <div className="fl">
            <label>{t("fields.definition")}</label>
            <Input aria-label={t("fields.definition")} className="inp" value={form.caliber} onChange={(event) => setValue("caliber", event.target.value)} placeholder={t("placeholder.definition")} />
          </div>
          <div className="fl full">
            <label>{t("fields.formula")}</label>
            <Textarea aria-label={t("fields.formula")} className="ta mono" value={form.caliberFormula} onChange={(event) => setValue("caliberFormula", event.target.value)} placeholder={t("placeholder.formula")} />
          </div>
          <div className="fl full">
            <label>{t("fields.sql")}</label>
            <Textarea aria-label={t("fields.sql")} className="ta mono" value={form.caliberSql} onChange={(event) => setValue("caliberSql", event.target.value)} placeholder={t("placeholder.sql")} />
          </div>
          <div
            id={pathFieldMarkerId}
            className="fl"
            data-form-field="path"
            tabIndex={-1}
          >
            <label id={`${pathFieldMarkerId}-label`}>{t("fields.path")}</label>
            <IndicatorPathCascader
              value={form.path}
              options={pathOptions}
              loading={pathLoading}
              error={pathError}
              onChange={handlePathChange}
              invalid={Boolean(errors["path"])}
              aria-invalid={errors["path"] ? "true" : undefined}
              aria-describedby={pathDescribedBy}
              aria-labelledby={`${pathFieldMarkerId}-label`}
            />
            {errors["path"] ? (
              <div id={pathValidationErrorId} className="match-hint" role="alert" style={{ color: "var(--danger)" }}>
                {errors["path"]}
              </div>
            ) : null}
            {pathError ? (
              <div id={pathConfigErrorId} className="match-hint" role="alert" style={{ color: "var(--danger)" }}>
                {pathError}{" "}
                <button className="btn" type="button" onClick={() => setPathRetryRevision((revision) => revision + 1)}>{t("path.retry")}</button>
              </div>
            ) : null}
            {!pathLoading && !pathError && form.path.trim() && !getIndicatorDimensionFromPath(form.path) ? (
              <div className="match-hint">
                {t("path.unmatched")}
              </div>
            ) : null}
          </div>
        </div>
      </div>

      <details className="metric-preview" onToggle={event => {
        const panel = event.currentTarget;
        if (panel.open) panel.scrollIntoView({ block: "nearest" });
      }}>
        <summary><Eye size={17} aria-hidden />{t("workspace.definitionPreview")}<CaretDown size={15} aria-hidden /></summary>
        <p>{t("workspace.previewNote")}</p>
        <dl>
          <dt>{t("fields.name")}</dt><dd>{form.name || "—"}</dd>
          <dt>{t("fields.definition")}</dt><dd>{form.caliber || "—"}</dd>
          <dt>{t("fields.formula")}</dt><dd>{form.caliberFormula || "—"}</dd>
          <dt>{t("fields.aggregation")}</dt><dd>{form.aggregation || "—"}</dd>
          <dt>{t("fields.path")}</dt><dd>{form.path || "—"}</dd>
        </dl>
      </details>

      <FormActionBar
        note={isEdit ? t("editor.saveEditHint") : t("editor.saveNewHint")}
        onCancel={() => isDirty ? setConfirmDiscard(true) : onCancel()}
        onSave={submit}
        saving={saveBusy}
        saveText={isEdit ? t("editor.saveEdit") : t("editor.saveNew")}
      />

      <ConfirmDialog
        open={confirmDiscard}
        title={t("shared.discardTitle", { ns: "common" })}
        content={t("shared.discardBody", { ns: "common" })}
        confirmText={t("shared.discard", { ns: "common" })}
        cancelText={t("shared.continueEditing", { ns: "common" })}
        onCancel={() => setConfirmDiscard(false)}
        onConfirm={() => {
          setConfirmDiscard(false);
          onCancel();
        }}
      />

      {isEdit && initial ? (
        <DangerZone
          description={t("editor.deleteHint")}
          actions={[
            {
              key: "delete-indicator",
              label: t("editor.delete"),
              icon: "trash",
              danger: true,
              onClick: () => onDelete(initial.id),
            },
          ]}
        />
      ) : null}
    </div>
  );
}
