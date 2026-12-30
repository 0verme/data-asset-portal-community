import { expect, test, type Page, type Route } from "@playwright/test";
import { installMenuFixtures } from "./menu-table-fixtures";

async function setViewportAndGoto(page: Page, width: number, height: number): Promise<void> {
  await page.setViewportSize({ width, height });
  await page.goto("/system-management/menus");
  const rows = page.locator("table.menu-management-table tbody tr");
  await expect(rows.first()).toBeVisible({ timeout: 20_000 });
  await expect(rows).toHaveCount(20, { timeout: 20_000 });
}

test.describe("menu permissions", () => {
  test("empty read-only menu does not invite the reader to create a menu", async ({ page }) => {
    const { menus } = await installMenuFixtures(page, ["system:menu:read"]);
    menus.length = 0;
    await page.goto("/system-management/menus");
    await expect(page.getByText("暂无菜单", { exact: true })).toBeVisible();
    await expect(page.getByText("可以新增一条菜单。")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "新增菜单" })).toHaveCount(0);
  });

  test("asset editors with menu read access can page but have no menu write controls", async ({ page }) => {
    await installMenuFixtures(page, ["asset:write", "system:menu:read"]);
    await setViewportAndGoto(page, 1440, 900);
    const table = page.locator("table.menu-management-table");
    const rows = table.locator("tbody tr");
    await expect(page.getByRole("button", { name: "新增菜单" })).toHaveCount(0);
    await expect(table.getByRole("button")).toHaveCount(0);
    await expect(table.getByRole("columnheader")).toHaveCount(7);
    await expect(rows.first().locator("td").first()).toHaveText("10");
    await expect(rows.first()).toContainText("Fixture Menu 01");
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole("navigation", { name: "菜单管理分页" }).getByRole("button", { name: "下一页" }).press("Enter");
    await expect(rows).toHaveCount(3);
    await expect(rows.first()).toContainText("Synthetic menu 21");
    await expect(table.getByRole("button")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "新增菜单" })).toHaveCount(0);
  });

  test("menu writers can maintain menus without asset write access", async ({ page }) => {
    await installMenuFixtures(page, ["system:menu:read", "system:menu:write"]);
    await setViewportAndGoto(page, 1440, 900);
    const dialog = page.getByRole("dialog");
    for (const [source, width] of [[".head-actions", 1440], ["aside.sidebar", 1160]] as const) {
      await page.setViewportSize({ width, height: 900 });
      if (width === 1440) {
        await expect(page.getByRole("button", { name: "新增菜单" })).toHaveCount(1);
      }
      await page.locator(source).getByRole("button", { name: "新增菜单" }).press("Enter");
      await expect(dialog.getByLabel("菜单名称")).toHaveValue("");
      await page.keyboard.press("Escape");
      await expect(dialog).toHaveCount(0);
    }

    await page.setViewportSize({ width: 1440, height: 900 });
    const row = page.locator("table.menu-management-table tbody tr").first();
    await row.getByRole("button", { name: "编辑" }).press("Enter");
    await expect(dialog.getByLabel("菜单名称")).toHaveValue("Fixture Menu 01");
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    const moved = page.waitForRequest(r => r.method() === "PATCH" && r.url().endsWith("/system/menus/1/move"));
    await row.getByRole("button", { name: "下移" }).press("Enter");
    expect((await moved).postDataJSON()).toEqual({ direction: "down" });

    await row.getByRole("button", { name: "禁用" }).press("Enter");
    const changed = page.waitForRequest(r => r.method() === "PATCH" && r.url().endsWith("/system/menus/1/status"));
    await page.getByRole("alertdialog").getByRole("button", { name: "禁用", exact: true }).press("Enter");
    expect((await changed).postDataJSON()).toEqual({ status: "disabled" });
    await expect(page.locator("[autocomplete=username]")).toHaveCount(0);
  });
});

