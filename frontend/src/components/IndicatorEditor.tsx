import React from "react";

import { getAssetFields, getAssetTables, type AssetTableField, type AssetTableItem } from "../api/assets.ts";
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
  FormErrorSummary,
  FormField,
  focusFirstFormError,
  formFieldElementId,
  Input,
  Select,
  Textarea,
  type FormFieldErrors,
} from "../ui/index.ts";
import { indicatorErrorMessage, type IndicatorFailure, validateIndicatorForm } from "./indicatorFormErrors.ts";

const INDICATOR_FORM_ID = "indicator-editor-form";
const SEMANTIC_STATE_OPTIONS = ["candidate", "certified", "deprecated"] as const;

interface IndicatorFormData {
  id: string;
  name: string;
  meaning: string;
  resultTableName: string;
  resultFieldName: string;
  sourceAssetId: number | null;
  sourceAssetName: string;
  sourceAssetQualifiedName: string;
  resultFieldId: number | null;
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

function normalizeOptionalId(value: unknown): number | null {
  if (value === undefined || value === null || String(value).trim() === "") return null;
  const normalized = Number(value);
  return Number.isInteger(normalized) && normalized > 0 ? normalized : null;
}

function getAssetOptionId(asset: AssetTableItem): number | null {
  return normalizeOptionalId(asset.assetId ?? asset["asset_id"]);
}

function getFieldOptionId(field: AssetTableField): number | null {
  return normalizeOptionalId(field.fieldId);
}

function assetLabel(asset: AssetTableItem): string {
  const qualifiedName = String(asset["qualifiedName"] || asset["qualified_name"] || "");
  const schema = String(asset["schemaName"] || asset["schema_name"] || asset.schema || qualifiedName.split(".").slice(0, -1).join("."));
  return [asset.cn, schema, asset.name].filter(Boolean).join(" · ");
}

function fieldLabel(field: AssetTableField): string {
  return [field.cn, field.name].filter(Boolean).join(" · ");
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
        assetId: normalizeOptionalId(initial.sourceAssetId),
        fieldId: normalizeOptionalId(initial.resultFieldId),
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
    sourceAssetId: normalizeOptionalId(initial?.sourceAssetId),
    sourceAssetName: String(initial?.sourceAssetName || ""),
    sourceAssetQualifiedName: String(initial?.sourceAssetQualifiedName || ""),
    resultFieldId: normalizeOptionalId(initial?.resultFieldId),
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
    dimension: getIndicatorDimensionFromPath(normalizedPath) || normalizedDimension,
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
  };
  const [confirmDiscard, setConfirmDiscard] = React.useState(false);
  const isEdit = mode === "edit";
  const [form, setForm] = React.useState<IndicatorFormData>(() => createFormState(initial));
  const [touched, setTouched] = React.useState(false);
  const formRef = React.useRef<HTMLDivElement>(null);
  const [validationFocusRequest, setValidationFocusRequest] = React.useState(0);
  const handledFocusRequestRef = React.useRef(0);
  const [pathOptions, setPathOptions] = React.useState<IndicatorPathOptionNode[]>([]);
  const [pathLoading, setPathLoading] = React.useState(false);
  const [pathFailure, setPathFailure] = React.useState<IndicatorFailure | null>(null);
  const pathError = indicatorErrorMessage(pathFailure, t);
  const [assetOptions, setAssetOptions] = React.useState<AssetTableItem[]>([]);
  const [assetLoading, setAssetLoading] = React.useState(false);
  const [assetFailure, setAssetFailure] = React.useState<IndicatorFailure | null>(null);
  const assetError = indicatorErrorMessage(assetFailure, t);
  const [fieldOptions, setFieldOptions] = React.useState<Record<number, AssetTableField[]>>({});
  const [fieldLoading, setFieldLoading] = React.useState(false);
  const [fieldFailure, setFieldFailure] = React.useState<IndicatorFailure | null>(null);
  const fieldError = indicatorErrorMessage(fieldFailure, t);
  const [assetRetryRevision, setAssetRetryRevision] = React.useState(0);
  const [fieldRetryRevision, setFieldRetryRevision] = React.useState(0);
  const [pathRetryRevision, setPathRetryRevision] = React.useState(0);
  const initialSnapshotRef = React.useRef(JSON.stringify(form));
  const isDirty = initialSnapshotRef.current !== JSON.stringify(form);
  const sourceAssetIdKey = Array.from(new Set(form.sources.map((source) => source.assetId).filter((id): id is number => id !== null))).sort((a, b) => a - b).join(",");

