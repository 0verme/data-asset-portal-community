import type { TFunction } from "i18next";
import { normalizeApiError } from "../../api/errorNormalizer.ts";
import { RemoteDiagnosticError } from "../../api/http.ts";
import { API_MODE } from "../../config/apiMode.ts";
import { remoteDiagnosticMessage } from "../../utils/remoteDiagnosticMessage.ts";
import { getErrorMessage } from "../../utils/ui.ts";

type LoadSource = "list" | "detail" | "options" | "references";

export function reportLoadMessage(error: unknown, source: LoadSource, t: TFunction<"report">, code?: string | null): string {
  if (error instanceof RemoteDiagnosticError) {
    // An HTTP fallback may still carry field diagnostics supplied by the server.
    const payload = "payload" in error ? error.payload : undefined;
    return getErrorMessage({ payload }, remoteDiagnosticMessage(error, t));
  }
  if (error && typeof error === "object" && ("payload" in error || "status" in error)) {
    return getErrorMessage(error, t(`errors.${source}`));
  }
  if (!(error instanceof Error) || !error.message) return t(`errors.${source}`);
  if (error instanceof TypeError && /^(failed to fetch|fetch failed|networkerror when attempting to fetch resource\.|network error|load failed)$/i.test(error.message)) {
    return t("errors.network");
  }
  if (source === "detail" && API_MODE === "mock" && code && error.message === `Report not found: ${code}`) {
    return t("errors.notFound", { code });
  }
  switch (error.message) {
    case "报表列表接口返回格式无效": return t("errors.invalidList");
    case "报表字典响应无效": return t("errors.invalidOptions");
    case "Invalid report payload": return t("errors.invalidDetail");
    case "报表列表接口返回格式无效：预期数组或 items 数组": return t("errors.invalidReportCollection");
    case "数据资产列表接口返回格式无效：预期数组或 items 数组": return t("error.invalidAssets", { ns: "indicator" });
    case "指标集合接口返回格式无效：预期数组或 items 数组": return t("error.invalidIndicators", { ns: "indicator" });
    case "Invalid indicator item": return t("error.invalidItem", { ns: "indicator" });
    default: return error.message;
  }
}

export function reportActionErrorMessage(error: unknown, t: TFunction<"report">): string {
  const { kind, status } = normalizeApiError(error);
  return t(`errors.${kind}`, { status });
}