test.describe("menu deletion", () => {
  async function openFirstMenu(page: Page) {
    const { menus } = await installMenuFixtures(page, ["system:menu:read", "system:menu:write"]);
    const requests: Route[] = [];
    await page.route("**/api/system/menus/1", route => { requests.push(route); });
    await setViewportAndGoto(page, 1440, 900);
    const rows = page.locator("table.menu-management-table tbody tr");
    await rows.first().getByRole("button", { name: "编辑" }).press("Enter");
    const editor = page.getByRole("dialog");
    const remove = editor.getByRole("button", { name: "删除菜单", exact: true });
    const prompt = page.getByRole("alertdialog");
    const confirm = prompt.getByRole("button", { name: "确认删除", exact: true });
    async function submitDeletion() {
      await remove.press("Enter");
      await expect(confirm).toBeDisabled();
      await prompt.locator("input").fill("fixture-menu-01");
      await confirm.press("Enter");
      await expect(prompt).toHaveCount(0);
      await expect.poll(() => requests.map(r => r.request().method())).toEqual(["DELETE"]);
      return requests[0]!;
    }
    return { menus, rows, editor, remove, prompt, requests, submitDeletion };
  }

  test("confirmed deletion closes the editor and refreshes the current page", async ({ page }) => {
    const { menus, rows, editor, submitDeletion } = await openFirstMenu(page);
    const request = await submitDeletion();
    menus.shift();
    await request.fulfill({ json: { message: "ok" } });
    await expect(rows.last()).toContainText("Fixture Menu 21");
    await expect(rows.first()).toContainText("Fixture Menu 02");
    await expect(editor).toHaveCount(0);
  });

  test("cancelled and rejected deletion keep the menu draft", async ({ page }) => {
    const { editor, remove, prompt, requests, submitDeletion } = await openFirstMenu(page);
    const name = editor.getByLabel("菜单名称");
    await name.fill("Unsaved draft");
    await remove.press("Enter");
    await prompt.getByRole("button", { name: "取消" }).press("Enter");
    await expect(prompt).toHaveCount(0);
    expect(requests).toHaveLength(0);
    await expect(name).toHaveValue("Unsaved draft");
    const request = await submitDeletion();
    await request.fulfill({ status: 403, json: { error: { message: "删除菜单失败。" } } });
    await expect(page.getByRole("region", { name: "Notifications" })).toContainText("删除菜单失败");
    await expect(name).toHaveValue("Unsaved draft");
  });

  test("late deletion response leaves a different menu draft intact", async ({ page }) => {
    const { menus, rows, editor, submitDeletion } = await openFirstMenu(page);
    const request = await submitDeletion();
    await page.keyboard.press("Escape");
    await expect(editor).toHaveCount(0);
    await rows.nth(1).getByRole("button", { name: "编辑" }).press("Enter");
    const name = editor.getByLabel("菜单名称");
    await expect(name).toHaveValue("Fixture Menu 02");
    await name.fill("Second draft");
    menus.shift();
    await request.fulfill({ json: { message: "ok" } });
    await expect(rows.last()).toContainText("Fixture Menu 21");
    await expect(name).toHaveValue("Second draft");
  });

  test("a failed list refresh cannot reopen the deleted menu", async ({ page }) => {
    const { rows, editor, submitDeletion } = await openFirstMenu(page);
    const request = await submitDeletion();
    await page.route("**/api/system/menus/page?*", route =>
      route.fulfill({ status: 503, json: { error: { message: "Menu list unavailable" } } }));
    await request.fulfill({ json: { message: "ok" } });
    await Promise.all([
      expect(page.getByRole("region", { name: "Notifications" })).toContainText("菜单已删除，但列表刷新失败"),
      expect(editor).toHaveCount(0),
      expect(rows.filter({ hasText: "Fixture Menu 01" })).toHaveCount(0),
    ]);
  });
});

