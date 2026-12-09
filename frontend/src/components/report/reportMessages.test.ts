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
