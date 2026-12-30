import assert from "node:assert/strict";
import test from "node:test";

import { i18n, i18nReady } from "../i18n/index.ts";
import {
  dailySchedule,
  intervalCount,
  intervalPreview,
  intervalSummary,
  scheduleTimeline,
  timesForHour,
} from "./upstream/scheduleStepper.ts";

await i18nReady;
const zh = i18n.getFixedT("zh-CN", "upstream");
const en = i18n.getFixedT("en-US", "upstream");
const at = (hour: number, minute = 0) => new Date(2025, 0, 1, hour, minute, 59);
const allDay = (minutes: number) => ({ minutes, startTime: "00:00" });
const everyFive = dailySchedule([], allDay(5));

test("keeps four fixed points in order, with no inferred execution results", () => {
  const plan = dailySchedule(["19:00", "01:00", "07:00", "13:00", "13:00"]);
  const { steps, next } = scheduleTimeline(plan, at(12), true);
  assert.equal(plan.rolling, false);
  assert.deepEqual(steps, [
    { label: "01:00", status: "reached", day: 0 },
    { label: "07:00", status: "previous", day: 0 },
    { label: "13:00", status: "next", day: 0 },
    { label: "19:00", status: "pending", day: 0 },
  ]);
  assert.deepEqual(next, steps[2]);
});

test("keeps one fixed point usable and skips an exact hit", () => {
  const plan = dailySchedule(["01:00"]);
  assert.deepEqual(scheduleTimeline(plan, at(0), true).steps, [
    { label: "01:00", status: "next", day: 0 },
  ]);
  assert.deepEqual(scheduleTimeline(plan, at(1), true).next, { label: "01:00", status: "next", day: 1 });
});

test("returns an empty plan without inventing a next slot", () => {
  for (const times of [[], null, ["24:00", null, "2:00", "20:60"]]) {
    assert.deepEqual(scheduleTimeline(dailySchedule(times), at(12), true), { steps: [], next: null });
  }
});

test("supports schedules with more than four points", () => {
  const times = ["01:00", "05:00", "09:00", "13:00", "17:00", "21:00"];
  const { steps } = scheduleTimeline(dailySchedule(times), at(10), true);
  assert.equal(steps.length, 6);
  assert.deepEqual(steps.map((step) => step.label), times);
  assert.equal(steps.find((step) => step.status === "next")?.label, "13:00");
  assert.equal(steps.filter((step) => step.status === "pending").length, 2);
});

test("keeps today's fixed timeline while the next slot moves to tomorrow", () => {
  const times = ["00:15", "00:30", "00:45", "18:00"];
  const { steps, next } = scheduleTimeline(dailySchedule(times), at(18, 1), true);
  assert.deepEqual(steps.map((step) => step.label), times);
  assert.deepEqual(steps.map((step) => step.status), ["reached", "reached", "reached", "previous"]);
  assert.deepEqual(next, { label: "00:15", status: "next", day: 1 });
});

test("all-day intervals count slots without expanding the day", () => {
  for (const [minutes, total, next] of [
    [30, 48, "14:30"], [10, 144, "14:30"], [5, 288, "14:25"], [1, 1440, "14:24"],
  ] as const) {
    const rule = allDay(minutes);
    const plan = dailySchedule([], rule);
    assert.equal(intervalCount(rule), total);
    assert.equal(intervalPreview(rule).length, 5);
    const timeline = scheduleTimeline(plan, at(14, 23), true);
    assert.equal(timeline.steps.length, 5);
    assert.equal(timeline.next?.label, next);
  }
  assert.equal(intervalSummary(zh, allDay(5)), "每 5 分钟一次 · 全天 288 次");
  assert.equal(intervalSummary(en, allDay(5)), "Every 5 min · All day · 288/day");
});

test("the five-slot timeline advances exactly at the planned minute", () => {
  const before = scheduleTimeline(everyFive, at(14, 23), true);
  assert.deepEqual(before.steps.map(({ label }) => label), ["14:15", "14:20", "14:25", "14:30", "14:35"]);
  assert.deepEqual(before.steps.map(({ status }) => status), ["reached", "previous", "next", "pending", "pending"]);
  const hit = scheduleTimeline(everyFive, at(14, 25), true);
  assert.deepEqual(hit.steps[1], { label: "14:25", status: "reached", day: 0 });
  assert.equal(hit.next?.label, "14:30");
  assert.deepEqual(hit.steps[2], hit.next);
});