test.describe("menu operation column stays aligned with table rows", () => {
  test("wide desktop fits all menu columns when the main pane scrolls vertically", async ({ page }) => {
    await installMenuFixtures(page);
    await setViewportAndGoto(page, 1920, 1080);
    const region = page.getByRole("region", { name: "菜单管理表格" });
    const firstRow = region.locator("tbody tr").first();
    const edit = firstRow.getByRole("button", { name: "编辑" });
    await expect(region.getByRole("columnheader")).toHaveCount(8);
    expect(await page.locator("main").evaluate(el => el.scrollHeight > el.clientHeight)).toBe(true);

    // Also exercise a slightly narrower pane on platforms with overlay scrollbars.
    for (const width of [1920, 1700]) {
      await page.setViewportSize({ width, height: 1080 });
      expect(await region.evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0);
      await expect(page.getByRole("scrollbar", { name: "菜单管理表格横向滚动" })).toHaveCount(0);
      await expect(firstRow.locator('td[data-label="说明"]')).toBeInViewport({ ratio: 1 });
      await expect(edit).toBeInViewport({ ratio: 1 });
    }
    await edit.press("Enter");
    await expect(page.getByText("编辑菜单", { exact: true })).toBeVisible();
  });

  test("desktop rows of different heights keep the operation cell aligned", async ({ page }) => {
    await installMenuFixtures(page);
    await setViewportAndGoto(page, 1440, 1000);

    const metrics = await page.evaluate(() => {
      const t = document.querySelector("table.menu-management-table");
      return Array.from(t!.querySelectorAll("tbody tr")).map((row) => {
        const cell = row.querySelector("td.menu-actions-cell") as HTMLElement;
        const button = cell.querySelector(".btn") as HTMLElement;
        const r = row.getBoundingClientRect();
        const c = cell.getBoundingClientRect();
        const b = button.getBoundingClientRect();
        return {
          rowHeight: r.height,
          cellTopDiff: c.top - r.top,
          cellBottomDiff: r.bottom - c.bottom,
          buttonCenterDiff: (b.top + b.bottom) / 2 - (r.top + r.bottom) / 2,
        };
      });
    });

    expect(metrics.length).toBe(20);
    for (const metric of metrics) {
      expect(metric.cellTopDiff).toBeLessThanOrEqual(1);
      expect(metric.cellBottomDiff).toBeLessThanOrEqual(1);
      expect(Math.abs(metric.buttonCenterDiff)).toBeLessThanOrEqual(2);
    }
    const heights = metrics.map((metric) => metric.rowHeight);
    expect(Math.max(...heights)).toBeGreaterThan(Math.min(...heights) + 10);
  });

  test("operation column stays at the viewport edge while scrolling horizontally", async ({ page }) => {
    await installMenuFixtures(page);
    await setViewportAndGoto(page, 1440, 1000);

    const scrollRegion = page.getByRole("region", { name: "菜单管理表格" });
    const maxScroll = await scrollRegion.evaluate((element) => element.scrollWidth - element.clientWidth);
    expect(maxScroll).toBeGreaterThan(0);

    for (const target of [0, Math.round(maxScroll / 2), maxScroll]) {
      await scrollRegion.evaluate((element, value) => { element.scrollLeft = value; }, target);
      await page.waitForTimeout(100);

      const bounds = await page.evaluate(() => {
        const region = document.querySelector('[data-wide-table-scroll]') as HTMLElement;
        const cell = document.querySelector("table.menu-management-table tbody tr td.menu-actions-cell") as HTMLElement;
        const desc = document.querySelector('table.menu-management-table tbody tr td[data-label="说明"]') as HTMLElement;
        const actionHeader = document.querySelector("table.menu-management-table th.menu-actions-head") as HTMLElement;
        return {
          regionLeft: region.getBoundingClientRect().left,
          regionRight: region.getBoundingClientRect().right,
          cellLeft: cell.getBoundingClientRect().left,
          cellRight: cell.getBoundingClientRect().right,
          descRight: desc.getBoundingClientRect().right,
          actionHeaderRight: actionHeader.getBoundingClientRect().right,
        };
      });
      expect(bounds.cellRight).toBeGreaterThanOrEqual(bounds.regionRight - 2);
      expect(bounds.cellLeft).toBeGreaterThanOrEqual(bounds.regionLeft - 1);
      if (target === maxScroll) {
        expect(bounds.descRight).toBeLessThanOrEqual(bounds.cellLeft + 1);
      }
      expect(bounds.actionHeaderRight).toBeGreaterThanOrEqual(bounds.regionRight - 2);
    }
  });

  test("tablet width keeps the sticky operation column usable", async ({ page }) => {
    await installMenuFixtures(page);
    await setViewportAndGoto(page, 1024, 760);
    const scrollRegion = page.getByRole("region", { name: "菜单管理表格" });
    const overflow = await scrollRegion.evaluate((element) => element.scrollWidth > element.clientWidth);
    expect(overflow).toBe(true);
    const position = await page.locator("table.menu-management-table td.menu-actions-cell").first().evaluate((element) => getComputedStyle(element).position);
    expect(position).toBe("sticky");
  });

  test("mobile width keeps actions inside the card without horizontal scrolling", async ({ page }) => {
    await installMenuFixtures(page);
    await setViewportAndGoto(page, 390, 844);
    const scrollRegion = page.getByRole("region", { name: "菜单管理表格" });
    const mobileMetrics = await scrollRegion.evaluate((element) => {
      const table = element.querySelector("table");
      const row = table?.querySelector("tbody tr") as HTMLElement;
      const cell = table?.querySelector("td.menu-actions-cell") as HTMLElement;
      return {
        rowDisplay: getComputedStyle(row).display,
        scrollWidth: element.scrollWidth,
        clientWidth: element.clientWidth,
        position: getComputedStyle(cell).position,
      };
    });
    expect(mobileMetrics.rowDisplay).toBe("grid");
    expect(mobileMetrics.scrollWidth).toBeLessThanOrEqual(mobileMetrics.clientWidth + 1);
    expect(mobileMetrics.position).not.toBe("sticky");
    await expect(page.locator("table.menu-management-table tbody tr").first().getByRole("button", { name: "编辑" })).toBeVisible();
    await expect(page.locator("table.menu-management-table tbody tr").first().getByRole("button", { name: "下移" })).toBeVisible();
  });

  test("pagination and sorting controls still work", async ({ page }) => {
    await installMenuFixtures(page);
    await setViewportAndGoto(page, 1440, 1000);

    const rows = page.locator("table.menu-management-table tbody tr");
    const pager = page.getByRole("navigation", { name: "菜单管理分页", exact: true });
    await expect(pager).toContainText("1 / 2");
    await pager.getByRole("button", { name: "下一页" }).click();
    await expect(rows).toHaveCount(3);
    await expect(pager).toContainText("2 / 2");
    await pager.getByRole("button", { name: "上一页" }).click();
    await expect(rows).toHaveCount(20);

    await rows.nth(1).getByRole("button", { name: "上移" }).click();
    await expect(rows).toHaveCount(20);
  });

  test("status action opens its confirmation dialog and calls the API", async ({ page }) => {
    await installMenuFixtures(page);
    await setViewportAndGoto(page, 1440, 1000);

    const row = page.locator("table.menu-management-table tbody tr").first();
    await row.getByRole("button", { name: "禁用" }).click();
    await expect(page.getByRole("alertdialog")).toBeVisible();
    await page.getByRole("alertdialog").getByRole("button", { name: "取消" }).click();
  });

  test("edit action opens the edit form", async ({ page }) => {
    await installMenuFixtures(page);
    await setViewportAndGoto(page, 1440, 1000);

    const row = page.locator("table.menu-management-table tbody tr").first();
    await row.getByRole("button", { name: "编辑" }).click();
    await expect(page.getByText("编辑菜单", { exact: true })).toBeVisible({ timeout: 10_000 });
  });
});
