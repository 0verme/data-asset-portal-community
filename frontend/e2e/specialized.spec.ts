import { expect, test, type Page } from "@playwright/test";

async function setMockAuth(page: Page, mode: "guest" | "admin"): Promise<void> {
  await page.addInitScript((authMode) => {
    localStorage.removeItem("dap_auth");
    if (authMode === "guest") return;
    localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin", name: "管理员" }));
  }, mode);
}

test("mobile field mapping keeps applied conditions separate from the pending draft", async ({ page }) => {
  await setMockAuth(page, "admin");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/field-mapping");
  const toggle = page.locator(".fm-toggle");
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator(".fm-stat-card")).toHaveCount(7);
  const row = page.locator(".fm-table tbody tr").first();
  await expect(row).toBeVisible();
  expect(await row.evaluate((element) => element.getBoundingClientRect().bottom)).toBeLessThanOrEqual(844);
  const definitions = page.locator(".fm-definitions");
  await definitions.locator("summary").press("Enter");
  await expect(definitions.locator("dt")).toHaveCount(7);
  await expect(definitions.locator("dd").first()).toBeVisible();
  await definitions.locator("summary").press("Space");
  await expect(definitions.locator("dd").first()).toBeHidden();

  await toggle.press("Enter");
  const table = page.getByLabel("源系统表名");
  await table.fill("MEMBER_PROFILE");
  await page.getByLabel("注释是否为空").selectOption("no");
  await page.getByRole("button", { name: "查询", exact: true }).click();
  await table.fill("PENDING_VALUE");
  await toggle.press("Space");
  const summary = page.locator(".fm-filter-summary");
  await expect(summary).toContainText("MEMBER_PROFILE");
  await expect(summary).toContainText("注释不为空");
  await expect(summary).toContainText("有尚未应用的修改");
  await expect(summary).not.toContainText("PENDING_VALUE");
  await toggle.click();
  await expect(table).toHaveValue("PENDING_VALUE");
  await page.getByRole("button", { name: "重置" }).click();
  await toggle.click();
  await expect(summary).toHaveCount(0);
});

test("field mapping filters and pagination use adapter controls", async ({ page }, testInfo) => {
  await setMockAuth(page, "admin");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/field-mapping");

  await expect(page.locator(".fm-card").first()).toBeVisible({ timeout: 20_000 });
  const toggle = page.locator(".fm-toggle");
  const srcTable = page.getByLabel("源系统表名");
  if (!(await srcTable.isVisible())) {
    await toggle.click();
  }
  await expect(srcTable).toHaveClass(/dap-ui-input/);
  await expect(page.getByLabel("目标字段")).toHaveClass(/dap-ui-input/);
  await expect(page.getByRole("button", { name: "查询", exact: true })).toHaveClass(/dap-ui-button/);
  await expect(page.getByRole("button", { name: "重置" })).toHaveClass(/dap-ui-button/);

  const sourceSystemSearch = page.getByRole("searchbox", { name: "搜索源系统" });
  await expect(sourceSystemSearch).toBeVisible();
  await expect(sourceSystemSearch).toHaveClass(/dap-ui-input/);
  await page.screenshot({ path: testInfo.outputPath("field-mapping-source-navigator-light.png"), fullPage: true });

  const nativeSelect = page.locator(".fm-optional-filter select");
  await expect(nativeSelect).toBeVisible();
  await expect(nativeSelect).toHaveCount(1);
  const nativeArrow = await nativeSelect.evaluate((element) => ({
    tagName: element.tagName,
    backgroundImage: getComputedStyle(element).backgroundImage,
    svgCount: element.querySelectorAll("svg").length,
  }));
  expect(nativeArrow.tagName).toBe("SELECT");
  expect(nativeArrow.backgroundImage).toContain("linear-gradient");
  expect(nativeArrow.svgCount).toBe(0);

  const allSystems = page.getByRole("button", { name: "全部源系统", exact: true });
  await expect(allSystems).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".fm-system")).toHaveCount(12);
  await sourceSystemSearch.fill("PIM");
  await expect(page.locator(".mapping-system-list .mapping-system-item")).toHaveCount(2);
  const productSystem = page.getByRole("button", { name: "商品中心 · PIM", exact: true });
  await productSystem.click();
  await expect(productSystem).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".fm-system")).toHaveCount(2);
  await expect(page.locator(".fm-system").first()).toContainText("商品中心 · PIM");
  await sourceSystemSearch.fill("");
  await allSystems.click();
  await expect(allSystems).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".fm-system")).toHaveCount(12);
  await page.getByLabel("源系统表名").fill("MEMBER_PROFILE");
  await page.getByRole("button", { name: "重置" }).click();
  await expect(page.getByLabel("源系统表名")).toHaveValue("");
  await expect(allSystems).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("button", { name: "查询帮助" })).toBeVisible();
  await expect(page.locator(".fm-system")).toHaveCount(12);

  const pageSize = page.getByRole("combobox", { name: "每页条数" });
  if (await pageSize.count()) {
    await expect(pageSize).toHaveClass(/dap-ui-select/);
    await expect(pageSize).toHaveClass(/dap-table-pagination__select/);
    await expect(pageSize).not.toHaveClass(/\bsel\b/);
    const pageSizeArrow = await pageSize.evaluate((element) => ({
      backgroundImage: getComputedStyle(element).backgroundImage,
      svgCount: Array.from(element.querySelectorAll("svg")).filter((svg) => {
        const rect = svg.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0;
      }).length,
    }));
    expect(pageSizeArrow.backgroundImage).toBe("none");
    expect(pageSizeArrow.svgCount).toBe(1);
    expect(await page.locator(".dap-table-pagination__select").evaluate((element) => getComputedStyle(element).width)).toBe("72px");
    await expect(page.getByRole("button", { name: "下一页" })).toHaveClass(/dap-ui-button/);
  }
});

