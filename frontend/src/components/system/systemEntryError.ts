import type { TFunction } from "i18next";
import { RemoteDiagnosticError } from "../../api/http.ts";
import { remoteDiagnosticMessage } from "../../utils/remoteDiagnosticMessage.ts";
import { getErrorMessage } from "../../utils/ui.ts";

type SystemEntryErrorKey = `systemManagement.${"loadDataFailed" | "loadParametersFailed" | "loadRolePermissionsFailed"}`;

export function systemEntryErrorMessage(cause: unknown, fallback: SystemEntryErrorKey, t: TFunction<"common">): string {
  if (cause instanceof RemoteDiagnosticError) {
    const payload = "payload" in cause ? cause.payload : undefined;
    return getErrorMessage({ payload }, remoteDiagnosticMessage(cause, t));
  }
  return getErrorMessage(cause, t(fallback));
}