  React.useEffect(() => {
    const nextForm = createFormState(initial);
    setForm(nextForm);
    setTouched(false);
    initialSnapshotRef.current = JSON.stringify(nextForm);
  }, [initial]);

  React.useEffect(() => {
    let cancelled = false;

    async function loadAssetOptions(): Promise<void> {
      setAssetLoading(true);
      setAssetFailure(null);
      try {
        const items = await getAssetTables();
        if (!cancelled) {
          setAssetOptions(Array.isArray(items) ? items.filter((item) => getAssetOptionId(item) !== null) : []);
        }
      } catch (error: unknown) {
        if (!cancelled) {
          setAssetFailure({ error, fallback: "error.assets" });
        }
      } finally {
        if (!cancelled) setAssetLoading(false);
      }
    }

    void loadAssetOptions();
    return () => {
      cancelled = true;
    };
  }, [assetRetryRevision]);

  React.useEffect(() => {
    let cancelled = false;
    const assetIds = sourceAssetIdKey ? sourceAssetIdKey.split(",").map(Number) : [];
    if (!assetIds.length) {
      setFieldOptions({});
      setFieldFailure(null);
      setFieldLoading(false);
      return undefined;
    }

    async function loadFieldOptions(): Promise<void> {
      setFieldLoading(true);
      setFieldFailure(null);
      try {
        const entries = await Promise.all(assetIds.map(async (assetId) => [
          assetId,
          await getAssetFields({ assetId }),
        ] as const));
        if (!cancelled) {
          setFieldOptions(Object.fromEntries(entries.map(([assetId, items]) => [assetId, Array.isArray(items) ? items : []])));
        }
      } catch (error: unknown) {
        if (!cancelled) {
          setFieldFailure({ error, fallback: "error.fields" });
        }
      } finally {
        if (!cancelled) setFieldLoading(false);
      }
    }

    void loadFieldOptions();
    return () => {
      cancelled = true;
    };
  }, [sourceAssetIdKey, fieldRetryRevision]);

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

  const fieldOptionsFor = (assetId: number | null) => assetId === null ? [] : fieldOptions[assetId] || [];

  const handlePathChange = (path: string, meta: IndicatorPathChangeMeta) => {
    setValues({
      path,
      dimension: meta.rootDimension || getIndicatorDimensionFromPath(path) || form.dimension,
    });
  };

