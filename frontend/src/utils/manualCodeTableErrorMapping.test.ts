import assert from "node:assert/strict";
import test from "node:test";

import { mapApiFormFieldErrors } from "./formFieldErrorMapping.ts";

const MANUAL_CODE_TABLE_FIELDS = ["tableCode", "tableName", "style", "owner", "status", "remark"];

interface HttpError extends Error {
  status?: number;
  payload?: unknown;
}

function httpError(status: number, payload: unknown): HttpError {
  const error = new Error("untrusted server text") as HttpError;
  error.status = status;
  error.payload = payload;
  return error;
}

test("maps only allow-listed validation fields to safe field messages", () => {
  const errors = mapApiFormFieldErrors(httpError(422, {
    error: {
      message: "private response",
      details: MANUAL_CODE_TABLE_FIELDS.map((field) => ({ field, message: `private ${field} detail` })),
    },
  }), MANUAL_CODE_TABLE_FIELDS);

  assert.deepEqual(errors, MANUAL_CODE_TABLE_FIELDS.map((field) => ({
    field,
    message: "服务端校验未通过，请检查此字段。",
  })));
  assert.doesNotMatch(JSON.stringify(errors), /private/);
});

test("keeps unknown field names and raw details at the safe form level", () => {
  assert.deepEqual(mapApiFormFieldErrors(httpError(422, {
    error: {
      message: "private response",
      details: [{ field: "internalColumn", message: "secret schema detail" }],
    },
  }), MANUAL_CODE_TABLE_FIELDS), [{
    field: "form",
    message: "提交内容未通过校验，请检查表单后重试。",
  }]);
});

test("maps duplicate conflicts to safe messages without inventing field paths", () => {
  assert.deepEqual(mapApiFormFieldErrors(httpError(409, {
    error: { code: "DUPLICATE", message: "private duplicate detail" },
  }), MANUAL_CODE_TABLE_FIELDS), [{
    field: "form",
    message: "当前数据存在冲突，请检查后重试。",
  }]);
});

test("stored manual table issues render in either language without exposing field diagnostics", async () => {
  const { i18n, i18nReady } = await import("../i18n/index.ts");
  const { manualApiFormIssues, localizeManualFormErrors } = await import("./manualCodeTableErrors.ts");
  await i18nReady;
  const issues = manualApiFormIssues(httpError(409, { error: { details: [
    { field: "tableCode", message: "private code detail" },
    { field: "tenantId", message: "private tenant detail" },
  ] } }), MANUAL_CODE_TABLE_FIELDS);
  assert.deepEqual(localizeManualFormErrors(issues, i18n.getFixedT("zh-CN", "dictionary")), {
    tableCode: "此字段与现有数据冲突，请修改后重试。",
    form: "当前数据存在冲突，请检查后重试。",
  });
  assert.deepEqual(localizeManualFormErrors(issues, i18n.getFixedT("en-US", "dictionary")), {
    tableCode: "This field conflicts with existing data. Change it and try again.",
    form: "The data conflicts with an existing record. Check it and try again.",
  });
});

test("local contract errors translate by type while identical API diagnostic text stays verbatim", async () => {
  const { i18n, i18nReady } = await import("../i18n/index.ts");
  const { ManualCodeTableClientError } = await import("../api/manualCodeTableClientError.ts");
  const { manualCodeTableErrorMessage } = await import("./manualCodeTableErrors.ts");
  await i18nReady;
  const t = i18n.getFixedT("en-US", "dictionary");
  const message = "码值表不存在：数据００１";
  assert.equal(manualCodeTableErrorMessage(new ManualCodeTableClientError("client.missingTable", message, "数据００１"), "loadTables", t),
    "Code table not found: 数据００１");
  assert.equal(manualCodeTableErrorMessage(new Error(message), "loadTables", t), message);
});

test("manual table load keeps server details when the HTTP error has no message", async () => {
  const { i18n, i18nReady } = await import("../i18n/index.ts");
  const { RemoteDiagnosticError } = await import("../api/http.ts");
  const { manualCodeTableErrorMessage } = await import("./manualCodeTableErrors.ts");
  await i18nReady;
  const error = Object.assign(new RemoteDiagnosticError({ code: "httpStatus", status: 422, statusText: "Unprocessable Entity" }), {
    payload: { error: { details: ["CUSTOM_E42 / 原始诊断"] } },
  });
  for (const language of ["zh-CN", "en-US"]) {
    assert.equal(manualCodeTableErrorMessage(error, "loadTables", i18n.getFixedT(language, "dictionary")), "CUSTOM_E42 / 原始诊断");
  }
});
