import { i18n } from "../../i18n/index.ts";
import { isValidLatestOutputTime } from "../../utils/push.ts";
import { getFrequencyParamConfig, ID_RE, SYSTEM_ID_RE } from "./pushConstants.ts";

let pushFieldSeed = 0;

export interface PushOptionField {
  _key: string;
  name: string;
  cn: string;
  meaning: string;
  src: string;
  type: string;
}

export type PushField = PushOptionField;

export interface PushJobLike {
  cn?: string | undefined;
  sourceFileName?: string | undefined;
  targetFileName?: string | undefined;
  sourcePath?: string | undefined;
  targetPath?: string | undefined;
  freqType?: string | undefined;
  freq?: string | undefined;
  enabled?: boolean | undefined;
}

export interface PushSystemForm {
  id: string;
  name: string;
  abbr: string;
  host: string;
  port: string | number;
  importanceLevel: string;
  latestOutputTime: string;
}

export interface PushJobForm {
  cn: string;
  sourceFileName: string;
  freqType: string;
  freq: string;
}

export interface FieldValidationErrors {
  name?: boolean | undefined;
  cn?: boolean | undefined;
}

export interface JobValidationResult {
  errors: string[];
  fieldErrors: Record<string, FieldValidationErrors>;
  /** Safe local messages keyed by the controls that can correct each error. */
  formFields: Record<string, string>;
}

export function defaultFreqParam(freqType: string): string {
  const config = getFrequencyParamConfig(freqType);
  return config?.options[0]?.value || "";
}

export function formatFreq(job: PushJobLike = {}, t = i18n.getFixedT(null, "push")): string {
  const type = job.freqType || "";
  const param = job.freq || "";
  const config = getFrequencyParamConfig(type);
  if (!config) return type;
  if (type === "每月")
    return param === "LAST" ? t("schedule.monthEnd") : param ? t("schedule.monthlyDay", { day: param }) : type;
  const matched = config.options.find((item) => item.value === param);
  if (type === "每周") return matched ? t("schedule.weeklyDay", { day: t(matched.labelKey) }) : type;
  return matched ? t(matched.labelKey, { minutes: param }) : type;
}

export function createPushField(): PushField {
  return {
    _key: `push_field_${++pushFieldSeed}`,
    name: "",
    cn: "",
    meaning: "",
    src: "DWM",
    type: "string",
  };
}

export function normalizePushFields(
  fields: readonly Partial<PushField>[] | null | undefined,
): PushField[] {
  return (fields || []).map((field) => ({
    _key: field._key || `push_field_${++pushFieldSeed}`,
    name: field.name || "",
    cn: field.cn || "",
    meaning: field.meaning || "",
    src: field.src || "DWM",
    type: field.type || "string",
  }));
}

export function isRenameJob(job: PushJobLike | null | undefined): boolean {
  return Boolean(
    job?.sourceFileName &&
      job?.targetFileName &&
      job.sourceFileName !== job.targetFileName,
  );
}

export function formatRenameHint(job: PushJobLike | null | undefined): string {
  if (!isRenameJob(job)) return "";
  return `${job?.sourceFileName} → ${job?.targetFileName}`;
}

export function validateSystem(
  form: PushSystemForm,
  existingIds: readonly string[],
  oldId: string,
  t = i18n.getFixedT(null, "push"),
): string[] {
  const errors: string[] = [];
  const normalizedId = form.id.trim();

  if (!form.name.trim()) errors.push(t("validation.systemName"));
  if (!normalizedId) {
    errors.push(t("validation.systemId"));
  } else if (!SYSTEM_ID_RE.test(normalizedId)) {
    errors.push(t("validation.idFormat"));
  } else if (existingIds.some((id) => id === normalizedId && id !== oldId)) {
    errors.push(t("validation.duplicateId", { id: normalizedId }));
  }
  if (!form.abbr.trim()) errors.push(t("validation.abbr"));
  if (!form.host.trim()) errors.push(t("validation.host"));
  if (!String(form.port).trim() || Number.isNaN(Number(form.port))) {
    errors.push(t("validation.port"));
  }
  if (
    form.importanceLevel === "important" &&
    form.latestOutputTime.trim() &&
    !isValidLatestOutputTime(form.importanceLevel, form.latestOutputTime)
  ) {
    errors.push(t("validation.deadline"));
  }
  return errors;
}

export function validateJob(
  form: PushJobForm,
  fields: readonly PushField[],
  t = i18n.getFixedT(null, "push"),
): JobValidationResult {
  const errors: string[] = [];
  const fieldErrors: Record<string, FieldValidationErrors> = {};
  const formFields: Record<string, string> = {};

  if (!form.cn.trim()) {
    const message = t("validation.jobName");
    errors.push(message);
    formFields["cn"] = message;
  }
  if (!form.sourceFileName.trim()) {
    const message = t("validation.sourceFile");
    errors.push(message);
    formFields["sourceFileName"] = message;
  }
  const freqConfig = getFrequencyParamConfig(form.freqType);
  if (freqConfig && !form.freq) {
    const message = t("validation.frequency", { label: t(freqConfig.labelKey) });
    errors.push(message);
    formFields["freq"] = message;
  }
  if (!fields.length) {
    const message = t("validation.fields");
    errors.push(message);
    formFields["fields"] = message;
  }

  const fieldNames = new Set<string>();
  fields.forEach((field) => {
    const rowErrors: FieldValidationErrors = {};
    const normalizedName = field.name.trim();
    const namePath = `fields.${field._key}.name`;
    if (!normalizedName) {
      rowErrors.name = true;
      formFields[namePath] = t("validation.fieldName");
    } else if (!ID_RE.test(normalizedName)) {
      rowErrors.name = true;
      formFields[namePath] = t("validation.fieldFormat");
    } else if (fieldNames.has(normalizedName)) {
      rowErrors.name = true;
      formFields[namePath] = t("validation.duplicateField");
    } else {
      fieldNames.add(normalizedName);
    }
    if (!field.cn.trim()) {
      rowErrors.cn = true;
      formFields[`fields.${field._key}.cn`] = t("validation.fieldCn");
    }
    if (Object.keys(rowErrors).length) fieldErrors[field._key] = rowErrors;
  });
  if (Object.keys(fieldErrors).length) {
    errors.push(t("validation.fieldRows"));
  }
  return { errors, fieldErrors, formFields };
}

export function getJobFormFieldLabel(
  fieldPath: string,
  fields: readonly Pick<PushField, "_key">[],
  freqType: string,
  t = i18n.getFixedT(null, "push"),
): string {
  if (fieldPath === "cn") return t("job.name");
  if (fieldPath === "sourceFileName") return t("job.sourceFile");
  if (fieldPath === "freq") return t(getFrequencyParamConfig(freqType)?.labelKey ?? "schedule.detail");
  if (fieldPath === "fields") return t("field.list");

  for (const [index, field] of fields.entries()) {
    const prefix = `fields.${field._key}.`;
    if (!fieldPath.startsWith(prefix)) continue;
    const rowField = fieldPath.slice(prefix.length);
    if (rowField === "name") return t("field.rowName", { row: index + 1 });
    if (rowField === "cn") return t("field.rowCn", { row: index + 1 });
    return t("field.info");
  }
  return t("field.formField");
}
