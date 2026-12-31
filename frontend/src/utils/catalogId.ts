// Keep the exact JSON token for integer keys that would round to another row.
export type CatalogId = number | `${bigint}`;

export function isWideId(value: unknown): value is `${bigint}` {
  return typeof value === "string" && /^-?[1-9]\d{15,}$/.test(value) && !Number.isSafeInteger(Number(value));
}

export function positiveCatalogId(value: unknown): CatalogId | null {
  if (typeof value === "number") return Number.isSafeInteger(value) && value > 0 ? value : null;
  if (typeof value !== "string" || !/^[+]?\d+$/.test(value.trim())) return null;
  const digits = value.trim().replace(/^\+?0*/, "");
  if (!digits || digits.length > 19 || (digits.length === 19 && digits > "9223372036854775807")) return null;
  return isWideId(digits) ? digits : Number(digits);
}

// A raw "new" segment opens the creation form. Encode its first character
// for a stored identifier, preserving case and avoiding double encoding.
export function catalogDetailPath(kind: "indicator" | "report", code: string) {
  const prefix = kind === "indicator" ? "/indicator-maintenance/" : "/report-assets/";
  return prefix + (code === "new" ? "%6Eew" : encodeURIComponent(code));
}

export function warehouseReferencePath(tableName: string | undefined | null, asset: unknown, field?: unknown) {
  const assetId = positiveCatalogId(asset);
  const fieldId = positiveCatalogId(field);
  if (!tableName || !assetId || (field != null && !fieldId)) return null;
  return `/data-warehouse/${encodeURIComponent(tableName)}?assetId=${assetId}${fieldId ? `&fieldId=${fieldId}` : ""}`;
}

const referenceKeys = new Set([
  "sourceSystemId", "upstreamSystemId", "dataSourceId",
  "tablePk", "fieldPk", "tableId", "standardVersionId", "assetId", "fieldId", "relationId", "sourceAssetId", "sourceFieldId", "resultFieldId",
  "asset_id", "field_id", "relation_id", "source_asset_id", "source_field_id", "result_field_id",
]);

// Only opt in on endpoints where "id" itself is a numeric catalog key.
export type CatalogIdMode = boolean | "withId";
const keysWithId = new Set([...referenceKeys, "id"]);

// Older JSON.parse implementations omit the original number. Consume entire JSON
// strings (including escaped quotes) so a name or SQL text can never become a key.
// Quote only a wide integer immediately following an actual catalog property.
function preserveWideKeys(text: string, keys: ReadonlySet<string>): string {
  const stringAndValue = /"(?:[^"\\]|\\.)*"(?:\s*:\s*(-?[1-9]\d{15,})(?=\s*[,}]))?/g;
  return text.replace(stringAndValue, (token, digits: string | undefined) => {
    if (!isWideId(digits)) return token;
    const key = JSON.parse(token.slice(0, token.lastIndexOf('"') + 1));
    if (!keys.has(key)) return token;
    return token.slice(0, -digits.length) + '"' + digits + '"';
  });
}

export function parseCatalogJson(text: string, withId = false): unknown {
  // Ordinary integer keys need no per-property reviver.
  if (!/\d{16}|\d[.eE][+-]?\d/.test(text)) return JSON.parse(text);
  const keys = withId ? keysWithId : referenceKeys;
  const hasSource = JSON.parse("1", (_key, _value, context?: { source?: string }) => context?.source === "1");
  return JSON.parse(hasSource ? text : preserveWideKeys(text, keys), (key, value: unknown, context?: { source?: string }) => {
    if (typeof value !== "number" || Number.isSafeInteger(value) || !keys.has(key)) return value;
    if (!isWideId(context?.source)) throw new Error("Invalid or imprecise catalog ID");
    return context.source;
  });
}