test("lineage chrome uses adapters and keeps the canvas mounted", async ({ page }, testInfo) => {
  await setMockAuth(page, "admin");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/lineage");

  await expect(page.locator(".page-title")).toContainText("血缘分析", { timeout: 20_000 });
  await expect(page.getByRole("combobox", { name: "血缘视图" })).toBeVisible();
  const directions = page.getByRole("radiogroup", { name: "血缘方向" });
  await expect(directions.getByRole("radio")).toHaveCount(3);
  await expect(directions.getByRole("radio", { name: "上下游", exact: true })).toBeChecked();
  await expect(page.getByRole("combobox", { name: "血缘层级" })).toBeVisible();
  await expect(page.getByLabel("血缘节点名称")).toHaveClass(/dap-ui-input/);
  await expect(page.getByRole("button", { name: /刷新|加载中/ })).toHaveClass(/dap-ui-button/);
  await expect(page.getByRole("button", { name: "查询", exact: true })).toHaveClass(/dap-ui-button/);
  await expect(page.getByRole("button", { name: "清空" })).toHaveClass(/dap-ui-button/);

  const lineageSelects = [
    page.getByRole("combobox", { name: "血缘视图" }),
    page.getByRole("combobox", { name: "血缘层级" }),
  ];
  for (const select of lineageSelects) {
    await expect(select).toHaveClass(/dap-ui-select/);
    await expect(select).not.toHaveClass(/\bsel\b/);
    const geometry = await select.evaluate((element) => {
      const caret = element.querySelector("svg");
      const caretBox = caret?.getBoundingClientRect();
      return {
        backgroundImage: getComputedStyle(element).backgroundImage,
        paddingRight: getComputedStyle(element).paddingRight,
        visibleSvgCount: Array.from(element.querySelectorAll("svg")).filter((svg) => {
          const rect = svg.getBoundingClientRect();
          return rect.width > 0 && rect.height > 0;
        }).length,
        caretWidth: caretBox?.width ?? 0,
        caretHeight: caretBox?.height ?? 0,
      };
    });
    expect(geometry.backgroundImage).toBe("none");
    expect(geometry.paddingRight).not.toBe("36px");
    expect(geometry.visibleSvgCount).toBe(1);
    expect(geometry.caretWidth).toBeGreaterThan(0);
    expect(geometry.caretHeight).toBeGreaterThan(0);
  }

  const view = lineageSelects[0];
  await view?.focus();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("option")).toHaveCount(2);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("option")).toHaveCount(0);
  await expect(page.locator(".lineage-canvas, .lineage-viewer").first()).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("lineage-select-after.png"), fullPage: true });
});

test("mobile lineage direction stays pending until refresh and long errors stay readable", async ({ page }) => {
  await setMockAuth(page, "admin");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/lineage?view=table&depth=2&direction=both");
  const directions = page.getByRole("radiogroup", { name: "血缘方向" });
  const both = directions.getByRole("radio", { name: "上下游", exact: true });
  const downstream = directions.getByRole("radio", { name: "下游", exact: true });
  await expect(both).toBeChecked();
  await both.press("ArrowRight");
  await expect(downstream).toBeFocused();
  await expect(downstream).toBeChecked();
  expect(new URL(page.url()).searchParams.get("direction")).toBe("both");
  await page.getByRole("button", { name: "刷新", exact: true }).click();
  await expect.poll(() => new URL(page.url()).searchParams.get("direction")).toBe("downstream");
  await page.reload();
  await expect(downstream).toBeChecked();

  const missing = "NO_MATCH_".repeat(10);
  const field = page.getByLabel("血缘节点名称");
  await field.fill(missing);
  await field.press("Enter");
  const error = page.locator("#lineage-query-status");
  await expect(error).toHaveRole("alert");
  await expect(error).toContainText(missing);
  await expect(field).toHaveAccessibleDescription(new RegExp(missing));
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 844 });
    expect(await page.locator(".lineage-toolbar").evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    expect(await error.evaluate((el) => el.getBoundingClientRect().right)).toBeLessThanOrEqual(width);
  }
  await page.getByRole("button", { name: "清空", exact: true }).click();
  await expect(error).toBeEmpty();
  await expect(downstream).toBeChecked();
});

