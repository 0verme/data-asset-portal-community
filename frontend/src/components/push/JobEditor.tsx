import { useTranslation } from "react-i18next";
import { VITE_API_MODE } from "../../config/apiMode.ts";
import React from "react";

import type { PushJobItem, PushSystemItem } from "../../data/pushSystems.ts";
import { getLegacyAwareOptions, isLegacyDictValue, normalizeDictOptions, type DictOption, type OptionInputItem } from "../../utils/optionUtils.ts";
import { BinaryStatusToggle, ConfirmDialog, DangerZone, FormActionBar, PageHeader } from "../common/index.ts";
import { optionLabel } from "../../utils/ui.ts";
import {
  DEFAULT_DELIMITER_OPTIONS,
  DEFAULT_ENCODING_OPTIONS,
  DEFAULT_FREQ_TYPE_OPTIONS,
  FIELD_TYPE_OPTIONS,
  getFrequencyParamConfig,
} from "./pushConstants.ts";
import {
  createPushField,
  defaultFreqParam,
  formatRenameHint,
  getJobFormFieldLabel,
  isRenameJob,
  normalizePushFields,
  validateJob,
  type FieldValidationErrors,
  type JobValidationResult,
  type PushField,
  type PushJobForm,
} from "./pushUtils.ts";
import { Icon } from "../ui.tsx";
import {
  Button,
  FormErrorSummary,
  FormField,
  focusFirstFormError,
  IconButton,
  Input,
  Select,
  Textarea,
} from "../../ui/index.ts";

interface JobFormData extends PushJobForm {
  id: string;
  sourcePath: string;
  targetPath: string;
  targetFileName: string;
  delimiter: string;
  encoding: string;
  rowCnt: string;
  enabled: boolean;
  desc: string;
}

const JOB_FORM_ID = "push-job-editor-form";
const EMPTY_JOB_VALIDATION: JobValidationResult = {
  errors: [],
  fieldErrors: {},
  formFields: {},
};

function normalizeEnabled(value: string | boolean): boolean {
  return typeof value === "boolean" ? value : value === "enabled";
}

function normalizeSelectOptions(options: readonly OptionInputItem[], currentValue: string): DictOption[] {
  return getLegacyAwareOptions(normalizeDictOptions(options), currentValue);
}

function createForm(
  initial: PushJobItem | null,
  defaults: { delimiter: string; encoding: string; freqType: string },
): JobFormData {
  return {
    id: initial?.id || "",
    cn: initial?.cn || "",
    sourcePath: initial?.sourcePath || "",
    sourceFileName: initial?.sourceFileName || "",
    targetPath: initial?.targetPath || "",
    targetFileName: initial?.targetFileName || initial?.sourceFileName || "",
    freqType: initial?.freqType || defaults.freqType,
    freq: initial?.freq ?? defaultFreqParam(initial?.freqType || defaults.freqType),
    delimiter: initial?.delimiter || defaults.delimiter,
    encoding: initial?.encoding || defaults.encoding,
    rowCnt: initial?.rowCnt || "",
    enabled: initial?.enabled ?? true,
    desc: initial?.desc || "",
  };
}

export interface JobEditorProps {
  mode: "new" | "edit";
  system: Pick<PushSystemItem, "id" | "name" | "abbr">;
  initial?: PushJobItem | null | undefined;
  delimiterOptions?: readonly OptionInputItem[] | undefined;
  encodingOptions?: readonly OptionInputItem[] | undefined;
  freqTypeOptions?: readonly OptionInputItem[] | undefined;
  onSave: (job: PushJobItem, oldId?: string) => void | Promise<unknown>;
  onCancel: () => void;
  onBackToList: () => void;
  onBackToSystem: () => void;
  onBackToJob?: (() => void) | undefined;
  onDelete?: ((jobId: string) => void | Promise<unknown>) | undefined;
}

