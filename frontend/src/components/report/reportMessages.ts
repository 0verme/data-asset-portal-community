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
  if (error instanceof TypeError) return t("errors.network");
  if (error instanceof Error) {
    if (source === "detail" && API_MODE === "mock" && code) return t("errors.notFound", { code });
    if (source === "list") return t("errors.invalidList");
    if (source === "options") return t("errors.invalidOptions");
    if (source === "detail") return t("errors.invalidDetail");
  }
  return t(`errors.${source}`);
}

export function reportActionErrorMessage(error: unknown, t: TFunction<"report">): string {
  const { kind, status } = normalizeApiError(error);
  return t(`errors.${kind}`, { status });
}
