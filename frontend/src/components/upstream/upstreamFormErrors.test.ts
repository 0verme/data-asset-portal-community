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

test("structured diagnostics retain their original language and field association", () => {
  const diagnostic = "系统标识不能为空";
  const result = normalizeUpstreamApiError(apiError([
    { field: "system_id", message: diagnostic },
    { field: "internalOnlyField", message: "internalOnlyField is required" },
  ]));
  assert.deepEqual(result.fieldErrors.map(error => error.field), ["id", null]);
  for (const t of [en, zh]) {
    assert.deepEqual(result.fieldErrors.map(error => formatUpstreamFieldError(error, t)),
      [diagnostic, "internalOnlyField is required"]);
  }
  assert.equal(result.diagnostic, "Upstream validation failed");
  assert.deepEqual(getUpstreamErrorSummary(result.fieldErrors, en), ["Fields to correct: 2", "System ID", "Form"]);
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
