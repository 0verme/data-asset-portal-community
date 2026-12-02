import assert from "node:assert/strict";

export const demoOrigin = "https://data.overme.cn";
export const readinessSource = demoOrigin + "/api/portal/readiness";
export const snapshotFile = new URL("../evidence/readiness.json", import.meta.url);

// Module IDs and metric identities are part of the public portal/readiness contract.
const metrics = {
  "data-warehouse": "table_readiness",
  mapping: "field_mapping_coverage",
  root: "root_definition_readiness",
  indicator: "metric_definition",
  codeTable: "code_table_readiness",
  report: "report_asset_link",
  apiAsset: "api_asset_link",
  push: "push_job_readiness",
  lineage: "lineage_snapshot_coverage",
  system: null,
};
const count = value => Number.isSafeInteger(value) && value >= 0;
const instant = value => typeof value === "string" && Number.isFinite(Date.parse(value));

export function validateSnapshot(snapshot) {
  assert.equal(snapshot.source, readinessSource);
  assert(instant(snapshot.sampledAt), "Missing sample time");
  for (const build of [snapshot.frontend, snapshot.backend]) {
    assert.match(build.productVersion, /^v\d+\.\d+\.\d+(?:[-+][\w.-]+)?$/);
    assert.match(build.buildSha, /^[0-9a-f]{40}$/);
  }
  assert.deepEqual(snapshot.items.map(item => item.moduleId).sort(), Object.keys(metrics).sort(),
    "Incomplete, duplicate or unrecognised readiness modules");
  for (const item of snapshot.items) {
    const {moduleId, metricId, status, definition, numerator, denominator, percentage, excludedDisabledCount} = item;
    assert.equal(metricId, metrics[moduleId]);
    assert(item.updatedAt === null || instant(item.updatedAt));
    assert(excludedDisabledCount === null || count(excludedDisabledCount));
    if (moduleId === "system") assert.equal(status, "not_applicable");
    if (status === "ready") {
      assert(typeof definition === "string" && definition.trim().length > 0);
      assert(count(numerator) && count(denominator) && denominator > 0 && numerator <= denominator);
      assert(Number.isFinite(percentage) && percentage >= 0 && percentage <= 100 &&
        Math.abs(percentage - 100 * numerator / denominator) <= 0.05000001, "Inconsistent percentage");
    } else {
      assert(["not_applicable", "unavailable", "pending_definition", "pending_integration"].includes(status));
      assert.equal(percentage, null, "Unknown readiness must have no percentage");
      assert(numerator === null || count(numerator));
      assert(denominator === null || count(denominator));
    }
  }
}
