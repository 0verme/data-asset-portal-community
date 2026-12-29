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
        const outerWidth = Math.min(viewport.width - 48, layout === "standard" ? 1656 : Infinity);
        const edge = (viewport.width - outerWidth) / 2;
        expect(panel!.x).toBe(edge);
        expect(panel!.width).toBe(230);
        expect(content!.x - panel!.x - panel!.width).toBe(24);
        expect(content!.width).toBe(outerWidth - 254 - scrollbarWidth);
        const header = await page.locator(".topbar").boundingBox();
        expect(header!.x + header!.width / 2).toBe(edge + outerWidth / 2);
        if (route.startsWith("/upstream")) {
          const columns = await main.locator(".card-grid").evaluate(el => getComputedStyle(el).gridTemplateColumns.split(" ").length);
          expect(columns).toBe(viewport.width === 1280 ? 2 : 3);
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
          expect(await table.evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0);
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
      expect((await panel.boundingBox())!.x).toBe(width < 1200 ? 16 : 24);
    }
  }
});

test("portal and missing routes use their own single-column content", async ({ page }) => {
  await page.setViewportSize({ width: 2560, height: 1440 });
  for (const [path, expectedWidth] of [["/", 2560], ["/missing-workspace", 1320]] as const) {
    await page.goto(path);
    await expect(page.locator(".body")).not.toHaveAttribute("data-workspace-layout", /.+/);
    await expect(page.locator(".main-inner")).toHaveCSS("width", `${expectedWidth}px`);
  }
});
