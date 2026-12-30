import assert from "node:assert/strict";
import test from "node:test";

import { activeSchedule, scheduleDraft } from "./scheduleDraft.ts";
import { validateUnloadSchedule } from "../../data/unloadSchedule.ts";

test("fixed lists remain fixed and unsaved draft values never enter the other representation", () => {
  const times = ["00:05", "00:10", "00:15"];
  const fixed = scheduleDraft(null);
  assert.deepEqual(activeSchedule(fixed, times), { unloadTimes: times, unloadInterval: null });
  const draft = { ...fixed, interval: true, firstTime: "00:03" };
  assert.deepEqual(activeSchedule(draft, times), {
    unloadTimes: [],
    unloadInterval: { minutes: 5, startTime: "00:03", endTime: null },
  });
  const windowed = { ...draft, windowed: true, frequency: "custom", customMinutes: "17" };
  assert.deepEqual(activeSchedule(windowed, times), {
    unloadTimes: [],
    unloadInterval: { minutes: 17, startTime: "08:00", endTime: "22:00" },
  });
  assert.deepEqual(activeSchedule({ ...windowed, interval: false }, times), { unloadTimes: times, unloadInterval: null });
});

test("interval editor round trips the rule, including shifted and custom intervals", () => {
  for (const minutes of [5, 10, 15, 30, 60, 7, 1441]) {
    for (const endTime of [null, "22:15"]) {
      const rule = { minutes, startTime: "00:03", endTime };
      assert.deepEqual(activeSchedule(scheduleDraft(rule), []), { unloadTimes: [], unloadInterval: rule });
    }
  }
});

test("custom minutes require decimal digits before numeric conversion", () => {
  const draft = { ...scheduleDraft(), interval: true, frequency: "custom" };
  for (const customMinutes of ["", "0", "3.5", "+5", "-5", "1e2", "0xFF", "1 5", "9007199254740992"]) {
    const { unloadTimes, unloadInterval } = activeSchedule({ ...draft, customMinutes }, []);
    assert.equal(validateUnloadSchedule(unloadTimes, unloadInterval)[0]?.field, "unloadInterval.minutes");
  }
});
