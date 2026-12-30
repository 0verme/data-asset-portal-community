import { expect, test, type Page } from "@playwright/test";

async function mockSession(page: Page, permissions?: string[]) {
  await page.addInitScript((grants) => {
    const user = grants ? { role: "custom", user: "qa", permissions: grants } : { role: "admin", user: "admin" };
    localStorage.setItem("dap_auth", JSON.stringify(user));
  }, permissions);
}

test("Mock: governance direct access and navigation respect private grants", async ({ page }) => {
  await page.goto("/governance-todos");
  await expect(page.getByRole("heading", { name: "请登录后查看治理待办。" })).toBeVisible();
  await expect(page.locator(".todo-page")).toHaveCount(0);

  await mockSession(page, ["asset:write", "governance_todo:write"]);
  await page.reload();
  await expect(page.getByRole("heading", { name: "当前账号无权查看治理待办。" })).toBeVisible();
  await expect(page.locator(".todo-page")).toHaveCount(0);
  await expect(page.locator('[data-nav-measure-item="governanceTodos"]')).toHaveCount(0);
});

test("Mock: the homepage checks governance read access and opens the assigned list", async ({ page }) => {
  await mockSession(page, ["governance_todo:write"]);
  await page.goto("/");
  await expect(page.locator(".sp-stat-card").first()).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(page.locator(".workspace-tools")).toBeVisible();
  await expect(page.locator(".workspace-tools").getByRole("button", { name: "分配给我" })).toHaveCount(0);
  const mine = page.getByRole("region", { name: "分配给我" });
  await expect(mine).toHaveCount(0);
  const reader = await page.context().newPage();
  await reader.setViewportSize({ width: 1280, height: 900 });
  await mockSession(reader, ["governance_todo:read"]);
  await reader.goto("/");
  const assigned = reader.getByRole("region", { name: "分配给我" });
  await expect(assigned.locator("h3 small")).toHaveText("0");
  await assigned.getByRole("button", { name: "全部" }).click();
  await expect(reader).toHaveURL(/\/governance-todos$/);
  await expect(reader.locator("[aria-selected=true] [data-view=mine]")).toBeVisible();
  await expect(reader.getByRole("heading", { name: "暂无待办" })).toBeVisible();
  await expect(reader.getByRole("button", { name: "新建待办" })).toHaveCount(0);
  await reader.locator(".workspace-rail").getByRole("button", { name: "首页" }).click();
  await reader.locator(".workspace-tools").getByRole("button", { name: "通知中心" }).click();
  await reader.getByRole("dialog", { name: "通知中心" }).getByRole("button", { name: "分配给我" }).click();
  await expect(reader.locator("[aria-selected=true] [data-view=mine]")).toBeVisible();
});

