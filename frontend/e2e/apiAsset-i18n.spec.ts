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
  await page.getByRole("button", { name: "+ 添加" }).first().click();
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByLabel("第 1 行名称")).toHaveAccessibleDescription("请输入第 1 行参数名称。");
  await switchLocale("en-US", async () => {
    await expect(page.getByLabel("API name", { exact: true })).toHaveValue("保留草稿");
    await expect(page.getByLabel("Row 1 Name", { exact: true })).toHaveAccessibleDescription("Enter the parameter name in row 1.");
    await expect(page.getByLabel("Row 1 Location", { exact: true })).toHaveText("Query");
  });
});

test("Remote: API detail errors retain raw server diagnostics across a language switch without reloading", async ({ page }) => {
  test.skip(!remote, "Uses intercepted Remote API responses.");
  const diagnostic = "API 资产详情接口返回格式无效";
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    switch (new URL(route.request().url()).pathname) {
      case "/api/auth/me":
        return route.fulfill({ json: { data: { role: "admin", user: "tester", permissions: ["api_asset:read"] } } });
      case "/api/public-catalog/config":
        return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
      case "/api/api-assets/page":
        return route.fulfill({ json: { items: [], total: 0, page: 1, pageSize: 20, stats: { total: 0 },
          facets: { status: {}, method: {}, downstreamSystemId: {} } } });
      case "/api/api-assets/ORDERS":
        return route.fulfill({ status: 503, json: { error: { message: diagnostic } } });
      default:
        return route.fulfill({ json: { items: [] } });
    }
  });
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.goto("/api-assets/ORDERS");
  const alert = page.getByRole("alert").filter({ hasText: diagnostic });
  await expect(alert).toContainText("API 资产详情加载失败");
  await switchLocale("en-US", async () => {
    await expect(alert).toContainText("Could not load API asset details");
    await expect(alert.getByText(diagnostic, { exact: true })).toBeVisible();
  });
});
