import { appendFile, readFile, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { parseStableReleaseTag, readPinnedRelease, resolveLatestStableRelease } from "./release-metadata.mjs";

const DEFAULT_FRONTEND_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");

function newer(tag, reference) {
  const parts = value => parseStableReleaseTag(value).version.split(".").map(BigInt);
  const other = parts(reference);
  for (const [index, part] of parts(tag).entries()) {
    if (part !== other[index]) return part > other[index];
  }
  return false;
}

async function writeVersions(frontendRoot, productVersion, websiteVersion) {
  const {version} = parseStableReleaseTag(productVersion);
  const packagePath = resolve(frontendRoot, "package.json");
  const lockPath = resolve(frontendRoot, "package-lock.json");
  const [packageJson, packageLock] = await Promise.all([
    readFile(packagePath, "utf8").then(JSON.parse),
    readFile(lockPath, "utf8").then(JSON.parse),
  ]);
  if (!packageLock.packages?.[""]) {
    throw new Error("package-lock.json is missing the root packages[''] entry; refusing to write an incomplete version sync");
  }

  packageJson.version = version;
  packageLock.version = version;
  packageLock.packages[""].version = version;
  await Promise.all([
    writeFile(resolve(frontendRoot, "release.json"), JSON.stringify({ productVersion, websiteVersion }, null, 2) + "\n"),
    writeFile(packagePath, `${JSON.stringify(packageJson, null, 2)}\n`),
    writeFile(lockPath, `${JSON.stringify(packageLock, null, 2)}\n`),
  ]);
}

export async function prepareRelease(tag, frontendRoot = DEFAULT_FRONTEND_ROOT) {
  const pin = await readPinnedRelease(frontendRoot);
  if (!newer(tag, pin.productVersion)) throw new Error("Preparation requires a newer stable version");
  await writeVersions(frontendRoot, tag, pin.websiteVersion);
}

export async function syncReleaseVersion(
  tag,
  frontendRoot = DEFAULT_FRONTEND_ROOT,
  { env = process.env, fetchImpl = globalThis.fetch } = {},
) {
  const requested = tag === undefined ? null : parseStableReleaseTag(tag);
  const latestRelease = await resolveLatestStableRelease({ env, fetchImpl });
  const { tag: stableTag, version } = requested ?? parseStableReleaseTag(latestRelease.version);
  if (stableTag !== latestRelease.version) {
    return { shouldSync: false, version, latestTag: latestRelease.version };
  }

  const pin = await readPinnedRelease(frontendRoot);
  if (newer(pin.productVersion, stableTag) || newer(pin.websiteVersion, stableTag)) {
    return { shouldSync: false, version, latestTag: latestRelease.version };
  }
  await writeVersions(frontendRoot, stableTag, stableTag);
  return { shouldSync: true, version, latestTag: latestRelease.version };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  if (process.argv[2] === "--prepare") {
    await prepareRelease(process.argv[3]);
    console.log("Prepared candidate only. Website and published tags are unchanged.");
    process.exit(0);
  }
  const tag = process.argv[2] || process.env.RELEASE_TAG;
  const result = await syncReleaseVersion(tag);
  const outputPath = process.argv[3] || process.env.GITHUB_OUTPUT;
  if (outputPath) {
    await appendFile(outputPath, `should_sync=${result.shouldSync}\nlatest_tag=${result.latestTag}\n`);
  }
  if (result.shouldSync) {
    console.log(`Synchronized frontend package.json and package-lock.json to ${result.version}.`);
  } else {
    console.log(`Skipped synchronization. The latest stable Release is ${result.latestTag}; package files were not changed.`);
  }
}
