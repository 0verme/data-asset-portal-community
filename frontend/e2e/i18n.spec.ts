import { expect, test, type Page } from "@playwright/test";

async function expectCurrentWarehouseInEnglish(page: Page) {
  const navigation = page.locator(".topbar").getByRole("navigation");
  const warehouse = navigation.getByRole("button", { name: "Data Warehouse" });
  const more = navigation.getByRole("button", { name: "More", exact: true });
  await expect(warehouse.or(more).first()).toBeVisible();
  if (await warehouse.isVisible()) {
    if ((page.viewportSize()?.width ?? 0) >= 1200) {
      await expect(warehouse).toHaveAttribute("aria-current", "page");
    } else {
      await expect(warehouse).toHaveClass(/active/);
    }
    return;
  }
  await expect(more).toHaveClass(/active/);
  await more.click();
  const current = page.getByRole("menuitem", { name: "Data Warehouse" });
  await expect(current).toHaveAttribute("aria-current", "page");
  // An absolutely positioned popup can briefly add a scrollbar, hiding
  // the navigation at the 960px breakpoint as soon as the menu opens.
  await expect(current).toBeInViewport();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem").first()).toBeFocused();
  await expect(more).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Escape");
  await expect(more).toHaveAttribute("aria-expanded", "false");
}

test("desktop language switching is immediate, persistent, and preserves route/search state", async ({ page }, testInfo) => {
  await page.addInitScript(() => {
    if (sessionStorage.getItem("dap-562-i18n-e2e-clean") !== "1") {
      localStorage.removeItem("dap-language");
      localStorage.removeItem("dap_auth");
      sessionStorage.setItem("dap-562-i18n-e2e-clean", "1");
    }
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  const apiRequests: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/")) apiRequests.push(request.url());
  });

  await page.goto("/data-warehouse?layout=list");
  const search = page.getByRole("textbox", { name: "全局搜索" });
  await expect(search).toBeVisible();
  await expect(page.locator(".page-title")).toContainText("数据资产");
  await expect(page).toHaveTitle("数据资产门户");
  await expect(page.locator(".brand-name")).toContainText("数据资产门户");
  await expect(page.locator("html")).toHaveAttribute("lang", "zh-CN");
  await expect(page).toHaveURL(/\/data-warehouse$/);
  await search.fill("phase0-state-preservation");
  await expect.poll(() => new URL(page.url()).searchParams.get("q")).toBe("phase0-state-preservation");
  const stateUrl = page.url();
  await page.screenshot({ path: testInfo.outputPath("phase0-desktop-zh.png"), animations: "disabled" });
  await page.getByRole("button", { name: "风格设置" }).click();
  const settings = page.getByRole("dialog", { name: "风格设置" });
  await settings.getByRole("radio", { name: "暮光紫" }).check();
  await page.keyboard.press("Escape");
  await expect(settings).toBeHidden();
  await page.getByRole("button", { name: "切换到深色主题" }).click();

  const requestsBeforeSwitch = apiRequests.length;
  await page.getByRole("button", { name: "切换到英文" }).click();
  await expect(page.locator("html")).toHaveAttribute("lang", "en-US");
  await expect(page).toHaveTitle("Data Asset Portal");
  await expect(page.locator(".brand-name")).toContainText("Data Asset Portal");
  await expect(page.locator(".page-title")).toContainText("Data Assets");
  await expectCurrentWarehouseInEnglish(page);
  await expect(page.getByRole("textbox", { name: "Global search" })).toHaveValue("phase0-state-preservation");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("html")).toHaveAttribute("data-accent", "purple");
  await expect(page).toHaveURL(stateUrl);
  expect(apiRequests.length).toBe(requestsBeforeSwitch);
  await expect.poll(() => page.evaluate(() => localStorage.getItem("dap-language"))).toBe("en-US");
  await page.screenshot({ path: testInfo.outputPath("phase0-desktop-en.png"), animations: "disabled" });

  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("lang", "en-US");
  await expectCurrentWarehouseInEnglish(page);
  await expect(page.getByRole("textbox", { name: "Global search" })).toHaveValue("phase0-state-preservation");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("html")).toHaveAttribute("data-accent", "purple");

  await page.getByRole("button", { name: "Switch language to Chinese" }).click();
  await expect(page.locator("html")).toHaveAttribute("lang", "zh-CN");
  await expect(page).toHaveTitle("数据资产门户");
  await expect(page.locator(".brand-name")).toContainText("数据资产门户");
  await expect(page.getByRole("textbox", { name: "全局搜索" })).toHaveValue("phase0-state-preservation");
  await expect(page.getByRole("button", { name: "数据仓库" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("html")).toHaveAttribute("data-accent", "purple");
});

