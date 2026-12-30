import { expect, test } from "@playwright/test";
import { observeLocaleSwitch } from "./fixtures/locale-switch";

const remote = process.env["VITE_API_MODE"] === "remote";

test("Mock: API editor keeps unsaved rows and local validation across a language switch", async ({ page }) => {
  test.skip(remote, "Uses the Mock admin session.");
  await page.addInitScript(() => {
    localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin", name: "管理员" }));
  });
  const switchLocale = await observeLocaleSwitch(page, false);
  await page.goto("/api-assets/new");
  await page.getByLabel("API 名称").fill("保留草稿");
  const tables = page.locator(".report-picker").filter({ has: page.getByLabel("搜索关联表") });
  await tables.getByRole("button", { name: "下一页" }).click();
  const choice = tables.locator(".report-picker-item").first();
  await expect(choice).toBeVisible();
  const name = await choice.locator(".report-picker-item-title").innerText();
  await tables.getByRole("textbox").fill(name);
  await expect(tables.locator(".report-picker-item")).toHaveCount(1);
  await choice.press("Enter");
  await page.getByRole("button", { name: "+ 添加" }).first().click();
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByLabel("第 1 行名称")).toHaveAccessibleDescription("请输入第 1 行参数名称。");
  await switchLocale("en-US", async () => {
    await expect(page.getByRole("textbox", { name: "Search Related tables" })).toHaveValue(name);
    await expect(page.getByRole("navigation", { name: "Related tables pages" })).toBeVisible();
    await expect(page.locator(".report-ref-chip-text")).toHaveText([name]);
    await expect(page.getByLabel("API name", { exact: true })).toHaveValue("保留草稿");
    await expect(page.getByLabel("Row 1 Name", { exact: true })).toHaveAccessibleDescription("Enter the parameter name in row 1.");
    await expect(page.getByLabel("Row 1 Location", { exact: true })).toHaveText("Query");
  });
});

for (const detailsOnly of [false, true]) test(`Remote: API detail retains ${detailsOnly ? "server details" : "the raw server message"} across a locale switch`, async ({ page }) => {
  test.skip(!remote, "Uses intercepted Remote API responses.");
  const diagnostic = "API 资产详情接口返回格式无效";
  let releaseCatalog = () => {};
  const catalogResponse = new Promise<void>(resolve => { releaseCatalog = resolve; });
  let readinessCalls = 0;
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    switch (new URL(route.request().url()).pathname) {
      case "/api/auth/me":
        return route.fulfill({ json: { data: { role: "admin", user: "tester", permissions: ["api_asset:read"] } } });
      case "/api/public-catalog/config":
        return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
      case "/api/api-assets/systems":
        return route.fulfill({ json: { items: [], selected: null, page: 1, pageSize: 20, total: 0 } });
      case "/api/api-assets/page":
        await catalogResponse;
        return route.fulfill({ json: { items: [], total: 0, page: 1, pageSize: 20, stats: { total: 0 },
          facets: { status: {}, method: {}, downstreamSystemId: {} } } });
      case "/api/portal/readiness":
        readinessCalls += 1;
        return route.fulfill({ json: { status: "ready", numerator: 0, denominator: 1,
          definition: "Catalog readiness" } });
      case "/api/api-assets/ORDERS":
        return route.fulfill({ status: 503, json: { error: detailsOnly ? { details: [diagnostic] } : { message: diagnostic } } });
      default:
        return route.fulfill({ json: { items: [] } });
    }
  });
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.goto("/api-assets/ORDERS");
  const alert = page.getByRole("alert").filter({ hasText: diagnostic });
  const readiness = page.locator('.module-readiness[data-module="apiAsset"]');
  try {
    await expect(alert).toContainText("API 资产详情加载失败");
    await expect(readiness).toContainText("Catalog readiness");
  } finally {
    releaseCatalog();
  }
  await page.waitForLoadState("networkidle");
  expect(readinessCalls).toBe(1);
  await switchLocale("en-US", async () => {
    await expect(alert).toContainText("Could not load API asset details");
    await expect(alert.getByText(diagnostic, { exact: true })).toBeVisible();
  });
  expect(readinessCalls).toBe(1);
});

