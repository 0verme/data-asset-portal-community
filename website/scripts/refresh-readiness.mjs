import { rename, writeFile, rm } from "node:fs/promises";
import { randomUUID } from "node:crypto";
import { demoOrigin, readinessSource, snapshotFile, validateSnapshot } from "./readiness.mjs";

async function readPublicJson(url) {
  const response = await fetch(url, { redirect: "error", signal: AbortSignal.timeout(15000) });
  if (!response.ok) throw new Error(`Public endpoint ${url} returned ${response.status}`);
  return response.json();
}

async function readBuild(path) {
  const {productVersion, buildSha} = await readPublicJson(demoOrigin + path);
  return {productVersion, buildSha};
}

const temporary = new URL(`./.readiness-${randomUUID()}.tmp`, snapshotFile);
try {
  const [frontend, backend] = await Promise.all([readBuild("/build-info.json"), readBuild("/api/version")]);
  const {items} = await readPublicJson(readinessSource);
  const after = await Promise.all([readBuild("/build-info.json"), readBuild("/api/version")]);
  if (after[0].buildSha !== frontend.buildSha || after[1].buildSha !== backend.buildSha) {
    throw new Error("Demo build changed during sampling. Retry on a stable instance.");
  }
  const snapshot = {source: readinessSource, sampledAt: new Date().toISOString(), frontend, backend,
    items: items.map(({moduleId, metricId, status, definition, numerator, denominator, percentage, excludedDisabledCount, updatedAt}) =>
      ({moduleId, metricId, status, definition, numerator, denominator, percentage, excludedDisabledCount, updatedAt}))};
  validateSnapshot(snapshot);
  await writeFile(temporary, JSON.stringify(snapshot, null, 2) + "\n", {flag: "wx"});
  await rename(temporary, snapshotFile);
  console.log("Saved public demo snapshot. Run node website/build.mjs to render it.");
} catch (error) {
  console.error("Refresh failed. The last valid snapshot is retained.", error.message);
  process.exitCode = 1;
} finally {
  await rm(temporary, {force: true});
}
