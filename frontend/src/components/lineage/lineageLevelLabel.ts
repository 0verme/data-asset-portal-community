import type { TFunction } from "i18next";

const levels = ["HIGH", "MEDIUM", "LOW", "UNKNOWN"] as const;

// Only a UI label: selections, evidence records and query values keep the original code.
export function lineageLevelLabel(value: string, t: TFunction<"lineage">): string {
  const key = levels.find(level => level === value || level.toLowerCase() === value);
  return key ? t(`levels.${key}`) : value;
}
