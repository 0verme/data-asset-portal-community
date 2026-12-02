import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { snapshotFile, validateSnapshot } from "./readiness.mjs";

const sample = JSON.parse(await readFile(snapshotFile, "utf8"));

test("a single response contains each product module and its metric exactly once", () => {
  validateSnapshot(sample);
  for (const edit of [
    items => items.pop(),
    items => items.push(items[0]),
    items => { items[0].metricId = "other_metric"; },
  ]) {
    const changed = structuredClone(sample);
    edit(changed.items);
    assert.throws(() => validateSnapshot(changed));
  }
});

test("zero eligible assets, zero completed assets and unavailable statistics differ", () => {
  const changed = structuredClone(sample);
  const table = changed.items.find(item => item.moduleId === "data-warehouse");
  Object.assign(table, {status: "ready", numerator: 0, denominator: 30, percentage: 0});
  validateSnapshot(changed);
  table.denominator = 0;
  assert.throws(() => validateSnapshot(changed));
  Object.assign(table, {status: "unavailable", percentage: null});
  validateSnapshot(changed);
  table.percentage = 0;
  assert.throws(() => validateSnapshot(changed));
});

test("reject inconsistent ratios, missing provenance and untrusted sources", () => {
  for (const edit of [
    s => { Object.assign(s.items[0], {status: "ready", numerator: 2, denominator: 3, percentage: 67}); },
    s => { s.sampledAt = ""; },
    s => { s.backend.buildSha = ""; },
    s => { s.source = "http://localhost/"; },
  ]) {
    const changed = structuredClone(sample);
    edit(changed);
    assert.throws(() => validateSnapshot(changed));
  }
});