test("labels tomorrow and yesterday on opposite sides of midnight", () => {
  const before = scheduleTimeline(everyFive, at(23, 58), true);
  assert.deepEqual(before.steps.map(({ label, day }) => [label, day]), [
    ["23:50", 0], ["23:55", 0], ["00:00", 1], ["00:05", 1], ["00:10", 1],
  ]);
  const after = scheduleTimeline(everyFive, at(0), true);
  assert.deepEqual(after.steps[0], { label: "23:55", day: -1, status: "reached" });
  assert.equal(after.next?.label, "00:05");
});

test("the first minute anchors the preview and every hour of each new day", () => {
  const rule = { minutes: 5, startTime: "00:03", endTime: null };
  const plan = dailySchedule([], rule);
  assert.deepEqual(intervalPreview(rule), ["00:03", "00:08", "00:13", "00:18", "00:23"]);
  assert.equal(scheduleTimeline(plan, at(0, 4), true).next?.label, "00:08");
  assert.equal(timesForHour(plan, 23).at(-1), "23:58");
  assert.deepEqual(scheduleTimeline(plan, at(23, 58), true).next, { label: "00:03", day: 1, status: "next" });
});

test("daily windows start inclusively, end exclusively and jump over the gap", () => {
  const rule = { minutes: 10, startTime: "08:00", endTime: "22:00" };
  const plan = dailySchedule([], rule);
  assert.equal(plan.total, 84);
  assert.equal(intervalSummary(zh, rule), "每 10 分钟一次 · 08:00–22:00 · 每日 84 次");
  assert.deepEqual(timesForHour(plan, 8), ["08:00", "08:10", "08:20", "08:30", "08:40", "08:50"]);
  assert.deepEqual(timesForHour(plan, 22), []);
  for (const now of [at(21, 51), at(22), at(23, 59)]) {
    const { next, steps } = scheduleTimeline(plan, now, true);
    assert.equal(steps[1]?.label, "21:50");
    assert.deepEqual(next, { label: "08:00", day: 1, status: "next" });
  }
  const early = scheduleTimeline(plan, at(7, 59), true);
  assert.deepEqual(early.steps[1], { label: "21:50", day: -1, status: "previous" });
  assert.deepEqual(early.next, { label: "08:00", day: 0, status: "next" });
});

test("non-dividing and sparse intervals restart from the next daily anchor", () => {
  const rule = { minutes: 17, startTime: "08:55", endTime: "09:40" };
  const plan = dailySchedule([], rule);
  assert.deepEqual(intervalPreview(rule), ["08:55", "09:12", "09:29"]);
  assert.deepEqual(timesForHour(plan, 9), ["09:12", "09:29"]);
  assert.deepEqual(scheduleTimeline(plan, at(9, 29), true).next, { label: "08:55", status: "next", day: 1 });
  const daily = dailySchedule([], { ...rule, minutes: Number.MAX_SAFE_INTEGER });
  assert.equal(daily.total, 1);
  assert.deepEqual(scheduleTimeline(daily, at(9), true).steps.map((step) => step.day), [-1, 0, 1, 2, 3]);
});

test("invalid rules never create a preview, active slot or list count", () => {
  for (const rule of [
    ...[0, -2, NaN, Infinity, 0.5, 2 ** 53].map(allDay),
    { ...allDay(5), startTime: "24:00" }, { ...allDay(5), endTime: "00:00" },
    { ...allDay(5), endTime: "" }, { ...allDay(5), startTime: "12:00", endTime: "08:00" },
  ]) {
    assert.equal(intervalCount(rule), 0);
    assert.deepEqual(intervalPreview(rule), []);
    assert.deepEqual(scheduleTimeline(dailySchedule([], rule), at(12), true), { steps: [], next: null });
    assert.equal(intervalSummary(zh, rule), "暂无计划");
  }
});

test("pausing leaves only configured times in both modes", () => {
  for (const plan of [everyFive, dailySchedule(["02:30", "15:00"])]) {
    const { next, steps } = scheduleTimeline(plan, at(12), false);
    assert.equal(next, null);
    assert.equal(steps.length, Math.min(plan.total, 5));
    assert.ok(steps.every((step) => step.status === "paused" && step.day === 0));
  }
});

test("dense historical fixed schedules keep their exact points and only render a window", () => {
  const times = Array.from({ length: 288 }, (_, i) => everyFive.timeAt(i));
  times[1] = "00:06";
  const plan = dailySchedule(times);
  assert.equal(plan.total, 288);
  assert.equal(timesForHour(plan, 0)[1], "00:06");
  const { steps, next } = scheduleTimeline(plan, at(0, 5), true);
  assert.equal(steps.length, 5);
  assert.equal(next?.label, "00:06");
});