test("localized demo entry is tab-scoped until the visitor explicitly switches language", async ({ page, context }) => {
  // This test intentionally uses several document loads; CI can run the two
  // browsers on a busy runner. Do not relax individual state assertions.
  test.setTimeout(60_000);
  await page.goto("/data-warehouse", { waitUntil: "domcontentloaded" });
  await page.evaluate(() => localStorage.setItem("dap-language", "zh-CN"));
  await page.goto("/data-warehouse?lang=en-US&q=sales", { waitUntil: "domcontentloaded" });
  const html = page.locator("html");
  await expect(html).toHaveAttribute("lang", "en-US");
  await expect(page.getByRole("textbox", { name: "Global search" })).toHaveValue("sales");
  await expect.poll(() => new URL(page.url()).search).toBe("?q=sales");
  expect(await page.evaluate(() => localStorage.getItem("dap-language"))).toBe("zh-CN");
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(html).toHaveAttribute("lang", "en-US");

  const other = await context.newPage();
  await other.goto("/data-warehouse?lang=en-US&lang=bogus", { waitUntil: "domcontentloaded" });
  await expect(other.locator("html")).toHaveAttribute("lang", "zh-CN");
  await other.close();

  await page.goto("/data-warehouse?lang=bogus", { waitUntil: "domcontentloaded" });
  await expect(html).toHaveAttribute("lang", "en-US");
  await page.getByRole("button", { name: "Switch language to Chinese" }).click();
  await expect(html).toHaveAttribute("lang", "zh-CN");
  await page.goBack({ waitUntil: "domcontentloaded" });
  // The consumed query must not reapply. A browser can restore the old document
  // from its back/forward cache, so check initialization on a fresh load.
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(html).toHaveAttribute("lang", "zh-CN");
  await expect(page.getByRole("textbox", { name: "全局搜索" })).toHaveValue("sales");
  await page.goto("/data-warehouse?lang=en-US", { waitUntil: "domcontentloaded" });
  await expect(html).toHaveAttribute("lang", "en-US");
  await page.goto("/data-warehouse?lang=zh-CN", { waitUntil: "domcontentloaded" });
  await expect(html).toHaveAttribute("lang", "zh-CN");
});

test("medium desktop exposes language in the sidebar and keeps translated menus reachable", async ({ page }) => {
  await page.setViewportSize({ width: 960, height: 900 });
  await page.goto("/data-warehouse");
  await expect(page.locator(".topbar:not(.portal-topbar) .language-switcher")).toBeHidden();
  const primaryNavigation = page.locator(".topbar-nav-slot > .mainnav:not(.mainnav-measure)");
  await expect(primaryNavigation.getByRole("button", { name: "数据仓库" })).toBeVisible();
  const sidebarLanguageSwitcher = page.locator("#mobile-sidebar .sidebar-language-switcher");
  await expect(sidebarLanguageSwitcher.getByRole("button", { name: "切换到英文" })).toBeVisible();
  await sidebarLanguageSwitcher.getByRole("button", { name: "切换到英文" }).click();
  await expect(page.locator("html")).toHaveAttribute("lang", "en-US");
  await expectCurrentWarehouseInEnglish(page);
});

test("mobile navigation provides the language switch without closing or resetting the current module", async ({ page }, testInfo) => {
  await page.addInitScript(() => {
    if (sessionStorage.getItem("dap-562-i18n-e2e-clean") !== "1") {
      localStorage.removeItem("dap-language");
      localStorage.removeItem("dap_auth");
      sessionStorage.setItem("dap-562-i18n-e2e-clean", "1");
    }
  });
  await page.setViewportSize({ width: 320, height: 844 });
  await page.goto("/data-warehouse?layout=list");
  await expect(page.locator(".page-title")).toContainText("数据资产");
  await expect(page.locator(".topbar .language-switcher")).toBeHidden();
  await page.getByRole("button", { name: "打开导航" }).click();
  const drawer = page.locator("#mobile-sidebar");
  await expect(drawer.getByRole("button", { name: "切换到英文" })).toBeVisible();
  await drawer.getByRole("button", { name: "切换到英文" }).click();
  await expect(page.locator("html")).toHaveAttribute("lang", "en-US");
  await expect(drawer).toHaveClass(/open/);
  await expect(drawer.getByRole("button", { name: "Data Warehouse" })).toBeVisible();
  await expect(page.locator(".page-title")).toContainText("Data Assets");
  await expect(page).toHaveURL(/\/data-warehouse$/);
  await page.screenshot({ path: testInfo.outputPath("phase0-mobile-en-drawer.png"), animations: "disabled" });

  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("lang", "en-US");
  await expect(page.getByRole("button", { name: "打开导航" })).toHaveCount(0);
  await page.getByRole("button", { name: "Open navigation" }).click();
  await expect(page.locator("#mobile-sidebar").getByRole("button", { name: "Data Warehouse" })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("phase0-mobile-en.png"), animations: "disabled" });
});

test("invalid or inaccessible language storage safely falls back and switching remains usable", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(window, "localStorage", {
      configurable: false,
      get() {
        throw new DOMException("Storage unavailable", "SecurityError");
      },
    });
  });
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/data-warehouse");
  await expect(page.locator("html")).toHaveAttribute("lang", "zh-CN");
  await expect(page.locator(".page-title")).toContainText("数据资产");
  await page.getByRole("button", { name: "切换到英文" }).click();
  await expect(page.locator("html")).toHaveAttribute("lang", "en-US");
  await expect(page.locator(".page-title")).toContainText("Data Assets");
});
