import { expect, test } from "@playwright/test";
import { observeLocaleSwitch } from "./fixtures/locale-switch";

const remote = process.env["VITE_API_MODE"] === "remote";

test("Mock: switching language keeps indicator drafts and updates visible validation", async ({ page }) => {
  test.skip(remote, "Uses the mock indicator editor.");
  await page.addInitScript(() => {
    localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin", name: "Admin" }));
  });
  const switchLocale = await observeLocaleSwitch(page, false);
  await page.goto("/indicator-maintenance/new");
  await page.getByLabel("指标中文名", { exact: true }).fill("复购率");
  const sql = "SELECT COUNT(*) FROM orders";
  await page.getByLabel("口径 SQL", { exact: true }).fill(sql);
  await page.getByRole("button", { name: "创建指标", exact: true }).click();

  const summary = page.locator("#indicator-editor-form [role=alert]").first();
  await expect(summary).toContainText("指标 ID 不能为空");
  await switchLocale("en-US", async () => {
    await expect(summary).toContainText("Indicator ID is required");
    await expect(page.getByLabel("Chinese indicator name", { exact: true })).toHaveValue("复购率");
    await expect(page.getByLabel("Definition SQL", { exact: true })).toHaveValue(sql);
    await page.locator(".indicator-path-trigger").click();
    await expect(page.getByText("Level 1", { exact: true })).toBeVisible();
    await expect(page.locator(".indicator-path-option").filter({ hasText: "PRD 商品维度" })).toBeVisible();
  });
});

test("Remote: switching language keeps a failed indicator detail request and its diagnostic", async ({ page }) => {
  test.skip(!remote, "Exercises the remote HTTP contract.");
  // Detail and list load independently. Keep the list pending until the
  // diagnostic is visible, then observe the sidebar refresh it triggers.
  let releaseList!: () => void;
  const pendingList = new Promise<void>(resolve => { releaseList = resolve; });
  let listReleased = false;
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const { pathname: path, searchParams } = new URL(route.request().url());
    if (path === "/api/indicators/TEST_42") {
      return route.fulfill({ contentType: "text/html", body: "<html></html>" });
    }
    if (path === "/api/portal/readiness" && searchParams.get("module") === "indicator") {
      return route.fulfill({ json: { data: { status: "unavailable",
        definition: listReleased ? "After indicator list" : "Before indicator list" } } });
    }
    if (path === "/api/indicators") {
      await pendingList;
      listReleased = true;
      return route.fulfill({ json: { items: [], total: 0, page: 1, pageSize: 20,
        facets: { dimension: {}, status: {} }, stats: { indicatorCount: 0 } } });
    }
    if (path === "/api/public-catalog/config") {
      return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
    }
    if (path === "/api/auth/me") {
      return route.fulfill({ json: { data: { role: "admin", user: "tester", name: "Tester",
        permissions: ["indicator:read", "system:menu:read"] } } });
    }
    return route.fulfill({ json: { items: [] } });
  });
  const switchLocale = await observeLocaleSwitch(page, true);
  const error = page.getByRole("alert").filter({ hasText: "HTML" });
  const readiness = page.locator('.module-readiness[data-module="indicator"]');
  const filters = page.locator(".sidebar-filter-group").first();
  try {
    await page.goto("/indicator-maintenance/TEST_42");
    await expect(error).toContainText("接口返回的是 HTML 页面而不是 JSON");
    await expect(filters).toHaveAttribute("aria-busy", "true");
    await expect(readiness).toContainText("Before indicator list");
  } finally {
    releaseList();
  }
  await expect(filters).not.toHaveAttribute("aria-busy", "true");
  await expect(readiness).toContainText("After indicator list");
  await switchLocale("en-US", async () => {
    await expect(error).toContainText("The API returned HTML instead of JSON");
    await expect(error.getByRole("heading")).toHaveText("Unable to load indicator information");
  });
});
