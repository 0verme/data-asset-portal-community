import type { TFunction } from "i18next";
import { RemoteDiagnosticError } from "../api/http.ts";
import { remoteDiagnosticMessage } from "../utils/remoteDiagnosticMessage.ts";
import { getErrorMessage } from "../utils/ui.ts";

// Mock validation errors have no code. For Remote only translate the exact
// built-in validation responses, never arbitrary server text or field details.
const validation = [
  ["请输入账号", "usernameRequired"],
  ["请输入密码", "passwordRequired"],
  ["账号或密码不正确，请重试", "invalidCredentials"],
] as const;

export function loginErrorMessage(error: unknown, t: TFunction<"auth">): string {
  if (error instanceof RemoteDiagnosticError) {
    const message = remoteDiagnosticMessage(error, t);
    return "payload" in error ? getErrorMessage({ payload: error.payload }, message) : message;
  }
  const fallback = t("loginFailed");
  if (!(error instanceof Error)) return getErrorMessage(error, fallback);
  if ("payload" in error || "status" in error) {
    const response = "payload" in error ? error.payload as {
      error?: { code?: string; message?: string; details?: unknown };
    } | null : null;
    const diagnostic = response?.error;
    if (diagnostic && !diagnostic.details && diagnostic.message === error.message && "status" in error) {
      if (error.status === 401 && diagnostic.code === "INVALID_CREDENTIALS") {
        for (const [message, key] of validation) {
          if (error.message === message + "。") return t(key);
        }
      }
      if (error.status === 429 && diagnostic.code === "TOO_MANY_LOGIN_ATTEMPTS"
        && error.message === "登录尝试过于频繁，请稍后重试。") return t("tooManyAttempts");
    }
    return getErrorMessage(error, fallback);
  }
  if (error.message === "Invalid auth payload") return t("invalidResponse");
  for (const [message, key] of validation) {
    if (error.message === message) return t(key);
  }
  return error.message || fallback;
}
