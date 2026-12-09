import type { TFunction } from "i18next";
import { i18n } from "../i18n/index.ts";
import { getErrorMessage } from "./ui.ts";

type RootClientErrorCode = "invalidPage" | "invalidPayload" | "invalidCollection" | "invalidAbbr" | "missingRoot";
type RootFailureCode = "loadFailed" | "detailFailed" | "candidatesFailed" | "saveFailed" | "deleteFailed" | "importFailed";

export class RootClientError extends Error {
  readonly code: RootClientErrorCode;
  readonly abbr: string | undefined;

  constructor(code: RootClientErrorCode, message: string, abbr?: string) {
    super(message);
    this.code = code;
    this.abbr = abbr;
  }
}

export function rootErrorMessage(
  error: unknown,
  fallback: RootFailureCode,
  t: TFunction<"dictionary"> = i18n.getFixedT(null, "dictionary"),
): string {
  if (error instanceof RootClientError) return t(`module.${error.code}`, { abbr: error.abbr });
  return getErrorMessage(error, t(`module.${fallback}`));
}
