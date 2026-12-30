import assert from "node:assert/strict";
import test from "node:test";

import {
  formatSaveDiagnostic,
  formatUpstreamFieldError,
  getUpstreamErrorSummary,
  mergeUpstreamFieldErrors,
  normalizeUpstreamApiError,
  scrollToFirstUpstreamError,
  validateUpstreamForm,
} from "./upstreamFormErrors.ts";

import { RemoteDiagnosticError } from "../../api/http.ts";
import { i18n, i18nReady } from "../../i18n/index.ts";

await i18nReady;
const zh = i18n.getFixedT("zh-CN", "upstream");
const en = i18n.getFixedT("en-US", "upstream");

const validForm = {
  id: "up_cbs",
  abbr: "CBS",
  name: "商品中心",
  dbType: "PostgreSQL",
  host: "product.source.demo.invalid",
  unloadTimes: ["02:00"],
};

interface TestApiErrorPayload {
  error: {
    code: string;
    message: string;
    details: unknown[];
  };
}

class TestApiError extends Error {
  payload: TestApiErrorPayload;

  constructor(details: unknown[], code: string) {
    super("Upstream validation failed");
    this.payload = {
      error: {
        code,
        message: "Upstream validation failed",
        details,
      },
    };
  }
}

function apiError(
  details: unknown[],
  code = "UPSTREAM_VALIDATION_FAILED",
): TestApiError {
  return new TestApiError(details, code);
}

test("empty upstream fields produce local errors without relying on async state", () => {
  const errors = validateUpstreamForm({ ...validForm, abbr: "" });

  assert.deepEqual(errors.map((item) => item.field), ["abbr"]);
  const [firstError] = errors;
  assert.ok(firstError);
  assert.equal(formatUpstreamFieldError(firstError, zh), "系统简称不能为空");
  assert.equal(formatUpstreamFieldError(firstError, en), "Abbreviation is required");
  assert.deepEqual(validateUpstreamForm(validForm), []);
});

test("multiple local errors keep field order and report the correct count", () => {
  const errors = validateUpstreamForm({
    ...validForm,
    abbr: "",
    dbType: "",
    host: "",
    unloadTimes: [],
  });

  assert.deepEqual(errors.map((item) => item.field), ["abbr", "dbType", "host", "unloadTimes"]);
  assert.deepEqual(getUpstreamErrorSummary(errors, zh), [
    "还有 4 项需要修改",
    "系统简称",
    "数据库类型",
    "JDBC 地址",
    "卸数时间点",
  ]);
});

test("422 details produce localized guidance and retain the original diagnostics separately", () => {
  const result = normalizeUpstreamApiError(apiError([
    { field: "system_id", message: "id is required" },
    { field: "db_type", message: "dbType is not allowed: PostgreSQL" },
    { field: "internalOnlyField", message: "  private diagnostic  " },
    " unloadTimes[2]: time format invalid ",
  ]));
  assert.deepEqual(result.fieldErrors.map(error => error.field), ["id", "dbType", null, "unloadTimes[2]"]);
  assert.deepEqual(result.fieldErrors.map(error => error.diagnostic), [
    "id is required", "dbType is not allowed: PostgreSQL", "  private diagnostic  ", " unloadTimes[2]: time format invalid ",
  ]);
  assert.deepEqual(result.fieldErrors.map(error => formatUpstreamFieldError(error, en)), [
    "System ID is required",
    "Database type (PostgreSQL) — This value is missing from the configured options. Add it or choose another value.",
    "Could not save. Check your entries.",
    "Use HH:mm for unload times",
  ]);
  assert.deepEqual(result.fieldErrors.map(error => formatUpstreamFieldError(error, zh)), [
    "系统标识不能为空", "数据库类型 (PostgreSQL) — 当前值未在码值中维护，请补充码值或重新选择。", "保存失败，请检查填写内容。", "卸数时间点格式必须为 HH:mm",
  ]);
  assert.equal(result.diagnostic, "Upstream validation failed");
});

