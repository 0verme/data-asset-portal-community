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

const referenceKeys = new Set(["assetId", "fieldId", "asset_id", "field_id", "relationId", "sourceAssetId", "resultFieldId"]);

export function parseCatalogJson(text: string): unknown {
  // Ordinary integer keys need no per-property reviver. A match only selects the
  // parser, so text in a name or description is never rewritten.
  if (!/\d{16}|\d[.eE][+-]?\d/.test(text)) return JSON.parse(text);
  return JSON.parse(text, (key, value: unknown, context?: { source?: string }) => {
    if (typeof value !== "number" || Number.isSafeInteger(value) || !referenceKeys.has(key)) return value;
    // Older engines may omit the original token. Never put a rounded key in a write or a link.
    if (!isWideId(context?.source)) throw new Error("Invalid or imprecise catalog ID");
    return context.source;
  });
}
