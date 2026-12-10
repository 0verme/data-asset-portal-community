import type { TFunction } from "i18next";
import { normalizeApiError } from "../api/errorNormalizer.ts";
import { RemoteDiagnosticError } from "../api/http.ts";
import { ManualCodeTableClientError } from "../api/manualCodeTableClientError.ts";
import type dictionary from "../i18n/locales/zh-CN/dictionary.json" with { "resolution-mode": "import" };
import { mapApiFormFieldErrors } from "./formFieldErrorMapping.ts";
import { remoteDiagnosticMessage } from "./remoteDiagnosticMessage.ts";
import { getErrorMessage } from "./ui.ts";

type Resources = typeof dictionary.manualCodeTable;

export interface ManualCodeTableFormFieldError {
  field: string;
  key: `validation.${keyof Resources["validation"]}` | `server.${keyof Resources["server"]}` | "form.chooseStyle";
  status?: number | undefined;
}

export function manualApiFormIssues(error: unknown, allowedFields: readonly string[]): ManualCodeTableFormFieldError[] {
  const { kind, status } = normalizeApiError(error);
  return mapApiFormFieldErrors(error, allowedFields).map(({ field }) => ({
    field, status,
    key: field === "form" ? `server.${kind}` : kind === "validation" ? "validation.serverField" : "validation.conflictField",
  }));
}

export function localizeManualFormErrors(issues: ManualCodeTableFormFieldError[], t: TFunction<"dictionary">) {
  return Object.fromEntries(issues.map(({ field, key, status }) => [field, t(`manualCodeTable.${key}`, { status })]));
}

export function manualCodeTableErrorMessage(error: unknown, fallback: keyof Resources["errors"], t: TFunction<"dictionary">) {
  if (error instanceof ManualCodeTableClientError) return t(`manualCodeTable.${error.key}`, { value: error.value });
  if (error instanceof RemoteDiagnosticError) {
    // Keep server details ahead of the localized transport-status fallback.
    const payload = "payload" in error ? error.payload : undefined;
    return getErrorMessage({ payload }, remoteDiagnosticMessage(error, t));
  }
  return getErrorMessage(error, t(`manualCodeTable.errors.${fallback}`));
}