test("only recognized fields can show baseline-approved server prose verbatim", () => {
  const diagnostic = "此连接暂时不可用";
  const result = normalizeUpstreamApiError(apiError([
    { loc: ["body", "host_name"], msg: diagnostic },
    { field: "private", message: diagnostic },
    { field: "schema", message: "内部 schema 信息" },
    { field: "dept", message: "validation failed 内部信息" },
  ]));
  for (const t of [zh, en]) {
    assert.deepEqual(result.fieldErrors.map(error => formatUpstreamFieldError(error, t)), [
      diagnostic, t("error.generic"),
      t("manualCodeTable.validation.serverField", { ns: "dictionary" }),
      t("manualCodeTable.validation.serverField", { ns: "dictionary" }),
    ]);
  }
});

test("server validation uses the baseline field and reason to select guidance", () => {
  const result = normalizeUpstreamApiError(apiError([
    { field: "dbType", message: "field required" },
    { field: "status_code", message: "invalid state" },
    { field: "unload_times", message: "must contain at least one time" },
    "dept_name: not permitted: HR",
    { field: "host", message: "内部连接 invalid format" },
    { field: "body", message: "内部参数" },
  ]));
  assert.deepEqual(result.fieldErrors.map(error => formatUpstreamFieldError(error, en)), [
    "Select a database type", "Invalid status.", "Keep at least one unload time",
    "Business department (HR) — This value is missing from the configured options. Add it or choose another value.",
    "Invalid format for JDBC address", "Could not save. Check your entries.",
  ]);
});

test("deduplicates UI guidance without losing raw details or format-specific errors", () => {
  const details = [
    { field: "id", message: "id format is invalid" },
    { field: "id", message: "invalid prefix: DB_004" },
    { field: "internalFieldOne", message: "  internal diagnostic one  " },
    { field: "internalFieldTwo", message: "internal diagnostic two" },
  ];
  const result = normalizeUpstreamApiError(apiError(details));
  assert.deepEqual(result.rawDetails, details);
  assert.deepEqual(result.fieldErrors.map(error => formatUpstreamFieldError(error, en)), [
    "Invalid format for System ID", "Could not save. Check your entries.",
  ]);
  assert.deepEqual(result.fieldErrors.map(error => formatUpstreamFieldError(error, zh)), [
    "系统标识格式不正确", "保存失败，请检查填写内容。",
  ]);
});

test("only typed transport failures are retranslated when a save error is already visible", () => {
  const transport = new RemoteDiagnosticError({ code: "htmlInsteadOfJson" });
  const local = normalizeUpstreamApiError(transport);
  const raw = normalizeUpstreamApiError(new Error(transport.message));
  assert.match(formatSaveDiagnostic(local, en), /returned HTML instead of JSON/);
  assert.equal(formatSaveDiagnostic(raw, en), transport.message);
  assert.equal(formatSaveDiagnostic(normalizeUpstreamApiError(new Error("  JDBC E042  ")), en), "  JDBC E042  ");
});

test("known server codes retain a localizable key alongside the original diagnostic", () => {
  const result = normalizeUpstreamApiError(apiError([], "UPSTREAM_SYSTEM_ALREADY_EXISTS"));
  assert.equal(result.messageKey, "error.duplicate");
  assert.equal(result.diagnostic, "Upstream validation failed");
  assert.equal(en(result.messageKey), "This system ID already exists. Enter another ID and retry.");
});

test("client errors take priority over backend errors for the same field", () => {
  const clientErrors = validateUpstreamForm({ ...validForm, abbr: "" });
  const backendErrors = normalizeUpstreamApiError(apiError([
    { field: "abbr", message: "abbr is required" },
    { field: "dept", message: "dept is not allowed: 未分配" },
  ])).fieldErrors;
  const merged = mergeUpstreamFieldErrors(clientErrors, backendErrors);

  assert.deepEqual(merged.map((item) => item.field), ["abbr", "dept"]);
  const [firstMergedError] = merged;
  assert.ok(firstMergedError);
  assert.equal(formatUpstreamFieldError(firstMergedError, zh), "系统简称不能为空");
  assert.equal(mergeUpstreamFieldErrors(validateUpstreamForm(validForm), []).length, 0);
});

interface TestFocusTarget {
  focus(options?: FocusOptions): void;
}

