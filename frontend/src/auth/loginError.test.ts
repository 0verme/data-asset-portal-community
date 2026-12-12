import assert from "node:assert/strict";
import test from "node:test";
import { RemoteDiagnosticError } from "../api/http.ts";
import { i18n, i18nReady } from "../i18n/index.ts";
import { loginErrorMessage } from "./loginError.ts";

function remote(status: number, code: string, message: string, details?: unknown) {
  return Object.assign(new Error(message), { status, payload: { error: { code, message, details } } });
}

test("login validation and transport diagnostics render in the active language", async () => {
  await i18nReady;
  const attempts = remote(429, "TOO_MANY_LOGIN_ATTEMPTS", "登录尝试过于频繁，请稍后重试。");
  const unavailable = new RemoteDiagnosticError({ code: "httpStatus", status: 503, statusText: "Offline" });
  for (const language of ["en-US", "zh-CN"] as const) {
    const t = i18n.getFixedT(language, "auth");
    const en = language === "en-US";
    for (const [message, translation] of [
      ["请输入账号", "Enter your username."],
      ["请输入密码", "Enter your password."],
      ["账号或密码不正确，请重试", "Incorrect username or password. Try again."],
    ] as const) {
      assert.equal(loginErrorMessage(new Error(message), t), en ? translation : message);
      assert.equal(loginErrorMessage(remote(401, "INVALID_CREDENTIALS", message + "。"), t), en ? translation : message);
    }
    assert.equal(loginErrorMessage(attempts, t), en ? "Too many sign-in attempts. Try again later." : attempts.message);
    assert.equal(loginErrorMessage(unavailable, t), en ? "Request failed: 503 Offline" : "请求失败: 503 Offline");
    assert.equal(loginErrorMessage(new Error("Invalid auth payload"), t), en ? "The sign-in response is invalid." : "登录响应格式无效。");
    assert.equal(loginErrorMessage(undefined, t), en ? "Could not sign in. Try again." : "登录失败，请稍后重试。");
  }
});

test("login keeps custom diagnostics and details even when text resembles built-in errors", async () => {
  await i18nReady;
  const t = i18n.getFixedT("en-US", "auth");
  for (const response of [
    remote(401, "OTHER", "请输入账号。"),
    remote(503, "INVALID_CREDENTIALS", "请输入账号。"),
    remote(401, "INVALID_CREDENTIALS", "请输入账号"),
    remote(401, "INVALID_CREDENTIALS", "请使用企业统一认证。"),
    remote(400, "OTHER", "Invalid auth payload"),
  ]) assert.equal(loginErrorMessage(response, t), response.message);
  const error = remote(401, "INVALID_CREDENTIALS", "请输入密码。", ["服务端原文"]);
  assert.equal(loginErrorMessage(error, t), "服务端原文");
  const unavailable = new RemoteDiagnosticError({ code: "httpStatus", status: 503, statusText: "Offline" });
  assert.equal(loginErrorMessage(Object.assign(unavailable, { payload: error.payload }), t), "服务端原文");
});
