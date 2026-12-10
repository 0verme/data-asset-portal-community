import assert from "node:assert/strict";
import test from "node:test";

import { RemoteDiagnosticError } from "../../api/http.ts";
import { i18n, i18nReady } from "../../i18n/index.ts";
import { localizeReportFieldIssues, reportApiFieldIssues } from "./reportFormErrors.ts";
import { reportActionErrorMessage, reportLoadMessage } from "./reportMessages.ts";

test("saved field issues can be rendered in either locale without parsing diagnostic text", async () => {
  await i18nReady;
  const { fieldIssues, hasUnmappedErrors } = reportApiFieldIssues({
    status: 409, payload: { error: { details: [{ field: "name", message: "REPORT_ALREADY_EXISTS" }] } },
  });
  assert.equal(hasUnmappedErrors, false);
  assert.deepEqual(localizeReportFieldIssues(fieldIssues, i18n.getFixedT("en-US", "report")), {
    name: "This field conflicts with existing data. Change its value and try again.",
  });
  assert.deepEqual(localizeReportFieldIssues(fieldIssues, i18n.getFixedT("zh-CN", "report")), {
    name: "此字段与现有数据冲突，请修改后重试。",
  });
});

test("read failures localize client diagnostics while preserving identical server messages", async () => {
  await i18nReady;
  const t = i18n.getFixedT("en-US", "report");
  const diagnostic = new RemoteDiagnosticError({ code: "httpStatus", status: 503, statusText: "Offline" });
  const server = Object.assign(new Error(diagnostic.message), { status: 503 });
  assert.equal(reportLoadMessage(diagnostic, "options", t), "Request failed: 503 Offline");
  assert.equal(reportLoadMessage(server, "options", t), server.message);
  assert.equal(reportLoadMessage(undefined, "list", t), "Could not load report assets.");
  assert.equal(reportActionErrorMessage(server, t), "The service is temporarily unavailable. Try again later.");
});

test("unexpected load failures retain their diagnostics in both locales", async () => {
  await i18nReady;
  const parserError = await new Response("{").json().catch((error: unknown) => error);
  assert.ok(parserError instanceof SyntaxError);
  for (const locale of ["en-US", "zh-CN"]) {
    const t = i18n.getFixedT(locale, "report");
    assert.equal(reportLoadMessage(parserError, "options", t), parserError.message);
    const unexpected = new TypeError("Cannot read report metadata for tenant 42");
    for (const source of ["list", "detail", "options", "references"] as const) {
      assert.equal(reportLoadMessage(unexpected, source, t, "RPT_42"), unexpected.message);
    }
  }
});

test("known client contract errors identify the failing reference and preserve matching server text", async () => {
  await i18nReady;
  const t = i18n.getFixedT("en-US", "report");
  for (const [message, source, translated] of [
    ["报表列表接口返回格式无效", "list", "The report list response is invalid."],
    ["报表字典响应无效", "options", "The report options response is invalid."],
    ["Invalid report payload", "detail", "The report details response is invalid."],
    ["报表列表接口返回格式无效：预期数组或 items 数组", "references", "Invalid report list: expected an array or an items array"],
    ["指标集合接口返回格式无效：预期数组或 items 数组", "references", "Invalid indicator collection: expected an array or an items array"],
    ["数据资产列表接口返回格式无效：预期数组或 items 数组", "references", "Invalid asset list: expected an array or an items array"],
    ["Invalid indicator item", "references", "Invalid indicator item"],
  ] as const) {
    assert.equal(reportLoadMessage(new Error(message), source, t), translated);
    assert.equal(reportLoadMessage(Object.assign(new Error(message), { status: 400 }), source, t), message);
  }
  const zh = i18n.getFixedT("zh-CN", "report");
  assert.equal(reportLoadMessage(new Error("Report not found: RPT_42"), "detail", zh, "RPT_42"), zh("errors.notFound", { code: "RPT_42" }));
  assert.equal(reportLoadMessage(new TypeError("Failed to fetch"), "references", t), t("errors.network"));
});
