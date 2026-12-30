import { isValidTime } from "../components/common/time.ts";
import type { UnloadInterval } from "./upstreamSystems.ts";

export type ScheduleField = "unloadTimes" | `unloadTimes[${number}]` | "unloadInterval" | `unloadInterval.${keyof UnloadInterval}`;
export interface ScheduleIssue {
  field: ScheduleField;
  message: { key: "error.noTimes" | "error.timeFormat" | "error.minutes" | "error.window" | "error.conflict" | "error.invalidFormat" };
}

export function canonicalTimes(times: readonly string[]): string[] {
  return [...new Set(times.map(time => time.trim()))].sort();
}

function validClock(value: unknown): value is string {
  return typeof value === "string" && isValidTime(value);
}

// Validate only the active wire representation. Inactive editor drafts are never stored.
export function validateUnloadSchedule(times: unknown, interval: unknown): ScheduleIssue[] {
  const issues: ScheduleIssue[] = [];
  const add = (field: ScheduleField, key: ScheduleIssue["message"]["key"]) => {
    issues.push({ field, message: { key } });
  };
  if (interval == null) {
    if (!Array.isArray(times) || !times.length) add("unloadTimes", "error.noTimes");
    else times.forEach((value, index) => {
      if (typeof value !== "string" || !validClock(value.trim())) add(`unloadTimes[${index}]`, "error.timeFormat");
    });
    return issues;
  }
  if (times !== undefined && (!Array.isArray(times) || times.length)) add("unloadInterval", "error.conflict");
  if (typeof interval !== "object" || Array.isArray(interval)) {
    add("unloadInterval", "error.invalidFormat");
    return issues;
  }
  if (Object.keys(interval).some(key => !["minutes", "startTime", "endTime"].includes(key))) {
    add("unloadInterval", "error.invalidFormat");
  }
  const { minutes, startTime, endTime } = interval as Record<string, unknown>;
  if (typeof minutes !== "number" || !Number.isSafeInteger(minutes) || minutes <= 0) {
    add("unloadInterval.minutes", "error.minutes");
  }
  if (!validClock(startTime)) add("unloadInterval.startTime", "error.timeFormat");
  if (endTime != null) {
    if (!validClock(endTime)) add("unloadInterval.endTime", "error.timeFormat");
    else if (validClock(startTime) && startTime >= endTime) add("unloadInterval.endTime", "error.window");
  }
  return issues;
}
