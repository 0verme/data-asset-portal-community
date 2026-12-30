import { RemoteDiagnosticError } from "../../api/http.ts";
import { remoteDiagnosticMessage } from "../../utils/remoteDiagnosticMessage.ts";
import { getErrorMessage } from "../../utils/ui.ts";
import { validateUnloadSchedule, type ScheduleField, type ScheduleIssue } from "../../data/unloadSchedule.ts";
import type { TFunction } from "i18next";
import type { UpstreamFieldKey } from "./upstreamFieldContract.ts";

type ClientMessageKey = "error.required" | "editor.dbPrompt" | ScheduleIssue["message"]["key"];
type SaveMessageKey = "error.duplicate" | "error.retry" | "error.generic";
type UpstreamField = UpstreamFieldKey | "form";
type FieldPath = UpstreamField | ScheduleField;

export interface UpstreamFormError {
  field: FieldPath | null;
  message:
    | { key: ClientMessageKey | "error.generic" }
    | { key: "editor.legacy"; value: string }
    | { key: "manualCodeTable.validation.entryStatus" | "manualCodeTable.validation.serverField"; ns: "dictionary" }
    | { text: string };
  diagnostic?: string;
}

export interface UpstreamApiErrorResult {
  fieldErrors: UpstreamFormError[];
  messageKey: SaveMessageKey | null;
  diagnostic: string | RemoteDiagnosticError;
  // Keep the server's details independently of the deduplicated UI errors.
  rawDetails: readonly unknown[];
}

type UnknownRecord = Record<string, unknown>;

const FIELD_ALIASES: Readonly<Record<string, UpstreamField>> = Object.freeze({
  body: "form",
  db_type: "dbType",
  dept_name: "dept",
  host_name: "host",
  status_code: "status",
  system_id: "id",
  unload_times: "unloadTimes",
  unload_interval: "unloadInterval",
});

const KNOWN_FIELDS = new Set<UpstreamField>([
  "form",
  "id",
  "abbr",
  "name",
  "dbType",
  "owner",
  "dept",
  "status",
  "host",
  "db",
  "schema",
  "unloadTimes",
  "unloadInterval",
]);

const FIELD_PATH_PATTERN = /^([A-Za-z_$][\w$]*)(?:\[(\d+)\]|\.(\d+))?$/;
const DETAIL_FIELD_PATTERN = /^([A-Za-z_$][\w$]*(?:\[\d+\]|\.\w+)?)\s*[:：]\s*(.+)$/;
const INTERNAL_FIELD_PATTERN = /\b(?:id|abbr|name|dbType|owner|dept|status|host|db|schema|unloadTimes|unloadInterval|minutes|startTime|endTime|body)\b/i;
const TECHNICAL_ERROR_PATTERN = /\b(?:is required|is not allowed|field required|validation(?: error| failed)?|422)\b/i;

function asRecord(value: unknown): UnknownRecord | null {
  return value && typeof value === "object" && !Array.isArray(value)
    ? value as UnknownRecord
    : null;
}

function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : String(value ?? "").trim();
}

function diagnosticText(value: unknown): string {
  return typeof value === "string" && value.trim() ? value : "";
}

