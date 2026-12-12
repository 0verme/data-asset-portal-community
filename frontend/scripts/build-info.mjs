import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { resolveReleaseMetadata } from "./release-metadata.mjs";

const repoRoot = fileURLToPath(new URL("../../", import.meta.url));

export function resolveBuildSha(env, root = repoRoot) {
  const supplied = env.DAP_BUILD_SHA?.trim();
  const valid = /^(?:[a-f0-9]{40}|[a-f0-9]{64})$/;
  if (supplied && !valid.test(supplied)) throw new Error("Expected DAP_BUILD_SHA to be a full lowercase Git commit SHA");
  if (!existsSync(resolve(root, ".git"))) {
    if (env.GITHUB_EVENT_NAME === "release") throw new Error("Release build requires a Git checkout");
    return supplied || null; // Unverified archive metadata is diagnostic only.
  }
  const git = (ref) => execFileSync("git", ["rev-parse", "--verify", ref], {
    cwd: root, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], timeout: 2000,
  }).trim();
  const sha = git("HEAD^{commit}");
  if (!valid.test(sha) || (supplied && supplied !== sha) || (env.GITHUB_SHA && env.GITHUB_SHA !== sha)) {
    throw new Error("Build SHA does not match checked-out HEAD");
  }
  if (env.GITHUB_EVENT_NAME === "release" && git(env.GITHUB_REF + "^{commit}") !== sha) {
    throw new Error("Release tag does not point to checked-out HEAD");
  }
  return sha;
}

export async function resolveBuildInfo(env = process.env, root = repoRoot) {
  const release = await resolveReleaseMetadata({ env, frontendRoot: resolve(root, "frontend") });
  return {
    release,
    buildInfo: { productVersion: release.version, buildSha: resolveBuildSha(env, root) },
  };
}

// Produce the same stamp for a backend-only build, using Node built-ins alone.
if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const { buildInfo } = await resolveBuildInfo();
  console.log(JSON.stringify(buildInfo));
}