test("lineage asset navigation filters, expands, selects, and follows graph state", async ({ page }, testInfo) => {
  await setMockAuth(page, "admin");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/lineage");

  await expect(page.locator(".page-title")).toContainText("血缘分析", { timeout: 20_000 });
  const search = page.getByLabel("搜索 Schema、表名或业务名称");
  await expect(search).toBeVisible();
  await expect(search).toHaveAttribute("type", "search");
  await expect(page.locator(".lineage-asset-count")).toContainText("5 张表");

  const schema = (name: string) => page.locator(".lineage-schema-heading").filter({ hasText: name });
  const unclassified = schema("未分类");
  await expect(page.locator(".lineage-schema-heading")).toHaveCount(1);
  await expect(unclassified).toHaveAttribute("aria-expanded", "true");

  await search.fill("DWD");
  await expect(page.locator(".lineage-schema-heading")).toHaveCount(1);
  await expect(unclassified).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByRole("button", { name: /DWD_TRADE_ORDER/ })).toBeVisible();
  await search.fill("");
  await expect(page.locator(".lineage-schema-heading")).toHaveCount(1);
  await expect(unclassified).toHaveAttribute("aria-expanded", "true");

  await page.getByRole("button", { name: "全部折叠" }).click();
  await expect(page.locator(".lineage-schema-heading[aria-expanded='true']")).toHaveCount(0);
  await page.getByRole("button", { name: "全部展开" }).click();
  await expect(page.locator(".lineage-schema-heading[aria-expanded='true']")).toHaveCount(1);
  await page.getByRole("button", { name: "全部折叠" }).click();
  await expect(page.locator(".lineage-schema-heading[aria-expanded='true']")).toHaveCount(0);
  await search.fill("no-match");
  await expect(page.locator(".lineage-asset-empty")).toContainText("没有匹配的 Schema 或表名");
  await search.fill("");

  await unclassified.click();
  await page.getByRole("button", { name: /DWD_TRADE_ORDER/ }).click();
  await page.locator("[aria-controls=lineage-inspector]").click();
  await expect(page.locator(".lineage-detail h2")).toHaveText("统一订单明细表");
  await expect.poll(async () => page.locator("lineage-viewer").evaluate((viewer) => (
    viewer as HTMLElement & { selectedNodeId?: string | null }
  ).selectedNodeId)).toBe("table:dwd:DWD_TRADE_ORDER");
  await expect(page.getByRole("button", { name: /DWD_TRADE_ORDER/ })).toHaveAttribute("aria-pressed", "true");

  await page.getByRole("button", { name: "全部折叠" }).click();
  await page.locator("lineage-viewer").locator('g.node[data-node-id="table:dwm:DWM_TRADE_ORDER_DETAIL_DI"]').click({ force: true });
  await expect(page.locator(".lineage-detail h2")).toHaveText("零售订单明细中间表");
  await expect(unclassified).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByRole("button", { name: /DWM_TRADE_ORDER_DETAIL_DI/ })).toHaveAttribute("aria-pressed", "true");

  const snapshotInfo = page.locator(".lineage-snapshot-info");
  await expect(snapshotInfo).toHaveJSProperty("open", false);
  await snapshotInfo.locator("summary").click();
  await expect(snapshotInfo).toContainText("retail-demo-20260720");
  await expect(snapshotInfo).toContainText("节点数量");
  await expect(snapshotInfo).toContainText("关系数量");
  await page.screenshot({ path: testInfo.outputPath("lineage-asset-navigation-after.png"), fullPage: true });

  await page.getByLabel("血缘节点名称").fill("POS_RECEIPT");
  await page.getByRole("button", { name: "查询" }).click();
  await expect(page.locator(".lineage-detail h2")).toHaveText("门店 POS 小票源表");
  await expect.poll(async () => page.locator("lineage-viewer").evaluate((viewer) => (
    viewer as HTMLElement & { selectedNodeId?: string | null }
  ).selectedNodeId)).toBe("table:pos:POS_RECEIPT");
  await expect(page.getByRole("button", { name: /POS_RECEIPT/ })).toHaveAttribute("aria-pressed", "true");

  const direction = page.getByRole("radiogroup", { name: "血缘方向" });
  await direction.getByRole("radio", { name: "上下游", exact: true }).press("ArrowLeft");
  await expect(direction.getByRole("radio", { name: "上游", exact: true })).toBeChecked();
  const depth = page.getByRole("combobox", { name: "血缘层级" });
  await depth.focus();
  await page.keyboard.press("ArrowDown");
  await page.getByRole("option", { name: "3 层" }).click();
  await page.getByRole("button", { name: /刷新|加载中/ }).click();
  await expect(page.locator(".lineage-detail h2")).toHaveText("门店 POS 小票源表");
  await expect.poll(async () => page.locator("lineage-viewer").evaluate((viewer) => (
    viewer as HTMLElement & { selectedNodeId?: string | null }
  ).selectedNodeId)).toBe("table:pos:POS_RECEIPT");
  await expect(page.getByRole("button", { name: /POS_RECEIPT/ })).toHaveAttribute("aria-pressed", "true");
});
