import type { TFunction } from "i18next";
import { ReferencePageError } from "../api/referenceOptions.ts";
import { RemoteDiagnosticError } from "../api/http.ts";
import type messages from "../i18n/locales/zh-CN/manualGovernance.json" with { "resolution-mode": "import" };
import { remoteDiagnosticMessage } from "../utils/remoteDiagnosticMessage.ts";

export type GovernanceError = { cause: unknown } | { key: `error.${keyof typeof messages.error}` };

export function governanceErrorMessage(error: GovernanceError, t: TFunction<"manualGovernance">): string {
  if ("key" in error) return t(error.key);
  if (error.cause instanceof ReferencePageError) return t("error.read");
  if (error.cause instanceof RemoteDiagnosticError) return remoteDiagnosticMessage(error.cause, t);
  return error.cause instanceof Error && error.cause.message ? error.cause.message : t("error.read");
}
