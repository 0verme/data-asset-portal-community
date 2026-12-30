// Copyright 2025 Jearhe
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

import type { TFunction } from "i18next";
import { canonicalTimes } from "../../data/unloadSchedule.ts";
import { isValidTime } from "../common/time.ts";
import type { UnloadInterval } from "../../data/upstreamSystems.ts";

const DAY = 24 * 60;

export type ScheduleStatus = "reached" | "previous" | "next" | "pending" | "paused";

export interface ScheduleStep {
  label: string;
  day: number;
  status: ScheduleStatus;
}

// A day is a local wall-clock rule, not a duration measured from yesterday.
// Random access keeps the interval path bounded even for a one-minute rule.
export interface DailySchedule {
  total: number;
  rolling: boolean;
  timeAt: (index: number) => string;
  countBefore: (minute: number) => number;
}

export function scheduleTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone;
}

function minuteOfDay(label: string): number {
  if (typeof label !== "string" || !isValidTime(label)) return NaN;
  return Number(label.slice(0, 2)) * 60 + Number(label.slice(3));
}

const pad = (value: number) => String(value).padStart(2, "0");

function formatTime(minute: number): string {
  return `${pad(Math.floor(minute / 60))}:${pad(minute % 60)}`;
}

function intervalSchedule({ minutes, startTime, endTime }: UnloadInterval): DailySchedule {
  const start = minuteOfDay(startTime);
  const end = endTime == null ? DAY : minuteOfDay(endTime);
  const total = Number.isSafeInteger(minutes) && minutes > 0 && start < end
    ? Math.ceil((end - start) / minutes)
    : 0;
  return {
    total,
    rolling: true,
    timeAt: (index) => formatTime(start + index * minutes),
    countBefore: (minute) => total ? Math.min(total, Math.max(0, Math.ceil((minute - start) / minutes))) : 0,
  };
}

export function intervalCount(rule: UnloadInterval): number {
  return intervalSchedule(rule).total;
}

export function intervalPreview(rule: UnloadInterval, limit = 5): string[] {
  const plan = intervalSchedule(rule);
  return Array.from({ length: Math.min(limit, plan.total) }, (_, index) => plan.timeAt(index));
}

export function intervalSummary(t: TFunction<"upstream">, rule: UnloadInterval): string {
  const total = intervalCount(rule);
  if (!total) return t("schedule.noPlan");
  const { minutes, startTime, endTime } = rule;
  if (endTime) return t("schedule.window", { minutes, startTime, endTime, total });
  return startTime === "00:00"
    ? t("schedule.allDay", { minutes, total })
    : t("schedule.from", { minutes, startTime, total });
}

export function dailySchedule(
  times: readonly unknown[] | null | undefined,
  interval?: UnloadInterval | null,
): DailySchedule {
  if (interval) return intervalSchedule(interval);
  const valid = Array.isArray(times)
    ? times.filter((time): time is string => typeof time === "string" && isValidTime(time))
    : [];
  const labels = canonicalTimes(valid);
  return {
    total: labels.length,
    rolling: labels.length > 48,
    timeAt: (index) => labels[index]!,
    countBefore: (minute) => {
      const first = labels.findIndex((label) => minuteOfDay(label) >= minute);
      return first === -1 ? labels.length : first;
    },
  };
}

export function timesForHour(plan: DailySchedule, hour: number): string[] {
  const first = plan.countBefore(hour * 60);
  const end = plan.countBefore((hour + 1) * 60);
  return Array.from({ length: end - first }, (_, index) => plan.timeAt(first + index));
}

export function scheduleTimeline(plan: DailySchedule, now: Date, enabled: boolean): {
  next: ScheduleStep | null;
  steps: ScheduleStep[];
} {
  const { total, rolling, timeAt } = plan;
  if (!total) return { next: null, steps: [] };
  if (!enabled) {
    const length = rolling ? Math.min(5, total) : total;
    return {
      next: null,
      steps: Array.from({ length }, (_, index) => ({ label: timeAt(index), day: 0, status: "paused" })),
    };
  }
  const minute = now.getHours() * 60 + now.getMinutes();
  const nextIndex = plan.countBefore(minute + 1);
  const stepAt = (index: number): ScheduleStep => {
    // The previous two points can precede midnight. Floor division also
    // covers schedules with just one or two points per day.
    const day = Math.floor(index / total);
    const label = timeAt(index - day * total);
    let status: ScheduleStatus;
    if (index === nextIndex) status = "next";
    else if (index > nextIndex) status = "pending";
    else if (index === nextIndex - 1 && (day !== 0 || minuteOfDay(label) !== minute)) status = "previous";
    else status = "reached";
    return { label, status, day };
  };
  const steps = rolling
    ? [-2, -1, 0, 1, 2].map((offset) => stepAt(nextIndex + offset))
    : Array.from({ length: total }, (_, index) => stepAt(index));
  return { next: stepAt(nextIndex), steps };
}
