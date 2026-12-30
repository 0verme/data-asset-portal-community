import assert from "node:assert/strict";
import test from "node:test";

import {
  getUpstreamSystem,
  getUpstreamSystemAdminDetail,
  getUpstreamSystemPage,
  getUpstreamSystems,
  patchUpstreamStatus,
  resetUpstreamOverrides,
  saveUpstreamSystem,
} from "./upstream.ts";

test("Mock stores a single interval, searches only configured values and preserves it on older writes", async t => {
  t.after(resetUpstreamOverrides);
  const original = await getUpstreamSystemAdminDetail("up_member");
  const interval = { minutes: 137, startTime: "08:27", endTime: "22:17" };
  const id = original.id;
  const saved = await saveUpstreamSystem({ ...original, unloadTimes: [], unloadInterval: interval }, id);
  assert.deepEqual(saved.unloadInterval, interval);
  assert.deepEqual(saved.unloadTimes, []);
  for (const keyword of ["08:27", "22:17", "137"]) {
    const response = await getUpstreamSystemPage({ keyword });
    assert.deepEqual(response.items.map(item => item.id), [id]);
    assert.deepEqual(response.items[0]?.unloadInterval, interval);
  }
  for (const keyword of ["10:44", "01:00"]) {
    const response = await getUpstreamSystems({ keyword });
    assert.ok(!response.some(item => item.id === id));
  }
  const legacy = { ...original, name: "New name", unloadTimes: [] };
  delete legacy.unloadInterval;
  await saveUpstreamSystem(legacy, id);
  await patchUpstreamStatus(id, "disabled");
  const readback = await getUpstreamSystem(id);
  assert.equal(readback.name, legacy.name);
  assert.equal(readback.status, "disabled");
  assert.deepEqual(readback.unloadInterval, interval);
  await assert.rejects(saveUpstreamSystem({ ...legacy, unloadTimes: ["10:44"] }, id), { status: 422 });
  await assert.rejects(saveUpstreamSystem({ ...saved, unloadTimes: ["10:44"] }, id), { status: 422 });
  await assert.rejects(saveUpstreamSystem({ ...saved, unloadInterval: null }, id), { status: 422 });
  assert.deepEqual((await getUpstreamSystemAdminDetail(id)).unloadInterval, interval);
  const fixed = await saveUpstreamSystem({ ...saved, unloadTimes: ["10:44", "00:40", "10:44"], unloadInterval: null }, id);
  assert.deepEqual(fixed.unloadTimes, ["00:40", "10:44"]);
  assert.equal((await getUpstreamSystemAdminDetail(id)).unloadInterval, null);
});

test("Mock rejects duplicate creates and renames without overwriting a different system's rule", async t => {
  t.after(resetUpstreamOverrides);
  const original = await getUpstreamSystemAdminDetail("up_member");
  const all = await getUpstreamSystems();
  for (const oldId of [undefined, original.id]) {
    await assert.rejects(saveUpstreamSystem({ ...original, id: "up_stock_events" }, oldId), { status: 409 });
    assert.deepEqual(await getUpstreamSystems(), all);
  }
});
