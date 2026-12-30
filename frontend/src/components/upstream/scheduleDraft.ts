import type { UnloadInterval } from "../../data/upstreamSystems.ts";

export const INTERVAL_PRESETS = ["5", "10", "15", "30", "60"];

// Keep each choice's edits while switching modes. Only the active rule goes on the wire.
export function scheduleDraft(interval?: UnloadInterval | null) {
  const minutes = String(interval?.minutes ?? 5);
  const preset = INTERVAL_PRESETS.includes(minutes);
  const windowed = interval?.endTime != null;
  return {
    interval: interval != null,
    frequency: preset ? minutes : "custom",
    customMinutes: preset ? "" : minutes,
    windowed,
    firstTime: !windowed && interval ? interval.startTime : "00:00",
    startTime: windowed ? interval.startTime : "08:00",
    endTime: interval?.endTime ?? "22:00",
  };
}

export type ScheduleDraft = ReturnType<typeof scheduleDraft>;

export function activeSchedule(draft: ScheduleDraft, times: string[]) {
  if (!draft.interval) return { unloadInterval: null, unloadTimes: times };
  const raw = draft.frequency === "custom" ? draft.customMinutes : draft.frequency;
  return {
    unloadTimes: [],
    unloadInterval: {
      minutes: /^\d+$/.test(raw) ? Number(raw) : NaN,
      startTime: draft.windowed ? draft.startTime : draft.firstTime,
      endTime: draft.windowed ? draft.endTime : null,
    },
  };
}
