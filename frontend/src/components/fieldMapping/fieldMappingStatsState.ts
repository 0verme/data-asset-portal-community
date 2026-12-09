export type FieldMappingStatsStatus = "unknown" | "loading" | "error" | "ready";

export function fieldMappingStatDisplayValue(
  value: number | null | undefined,
  status: FieldMappingStatsStatus,
): number | string {
  if (typeof value === "number") return value;
  return status === "loading" ? "…" : "—";
}

export function fieldMappingStatsHintKey(
  status: FieldMappingStatsStatus,
): "stats.loading" | "stats.error" | "stats.waiting" | null {
  if (status === "ready") return null;
  if (status === "loading") return "stats.loading";
  if (status === "error") return "stats.error";
  return "stats.waiting";
}
