export const LOAD_MODE_META = {
  full: { label: "全量", tone: "tag-neutral" },
  incr: { label: "增量", tone: "tag-ok" },
  incr_zip: { label: "增量拉链", tone: "tag-info" },
  full_zip: { label: "全量拉链", tone: "tag-warn" },
} as const;

export function hasConfiguredFieldMappingValue(value: unknown): boolean {
  return String(value ?? "").trim().length > 0;
}

export function isFieldMappingLoadModeKey(mode: string): mode is keyof typeof LOAD_MODE_META {
  return Object.prototype.hasOwnProperty.call(LOAD_MODE_META, mode);
}

export function fieldMappingLoadModeValue(value: unknown): string {
  const raw = String(value ?? "");
  return raw.trim() ? raw : "";
}

export function isKnownFieldMappingLoadMode(value: unknown): boolean {
  return isFieldMappingLoadModeKey(fieldMappingLoadModeValue(value));
}

export function formatFieldMappingLoadMode(value: unknown): string {
  const rawValue = fieldMappingLoadModeValue(value);
  if (!rawValue) return "未设置";
  return isFieldMappingLoadModeKey(rawValue) ? LOAD_MODE_META[rawValue].label : `未知（${rawValue}）`;
}

export function isCompleteFieldMappingTableConfig(
  row: { targetLayer?: unknown; targetTable?: unknown; loadMode?: unknown },
): boolean {
  return hasConfiguredFieldMappingValue(row.targetLayer)
    && hasConfiguredFieldMappingValue(row.targetTable)
    && isKnownFieldMappingLoadMode(row.loadMode);
}
