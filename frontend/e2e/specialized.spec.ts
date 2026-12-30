import { expect, test } from "@playwright/test";
import { setMockAuth } from "./fixtures/mock-auth";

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
  const query = page.getByLabel("血缘节点名称");
  await query.fill("DWD_TRADE_ORDER");
  const clear = page.getByRole("button", { name: "清空", exact: true });
  await expect(clear).toHaveClass(/dap-ui-icon-button/);
  await clear.click();
  await expect(query).toHaveValue("");
  await expect(query).toBeFocused();
  await expect(clear).toHaveCount(0);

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

test("lineage layout, pending filters and candidate keys preserve the loaded graph", async ({ page }) => {
  await setMockAuth(page, "admin");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/lineage");
  const viewer = page.locator("lineage-viewer");
  const options = () => viewer.evaluate(el => (el as HTMLElement & {
    options: { direction: string };
  }).options.direction);
  const root = viewer.locator('[part~="node-emphasis"]');
  await expect(root).toHaveCount(1);
  const url = page.url();
  await page.getByRole("button", { name: "切换为纵向布局" }).click();
  await expect.poll(options).toBe("TB");
  await page.getByRole("button", { name: "切换为横向布局" }).click();
  await expect.poll(options).toBe("LR");
  const directions = page.getByRole("radiogroup", { name: "血缘方向" });
  const both = directions.getByRole("radio", { name: "上下游", exact: true });
  await both.press("ArrowRight");
  await expect(directions.getByRole("radio", { name: "下游", exact: true })).toBeChecked();
  await page.getByRole("button", { name: "撤销更改" }).click();
  await expect(both).toBeChecked();
  const input = page.getByLabel("血缘节点名称");
  await input.fill("ORDER");
  await input.press("Enter");
  const candidates = page.locator(".lineage-candidate");
  await expect(candidates.nth(1)).toBeVisible();
  await input.press("ArrowDown");
  await expect(candidates.first()).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(candidates.nth(1)).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(input).toBeFocused();
  await expect(candidates).toHaveCount(0);
  await expect(root).toHaveCount(1);
  expect(page.url()).toBe(url);
});

test("lineage asset navigation filters, expands, selects, and follows graph state", async ({ page }, testInfo) => {
  await setMockAuth(page, "admin");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/lineage");

  await expect(page.locator(".page-title")).toContainText("血缘分析", { timeout: 20_000 });
  const filters = page.locator(".topbar .hamburger");
  const sidebar = page.locator("#mobile-sidebar");
  await filters.click();
  const search = sidebar.getByLabel("搜索 Schema、表名或业务名称");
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
  await sidebar.getByRole("button", { name: /DWD_TRADE_ORDER/ }).click();
  await expect(sidebar).toBeHidden();
  await page.locator("[aria-controls=lineage-inspector]").click();
  await expect(page.locator(".lineage-detail h2")).toHaveText("统一订单明细表");
  await expect.poll(async () => page.locator("lineage-viewer").evaluate((viewer) => (
    viewer as HTMLElement & { selectedNodeId?: string | null }
  ).selectedNodeId)).toBe("table:dwd:DWD_TRADE_ORDER");
  await filters.click();
  await expect(sidebar.getByRole("button", { name: /DWD_TRADE_ORDER/ })).toHaveAttribute("aria-pressed", "true");

  await page.getByRole("button", { name: "全部折叠" }).click();
  await page.keyboard.press("Escape");
  await expect(sidebar).toBeHidden();
  await page.locator("lineage-viewer").locator('g.node[data-node-id="table:dwm:DWM_TRADE_ORDER_DETAIL_DI"]').click();
  await expect(page.locator(".lineage-detail h2")).toHaveText("零售订单明细中间表");
  await filters.click();
  await expect(unclassified).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByRole("button", { name: /DWM_TRADE_ORDER_DETAIL_DI/ })).toHaveAttribute("aria-pressed", "true");

  const snapshotInfo = page.locator(".lineage-snapshot-info");
  await expect(snapshotInfo).toHaveJSProperty("open", false);
  await snapshotInfo.locator("summary").click();
  await expect(snapshotInfo).toContainText("retail-demo-20260720");
  await expect(snapshotInfo).toContainText("节点数量");
  await expect(snapshotInfo).toContainText("关系数量");
  await page.screenshot({ path: testInfo.outputPath("lineage-asset-navigation-after.png"), fullPage: true });

  await page.keyboard.press("Escape");
  await expect(sidebar).toBeHidden();
  await page.getByLabel("血缘节点名称").fill("POS_RECEIPT");
  await page.getByRole("button", { name: "查询" }).click();
  await expect(page.locator(".lineage-detail h2")).toHaveText("门店 POS 小票源表");
  await expect.poll(async () => page.locator("lineage-viewer").evaluate((viewer) => (
    viewer as HTMLElement & { selectedNodeId?: string | null }
  ).selectedNodeId)).toBe("table:pos:POS_RECEIPT");
  await filters.click();
  await expect(sidebar.getByRole("button", { name: /POS_RECEIPT/ })).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Escape");
  await expect(sidebar).toBeHidden();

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
  await filters.click();
  await expect(sidebar.getByRole("button", { name: /POS_RECEIPT/ })).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Escape");
  await expect(sidebar).toBeHidden();
});
