import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { resolve } from "node:path";
import test from "node:test";

import {
  assertPackageReleaseVersion,
  parseStableReleaseTag,
  resolveLatestStableRelease,
  resolveReleaseMetadata,
  readPinnedRelease,
} from "./release-metadata.mjs";
import { prepareRelease, syncReleaseVersion } from "./sync-release-version.mjs";

const API_RELEASE = {
  draft: false,
  prerelease: false,
  tag_name: "v0.2.6",
};

async function checkout(t, version = "0.2.6") {
  const root = await mkdtemp(resolve(tmpdir(), "dap-release-"));
  t.after(() => rm(root, { recursive: true, force: true }));
  await writeFile(resolve(root, "package.json"), JSON.stringify({ version }));
  await writeFile(resolve(root, "package-lock.json"), JSON.stringify({ version, packages: { "": { version } } }));
  await writeFile(resolve(root, "release.json"), JSON.stringify({ productVersion: "v" + version, websiteVersion: "v" + version }));
  return root;
}

test("ordinary builds use the exact checkout offline, including an API outage", async (t) => {
  const frontendRoot = await checkout(t);
  for (const env of [{}, { DAP_RELEASE_TAG: "v0.2.6" }, { GITHUB_REF: "refs/heads/main" },
    { GITHUB_EVENT_NAME: "pull_request", GITHUB_REF: "refs/pull/615/merge" }]) {
    const metadata = await resolveReleaseMetadata({ env, frontendRoot, fetchImpl: () => assert.fail("unexpected lookup") });
    assert.deepEqual(metadata, {
      version: "v0.2.6",
      releaseUrl: "https://github.com/0verme/data-asset-portal-community/releases/tag/v0.2.6",
      repositoryUrl: "https://github.com/0verme/data-asset-portal-community",
      source: "checkout",
    });
  }
  await assert.rejects(resolveReleaseMetadata({ env: { DAP_RELEASE_TAG: "v9.9.9" }, frontendRoot }), /does not match/);
  await rm(resolve(frontendRoot, "release.json"));
  await assert.rejects(resolveReleaseMetadata({ env: { DAP_RELEASE_TAG: "v0.2.6" }, frontendRoot }), /release.json/);
});

test("each inconsistent npm snapshot fails even with an explicit tag", async (t) => {
  for (const [name, key] of [["package.json"], ["package-lock.json"], ["package-lock.json", "nested"]]) {
    const frontendRoot = await checkout(t);
    const path = resolve(frontendRoot, name);
    const file = JSON.parse(await readFile(path, "utf8"));
    (key ? file.packages[""] : file).version = "0.2.5";
    await writeFile(path, JSON.stringify(file));
    await assert.rejects(resolveReleaseMetadata({ env: { DAP_RELEASE_TAG: "v0.2.6" }, frontendRoot }), /must match/);
  }
});

test("only reconciliation queries the latest stable release", async () => {
  const latest = await resolveLatestStableRelease({ env: {}, fetchImpl: async url => {
    assert.equal(url, "https://api.github.com/repos/0verme/data-asset-portal-community/releases/latest");
    return { ok: true, json: async () => API_RELEASE };
  } });
  assert.equal(latest.version, "v0.2.6");
});

test("release events must match checkout and ref even with a pin", async (t) => {
  const frontendRoot = await checkout(t, "0.2.7");
  const env = { GITHUB_EVENT_NAME: "release", GITHUB_REF: "refs/tags/v0.2.7", DAP_RELEASE_TAG: "v0.2.7" };
  const eventPayload = { action: "published", release: { draft: false, prerelease: false, tag_name: "v0.2.7" } };
  const metadata = await resolveReleaseMetadata({ env, frontendRoot, eventPayload });
  assert.equal(metadata.version, "v0.2.7");
  assert.equal(metadata.source, "release-event");
  for (const release of [{ draft: true }, { prerelease: true }, { tag_name: "v0.2.6" }]) {
    await assert.rejects(resolveReleaseMetadata({ env, frontendRoot,
      eventPayload: { ...eventPayload, release: { ...eventPayload.release, ...release } } }));
  }
  await assert.rejects(resolveReleaseMetadata({ env: { ...env, GITHUB_REF: "refs/tags/v0.2.6", DAP_RELEASE_TAG: "" },
    frontendRoot, eventPayload: { ...eventPayload, release: API_RELEASE } }), /checked-out version/);
});

test("preparation preserves the live website and a stale synchronization never downgrades it", async (t) => {
  const root = await checkout(t);
  await prepareRelease("v0.10.0", root);
  assert.deepEqual(await readPinnedRelease(root), { productVersion: "v0.10.0", websiteVersion: "v0.2.6" });
  await assert.rejects(prepareRelease("v0.9.0", root), /newer/);
  const sync = tag => syncReleaseVersion(undefined, root, {
    env: {}, fetchImpl: async () => ({ ok: true, json: async () => ({ ...API_RELEASE, tag_name: tag }) }),
  });
  assert.equal((await sync("v0.2.6")).shouldSync, false);
  assert.deepEqual(await readPinnedRelease(root), { productVersion: "v0.10.0", websiteVersion: "v0.2.6" });
  assert.equal((await sync("v0.10.0")).shouldSync, true);
  assert.deepEqual(await readPinnedRelease(root), { productVersion: "v0.10.0", websiteVersion: "v0.10.0" });
});

