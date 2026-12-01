import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { assertPackageReleaseVersion, resolveReleaseMetadata } from "./release-metadata.mjs";

const repoRoot = fileURLToPath(new URL("../../", import.meta.url));

export function resolveBuildSha(env, root = repoRoot) {
  let sha = env.DAP_BUILD_SHA?.trim();
  if (!sha && existsSync(resolve(root, ".git"))) {
    try {
      sha = execFileSync("git", ["rev-parse", "--verify", "HEAD"], {
        cwd: root, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], timeout: 2000,
      }).trim();
    } catch {
      // Source archives and build environments without Git may lack a revision.
    }
  }
  if (!sha) return null;
  if (!/^(?:[a-f0-9]{40}|[a-f0-9]{64})$/.test(sha)) {
    throw new Error("Expected DAP_BUILD_SHA to be a full lowercase Git commit SHA");
  }
  return sha;
}

export async function resolveBuildInfo(env = process.env) {
  const release = await resolveReleaseMetadata({ env });
  if (release.source === "github-api") await assertPackageReleaseVersion(release.version);
  return {
    release,
    buildInfo: { productVersion: release.version, buildSha: resolveBuildSha(env) },
  };
}

// Produce the same stamp for a backend-only build, using Node built-ins alone.
if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const { buildInfo } = await resolveBuildInfo();
  console.log(JSON.stringify(buildInfo));
}