test("Mock: a reader opens the English mobile to-do list without maintenance controls", async ({ page }) => {
  await mockSession(page, ["governance_todo:read"]);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/data-warehouse?lang=en-US");
  await page.locator("button.hamburger").click();
  await page.getByRole("button", { name: "Asset Governance", exact: true }).click();
  await expect(page).toHaveURL(/\/governance-todos$/);
  await expect(page.getByRole("heading", { name: "Governance To-Dos" })).toBeVisible();
  await expect(page.locator(".todo-table tbody tr").first()).toBeVisible();
  await expect(page.getByRole("button", { name: /New to-do|Bulk edit|Export CSV|Edit|Health reports/ })).toHaveCount(0);
  await expect(page.locator(".todo-table")).not.toContainText("MISSING_OWNER");
  await expect(page.getByRole("tab", { name: /Trash/ })).toHaveCount(0);
  await page.getByRole("button", { name: "核对销售额与净销售额的退款统计范围", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.locator(".todo-history li").first()).toBeVisible();
  await expect(dialog.getByRole("button", { name: /Edit|Delete|Submit for review/ })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("Mock: health evidence links to a pinned to-do, issue history and the authorized asset", async ({ page }) => {
  await mockSession(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
  await page.goto("/governance-todos?lang=en-US");
  await page.getByRole("button", { name: "Health reports", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.locator(".health-report-list li")).toHaveCount(2);
  await dialog.getByRole("searchbox").fill("review");
  await expect(dialog.locator(".health-report-list li")).toHaveCount(1);
  await dialog.getByRole("button", { name: "Warehouse review" }).click();
  await expect(dialog.locator(".report-unchecked")).toContainText("Not checked");
  await expect(dialog.locator(".report-finding")).toContainText("Truncated");
  await expect(dialog.locator(".report-finding")).toContainText("owner_name");
  await page.screenshot({ path: test.info().outputPath("health-report.png"), animations: "disabled" });
  await dialog.getByRole("button", { name: "View to-do" }).click();
  await dialog.getByRole("button", { name: "Edit", exact: true }).click();
  await expect(dialog.locator(".todo-picker .todo-asset")).toContainText("dwm_product_sku_detail_di");
  await expect(dialog.locator(".todo-picker button")).toHaveCount(0);
  await dialog.getByRole("textbox", { name: "Work notes" }).fill("Waiting for an owner");
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect(dialog.locator(".todo-history li").first()).toContainText("Work notes");
  await dialog.getByRole("button", { name: "Latest report" }).click();
  await expect(dialog.locator(".todo-detail h2")).toHaveText("Warehouse review");
  await dialog.getByRole("button", { name: "View to-do" }).click();
  await dialog.getByRole("button", { name: "Reports for this issue" }).click();
  await expect(dialog.locator(".health-report-list li")).toHaveCount(2);
  await dialog.getByRole("button", { name: "Warehouse baseline" }).click();
  await dialog.getByRole("button", { name: "Asset health history" }).click();
  await expect(dialog.locator(".health-report-list li")).toHaveCount(2);
  await dialog.getByRole("button", { name: "Warehouse review" }).click();
  await dialog.locator("button.todo-asset").click();
  await expect(page).toHaveURL("/data-warehouse/dwm_product_sku_detail_di?assetId=1");
});

test("Mock: governance links open all four typed assets and incomplete lists", async ({ page }) => {
  await mockSession(page);
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/data-warehouse");
  await page.locator("#workspace-rail").getByRole("button", { name: "资产治理" }).click();
  await expect(page.getByRole("navigation", { name: "资产治理" }).getByRole("button", { name: "治理待办" }))
    .toHaveAttribute("aria-current", "page");

  for (const [title, key, path, text] of [
    ["补充商品明细表", "dwm_product_sku_detail_di", "/data-warehouse/dwm_product_sku_detail_di?assetId=1", "商品 SKU 明细中间表"],
    ["核对销售额", "ORD00002", "/indicator-maintenance/ORD00002", "净销售额"],
    ["复核库存日报", "RPT_INVENTORY_DAILY", "/report-assets/RPT_INVENTORY_DAILY", "库存健康日报"],
    ["复核库存日报", "STOCK_QUERY", "/api-assets/STOCK_QUERY", "商品库存查询 API"],
  ] as const) {
    await page.locator(".todo-link").filter({ hasText: title }).click();
    await page.getByRole("dialog").locator(".todo-asset").filter({ hasText: key }).click();
    await expect(page).toHaveURL(path);
    await expect(page.locator(".todo-page")).toHaveCount(0);
    await expect(page.getByRole("main")).toContainText(text);
    await page.goBack();
    await expect(page).toHaveURL(/\/governance-todos$/);
  }

  for (const [label, path] of [
    ["数据仓库", "/data-warehouse"], ["指标维护", "/indicator-maintenance"],
    ["报表资产", "/report-assets"], ["API 资产", "/api-assets"],
  ] as const) {
    await page.getByRole("navigation", { name: "未达标资产" }).getByRole("button", { name: label }).click();
    await expect(page).toHaveURL(path + "?readiness=incomplete");
    await expect(page.locator(".readiness-filter")).toBeVisible();
    await page.goBack();
  }
});
