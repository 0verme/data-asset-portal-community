import { expect, test, type Page } from "@playwright/test";

const existingAsset = "dwm_trade_order_item_di";
const remote = process.env["VITE_API_MODE"] === "remote";

function recordApi(page: Page) {
  const requests: string[] = [];
  page.on("request", request => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/")) requests.push(`${request.method()} ${url.pathname}${url.search}`);
  });
  return requests;
}

async function toEnglish(page: Page) {
  const switcher = page.locator('button[data-locale-target="en-US"]:visible');
  if (await switcher.count() === 0) {
    await page.getByRole("button", { name: "打开导航", exact: true }).click();
  }
  await switcher.click();
  await expect(page.locator("html")).toHaveAttribute("lang", "en-US");
  if (await page.locator("#mobile-sidebar.open").count()) await page.keyboard.press("Escape");
}

test("Mock: language preserves a warehouse filter, next page, and displayed rows", async ({ page }) => {
  test.skip(remote, "Uses the Mock catalog.");
  const requests = recordApi(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto(`/data-warehouse?domain=${encodeURIComponent("交易")}`);
  const rows = page.locator(".asset-page table.dt tbody tr");
  const pager = page.locator(".dap-table-pagination__page-index");
  await page.getByRole("button", { name: "下一页" }).click();
  await expect(pager).toHaveText(/^2 \/ \d+$/);
  const rowLinks = rows.locator("td:first-child");
  const rowNames = await rowLinks.allTextContents();
  expect(rowNames.length).toBeGreaterThan(0);
  const url = page.url();
  expect(new URL(url).searchParams.get("domain")).toBe("交易");

  await toEnglish(page);
  await expect(pager).toHaveText(/^2 \/ \d+$/);
  await expect(page).toHaveURL(url);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  expect(await rowLinks.allTextContents()).toEqual(rowNames);
  expect(requests).toEqual([]);
});

test("Mock: mobile dark portal keeps the active Ask AI result and its original answer", async ({ page }) => {
  test.skip(remote, "Uses built-in Mock AI and does not call an external model.");
  const requests = recordApi(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto(`/?q=${existingAsset}&scope=asset`);
  await expect(page.locator(".sp-hit-title").filter({ hasText: existingAsset }).first()).toBeVisible();
  const query = page.locator(".sp-search-field input");
  const question = "订单金额在哪张表？";
  await query.fill(question);
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect(page.locator(".sp-ai-candidate").first()).toBeVisible();
  const answer = page.locator(".sp-ai-summary");
  await expect(answer).toContainText("模拟演示");
  const original = await answer.innerText();
  const url = page.url();
  await expect(page.locator("#sp-ai-tab")).toHaveAttribute("aria-selected", "true");

  await toEnglish(page);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("#sp-ai-tab")).toHaveAttribute("aria-selected", "true");
  await expect(query).toHaveValue(question);
  await expect(answer).toHaveText(original);
  await expect(page).toHaveURL(url);
  expect(requests).toEqual([]);
});

test("Remote: edit draft and shared confirmation keep original values across both locales", async ({ page }) => {
  test.skip(!remote, "Uses intercepted HTTP routes for Remote.");
  const requests = recordApi(page);
  const table = {
    assetId: 42, name: "order_items", schema: "commerce", cn: "合成业务表",
    domain: "Commerce", layer: "DWD", owner: "Warehouse team", fieldCount: 1,
    fields: [{ fieldId: 99, name: "order_id", cn: "订单编号", type: "BIGINT", pk: true, nullable: false }],
  };
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const url = new URL(route.request().url());
    switch (url.pathname) {
      case "/api/auth/me": return route.fulfill({ json: { data: {
        user: "reviewer", role: "admin", permissions: ["asset:read", "asset:write"],
      } } });
      case "/api/public-catalog/config":
        return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
      case "/api/system/public-config":
        return route.fulfill({ json: { data: { site: { display_name: url.searchParams.get("lang") === "en-US" ? "English portal" : "中文门户" } } } });
      case "/api/system/menus":
        return route.fulfill({ json: { items: [{
          id: "1", code: "dwm", name: "数据仓库", path: "/data-warehouse", icon: "database",
          order: 1, status: "enabled", adminOnly: false, navPlacement: "primary",
        }] } });
      case "/api/assets/42": return route.fulfill({ json: { data: table } });
      case "/api/assets/domains": return route.fulfill({ json: { items: [{ name: "Commerce", count: 1 }] } });
      case "/api/assets/layers": return route.fulfill({ json: { items: [{ code: "DWD", cn: "明细数据", count: 1 }] } });
      case "/api/assets/tables": return route.fulfill({ json: { items: [table], total: 1 } });
      default: return route.fulfill({ json: { items: [] } });
    }
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/data-warehouse/order_items/edit?assetId=42");
  // Use the existing label to establish the editor is ready before collecting switch traffic.
  const ownerInChinese = page.getByRole("textbox", { name: "负责人" });
  await expect(ownerInChinese).toHaveValue("Warehouse team");
  const draft = "未保存的负责人";
  await ownerInChinese.fill(draft);
  await expect(page.locator(".brand-name")).toContainText("中文门户");
  const url = page.url();
  requests.length = 0;
  await toEnglish(page);
  await expect(page.locator(".brand-name")).toContainText("English portal");
  await expect(page.getByRole("textbox", { name: "Owner" })).toHaveValue(draft);
  await expect(page).toHaveURL(url);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

  // Use the shipping dialog service. The modal intentionally traps focus, so
  // change the locale via the same action used by the language switcher.
  const name = "财务表<保留原文>";
  await page.evaluate(async (assetName) => {
    const servicePath = "/src/components/common/confirmService.tsx";
    const { confirmDeleteAction } = await import(servicePath);
    void confirmDeleteAction({ name: assetName, confirmKeyword: assetName });
  }, name);
  const dialog = page.getByRole("alertdialog");
  const keyword = dialog.getByRole("textbox");
  await expect(dialog).toContainText(`Deleting this item “${name}” cannot be undone.`);
  await keyword.fill(name.slice(0, 3));
  await expect(dialog.getByRole("button", { name: "Confirm deletion" })).toBeDisabled();
  await page.evaluate(async () => {
    const localePath = "/src/i18n/index.ts";
    const { changeLanguage } = await import(localePath);
    await changeLanguage("zh-CN");
  });
  await expect(dialog).toContainText(`“${name}”删除后将无法恢复`);
  await expect(keyword).toHaveValue(name.slice(0, 3));
  await keyword.fill(name);
  await expect(dialog.getByRole("button", { name: "确认删除" })).toBeEnabled();
  await dialog.getByRole("button", { name: "取消" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("textbox", { name: "负责人" })).toHaveValue(draft);
  await expect(page.locator(".brand-name")).toContainText("中文门户");
  expect(requests).toEqual([
    "GET /api/system/public-config?lang=en-US",
    "GET /api/system/public-config?lang=zh-CN",
  ]);
});

test("Mock: the detail tab and its original SQL survive a live language switch", async ({ page }) => {
  test.skip(remote, "Uses the Mock warehouse detail.");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/data-warehouse/${existingAsset}`);
  await page.getByRole("tab", { name: "建表语句" }).click();
  const sql = page.locator(".ddl-code");
  await expect(sql).toContainText(existingAsset);
  const original = await sql.innerText();
  const url = page.url();
  await toEnglish(page);
  await expect(page.getByRole("tab", { name: "Create statement" })).toHaveAttribute("aria-selected", "true");
  await expect(page).toHaveURL(url);
  await expect(sql).toHaveText(original);
});
