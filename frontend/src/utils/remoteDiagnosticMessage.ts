import type common from "../i18n/locales/zh-CN/common.json" with { "resolution-mode": "import" };
import type { RemoteDiagnosticError } from "../api/http.ts";

type TranslateDiagnostic = (
  key: `remoteDiagnostic.${keyof typeof common.remoteDiagnostic}`,
  options: { ns: "common"; value?: number; duration?: string },
) => string;

export function remoteDiagnosticMessage(error: RemoteDiagnosticError, t: TranslateDiagnostic): string {
  const diagnostic = error.diagnostic;
  if (diagnostic.code === "htmlInsteadOfJson") return t("remoteDiagnostic.htmlInsteadOfJson", { ns: "common" });
  const ms = diagnostic.timeoutMs;
  const duration = ms % 1000 === 0
    ? t("remoteDiagnostic.seconds", { ns: "common", value: ms / 1000 })
    : t("remoteDiagnostic.milliseconds", { ns: "common", value: ms });
  return t("remoteDiagnostic.timeout", { ns: "common", duration });
}
