import { expect, test } from "@playwright/test";

const viewports = [
  { width: 1280, height: 800 }, { width: 1440, height: 1024 },
  { width: 1920, height: 1080 }, { width: 2560, height: 1440 },
  { width: 390, height: 844 },
];

const routes = [
  ["/upstream?view=card", ".upstream-list-page .tcard", "standard"],
  ["/data-warehouse", ".asset-wide-table tbody tr", "standard"],
  ["/field-mapping", ".fm-table-wrap tbody tr", "wide"],
  ["/lineage", "lineage-viewer", "wide"],
  ["/root-management", ".root-page .dap-table-pagination", "standard"],
  ["/indicator-maintenance", ".indicator-wide-table tbody tr", "standard"],
  ["/code-table-maintenance", ".manual-code-wide-table tbody tr", "standard"],
  ["/push", ".sys-grid", "standard"],
  ["/report-assets", ".report-wide-table tbody tr", "standard"],
  ["/api-assets", ".api-assets-wide-table tbody tr", "standard"],
  ["/governance-todos", ".todo-table tbody tr", "standard"],
  ["/system-management/menus", ".menu-management-table tbody tr", "standard"],
] as const;

test.use({ deviceScaleFactor: 1, reducedMotion: "reduce" });

for (const [route, ready, layout] of routes) {
  test(`workspace content and visible sidebar geometry on ${route}`, async ({ page }) => {
    if (route.startsWith("/system-management") || route === "/governance-todos") {
      await page.addInitScript(() => {
        localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin", name: "管理员" }));
      });
    }
    await page.goto(route);
    await expect(page.locator(ready).first()).toBeVisible();
    await expect(page.locator(".body")).toHaveAttribute("data-workspace-layout", layout);
    for (const viewport of viewports) {
      await test.step(`${viewport.width} × ${viewport.height}`, async () => {
        await page.setViewportSize(viewport);
        await expect(page.locator(".workspace-rail")).toHaveCount(viewport.width >= 1200 ? 1 : 0);
        const main = page.locator("main");
        const content = await main.locator(".main-inner > :first-child").boundingBox();
        const panel = await page.locator(".sidebar-panel").boundingBox();
        expect(await main.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(viewport.width);

        // WebKit can reserve a native scrollbar inside the main pane.
        const scrollbarWidth = await main.evaluate(el => el.offsetWidth - el.clientWidth);
        if (viewport.width < 960) {
          await expect(page.locator("#mobile-sidebar")).toBeHidden();
          expect(content!.x).toBe(12);
          expect(content!.width).toBe(viewport.width - 24 - scrollbarWidth);
          return;
        }
        const rail = (await page.locator(".workspace-rail").boundingBox())!;
        const header = (await page.locator(".topbar").boundingBox())!;
        const body = (await page.locator(".body").boundingBox())!;
        expect(rail.width).toBe(viewport.width < 1400 ? 188 : 206);
        expect(header.x).toBe(rail.width);
        expect(header.x + header.width).toBe(viewport.width);
        expect(body.x - rail.width).toBeCloseTo(viewport.width - body.x - body.width, 1);
        expect(body.width).toBeLessThanOrEqual(layout === "standard" ? 1792 : viewport.width - rail.width);
        if (route === "/lineage") {
          expect(panel).toBeNull();
          await expect(page.locator(".hamburger")).toBeVisible();
          expect(content!.x).toBeCloseTo(body.x, 1);
        } else if (route.startsWith("/system-management")) {
          expect(panel!.width).toBeCloseTo(body.width, 1);
          expect(content!.x).toBeCloseTo(body.x, 1);
          await expect(page.locator(".sidebar nav [aria-current=page]")).toBeVisible();
        } else {
          expect(panel!.x).toBeCloseTo(body.x, 1);
          expect(panel!.width).toBeCloseTo(Math.max(196, Math.min(236, viewport.width * .143)), 1);
          expect(content!.x - panel!.x - panel!.width).toBeCloseTo(Math.max(16, Math.min(24, viewport.width * .013)), 1);
        }
        expect(content!.x + content!.width + scrollbarWidth).toBeCloseTo(body.x + body.width, 1);
        if (route.startsWith("/upstream")) {
          const columns = await main.locator(".card-grid").evaluate(el => getComputedStyle(el).gridTemplateColumns.split(" ").length);
          expect(columns).toBeGreaterThanOrEqual(viewport.width <= 1440 ? 2 : 3);
        }
        if (route === "/lineage") {
          const canvas = await main.locator(".lineage-canvas").boundingBox();
          const card = (await main.locator(".lineage-card").boundingBox())!;
          expect(card.width).toBe(content!.width);
          expect(canvas!.width).toBe(card.width - 2);

          const toggle = main.locator("[aria-controls=lineage-inspector]");
          await toggle.click();
          const detail = (await main.locator(".lineage-detail").boundingBox())!;
          const inspectedCard = (await main.locator(".lineage-card").boundingBox())!;
          expect(detail.x + detail.width).toBeCloseTo(content!.x + content!.width, 1);
          expect(detail.x - inspectedCard.x - inspectedCard.width).toBe(16);
          expect((await main.locator(".lineage-canvas").boundingBox())!.width).toBe(inspectedCard.width - 2);
          await toggle.click();
        }
        const pagination = main.locator(".dap-table-pagination").first();
        if (await pagination.isVisible()) {
          const bounds = (await pagination.boundingBox())!;
          // Some modules put pagination inside a bordered table or alongside a count.
          expect(Math.abs(bounds.x + bounds.width - content!.x - content!.width)).toBeLessThanOrEqual(1);
        }
        const titleRow = (await main.locator(".page-head").first().boundingBox())!;
        expect(titleRow.x).toBe(content!.x);
        if (viewport.width >= 1920 && (route === "/system-management/menus" || route === "/indicator-maintenance" || route === "/field-mapping")) {
          const table = main.locator(".fm-table-wrap, [data-wide-table-scroll]").first();
          // The mapping table keeps its fixed, resizable columns. At 1920 the
          // full table fits after closing the filter pane, with the menu still open.
          if (route === "/field-mapping" && viewport.width === 1920) {
            const filters = page.locator(".workspace-filter-switch");
            await filters.click();
            await expect(page.locator(".sidebar-panel")).toBeHidden();
            await expect.poll(() => table.evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0);
            await filters.click();
            await expect(page.locator(".sidebar-panel")).toBeVisible();
          } else {
            expect(await table.evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0);
          }
        }
      });
    }
  });
}

test("field dimension scroll stays local and disappears when all columns fit", async ({ page }) => {
  await page.goto("/field-mapping");
  await page.locator(".fm-tabs button").filter({ hasText: "字段维度" }).click();
  const region = page.locator(".fm-table-wrap");
  await expect(region.locator("table:not(.is-table-view) tbody tr").first()).toBeVisible();
  await page.setViewportSize({ width: 1920, height: 1080 });
  expect(await region.evaluate(el => el.scrollWidth - el.clientWidth)).toBeGreaterThan(0);
  await region.evaluate(el => { el.scrollLeft = 60; });
  expect(await region.evaluate(el => el.scrollLeft)).toBeGreaterThan(0);
  await page.setViewportSize({ width: 2560, height: 1440 });
  expect(await region.evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0);
});

test("desktop grid starts at the drawer breakpoint and uses compact outer margins", async ({ page }) => {
  await page.goto("/upstream");
  const panel = page.locator(".sidebar-panel");
  for (const width of [959, 960, 1199, 1200]) {
    await page.setViewportSize({ width, height: 900 });
    if (width < 960) {
      await expect(panel).toBeHidden();
    } else {
      await expect(panel).toBeVisible();
      await expect(page.locator(".workspace-rail")).toHaveCount(width < 1200 ? 0 : 1);
      expect((await panel.boundingBox())!.x).toBeCloseTo(width < 1200 ? 16 : 188 + width * .021, 1);
    }
  }
});

test("portal and missing routes use their own single-column content", async ({ page }) => {
  await page.setViewportSize({ width: 2560, height: 1440 });
  for (const [path, expectedWidth] of [["/", 2560 - 206], ["/missing-workspace", 1320]] as const) {
    await page.goto(path);
    await expect(page.locator(".body")).not.toHaveAttribute("data-workspace-layout", /.+/);
    await expect(page.locator(".main-inner")).toHaveCSS("width", `${expectedWidth}px`);
  }
});

test("lineage viewer fits the initial desktop viewport without hiding its zoom controls", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto("/lineage");
  const viewer = page.locator("lineage-viewer");
  await expect(viewer.locator('[part~="node-emphasis"]')).toHaveCount(1);
  for (const [width, height] of [[1280, 720], [2560, 1440]] as const) {
    await page.setViewportSize({ width, height });
    await expect(viewer).toBeInViewport({ ratio: .999 });
    expect((await viewer.boundingBox())!.height).toBeGreaterThan(height * .38);
    const search = (await page.locator("#lineage-node-name").boundingBox())!;
    const icon = (await page.locator(".lineage-query-field > svg").boundingBox())!;
    expect(search.width).toBeGreaterThan(300);
    expect(Math.abs(icon.y + icon.height / 2 - search.y - search.height / 2)).toBeLessThan(2);
    expect(icon.x).toBeGreaterThan(search.x);
    expect(icon.x + icon.width).toBeLessThan(search.x + search.width);
    await page.screenshot({ path: testInfo.outputPath(`lineage-${width}.png`) });
  }
});