export function JobEditor({
  mode,
  system,
  initial = null,
  delimiterOptions = DEFAULT_DELIMITER_OPTIONS,
  encodingOptions = DEFAULT_ENCODING_OPTIONS,
  freqTypeOptions = DEFAULT_FREQ_TYPE_OPTIONS,
  onSave,
  onCancel,
  onBackToList,
  onBackToSystem,
  onBackToJob,
  onDelete,
}: JobEditorProps) {
  const { t } = useTranslation("push");
  const [deleteOpen, setDeleteOpen] = React.useState(false);
  const isEdit = mode === "edit";
  const normalizedDelimiterOptions = normalizeDictOptions(delimiterOptions);
  const normalizedEncodingOptions = normalizeDictOptions(encodingOptions);
  const normalizedFreqTypeOptions = normalizeDictOptions(freqTypeOptions);
  const remoteApi = VITE_API_MODE === "remote";
  const defaultFreqType = normalizedFreqTypeOptions[0]?.value || (remoteApi ? "" : DEFAULT_FREQ_TYPE_OPTIONS[0]?.value || "T+1");
  const defaultDelimiter = normalizedDelimiterOptions[0]?.value || (remoteApi ? "" : DEFAULT_DELIMITER_OPTIONS[0]?.value || "|");
  const defaultEncoding = normalizedEncodingOptions[0]?.value || (remoteApi ? "" : DEFAULT_ENCODING_OPTIONS[0]?.value || "UTF-8");
  const defaults = { delimiter: defaultDelimiter, encoding: defaultEncoding, freqType: defaultFreqType };
  const [form, setForm] = React.useState<JobFormData>(() => createForm(initial, defaults));
  const [fields, setFields] = React.useState<PushField[]>(() => (
    initial?.fields?.length ? normalizePushFields(initial.fields) : [createPushField()]
  ));
  const [touched, setTouched] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [validationFocusRequest, setValidationFocusRequest] = React.useState(0);
  const formRef = React.useRef<HTMLDivElement>(null);
  const handledValidationFocusRequestRef = React.useRef(0);
  const initialSnapshotRef = React.useRef(JSON.stringify({ form, fields }));
  const isDirty = initialSnapshotRef.current !== JSON.stringify({ form, fields });
  const oldId = initial?.id || "";
  const deleteInitial = isEdit ? initial : null;

  React.useEffect(() => {
    const nextForm = createForm(initial, defaults);
    const nextFields = initial?.fields?.length ? normalizePushFields(initial.fields) : [createPushField()];
    setForm(nextForm);
    setFields(nextFields);
    setTouched(false);
    setSaving(false);
    initialSnapshotRef.current = JSON.stringify({ form: nextForm, fields: nextFields });
  }, [initial, defaultDelimiter, defaultEncoding, defaultFreqType]);

  const validation = touched ? validateJob(form, fields, t) : EMPTY_JOB_VALIDATION;
  React.useLayoutEffect(() => {
    if (validationFocusRequest <= handledValidationFocusRequestRef.current) return;
    handledValidationFocusRequestRef.current = validationFocusRequest;
    focusFirstFormError(formRef.current, validation.formFields, "auto");
  }, [validation.formFields, validationFocusRequest]);

  const delimiterSelectOptions = normalizeSelectOptions(delimiterOptions, form.delimiter);
  const encodingSelectOptions = normalizeSelectOptions(encodingOptions, form.encoding);
  const freqTypeSelectOptions = normalizeSelectOptions(freqTypeOptions, form.freqType);
  const delimiterLegacy = isLegacyDictValue(delimiterOptions, form.delimiter);
  const encodingLegacy = isLegacyDictValue(encodingOptions, form.encoding);
  const freqTypeLegacy = isLegacyDictValue(freqTypeOptions, form.freqType);

  const setValue = <K extends keyof JobFormData>(key: K, value: JobFormData[K]) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };
  const setSourceFileName = (value: string) => setForm((prev) => {
    const shouldSyncTarget = !prev.targetFileName.trim() || prev.targetFileName === prev.sourceFileName;
    return {
      ...prev,
      sourceFileName: value,
      targetFileName: shouldSyncTarget ? value : prev.targetFileName,
    };
  });
  const setFreqType = (value: string) => setForm((prev) => ({ ...prev, freqType: value, freq: defaultFreqParam(value) }));
  const freqParamConfig = getFrequencyParamConfig(form.freqType);
  const setField = (fieldKey: string, patch: Partial<PushField>) => {
    setFields((prev) => prev.map((field) => (field._key === fieldKey ? { ...field, ...patch } : field)));
  };
  const addField = () => setFields((prev) => [...prev, createPushField()]);
  const deleteField = (fieldKey: string) => setFields((prev) => prev.filter((field) => field._key !== fieldKey));
  const moveField = (index: number, direction: -1 | 1) => {
    const nextIndex = index + direction;
    if (nextIndex < 0 || nextIndex >= fields.length) return;

    setFields((prev) => {
      const current = prev[index];
      const target = prev[nextIndex];
      if (!current || !target) return prev;
      const next = prev.slice();
      next[index] = target;
      next[nextIndex] = current;
      return next;
    });
  };

  const save = async (): Promise<void> => {
    setTouched(true);
    const nextValidation = validateJob(form, fields, t);
    if (nextValidation.errors.length || saving) {
      if (nextValidation.errors.length) {
        setValidationFocusRequest((request) => request + 1);
      }
      return;
    }

    const generatedId = oldId || `JOB_${system.abbr}_${Date.now().toString(36).toUpperCase()}`;
    setSaving(true);
    try {
      await onSave(
        {
          ...(initial || {}),
          ...form,
          id: generatedId,
          cn: form.cn.trim(),
          sourcePath: form.sourcePath.trim() || "-",
          sourceFileName: form.sourceFileName.trim(),
          targetPath: form.targetPath.trim() || "-",
          targetFileName: form.targetFileName.trim() || form.sourceFileName.trim(),
          rowCnt: form.rowCnt.trim() || "-",
          desc: form.desc.trim() || "暂无说明",
          fields: fields.map((field) => ({
            name: field.name.trim(),
            cn: field.cn.trim(),
            meaning: field.meaning.trim(),
            src: field.src.trim() || "DWM",
            type: field.type,
          })),
        },
        oldId || undefined,
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <div id={JOB_FORM_ID} ref={formRef}>
      <PageHeader
        back={{ onClick: onCancel, text: isEdit ? t("nav.back") : t("nav.backSystem") }}
        breadcrumbs={[
          { label: t("system.list"), onClick: onBackToList },
          { label: system.id, onClick: onBackToSystem },
          ...(isEdit ? [{ label: oldId, onClick: onBackToJob }] : []),
          { label: isEdit ? t("job.edit") : t("job.create") },
        ]}
        icon={isEdit ? "edit" : "plus"}
        title={isEdit ? t("job.editTitle") : t("job.newTitle")}
        subtitle={`${system.name} / ${system.id}`}
      />

      <FormErrorSummary
        formId={JOB_FORM_ID}
        errors={validation.formFields}
        getFieldLabel={(field) => getJobFormFieldLabel(field, fields, form.freqType, t)}
        title={t("validation.summary")}
      />

      <div className="form-card">
        <h3><Icon name="file" size={14} />{t("job.fileHeader")}</h3>
        <div className="form-grid">
          <FormField
            className="fl"
            formId={JOB_FORM_ID}
            name="cn"
            label={t("job.name")}
            error={validation.formFields["cn"]}
          >
            <Input aria-label={t("job.name")} className={`inp${validation.formFields["cn"] ? " invalid" : ""}`} value={form.cn} onChange={(event) => setValue("cn", event.target.value)} placeholder={t("placeholder.jobName")} />
          </FormField>
          <div className="fl">
            <label>{t("job.sourcePath")}</label>
            <Input aria-label={t("job.sourcePath")} className="inp mono" value={form.sourcePath} onChange={(event) => setValue("sourcePath", event.target.value)} placeholder={t("placeholder.sourcePath")} />
          </div>
          <FormField
            className="fl"
            formId={JOB_FORM_ID}
            name="sourceFileName"
            label={t("job.sourceFile")}
            error={validation.formFields["sourceFileName"]}
          >
            <Input aria-label={t("job.sourceFile")} className={`inp mono${validation.formFields["sourceFileName"] ? " invalid" : ""}`} value={form.sourceFileName} onChange={(event) => setSourceFileName(event.target.value)} placeholder={t("placeholder.sourceFile")} />
          </FormField>
          <div className="fl">
            <label>{t("job.targetPath")}</label>
            <Input aria-label={t("job.targetPath")} className="inp mono" value={form.targetPath} onChange={(event) => setValue("targetPath", event.target.value)} placeholder={t("placeholder.targetPath")} />
          </div>
          <div className="fl">
            <label>{t("job.targetFile")}</label>
            <Input aria-label={t("job.targetFile")} className="inp mono" value={form.targetFileName} onChange={(event) => setValue("targetFileName", event.target.value)} placeholder={t("placeholder.targetFile")} />
          </div>
          {isRenameJob(form) ? <div className="fl full"><div className="editor-sub mono">{t("job.renameHint", { files: formatRenameHint(form) })}</div></div> : null}
          <div className="fl">
            <label>{t("job.delimiter")}</label>
            <Select<string>
              aria-label={t("job.delimiter")}
              className="sel mono"
              items={delimiterSelectOptions.map((item) => ({ label: optionLabel(item), value: item.value }))}
              value={form.delimiter || null}
              onValueChange={(value) => setValue("delimiter", value || "")}
            />
            {delimiterLegacy ? <div className="editor-sub" style={{ marginTop: 6, color: "var(--warn)" }}>{t("legacy.delimiter")}</div> : null}
          </div>
          <div className="fl">
            <label>{t("job.encoding")}</label>
            <Select<string>
              aria-label={t("job.encoding")}
              className="sel mono"
              items={encodingSelectOptions.map((item) => ({ label: optionLabel(item), value: item.value }))}
              value={form.encoding || null}
              onValueChange={(value) => setValue("encoding", value || "")}
            />
            {encodingLegacy ? <div className="editor-sub" style={{ marginTop: 6, color: "var(--warn)" }}>{t("legacy.encoding")}</div> : null}
          </div>
          <div className="fl">
            <label>{t("job.frequency")}</label>
            <Select<string>
              aria-label={t("job.frequency")}
              className="sel"
              items={freqTypeSelectOptions.map((item) => ({ label: optionLabel(item), value: item.value }))}
              value={form.freqType || null}
              onValueChange={(value) => setFreqType(value || "")}
            />
            {freqTypeLegacy ? <div className="editor-sub" style={{ marginTop: 6, color: "var(--warn)" }}>{t("legacy.frequency")}</div> : null}
          </div>
          {freqParamConfig ? (
            <FormField
              className="fl"
              formId={JOB_FORM_ID}
              name="freq"
              label={t(freqParamConfig.labelKey)}
              error={validation.formFields["freq"]}
            >
              <Select<string>
                aria-label={t(freqParamConfig.labelKey)}
                className={`sel${validation.formFields["freq"] ? " invalid" : ""}`}
                items={freqParamConfig.options.map((item) => ({ label: t(item.labelKey, { minutes: item.value, day: item.value }), value: item.value }))}
                value={form.freq || null}
                onValueChange={(value) => setValue("freq", value || "")}
              />
            </FormField>
          ) : (
            <div className="fl">
              <label>{t("job.frequencyDetails")}</label>
              <Input aria-label={t("job.frequencyDetails")} className="inp" value={t("job.upstreamSchedule")} disabled readOnly />
            </div>
          )}
          <div className="fl">
            <label>{t("job.rows")}</label>
            <Input aria-label={t("job.rows")} className="inp" value={form.rowCnt} onChange={(event) => setValue("rowCnt", event.target.value)} placeholder={t("placeholder.rows")} />
          </div>
          <div className="fl full">
            <label>{t("job.desc")}</label>
            <Textarea aria-label={t("job.desc")} className="ta" value={form.desc} onChange={(event) => setValue("desc", event.target.value)} placeholder={t("placeholder.jobDesc")} />
          </div>
          <div className="fl">
            <label>{t("system.status")}</label>
            <BinaryStatusToggle mode="enabled" value={form.enabled} onChange={(nextValue) => setValue("enabled", normalizeEnabled(nextValue))} />
          </div>
        </div>
      </div>

      <div className="form-card">
        <div className="form-card-head">
          <h3><Icon name="columns" size={14} />{t("field.list")}</h3>
          <span className="form-card-meta">{t("field.total", { count: fields.length })}</span>
        </div>
        <div className="fe-scroll">
          <table className="fields-edit mobile-edit-table">
            <thead>
              <tr>
                <th style={{ width: 34 }}>#</th>
                <th style={{ minWidth: 170 }}>{t("field.name")}</th>
                <th style={{ minWidth: 140 }}>{t("field.cn")}</th>
                <th style={{ minWidth: 200 }}>{t("field.meaning")}</th>
                <th style={{ minWidth: 130 }}>{t("field.source")}</th>
                <th style={{ width: 150 }}>{t("field.type")}</th>
                <th style={{ width: 110 }}></th>
              </tr>
            </thead>
            <tbody>
              {fields.map((field, index) => {
                const rowErrors: FieldValidationErrors = validation.fieldErrors[field._key] || {};

                return (
                  <tr key={field._key}>
                    <td data-label={t("field.position")} className="idx-cell">{index + 1}</td>
                    <td data-label={t("field.name")}>
                      <FormField
                        formId={JOB_FORM_ID}
                        name={`fields.${field._key}.name`}
                        label={t("field.rowName", { row: index + 1 })}
                        hideLabel
                        error={validation.formFields[`fields.${field._key}.name`]}
                      >
                        <Input aria-label={t("field.rowName", { row: index + 1 })} className={`cell-inp mono${rowErrors.name ? " invalid" : ""}`} value={field.name} onChange={(event) => setField(field._key, { name: event.target.value })} placeholder={t("placeholder.fieldName")} />
                      </FormField>
                    </td>
                    <td data-label={t("field.cn")}>
                      <FormField
                        formId={JOB_FORM_ID}
                        name={`fields.${field._key}.cn`}
                        label={t("field.rowCn", { row: index + 1 })}
                        hideLabel
                        error={validation.formFields[`fields.${field._key}.cn`]}
                      >
                        <Input aria-label={t("field.rowCn", { row: index + 1 })} className={`cell-inp${rowErrors.cn ? " invalid" : ""}`} value={field.cn} onChange={(event) => setField(field._key, { cn: event.target.value })} placeholder={t("field.cn")} />
                      </FormField>
                    </td>
                    <td data-label={t("field.meaning")}>
                      <Input aria-label={t("field.meaning")} className="cell-inp" value={field.meaning} onChange={(event) => setField(field._key, { meaning: event.target.value })} placeholder={t("placeholder.meaning")} />
                    </td>
                    <td data-label={t("field.source")}>
                      <Input aria-label={t("field.source")} className="cell-inp" value={field.src} onChange={(event) => setField(field._key, { src: event.target.value })} placeholder={t("field.source")} />
                    </td>
                    <td data-label={t("field.type")}>
                      <Select<string>
                        aria-label={t("field.type")}
                        className="cell-inp mono"
                        items={FIELD_TYPE_OPTIONS.map((item) => ({ label: item, value: item }))}
                        value={field.type || null}
                        onValueChange={(value) => setField(field._key, { type: value || "" })}
                      />
                    </td>
                    <td data-label="">
                      <div className="row-tools">
                        <IconButton aria-label={t("field.moveUp", { field: field.name || index + 1 })} className="icon-btn" disabled={index === 0} icon={<Icon name="up" size={14} />} onClick={() => moveField(index, -1)} size="sm" type="button" variant="tertiary" />
                        <IconButton aria-label={t("field.moveDown", { field: field.name || index + 1 })} className="icon-btn" disabled={index === fields.length - 1} icon={<Icon name="down" size={14} />} onClick={() => moveField(index, 1)} size="sm" type="button" variant="tertiary" />
                        <IconButton aria-label={t("field.remove", { field: field.name || index + 1 })} className="icon-btn danger" disabled={fields.length === 1} icon={<Icon name="trash" size={14} />} onClick={() => deleteField(field._key)} size="sm" type="button" variant="danger" />
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <FormField
          formId={JOB_FORM_ID}
          name="fields"
          label={t("field.list")}
          hideLabel
          error={validation.formFields["fields"]}
        >
          <Button className="add-field" size="sm" type="button" variant="tertiary" onClick={addField}><Icon name="plus" size={14} />{t("field.add")}</Button>
        </FormField>
      </div>

      <FormActionBar
        note={isEdit ? t("job.editNote") : t("job.createNote")}
        onCancel={onCancel}
        onSave={save}
        saving={saving}
        isDirty={isDirty}
      />
      {deleteInitial ? (
        <DangerZone
          description={t("job.deleteWarning")}
          actions={[
            {
              key: "delete-push-job",
              label: t("job.delete"),
              icon: "trash",
              danger: true,
              onClick: () => setDeleteOpen(true),
            },
          ]}
        />
      ) : null}
      {deleteInitial ? (
        <ConfirmDialog
          open={deleteOpen}
          danger
          content={t("job.impact")}
          details={[t("job.checkDependencies"), t("job.rejection")]}
          confirmKeyword={oldId}
          confirmKeywordLabel={t("job.confirmId")}
          onCancel={() => setDeleteOpen(false)}
          onConfirm={() => {
            setDeleteOpen(false);
            return onDelete?.(oldId);
          }}
        />
      ) : null}
    </div>
  );
}