interface TestFieldElement {
  getAttribute(name: string): string | null;
  scrollIntoView(options?: ScrollIntoViewOptions): void;
  querySelector(selector: string): TestFocusTarget | null;
}

interface ScrollCall {
  field: string;
  options?: ScrollIntoViewOptions;
}

test("first invalid upstream field is scrolled into view and focused safely", () => {
  const calls: ScrollCall[] = [];
  let focusOptions: FocusOptions | undefined;
  const focusTarget: TestFocusTarget = {
    focus(options) {
      focusOptions = options;
    },
  };
  const fieldElements: TestFieldElement[] = [
    {
      getAttribute: () => "abbr",
      scrollIntoView(options) {
        calls.push(options ? { field: "abbr", options } : { field: "abbr" });
      },
      querySelector: () => focusTarget,
    },
    {
      getAttribute: () => "host",
      scrollIntoView() {
        calls.push({ field: "host" });
      },
      querySelector: () => focusTarget,
    },
  ];
  const previousDocument = globalThis.document;
  Object.defineProperty(globalThis, "document", {
    configurable: true,
    value: { querySelectorAll: () => fieldElements },
  });

  try {
    assert.equal(scrollToFirstUpstreamError([
      { field: "host", message: { key: "error.required" } },
      { field: "abbr", message: { key: "error.required" } },
    ]), true);
    assert.deepEqual(calls, [{
      field: "abbr",
      options: { behavior: "smooth", block: "center" },
    }]);
    assert.deepEqual(focusOptions, { preventScroll: true });
  } finally {
    Object.defineProperty(globalThis, "document", {
      configurable: true,
      value: previousDocument,
    });
  }
});

test("interval validation rejects mixed rules, invalid clocks, non-integers and reversed windows", () => {
  const rule = { minutes: 10, startTime: "08:00", endTime: "22:00" };
  const form = { ...validForm, unloadTimes: [], unloadInterval: rule };
  const fields = (interval: unknown) => validateUpstreamForm({ ...form, unloadInterval: interval }).map(item => item.field);
  assert.deepEqual(fields(rule), []);
  assert.deepEqual(fields({ minutes: 5, startTime: "00:03" }), []);
  assert.deepEqual(fields({ ...rule, endTime: null }), []);
  assert.deepEqual(fields({ ...rule, extra: true }), ["unloadInterval"]);
  for (const minutes of [false, "5", 0, -1, 0.5, Number.NaN, Number.MAX_SAFE_INTEGER + 1]) {
    assert.deepEqual(fields({ ...rule, minutes }), ["unloadInterval.minutes"]);
  }
  for (const startTime of [undefined, "", ["08:00"], "1:00", "24:00", "00:60"]) {
    assert.deepEqual(fields({ ...rule, startTime }), ["unloadInterval.startTime"]);
  }
  for (const endTime of ["08:00", "07:59", "", "23:60"]) {
    assert.deepEqual(fields({ ...rule, endTime }), ["unloadInterval.endTime"]);
  }
  assert.deepEqual(validateUpstreamForm({ ...validForm, unloadInterval: rule }).map(item => item.field), ["unloadInterval"]);
  assert.deepEqual(validateUpstreamForm({ ...validForm, unloadTimes: ["21:00", ""] }).map(item => item.field), ["unloadTimes[1]"]);
});

test("interval field errors from the service and nested 422s remain localized", () => {
  const result = normalizeUpstreamApiError(apiError([
    { field: "unloadInterval.minutes", message: "Input should be a valid integer" },
    { loc: ["body", "unloadInterval", "startTime"], msg: "String should match pattern" },
    { field: "unloadInterval.endTime", message: "Value error, endTime must be later than startTime" },
    { field: "unloadInterval", message: "set unloadInterval to null to use fixed times" },
  ]));
  assert.deepEqual(result.fieldErrors.map(error => error.field), [
    "unloadInterval.minutes", "unloadInterval.startTime", "unloadInterval.endTime", "unloadInterval",
  ]);
  for (const t of [zh, en]) {
    assert.deepEqual(result.fieldErrors.map(error => formatUpstreamFieldError(error, t)), [
      t("error.minutes"), t("error.timeFormat"), t("error.window"), t("error.conflict"),
    ]);
  }
});
