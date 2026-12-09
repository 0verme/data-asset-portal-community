import type { TFunction } from "i18next";
import { FieldMappingResponseError } from "../../api/fieldMapping.ts";
import { RemoteDiagnosticError } from "../../api/http.ts";
import { remoteDiagnosticMessage } from "../../utils/remoteDiagnosticMessage.ts";

export function mappingErrorMessage(error: Error, t: TFunction<"fieldMapping">): string {
  if (error instanceof RemoteDiagnosticError) return remoteDiagnosticMessage(error, t);
  return error instanceof FieldMappingResponseError ? t(`responseErrors.${error.code}`) : error.message;
}
