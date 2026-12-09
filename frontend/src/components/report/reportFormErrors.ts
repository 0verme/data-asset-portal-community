import type { TFunction } from "i18next";
import { i18n } from "../../i18n/index.ts";
import { normalizeApiError } from "../../api/errorNormalizer.ts";
import { mapApiFormFieldErrors } from "../../utils/formFieldErrorMapping.ts";
import type { FormFieldErrors } from "../../ui/formErrors.ts";

export const REPORT_SERVER_FIELD_NAMES = [
  "code",
  "name",
  "type",
  "domain",
  "ownerDept",
  "ownerName",
  "statPeriod",
  "statCaliber",
  "effectiveDate",
  "expireDate",
] as const;

export interface ReportApiFieldErrors {
  fieldErrors: FormFieldErrors;
  hasUnmappedErrors: boolean;
}

type ServerIssueKey = "validation.duplicate" | "validation.server" | "validation.conflict";
export type ReportFieldIssues = Readonly<Record<string, ServerIssueKey>>;

export function reportApiFieldIssues(error: unknown): {
  fieldIssues: ReportFieldIssues;
  hasUnmappedErrors: boolean;
} {
  const normalized = normalizeApiError(error);
  if (normalized.code === "REPORT_ALREADY_EXISTS") {
    return { fieldIssues: { code: "validation.duplicate" }, hasUnmappedErrors: false };
  }
  if (normalized.kind !== "validation" && normalized.kind !== "conflict") {
    return { fieldIssues: {}, hasUnmappedErrors: false };
  }

  const mapped = mapApiFormFieldErrors(error, REPORT_SERVER_FIELD_NAMES);
  const issue = normalized.kind === "validation" ? "validation.server" : "validation.conflict";
  return {
    fieldIssues: Object.fromEntries(mapped.filter(({ field }) => field !== "form").map(({ field }) => [field, issue])),
    hasUnmappedErrors: mapped.some(({ field }) => field === "form"),
  };
}

export function localizeReportFieldIssues(issues: ReportFieldIssues, t: TFunction<"report">): FormFieldErrors {
  return Object.fromEntries(Object.entries(issues).map(([field, key]) => [field, t(key)]));
}

export function mapReportApiFieldErrors(error: unknown): ReportApiFieldErrors {
  const { fieldIssues, hasUnmappedErrors } = reportApiFieldIssues(error);
  return { fieldErrors: localizeReportFieldIssues(fieldIssues, i18n.getFixedT(null, "report")), hasUnmappedErrors };
}

export interface ReportValidationValues {
  code: string;
  name: string;
  type: string;
  domain: string;
  statPeriod: string;
  statCaliber: string;
  ownerDept: string;
  ownerName: string;
  effectiveDate: string;
  expireDate: string;
}

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const REPORT_CODE_RE = /^[A-Z][A-Z0-9_-]{2,63}$/;

/** Map existing ReportEditor local validation rules to their rendered field paths. */
export function validateReportForm(form: ReportValidationValues, t: TFunction<"report"> = i18n.getFixedT(null, "report")): FormFieldErrors {
  const errors: Record<string, string> = {};
  const code = form.code.trim();
  if (!code) errors["code"] = t("validation.codeRequired");
  else if (!REPORT_CODE_RE.test(code.toUpperCase())) {
    errors["code"] = t("validation.codeFormat");
  }

  if (!form.name.trim()) errors["name"] = t("validation.nameRequired");
  if (!form.type.trim()) errors["type"] = t("validation.typeRequired");
  if (!form.domain.trim()) errors["domain"] = t("editor.chooseDomain");
  if (!form.ownerDept.trim()) errors["ownerDept"] = t("validation.departmentRequired");
  if (!form.ownerName.trim()) errors["ownerName"] = t("validation.ownerRequired");
  if (!form.statPeriod.trim()) errors["statPeriod"] = t("editor.choosePeriod");
  if (!form.statCaliber.trim()) errors["statCaliber"] = t("editor.chooseCaliber");

  if (form.effectiveDate.trim() && !DATE_RE.test(form.effectiveDate.trim())) {
    errors["effectiveDate"] = t("validation.effectiveFormat");
  }
  if (form.expireDate.trim() && !DATE_RE.test(form.expireDate.trim())) {
    errors["expireDate"] = t("validation.expireFormat");
  }
  const validEffectiveDate = DATE_RE.test(form.effectiveDate.trim());
  const validExpireDate = DATE_RE.test(form.expireDate.trim());
  if (validEffectiveDate && validExpireDate && form.expireDate.trim() < form.effectiveDate.trim()) {
    errors["expireDate"] = t("validation.dateOrder");
  }
  return errors;
}
