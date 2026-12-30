import type indicator from "../i18n/locales/zh-CN/indicator.json" with { "resolution-mode": "import" };
import type { TFunction } from "i18next";
import { RemoteDiagnosticError } from "../api/http.ts";
import { i18n } from "../i18n/index.ts";
import { remoteDiagnosticMessage } from "../utils/remoteDiagnosticMessage.ts";
import { getErrorMessage } from "../utils/ui.ts";
import type { IndicatorSource } from "../data/indicators.ts";
import { positiveCatalogId } from "../utils/catalogId.ts";
import type { FormFieldErrors } from "../ui/formErrors.ts";

export interface IndicatorFormValidationValues {
  id: string;
  name: string;
  registrar: string;
  registeredAt: string;
  path: string;
  sources?: IndicatorSource[];
}

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

export function invalidIndicatorSource(sources: IndicatorSource[] = []) {
  for (const [index, source] of sources.entries()) {
    const asset = positiveCatalogId(source.assetId);
    if (source.assetId != null && !asset) return { index, table: true };
    if (!asset && source.fieldId == null && (source.tableName || source.qualifiedName || source.fieldName)) {
      return { index, table: true };
    }
    if (source.fieldId != null && !positiveCatalogId(source.fieldId)) return { index, table: !asset };
  }
  return undefined;
}

/** Keep local IndicatorEditor validation keyed to the rendered field paths. */
export function validateIndicatorForm(form: IndicatorFormValidationValues, t = i18n.getFixedT(null, "indicator")): FormFieldErrors {
  const errors: Record<string, string> = {};
  if (!form.id.trim()) errors["id"] = t("validation.id");
  if (!form.name.trim()) errors["name"] = t("validation.name");
  if (!form.registrar.trim()) errors["registrar"] = t("validation.registrar");
  if (!DATE_RE.test(form.registeredAt.trim())) errors["registeredAt"] = t("validation.registeredAt");
  const invalid = invalidIndicatorSource(form.sources);
  if (invalid) errors["sources"] = t("validation.sources", { number: invalid.index + 1 });
  if (!form.path.trim()) errors["path"] = t("validation.path");
  return errors;
}

export interface IndicatorFailure {
  error: unknown;
  fallback: `error.${"assets" | "fields" | "path" | "list" | "detail" | "save" | "delete" | "status"}`;
}

// These legacy client producers expose only Error.message. HTTP responses
// and typed transport diagnostics retain their provenance and bypass this map.
const clientErrorKeys = new Map<string, `error.${keyof typeof indicator.error}`>([
  ["指标分页接口返回格式无效", "error.invalidPage"],
  ["Invalid indicator item", "error.invalidItem"],
  ["Invalid indicator payload", "error.invalidDetail"],
  ["指标集合接口返回格式无效：预期数组或 items 数组", "error.invalidIndicators"],
  ["指标路径树接口返回格式无效：预期数组或 items 数组", "error.invalidPaths"],
  ["数据资产列表接口返回格式无效：预期数组或 items 数组", "error.invalidAssets"],
]);

export function indicatorErrorMessage(failure: IndicatorFailure | null, t: TFunction<"indicator">): string {
  if (!failure) return "";
  const { error, fallback } = failure;
  const editorLookup = fallback === "error.assets" || fallback === "error.fields" || fallback === "error.path";
  if (error instanceof RemoteDiagnosticError) {
    const message = remoteDiagnosticMessage(error, t);
    return !editorLookup && "payload" in error ? getErrorMessage({ payload: error.payload }, message) : message;
  }
  if (!(error instanceof Error)) return t(fallback);
  if ("payload" in error || "status" in error) {
    return editorLookup ? error.message : getErrorMessage(error, t(fallback));
  }
  if (!error.message) return t(fallback);

  const key = clientErrorKeys.get(error.message);
  if (key) return t(key);
  for (const [prefix, key] of [
    ["Indicator already exists: ", "error.duplicateId"],
    ["Indicator not found: ", "error.missingId"],
    ["未找到数据表: ", "error.missingTable"],
  ] as const) {
    if (error.message.startsWith(prefix)) return t(key, { id: error.message.slice(prefix.length) });
  }
  return error.message;
}