function baseField(field: string | null): string {
  return field?.split(/\.|\[/)[0] || "";
}

function normalizeFieldPath(value: unknown): FieldPath | null {
  const rawField = text(value);
  if (!rawField) return null;
  if (rawField === "unloadInterval.minutes" || rawField === "unloadInterval.startTime" || rawField === "unloadInterval.endTime") {
    return rawField;
  }

  const match = FIELD_PATH_PATTERN.exec(rawField);
  if (!match) return null;

  const rawBase = match[1];
  if (!rawBase) return null;
  const canonicalBase = FIELD_ALIASES[rawBase] || rawBase as UpstreamField;
  if (!KNOWN_FIELDS.has(canonicalBase)) return null;

  const index = match[2] ?? match[3];
  if (index === undefined) return canonicalBase;
  return canonicalBase === "unloadTimes" ? `unloadTimes[${Number(index)}]` : null;
}

function getApiError(error: unknown): UnknownRecord | null {
  const errorRecord = asRecord(error);
  const payload = asRecord(errorRecord?.["payload"]);
  return asRecord(payload?.["error"]);
}

function getErrorDetails(error: unknown): unknown[] {
  const details = getApiError(error)?.["details"];
  return Array.isArray(details) ? details : [];
}

function getErrorCode(error: unknown): string {
  return text(getApiError(error)?.["code"]).toUpperCase();
}

export function upstreamErrorMessage(error: unknown, fallback: string, t: TFunction<"upstream">): string {
  if (error instanceof RemoteDiagnosticError) {
    const payload = "payload" in error ? error.payload : undefined;
    return getErrorMessage({ payload }, remoteDiagnosticMessage(error, t));
  }
  return getErrorMessage(error, fallback);
}

export function formatSaveDiagnostic(error: UpstreamApiErrorResult, t: TFunction<"upstream">): string {
  return typeof error.diagnostic === "string" ? error.diagnostic : remoteDiagnosticMessage(error.diagnostic, t);
}

function getRawErrorMessage(error: unknown): string | RemoteDiagnosticError {
  if (error instanceof RemoteDiagnosticError) return error;
  const errorRecord = asRecord(error);
  const apiError = getApiError(error);
  return diagnosticText(apiError?.["message"]) || diagnosticText(errorRecord?.["message"]);
}

function fieldGuidance(field: FieldPath | null, message: string): UpstreamFormError["message"] {
  if (!field || field === "form") return { key: "error.generic" };
  if (field === "unloadInterval.minutes") return { key: "error.minutes" };
  if (field === "unloadInterval.endTime" && /after|greater|later|window/i.test(message)) return { key: "error.window" };
  if (field === "unloadInterval.startTime" || field === "unloadInterval.endTime") return { key: "error.timeFormat" };
  if (field === "unloadInterval") return { key: /conflict|unloadTimes|together|fixed times/i.test(message) ? "error.conflict" : "error.invalidFormat" };
  if (baseField(field) === "unloadTimes") {
    if (/with an interval/i.test(message)) return { key: "error.conflict" };
    if (/at least one time|contain at least|error\.noTimes/i.test(message)) return { key: "error.noTimes" };
    if (/time format|hh:mm|error\.timeFormat/i.test(message)) return { key: "error.timeFormat" };
  }
  if (/is required|field required|must not be empty|cannot be empty|不能为空/i.test(message)) {
    return { key: field === "dbType" ? "editor.dbPrompt" : "error.required" };
  }
  if (/not allowed|not permitted|must be one of|invalid enum/i.test(message)) {
    if (field === "status") return { key: "manualCodeTable.validation.entryStatus", ns: "dictionary" };
    const value = field === "dbType" || field === "dept"
      ? message.match(/(?:not allowed|not permitted)\s*:\s*(.+)$/i)?.[1]?.trim() ?? ""
      : "";
    return { key: "editor.legacy", value };
  }
  if (field === "status" && /invalid/i.test(message)) {
    return { key: "manualCodeTable.validation.entryStatus", ns: "dictionary" };
  }
  if (/format.*invalid|invalid format/i.test(message)) return { key: "error.invalidFormat" };
  if (/[\u4e00-\u9fff]/.test(message) && !INTERNAL_FIELD_PATTERN.test(message) && !TECHNICAL_ERROR_PATTERN.test(message)) {
    return { text: message };
  }
  return { key: "manualCodeTable.validation.serverField", ns: "dictionary" };
}

function readDetail(detail: unknown): UpstreamFormError | null {
  const record = asRecord(detail);
  const diagnostic = diagnosticText(typeof detail === "string" ? detail : record?.["message"] ?? record?.["msg"]);
  if (!diagnostic) return null;

  const match = typeof detail === "string" ? DETAIL_FIELD_PATTERN.exec(diagnostic.trim()) : null;
  const path = Array.isArray(record?.["loc"]) ? record["loc"] : [];
  const location = path.at(-2) === "unloadInterval" ? path.slice(-2).join(".") : path.slice().reverse().find(item => typeof item === "string");
  const field = normalizeFieldPath(match?.[1] ?? record?.["field"] ?? location);
  return { field, message: fieldGuidance(field, match?.[2] ?? diagnostic), diagnostic };
}

function uniqueErrors(errors: readonly UpstreamFormError[]): UpstreamFormError[] {
  const seen = new Set<string>();
  return errors.filter((error) => {
    const key = error.field || "form";
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

export function validateUpstreamForm(form: unknown): UpstreamFormError[] {
  const values = asRecord(form) || {};
  const errors: UpstreamFormError[] = [];
  const add = (field: FieldPath, key: ClientMessageKey): void => {
    errors.push({ field, message: { key } });
  };
  const value = (key: string): string => text(values[key]);

  if (!value("id")) add("id", "error.required");
  if (!value("abbr")) add("abbr", "error.required");
  if (!value("name")) add("name", "error.required");
  if (!value("dbType")) add("dbType", "editor.dbPrompt");
  if (!value("host")) add("host", "error.required");
  errors.push(...validateUnloadSchedule(values["unloadTimes"], values["unloadInterval"]));

  return errors;
}

export function normalizeUpstreamApiError(error: unknown): UpstreamApiErrorResult {
  const details = getErrorDetails(error);
  const fieldErrors = uniqueErrors(details.map(readDetail).filter(error => error !== null));
  const diagnostic = getRawErrorMessage(error);
  const code = getErrorCode(error);
  const messageKey = fieldErrors.length ? null
    : code === "UPSTREAM_SYSTEM_ALREADY_EXISTS" ? "error.duplicate"
    : code === "UPSTREAM_DATA_SOURCE_ERROR" ? "error.retry" : "error.generic";
  return { fieldErrors, messageKey, diagnostic, rawDetails: details };
}

export function mergeUpstreamFieldErrors(
  clientErrors: readonly UpstreamFormError[],
  serverErrors: readonly UpstreamFormError[],
): UpstreamFormError[] {
  return uniqueErrors([...clientErrors, ...serverErrors]);
}

function fieldLabel(error: UpstreamFormError, t: TFunction<"upstream">): string {
  const field = error.field;
  if (field === "unloadInterval.minutes") return t("fields.minutes");
  if (field === "unloadInterval.startTime") return t("fields.startTime");
  if (field === "unloadInterval.endTime") return t("fields.endTime");
  const key = !field ? "form" : field.startsWith("unloadTimes[") ? "unloadTimes" : field as UpstreamField;
  return t(`fields.${key}`);
}

export function formatUpstreamFieldError(error: UpstreamFormError, t: TFunction<"upstream">): string {
  const { message } = error;
  if ("text" in message) return message.text;
  if ("ns" in message) return t(message.key, { ns: message.ns });
  if (message.key === "editor.legacy") {
    const field = fieldLabel(error, t);
    return `${message.value ? `${field} (${message.value})` : field} — ${t(message.key)}`;
  }
  return t(message.key, { field: fieldLabel(error, t) });
}

export function getUpstreamErrorSummary(errors: readonly UpstreamFormError[], t: TFunction<"upstream">): string[] {
  if (!errors.length) return [];
  return [
    t("error.summary", { total: errors.length }),
    ...new Set(errors.map(error => fieldLabel(error, t))),
  ];
}

export function isSameUpstreamField(left: string | null, right: string): boolean {
  return Boolean(left) && (left === right || baseField(left) === baseField(right));
}

export function scrollToFirstUpstreamError(errors: readonly UpstreamFormError[]): boolean {
  const fieldKeys = new Set<string>(errors.flatMap(({ field }) => field ? [field] : []));
  if (!fieldKeys.size || typeof document === "undefined") return false;

  const fieldElement = Array.from(document.querySelectorAll<HTMLElement>("[data-form-field]")).find((element) => {
    const field = element.getAttribute("data-form-field");
    return field ? fieldKeys.has(field) : false;
  });
  if (!fieldElement) return false;

  fieldElement.scrollIntoView?.({ behavior: "smooth", block: "center" });
  const focusTarget = fieldElement.querySelector<HTMLElement>("input, select, textarea, button, [tabindex]");
  if (focusTarget && typeof focusTarget.focus === "function") {
    try {
      focusTarget.focus({ preventScroll: true });
    } catch {
      focusTarget.focus();
    }
  }
  return true;
}
