import assert from "node:assert/strict";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import { resolveBuildInfo, resolveBuildSha } from "./build-info.mjs";

test("an archive without provenance has no SHA, and a build pin must identify a commit", async (t) => {
  const archive = await mkdtemp(join(tmpdir(), "dap-source-"));
  t.after(() => rm(archive, { recursive: true, force: true }));
  assert.equal(resolveBuildSha({}, archive), null);
  assert.equal(resolveBuildSha({ DAP_BUILD_SHA: "a".repeat(40) }, archive), "a".repeat(40));
  assert.throws(() => resolveBuildSha({ DAP_BUILD_SHA: "main" }, archive), /commit SHA/);
});

test("a release-event stamp follows the published tag before package sync", async (t) => {
  const dir = await mkdtemp(join(tmpdir(), "dap-release-"));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const path = join(dir, "event.json");
  await writeFile(path, JSON.stringify({
    action: "published", release: { tag_name: "v1.2.4", draft: false, prerelease: false },
  }));
  const env = {
    GITHUB_EVENT_NAME: "release", GITHUB_EVENT_PATH: path, GITHUB_REF: "refs/tags/v1.2.4",
    DAP_RELEASE_TAG: "v1.2.3", DAP_BUILD_SHA: "c".repeat(40),
  };
  const { release, buildInfo } = await resolveBuildInfo(env);
  assert.equal(release.version, "v1.2.4");
  assert.deepEqual(buildInfo, { productVersion: release.version, buildSha: env.DAP_BUILD_SHA });
  await assert.rejects(resolveBuildInfo({ ...env, GITHUB_REF: "refs/tags/v1.2.5" }), /does not match/);
});
