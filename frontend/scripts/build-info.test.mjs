import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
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

test("actual checked-out commit must agree with event, tag and explicit or CI pins", async (t) => {
  const dir = await mkdtemp(join(tmpdir(), "dap-release-"));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const git = (...args) => execFileSync("git", ["-c", "user.name=fixture", "-c", "user.email=fixture@demo.invalid",
    "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", ...args], { cwd: dir, encoding: "utf8" }).trim();
  const path = join(dir, "event.json");
  await writeFile(path, JSON.stringify({
    action: "published", release: { tag_name: "v1.2.4", draft: false, prerelease: false },
  }));
  const env = { GITHUB_EVENT_NAME: "release", GITHUB_EVENT_PATH: path, GITHUB_REF: "refs/tags/v1.2.4" };
  const frontend = join(dir, "frontend");
  await mkdir(frontend);
  await writeFile(join(frontend, "release.json"), JSON.stringify({ productVersion: "v1.2.4", websiteVersion: "v1.2.3" }));
  await writeFile(join(frontend, "package.json"), JSON.stringify({ version: "1.2.4" }));
  await writeFile(join(frontend, "package-lock.json"), JSON.stringify({ version: "1.2.4", packages: { "": { version: "1.2.4" } } }));
  await assert.rejects(resolveBuildInfo(env, dir), /requires a Git checkout/);
  git("init", "-q", "-b", "main");
  git("add", "frontend");
  git("commit", "-qm", "prepared");
  git("tag", "-a", "v1.2.4", "-m", "fixture");
  const sha = git("rev-parse", "HEAD");
  const { buildInfo } = await resolveBuildInfo({ ...env, GITHUB_SHA: sha, DAP_BUILD_SHA: sha }, dir);
  assert.deepEqual(buildInfo, { productVersion: "v1.2.4", buildSha: sha });
  for (const key of ["GITHUB_SHA", "DAP_BUILD_SHA"]) {
    await assert.rejects(resolveBuildInfo({ ...env, [key]: "c".repeat(40) }, dir), /HEAD/);
  }
  await assert.rejects(resolveBuildInfo({ ...env, GITHUB_REF: "refs/tags/v1.2.5" }, dir), /does not match/);
  git("commit", "--allow-empty", "-qm", "later build");
  await assert.rejects(resolveBuildInfo(env, dir), /does not point/);
  assert.equal((await resolveBuildInfo({}, dir)).buildInfo.buildSha, git("rev-parse", "HEAD"));
});
