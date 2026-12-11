// Build from this checkout's version, not the moving releases/latest endpoint.
import { execFileSync } from "node:child_process";
import { readFile } from "node:fs/promises";
import { assertPackageReleaseVersion } from "./scripts/release-metadata.mjs";

const { version } = JSON.parse(await readFile("package.json", "utf8"));
const tag = `v${version}`;
await assertPackageReleaseVersion(tag);
execFileSync("npm", ["run", "build"], {
  stdio: "inherit",
  env: { ...process.env, DAP_RELEASE_TAG: tag, VITE_API_MODE: "remote", VITE_API_BASE_URL: "/api" },
});
