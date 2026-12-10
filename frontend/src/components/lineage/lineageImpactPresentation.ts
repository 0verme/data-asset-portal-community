import type { ImpactResult } from "../../api/lineageImpact.ts";

export function impactTableMetric(
  value: number | null, coverage: ImpactResult["coverage"], complete: boolean, depth: number,
) {
  if (value !== null && (value > 0 || (coverage === "snapshot" && complete))) return value;
  if (depth === 0) return "notApplicable";
  return coverage === "unverified" ? "unverified" : "unknown";
}
