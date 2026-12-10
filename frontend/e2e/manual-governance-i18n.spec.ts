import { expect, test } from "@playwright/test";
import { observeLocaleSwitch } from "./fixtures/locale-switch";

test("Remote: governance registration keeps its draft, validation and asset search across language changes", async ({ page }) => {
  test.skip(process.env["VITE_API_MODE"] !== "remote", "Governance registration uses the remote API.");
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/me") return route.fulfill({ json: { data: {
      role: "admin", user: "admin", permissions: ["code_table:read", "code_table:write", "asset:read"],
    } } });
    if (path === "/api/public-catalog/config") return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
    if (path === "/api/manual-code-tables/registrations/page") return route.fulfill({ json: {
      items: [], total: 0, page: 1, pageSize: 20,
      stats: { total: 0, enabled: 0, disabled: 0, styleCount: 0, bound: 0, legacy: 0, standards: 0 },
      facets: { styleTotal: 0, statusTotal: 0, styles: {}, statuses: { enabled: 0, disabled: 0 } },
    } });
    return route.fulfill({ json: { items: [], hasMore: false } });
  });
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.goto("/code-table-maintenance");
  await page.getByRole("button", { name: "登记物理资产", exact: true }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("查找数仓资产").fill("prod.dim_地区");
  await dialog.getByLabel("码表用途").fill("业务枚举 / V2");
  await dialog.getByRole("button", { name: "确认保存" }).click();
  await expect(dialog.getByRole("alert")).toHaveText("请填写操作原因。");
  await page.waitForLoadState("networkidle");
  await switchLocale("en-US", async () => {
    await expect(dialog.getByRole("heading", { name: "Register physical asset" })).toBeVisible();
    await expect(dialog.getByRole("alert")).toHaveText("Enter a reason for this change.");
    await expect(dialog.getByLabel("Code table purpose")).toHaveValue("业务枚举 / V2");
    await expect(dialog.getByLabel("Find a warehouse asset")).toHaveValue("prod.dim_地区");
  }, { modalOpen: true });
});