test("Remote: translating an API list transport failure does not refresh readiness", async ({ page }) => {
  test.skip(!remote, "Uses intercepted Remote API responses.");
  let releaseCatalog = () => {};
  const catalogResponse = new Promise<void>(resolve => { releaseCatalog = resolve; });
  let readinessCalls = 0;
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    switch (new URL(route.request().url()).pathname) {
      case "/api/public-catalog/config":
        return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
      case "/api/api-assets/systems":
        return route.fulfill({ json: { items: [], selected: null, page: 1, pageSize: 20, total: 0 } });
      case "/api/api-assets/page":
        await catalogResponse;
        return route.fulfill({ contentType: "text/html", body: "<html></html>" });
      case "/api/portal/readiness":
        readinessCalls += 1;
        return route.fulfill({ json: { status: "ready", numerator: 0, denominator: 1,
          definition: "Catalog readiness" } });
      default:
        return route.fulfill({ json: { items: [] } });
    }
  });
  const switchLocale = await observeLocaleSwitch(page, true);
  const readiness = page.locator('.module-readiness[data-module="apiAsset"]');
  try {
    await page.goto("/api-assets");
    await expect(readiness).toContainText("Catalog readiness");
  } finally {
    releaseCatalog();
  }
  const alert = page.getByRole("alert").filter({ hasText: "HTML" });
  await expect(alert).toContainText("接口返回的是 HTML 页面而不是 JSON");
  await page.waitForLoadState("networkidle");
  expect(readinessCalls).toBe(1);
  await switchLocale("en-US", async () => {
    await expect(alert).toContainText("The API returned HTML instead of JSON");
  });
  expect(readinessCalls).toBe(1);
});

for (const malformedItem of [false, true]) test(`Remote: API editor ${malformedItem ? "reference contract" : "reference transport"} error switches language and keeps the draft`, async ({ page }) => {
  test.skip(!remote, "Uses intercepted Remote API responses.");
  const chinese = malformedItem ? "指标记录格式无效" : "接口返回的是 HTML 页面而不是 JSON";
  const english = malformedItem ? "Invalid indicator item" : "The API returned HTML instead of JSON";
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    switch (new URL(route.request().url()).pathname) {
      case "/api/auth/me":
        return route.fulfill({ json: { data: { role: "admin", user: "tester", permissions: ["api_asset:read", "api_asset:write", "asset:read", "indicator:read"] } } });
      case "/api/public-catalog/config":
        return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
      case "/api/api-assets/systems":
        return route.fulfill({ json: { items: [], selected: null, page: 1, pageSize: 20, total: 0 } });
      case "/api/api-assets/page":
        return route.fulfill({ json: { items: [], total: 0, page: 1, pageSize: 20, stats: { total: 0 },
          facets: { status: {}, method: {}, downstreamSystemId: {} } } });
      case "/api/assets/references/tables":
        return malformedItem ? route.fulfill({ json: { items: [], page: 1, pageSize: 20, total: 0 } }) : route.fulfill({ contentType: "text/html", body: "<html></html>" });
      case "/api/indicators/references/items":
        return route.fulfill({ json: { items: malformedItem ? [null] : [], page: 1, pageSize: 20, total: malformedItem ? 1 : 0 } });
      default:
        return route.fulfill({ json: { items: [] } });
    }
  });
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.goto("/api-assets/new");
  const alert = page.getByRole("alert").filter({ has: page.getByRole("button", { name: /加载关联资产|Retry loading related assets/ }) });
  await expect(alert).toContainText(chinese);
  await page.getByLabel("API 名称", { exact: true }).fill("保留引用草稿");
  await page.waitForLoadState("networkidle");
  await switchLocale("en-US", async () => {
    await expect(alert).toContainText(english);
    await expect(alert.getByRole("button", { name: "Retry loading related assets" })).toBeVisible();
    await expect(page.getByLabel("API name", { exact: true })).toHaveValue("保留引用草稿");
  });
});
