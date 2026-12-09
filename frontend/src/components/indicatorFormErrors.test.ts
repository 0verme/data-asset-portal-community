import assert from "node:assert/strict";
import test from "node:test";

import { i18n, i18nReady } from "../i18n/index.ts";
import { RemoteDiagnosticError } from "../api/http.ts";
import { indicatorErrorMessage, validateIndicatorForm } from "./indicatorFormErrors.ts";

const validFields = {
  id: "KPI_100",
  name: "会员复购率",
  registrar: "何嘉佳",
  registeredAt: "2025-06-17",
  path: "PRD > 商品运营 > 规模",
};

test("indicator validation returns canonical field errors in form order", () => {
  assert.deepEqual(validateIndicatorForm({
    id: " ",
    name: "",
    registrar: "",
    registeredAt: "",
    path: "",
  }), {
    id: "指标 ID 不能为空",
    name: "指标中文名不能为空",
    registrar: "登记人不能为空",
    registeredAt: "登记日期必须使用 yyyy-mm-dd",
    path: "指标路径不能为空",
  });
});

test("indicator validation accepts trimmed required fields and ISO dates", () => {
  assert.deepEqual(validateIndicatorForm({
    ...validFields,
    id: " KPI_100 ",
    name: " 会员复购率 ",
  }), {});
});

test("indicator validation maps a malformed date to its field", () => {
  assert.deepEqual(validateIndicatorForm({ ...validFields, registeredAt: "2025/06/17" }), {
    registeredAt: "登记日期必须使用 yyyy-mm-dd",
  });
});

test("retained failures and field validation use the selected locale while server diagnostics remain verbatim", async () => {
  await i18nReady;
  const form = { ...validFields, id: "", path: "" };
  const diagnostic = new RemoteDiagnosticError({ code: "httpStatus", status: 503, statusText: "Offline" });
  diagnostic.message = "opaque";
  const payload = { error: { details: ["Server detail"] } };
  const detailedDiagnostic = Object.assign(new RemoteDiagnosticError(diagnostic.diagnostic), { payload, message: "opaque" });
  const local = new Error("Indicator already exists: 指标42");
  const server = Object.assign(new Error(local.message), { status: 409 });
  const detailedServer = Object.assign(new Error(local.message), { status: 409, payload });

  for (const language of ["en-US", "zh-CN"] as const) {
    const t = i18n.getFixedT(language, "indicator");
    const english = language === "en-US";
    assert.deepEqual(validateIndicatorForm(form, t), {
      id: english ? "Indicator ID is required" : "指标 ID 不能为空",
      path: english ? "Indicator path is required" : "指标路径不能为空",
    });
    assert.equal(indicatorErrorMessage({ error: undefined, fallback: "error.path" }, t),
      english ? "Unable to load the indicator path configuration." : "指标路径配置加载失败。");
    assert.equal(indicatorErrorMessage({ error: diagnostic, fallback: "error.list" }, t),
      english ? "Request failed: 503 Offline" : "请求失败: 503 Offline");
    for (const fallback of ["error.assets", "error.fields", "error.path"] as const) {
      assert.equal(indicatorErrorMessage({ error: detailedServer, fallback }, t), server.message);
      assert.equal(indicatorErrorMessage({ error: detailedDiagnostic, fallback }, t),
        english ? "Request failed: 503 Offline" : "请求失败: 503 Offline");
    }
    for (const fallback of ["error.list", "error.detail"] as const) {
      assert.equal(indicatorErrorMessage({ error: detailedServer, fallback }, t), "Server detail");
      assert.equal(indicatorErrorMessage({ error: detailedDiagnostic, fallback }, t), "Server detail");
    }
    assert.equal(indicatorErrorMessage({ error: local, fallback: "error.save" }, t),
      english ? "Indicator already exists: 指标42" : "指标已存在：指标42");
    assert.equal(indicatorErrorMessage({ error: server, fallback: "error.save" }, t), server.message);
  }
});
