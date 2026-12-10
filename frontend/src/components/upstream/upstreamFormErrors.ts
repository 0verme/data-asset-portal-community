import { RemoteDiagnosticError } from "../../api/http.ts";
import { remoteDiagnosticMessage } from "../../utils/remoteDiagnosticMessage.ts";
import { getErrorMessage } from "../../utils/ui.ts";
import { isValidTime } from "../common/time.ts";
import type { TFunction } from "i18next";
import type { UpstreamFieldKey } from "./upstreamFieldContract.ts";

type ClientMessageKey = "error.required" | "editor.dbPrompt" | "error.noTimes" | "error.timeFormat";
type SaveMessageKey = "error.duplicate" | "error.retry" | "error.generic";
type UpstreamField = UpstreamFieldKey | "form";
type FieldPath = UpstreamField | `unloadTimes[${number}]`;

export interface UpstreamFormError {
  field: FieldPath | null;
  message: { key: ClientMessageKey } | { diagnostic: string };
}

export interface UpstreamApiErrorResult {
  fieldErrors: UpstreamFormError[];
  messageKey: SaveMessageKey | null;
  diagnostic: string | RemoteDiagnosticError;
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
]);

const FIELD_PATH_PATTERN = /^([A-Za-z_$][\w$]*)(?:\[(\d+)\]|\.(\d+))?$/;
const DETAIL_FIELD_PATTERN = /^([A-Za-z_$][\w$]*(?:\[\d+\]|\.\d+)?)\s*[:：]/;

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
  return field?.split("[")[0] || "";
}

function normalizeFieldPath(value: unknown): FieldPath | null {
  const rawField = text(value);
  if (!rawField) return null;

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

function readDetail(detail: unknown): { field: FieldPath | null; rawMessage: string } {
  if (typeof detail === "string") {
    const rawMessage = diagnosticText(detail);
    const match = DETAIL_FIELD_PATTERN.exec(rawMessage);
    return {
      field: normalizeFieldPath(match?.[1]),
      rawMessage,
    };
  }

  const record = asRecord(detail);
  if (!record) return { field: null, rawMessage: "" };

  const location = Array.isArray(record["loc"]) ? record["loc"].slice().reverse().find((item) => typeof item === "string") : undefined;
  const rawField = record["field"] ?? location;
  const rawMessage = diagnosticText(record["message"] ?? record["msg"]);
  return { field: normalizeFieldPath(rawField), rawMessage };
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
  const unloadTimes = Array.isArray(values["unloadTimes"]) ? values["unloadTimes"] : [];

  if (!value("id")) add("id", "error.required");
  if (!value("abbr")) add("abbr", "error.required");
  if (!value("name")) add("name", "error.required");
  if (!value("dbType")) add("dbType", "editor.dbPrompt");
  if (!value("host")) add("host", "error.required");
  if (!unloadTimes.length) {
    add("unloadTimes", "error.noTimes");
  } else {
    unloadTimes.forEach((item, index) => {
      if (!isValidTime(item)) add(`unloadTimes[${index}]`, "error.timeFormat");
    });
  }

  return errors;
}

export function normalizeUpstreamApiError(error: unknown): UpstreamApiErrorResult {
  const details = getErrorDetails(error);
  const fieldErrors = details.map(readDetail)
    .filter(({ rawMessage }) => Boolean(rawMessage))
    .map(({ field, rawMessage }) => ({ field, message: { diagnostic: rawMessage } }));
  const diagnostic = getRawErrorMessage(error);
  const code = getErrorCode(error);
  const messageKey = fieldErrors.length ? null
    : code === "UPSTREAM_SYSTEM_ALREADY_EXISTS" ? "error.duplicate"
    : code === "UPSTREAM_DATA_SOURCE_ERROR" ? "error.retry" : "error.generic";
  return { fieldErrors, messageKey, diagnostic };
}

export function mergeUpstreamFieldErrors(
  clientErrors: readonly UpstreamFormError[],
  serverErrors: readonly UpstreamFormError[],
): UpstreamFormError[] {
  return uniqueErrors([...clientErrors, ...serverErrors]);
}

function fieldLabel(error: UpstreamFormError, t: TFunction<"upstream">): string {
  const field = error.field;
  const key = !field ? "form" : field.startsWith("unloadTimes[") ? "unloadTimes" : field as UpstreamField;
  return t(`fields.${key}`);
}

export function formatUpstreamFieldError(error: UpstreamFormError, t: TFunction<"upstream">): string {
  return "diagnostic" in error.message
    ? error.message.diagnostic
    : t(error.message.key, { field: fieldLabel(error, t) });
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
