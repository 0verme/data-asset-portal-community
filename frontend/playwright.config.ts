import { defineConfig, devices } from "@playwright/test";

const outputDir = process.env["DAP_KUMO_TEST_OUTPUT"] || process.env["RUNNER_TEMP"];
if (!outputDir) throw new Error("Set DAP_KUMO_TEST_OUTPUT to an issue-specific test output directory.");

const baseURL = process.env["DAP_KUMO_BASE_URL"] || "http://127.0.0.1:4178";
const serverPort = new URL(baseURL).port || "4178";

const liveLineage = process.env["DAP_LINEAGE_REMOTE_E2E"] === "1";
const backendPort = Number(process.env["DAP_LINEAGE_TEST_PORT"] || 18726);
const backendURL = `http://127.0.0.1:${backendPort}`;

export default defineConfig({
  testDir: "./e2e",
  testMatch: "**/*.spec.ts",
  fullyParallel: true,
  forbidOnly: Boolean(process.env["CI"]),
  retries: 0,
  workers: process.env["CI"] ? 2 : undefined,
  reporter: "list",
  outputDir,
  use: {
    baseURL,
    headless: true,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
  },
  projects: [
    ...(liveLineage ? [{ name: "firefox", use: { ...devices["Desktop Firefox"] } }] : []),
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"], browserName: "chromium" },
    },
    {
      name: "webkit",
      use: { ...devices["Desktop Safari"], browserName: "webkit" },
    },
  ],
  webServer: [
    ...(liveLineage ? [{
      command: `python e2e/fixtures/lineage_remote.py --port ${backendPort}`,
      url: `${backendURL}/healthz`,
      reuseExistingServer: false,
    }] : []),
    {
      command: `npm run dev -- --host 127.0.0.1 --port ${serverPort} --strictPort`,
      env: {
        NODE_ENV: "development",
        ...(liveLineage ? { VITE_API_MODE: "remote", VITE_BACKEND_URL: backendURL } : {}),
      },
      url: `${baseURL}/__kumo-spike`,
      // Never silently attach to another worktree's dev server on the default port.
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
