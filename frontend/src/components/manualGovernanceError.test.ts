import assert from "node:assert/strict";
import test from "node:test";
import { RemoteDiagnosticError } from "../api/http.ts";
import { i18n, i18nReady } from "../i18n/index.ts";
import { governanceErrorMessage } from "./manualGovernanceError.ts";

test("governance dialogs localize pending errors and preserve server diagnostics verbatim", async () => {
  await i18nReady;
  const zh = i18n.getFixedT("zh-CN", "manualGovernance");
  const en = i18n.getFixedT("en-US", "manualGovernance");
  const validation = { key: "error.review" } as const;
  const diagnostic = { cause: new RemoteDiagnosticError({ code: "httpStatus", status: 503, statusText: "Busy" }) };
  const raw = { cause: new Error("error.review · 数据源 / dim_status") };

  assert.equal(governanceErrorMessage(validation, zh), "请填写操作所需的分类和理由。");
  assert.equal(governanceErrorMessage(validation, en), "Enter the reason and any classification required for this action.");
  assert.equal(governanceErrorMessage(diagnostic, zh), "请求失败: 503 Busy");
  assert.equal(governanceErrorMessage(diagnostic, en), "Request failed: 503 Busy");
  assert.equal(governanceErrorMessage({ cause: undefined }, en), "Could not load the data. Please try again.");
  for (const t of [zh, en]) assert.equal(governanceErrorMessage(raw, t), raw.cause.message);
});
