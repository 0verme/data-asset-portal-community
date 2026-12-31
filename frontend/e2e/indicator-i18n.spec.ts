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
  // diagnostic is visible, then retry the unavailable metric independently.
  let releaseList!: () => void;
  const pendingList = new Promise<void>(resolve => { releaseList = resolve; });
  let listReleased = false;
  let readinessCalls = 0;
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const { pathname: path, searchParams } = new URL(route.request().url());
    if (path === "/api/indicators/TEST_42") {
      return route.fulfill({ contentType: "text/html", body: "<html></html>" });
    }
    if (path === "/api/portal/readiness" && searchParams.get("module") === "indicator") {
      readinessCalls += 1;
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
  await expect(readiness).toContainText("Before indicator list");
  expect(readinessCalls).toBe(1);
  await readiness.getByRole("button").click();
  await expect(readiness).toContainText("After indicator list");
  expect(readinessCalls).toBe(2);
  await switchLocale("en-US", async () => {
    await expect(error).toContainText("The API returned HTML instead of JSON");
    await expect(error.getByRole("heading")).toHaveText("Unable to load indicator information");
  });
});

test("Mock: recreating a field with the same name does not resolve an old indicator ID", async ({ page }) => {
  test.skip(remote, "Uses the in-memory Mock catalog.");
  await page.addInitScript(() => {
    localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin", name: "Admin" }));
  });
  await page.goto("/indicator-maintenance/new");
  await expect(page.getByRole("heading", { name: "新增指标" })).toBeVisible();
  // Seed the same in-memory API used by the editor. A reload would reset the mock store.
  await page.evaluate(async ([assets, indicators]) => {
    const { saveAssetTable } = await import(assets!);
    const { createIndicator } = await import(indicators!);
    const field = { name: "amount", cn: "金额", type: "bigint" };
    const table = { name: "amounts", cn: "金额表", layer: "DWD", fields: [field] };
    const created = await saveAssetTable(table);
    const assetId = created.assetId;
    await createIndicator({
      id: "TEST_MOCK", name: "合计", registrar: "tester", registeredAt: "2026-01-01", path: "PRD",
      sources: [{ assetId, fieldId: created.fields[0].fieldId, tableName: "amounts",
        fieldName: "amount", fieldCn: "金额", availability: "available" }],
    });
    await saveAssetTable({ ...table, fields: [] }, { assetId });
    await saveAssetTable(table, { assetId });
    history.pushState({}, "", "/indicator-maintenance/TEST_MOCK/edit");
    dispatchEvent(new PopStateEvent("popstate"));
  }, ["/src/api/assets.ts", "/src/api/indicator.ts"]);
  const source = page.getByRole("combobox", { name: "来源字段 1" });
  await expect(source).toHaveText("amount（当前关系不可解析）");
  await source.click();
  await page.getByRole("option", { name: "金额 · amount", exact: true }).click();
  await expect(source).toHaveText("金额 · amount");
});
