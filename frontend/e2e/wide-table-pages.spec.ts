import { expect, test, type Page } from "@playwright/test";

async function setAdminSession(page: Page): Promise<void> {
  await page.addInitScript(() => {
    localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "table-admin", name: "表格回归管理员" }));
    localStorage.setItem("dap-theme", "light");
  });
}

const listRoutes = [
  ["数据仓库", "/data-warehouse?layout=list"],
  ["指标维护", "/indicator-maintenance?view=list"],
  ["报表资产", "/report-assets?view=list"],
  ["API 资产", "/api-assets?view=list"],
  ["手工码值表", "/code-table-maintenance"],
  ["数据词根", "/root-management"],
  ["上游卸数", "/upstream?view=list"],
  ["下游推送系统", "/push?view=list"],
  ["用户管理", "/system-management/users"],
  ["角色管理", "/system-management/roles"],
  ["菜单管理", "/system-management/menus"],
  ["参数字典", "/system-management/param-dicts"],
  ["操作日志", "/system-management/operation-logs"],
] as const;

test("indicator and report actions are reachable before scrolling and leave the preceding column accessible", async ({ page, browserName }) => {
  await setAdminSession(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  for (const path of ["/indicator-maintenance?view=list", "/report-assets?view=list"]) {
    await page.goto(path);
    const viewport = page.locator(".wide-table-scroll").first();
    const row = viewport.locator("tbody tr").first();
    const actions = row.locator(".row-actions button");
    await expect(actions.first()).toBeVisible();
    expect(await viewport.evaluate(el => el.scrollLeft)).toBe(0);
    await row.locator(".indicator-summary-btn").last().focus();
    const tab = browserName === "webkit" && process.platform === "darwin" ? "Alt+Tab" : "Tab";
    await page.keyboard.press(tab);
    await expect(actions.first()).toBeFocused();
    await expect(actions.last()).toBeInViewport({ ratio: 1 });
    expect(await viewport.evaluate(el => el.scrollLeft)).toBe(0);
    await viewport.evaluate(el => { el.scrollLeft = el.scrollWidth; });
    const gap = await row.evaluate(element => {
      const cells = element.querySelectorAll("td");
      return cells[cells.length - 1]!.getBoundingClientRect().left
        - cells[cells.length - 2]!.getBoundingClientRect().right;
    });
    expect(gap).toBeGreaterThanOrEqual(-1);
    await expect(actions.last()).toBeInViewport({ ratio: 1 });
    await page.keyboard.press("Enter");
    await expect(page.locator(".indicator-detail-drawer")).toBeVisible();
  }
});

async function verifyWideTable(page: Page, label: string): Promise<void> {
  const region = page.locator(".wide-table-scroll").first();
  await expect(region, `${label} should render its list table`).toBeVisible({ timeout: 20_000 });

  const before = await region.evaluate((element) => {
    const table = element.querySelector("table");
    return {
      scrollWidth: element.scrollWidth,
      clientWidth: element.clientWidth,
      tableWidth: table?.getBoundingClientRect().width ?? 0,
    };
  });
  expect(before.tableWidth, `${label} table should have a measurable width`).toBeGreaterThan(0);
  expect(before.scrollWidth, `${label} table content must remain inside its scroll viewport`).toBeGreaterThanOrEqual(before.tableWidth - 1);

  if (before.scrollWidth > before.clientWidth + 1) {
    await region.evaluate((element) => { element.scrollLeft = element.scrollWidth; });
    const rightEdge = await region.evaluate((element) => {
      const headers = Array.from(element.querySelectorAll("thead th"))
        .filter((header) => getComputedStyle(header).display !== "none");
      const lastHeader = headers.at(-1);
      return {
        headerRight: lastHeader?.getBoundingClientRect().right ?? 0,
        viewportRight: element.getBoundingClientRect().right,
      };
    });
    expect(rightEdge.headerRight, `${label} final column should be reachable at the scroll end`)
      .toBeLessThanOrEqual(rightEdge.viewportRight + 2);
    expect(rightEdge.headerRight, `${label} final column should be visible at the scroll end`)
      .toBeGreaterThan(rightEdge.viewportRight - 240);
  }
}

async function verifyMobileCard(page: Page, label: string): Promise<void> {
  const region = page.locator(".wide-table-scroll").first();
  await expect(region, `${label} mobile table viewport should remain visible`).toBeVisible();
  const mobileLayout = await region.evaluate((element) => {
    const table = element.querySelector("table");
    const row = table?.querySelector("tbody tr");
    return {
      isCard: table?.classList.contains("mobile-card-table") ?? false,
      rowDisplay: row ? getComputedStyle(row).display : null,
      scrollWidth: element.scrollWidth,
      clientWidth: element.clientWidth,
    };
  });
  if (mobileLayout.isCard && mobileLayout.rowDisplay) {
    expect(mobileLayout.rowDisplay, `${label} should keep its mobile card rows`).toBe("grid");
    expect(mobileLayout.scrollWidth, `${label} mobile cards should not require wide-table scrolling`)
      .toBeLessThanOrEqual(mobileLayout.clientWidth + 1);
  }
  await expect(page.locator(".wide-table-sticky-scrollbar")).toHaveCount(0);
}

test("mobile card labels leave the full value column to grouped content", async ({ page }) => {
  await setAdminSession(page);
  await page.setViewportSize({ width: 390, height: 844 });
  const groups = [
    ["/data-warehouse?layout=list", ".asset-meaning-context"],
    ["/indicator-maintenance?view=list", ".indicator-path"],
    ["/report-assets?view=list", ".indicator-date span"],
  ] as const;
  for (const [route, selector] of groups) {
    await page.goto(route);
    const detail = page.locator(".mobile-card-table tbody").locator(selector).first();
    await expect(detail).toBeVisible();
    const metrics = await detail.evaluate(element => {
      const cell = element.closest("td")!;
      const bounds = cell.getBoundingClientRect();
      const value = cell.firstElementChild!.getBoundingClientRect();
      const content = element.getBoundingClientRect();
      return {
        labelWidth: value.left - bounds.left,
        inset: content.left - value.left,
        overflow: content.right - bounds.right,
        width: cell.scrollWidth - cell.clientWidth,
      };
    });
    expect(metrics.labelWidth, route).toBeGreaterThan(60);
    expect(metrics.inset, route).toBeGreaterThanOrEqual(-1);
    expect(metrics.overflow, route).toBeLessThanOrEqual(1);
    expect(metrics.width, route).toBeLessThanOrEqual(1);
  }
});

test("audited wide-table pages keep every column reachable without clipping outside the viewport", async ({ page }) => {
  test.setTimeout(180_000);
  await setAdminSession(page);

  for (const [label, route] of listRoutes) {
    await test.step(label, async () => {
      await page.setViewportSize({ width: 1440, height: 850 });
      await page.goto(route);
      // The mock word-root catalog starts empty. Give its table a row in this browser session.
      if (route === "/root-management" && process.env["VITE_API_MODE"] !== "remote") {
        await page.locator(".root-page .page-head").getByRole("button", { name: "新增词根" }).click();
        await page.getByLabel("词根缩写").fill("widerow");
        await page.getByLabel("中文名").fill("宽表测试词根");
        await page.getByRole("button", { name: "保存", exact: true }).click();
      }
      await verifyWideTable(page, label);
      await page.setViewportSize({ width: 390, height: 844 });
      await verifyMobileCard(page, label);
    });
  }

  await test.step("下游推送作业", async () => {
    await page.setViewportSize({ width: 1440, height: 850 });
    await page.goto("/push?view=list");
    const systemRow = page.locator(".push-systems-wide-table tbody tr").first();
    await expect(systemRow).toBeVisible({ timeout: 20_000 });
    await systemRow.click();
    await verifyWideTable(page, "下游推送作业");
    await page.setViewportSize({ width: 390, height: 844 });
    await verifyMobileCard(page, "下游推送作业");
  });
});