test("API failures and non-stable or malformed tags fail instead of using a fixed version", async () => {
  await assert.rejects(
    resolveLatestStableRelease({ env: {}, fetchImpl: async () => ({ ok: false, status: 503 }) }),
    /HTTP 503.*no fallback version is used/,
  );
  await assert.rejects(
    resolveLatestStableRelease({ env: {}, fetchImpl: async () => ({ ok: true, json: async () => ({ ...API_RELEASE, prerelease: true }) }) }),
    /published stable Release/,
  );
  assert.deepEqual(parseStableReleaseTag("v0.2.6"), { tag: "v0.2.6", version: "0.2.6" });
  for (const invalid of ["V0.2.6", "0.2.6", "v0.2.7-rc.1", "v01.2.3"]) {
    assert.throws(() => parseStableReleaseTag(invalid), /vX\.Y\.Z/);
  }
});

test("reconciliation reads latest stable and updates the pin and npm roots without changing dependencies", async () => {
  const frontendRoot = await mkdtemp(resolve(tmpdir(), "dap-release-version-"));
  try {
    await writeFile(resolve(frontendRoot, "release.json"), JSON.stringify({ productVersion: "v0.2.0", websiteVersion: "v0.2.0" }));
    await writeFile(resolve(frontendRoot, "package.json"), `${JSON.stringify({ name: "dap", version: "0.2.0" }, null, 2)}\n`);
    await writeFile(resolve(frontendRoot, "package-lock.json"), `${JSON.stringify({ name: "dap", version: "0.2.0", packages: { "": { name: "dap", version: "0.2.0" }, "node_modules/demo": { version: "1.0.0" } } }, null, 2)}\n`);
    const result = await syncReleaseVersion(undefined, frontendRoot, {
      env: {},
      fetchImpl: async () => ({ ok: true, json: async () => ({ draft: false, prerelease: false, tag_name: "v0.2.7" }) }),
    });
    assert.deepEqual(result, { shouldSync: true, version: "0.2.7", latestTag: "v0.2.7" });
    await assertPackageReleaseVersion("v0.2.7", frontendRoot);
    const lock = JSON.parse(await readFile(resolve(frontendRoot, "package-lock.json"), "utf8"));
    assert.equal(lock.packages["node_modules/demo"].version, "1.0.0");
  } finally {
    await rm(frontendRoot, { recursive: true, force: true });
  }
});

test("a published non-latest stable Release is skipped without changing package files", async () => {
  const frontendRoot = await mkdtemp(resolve(tmpdir(), "dap-release-version-stale-"));
  try {
    const packagePath = resolve(frontendRoot, "package.json");
    const lockPath = resolve(frontendRoot, "package-lock.json");
    const packageContents = `${JSON.stringify({ name: "dap", version: "0.2.6" }, null, 2)}\n`;
    const lockContents = `${JSON.stringify({ name: "dap", version: "0.2.6", packages: { "": { name: "dap", version: "0.2.6" } } }, null, 2)}\n`;
    await writeFile(packagePath, packageContents);
    await writeFile(lockPath, lockContents);
    const result = await syncReleaseVersion("v0.1.9", frontendRoot, {
      env: {},
      fetchImpl: async () => ({ ok: true, json: async () => ({ draft: false, prerelease: false, tag_name: "v0.2.6" }) }),
    });
    assert.deepEqual(result, { shouldSync: false, version: "0.1.9", latestTag: "v0.2.6" });
    assert.equal(await readFile(packagePath, "utf8"), packageContents);
    assert.equal(await readFile(lockPath, "utf8"), lockContents);
  } finally {
    await rm(frontendRoot, { recursive: true, force: true });
  }
});

test("prerelease, invalid latest tag, and API failure all fail without writing versions", async () => {
  const frontendRoot = await mkdtemp(resolve(tmpdir(), "dap-release-version-fail-"));
  try {
    const packagePath = resolve(frontendRoot, "package.json");
    const lockPath = resolve(frontendRoot, "package-lock.json");
    const packageContents = `${JSON.stringify({ name: "dap", version: "0.2.6" }, null, 2)}\n`;
    const lockContents = `${JSON.stringify({ name: "dap", version: "0.2.6", packages: { "": { name: "dap", version: "0.2.6" } } }, null, 2)}\n`;
    await writeFile(packagePath, packageContents);
    await writeFile(lockPath, lockContents);
    await assert.rejects(
      syncReleaseVersion("v0.2.7-rc.1", frontendRoot, { env: {}, fetchImpl: () => assert.fail("invalid event tag must be rejected before API access") }),
      /vX\.Y\.Z/,
    );
    await assert.rejects(
      syncReleaseVersion("v0.2.6", frontendRoot, { env: {}, fetchImpl: async () => ({ ok: false, status: 503 }) }),
      /HTTP 503.*no fallback version is used/,
    );
    await assert.rejects(
      syncReleaseVersion("v0.2.6", frontendRoot, { env: {}, fetchImpl: async () => ({ ok: true, json: async () => ({ draft: false, prerelease: false, tag_name: "v0.2.6-beta" }) }) }),
      /vX\.Y\.Z/,
    );
    await assert.rejects(
      syncReleaseVersion(undefined, frontendRoot, { env: {}, fetchImpl: async () => ({ ok: true, json: async () => ({ ...API_RELEASE, draft: true }) }) }),
      /published stable Release/,
    );
    assert.equal(await readFile(packagePath, "utf8"), packageContents);
    assert.equal(await readFile(lockPath, "utf8"), lockContents);
  } finally {
    await rm(frontendRoot, { recursive: true, force: true });
  }
});