  const handleSourceAssetChange = (index: number, value: string) => {
    const assetId = normalizeOptionalId(value);
    const selectedAsset = assetOptions.find((item) => getAssetOptionId(item) === assetId);
    const sources = form.sources.map((source, sourceIndex) => sourceIndex === index ? {
      ...source,
      assetId,
      fieldId: null,
      tableName: selectedAsset?.name || "",
      schemaName: String(selectedAsset?.["schemaName"] || selectedAsset?.["schema_name"] || ""),
      qualifiedName: String(selectedAsset?.["qualifiedName"] || selectedAsset?.["qualified_name"] || ""),
      fieldName: "",
      availability: "available" as const,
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
    const fieldId = normalizeOptionalId(value);
    const current = form.sources[index];
    const selectedField = fieldOptionsFor(current?.assetId || null).find((item) => getFieldOptionId(item) === fieldId);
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
    const derivedDimension = getIndicatorDimensionFromPath(normalizedPath) || normalizeIndicatorDimension(form.dimension);
    const aggregation = INDICATOR_AGGREGATION_OPTIONS.includes(form.aggregation as IndicatorAggregation)
      ? form.aggregation
      : null;

    void onSave({
      id: form.id.trim().toUpperCase(),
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

      <div className="form-card">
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

      <div className="form-card">
        <h3><Icon name="info" size={14} />{t("section.definition")}</h3>
        <div className="form-grid">
          <div className="fl full">
            <label>{t("fields.meaning")}</label>
            <Textarea aria-label={t("fields.meaning")} className="ta" value={form.meaning} onChange={(event) => setValue("meaning", event.target.value)} placeholder={t("placeholder.meaning")} />
          </div>
          <div className="fl full">
            <label>{t("fields.sourceReferences")}</label>
            {form.sources.map((source, index) => {
              const currentFields = fieldOptionsFor(source.assetId);
              const extraAsset = source.assetId !== null && !assetOptions.some((item) => getAssetOptionId(item) === source.assetId)
                ? [{ label: t("source.unresolved", { name: source.qualifiedName || [source.schemaName, source.tableName].filter(Boolean).join(".") || source.tableName }), value: source.assetId }]
                : [];
              const extraField = source.fieldId !== null && !currentFields.some((item) => getFieldOptionId(item) === source.fieldId)
                ? [{ label: t("source.unresolved", { name: source.fieldName || t("source.currentField") }), value: source.fieldId }]
                : [];
              return (
                <div className="form-grid" key={`${source.assetId || "new"}-${source.fieldId || "table"}-${index}`}>
                  <div className="fl">
                    <label htmlFor={`indicator-source-table-${index}`}>{t("source.tableNumber", { number: index + 1 })}</label>
                    <Select<string | number>
                      aria-label={t("source.tableNumber", { number: index + 1 })}
                      className="inp"
                      disabled={assetLoading}
                      items={[
                        { label: t("source.selectTable"), value: "" },
                        ...extraAsset,
                        ...assetOptions.flatMap((asset) => {
                          const assetId = getAssetOptionId(asset);
                          return assetId === null ? [] : [{ label: assetLabel(asset) || t("source.unnamedAsset"), value: assetId }];
                        }),
                      ]}
                      value={source.assetId || ""}
                      placeholder={t("source.selectTable")}
                      onValueChange={(value) => handleSourceAssetChange(index, value === null ? "" : String(value))}
                    />
                  </div>
                  <div className="fl">
                    <label htmlFor={`indicator-source-field-${index}`}>{t("source.optionalField")}</label>
                    <Select<string | number>
                      aria-label={t("source.fieldNumber", { number: index + 1 })}
                      className="inp"
                      disabled={!source.assetId || fieldLoading}
                      items={[
                        { label: t("source.wholeTable"), value: "" },
                        ...extraField,
                        ...currentFields.flatMap((field) => {
                          const fieldId = getFieldOptionId(field);
                          return fieldId === null ? [] : [{ label: fieldLabel(field) || t("source.unnamedField"), value: fieldId }];
                        }),
                      ]}
                      value={source.fieldId || ""}
                      placeholder={t("source.wholeTable")}
                      onValueChange={(value) => handleSourceFieldChange(index, value === null ? "" : String(value))}
                    />
                  </div>
                  <div className="fl full">
                    <button
                      className="btn"
                      type="button"
                      onClick={() => {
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
              onClick={() => setValues({ sources: [...form.sources, {
                assetId: null,
                fieldId: null,
                tableName: "",
                schemaName: "",
                qualifiedName: "",
                fieldName: "",
                availability: "unknown",
              }] })}
            >{t("source.add")}</button>
            {assetError ? (
              <div className="match-hint" role="alert" style={{ color: "var(--danger)" }}>
                {assetError}{" "}
                <button className="btn" type="button" onClick={() => setAssetRetryRevision((revision) => revision + 1)}>{t("source.retryAssets")}</button>
              </div>
            ) : null}
            {fieldError ? (
              <div className="match-hint" role="alert" style={{ color: "var(--danger)" }}>
                {fieldError}{" "}
                <button className="btn" type="button" onClick={() => setFieldRetryRevision((revision) => revision + 1)}>{t("source.retryFields")}</button>
              </div>
            ) : null}
            {!assetLoading && !assetError && !assetOptions.length ? <div className="match-hint">{t("source.noStableIds")}</div> : null}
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
