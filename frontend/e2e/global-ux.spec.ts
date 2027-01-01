import { expect, test, type Page } from "@playwright/test";
import { setMockAuth, setTableAdmin } from "./fixtures/mock-auth";
import { defaultPublicBranding } from "./fixtures/public-branding";

// Traverse as soon as the graph is rendered, before a delayed URL write can run.
async function goBackOnFirstGraph(page: Page) {
  await page.addInitScript(() => {
    const observer = new MutationObserver(() => {
      if (!document.querySelector(".lineage-card-head")) return;
      observer.disconnect();
      history.back();
    });
    observer.observe(document, { childList: true, subtree: true });
  });
}

test.describe("Remote UX states", () => {
  for (const outcome of ["zero", "empty", "failure", "forbidden", "invalid"] as const) {
    test(`asset statistics distinguish loading and ${outcome}`, async ({ page }) => {
      const statsPath = "/api/portal/stats";
      let release!: () => void;
      const pending = new Promise<void>((resolve) => { release = resolve; });
      await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
      await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
        switch (new URL(route.request().url()).pathname) {
          case "/api/auth/me": return route.fulfill({ status: 401, json: {} });
          case "/api/system/public-config": return route.fulfill({ json: defaultPublicBranding });
          case "/api/public-catalog/config":
            return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
          case statsPath:
            await pending;
            if (outcome === "failure" || outcome === "forbidden") {
              return route.fulfill({ status: outcome === "failure" ? 503 : 403, json: { message: "Fixture error" } });
            }
            return route.fulfill({ json: {
              items: outcome === "zero" ? [{ label: "Dashboard count", value: 0 }]
                : outcome === "invalid" ? null : [],
            } });
          default: return route.fulfill({ json: { items: [] } });
        }
      });
      try {
        const requested = page.waitForRequest((request) => new URL(request.url()).pathname === statsPath);
        await page.goto("/");
        await requested;
        await expect(page.getByRole("status", { name: "Loading asset statistics…" })).toBeVisible();
        await expect(page.locator(".sp-stat-num")).toHaveCount(0);
      } finally {
        release();
      }
      if (outcome === "zero") {
        await expect(page.locator(".sp-stat-num")).toHaveText("0");
      } else if (outcome === "empty") {
        await expect(page.getByText("No asset statistics available")).toBeVisible();
      } else {
        await expect(page.getByRole("alert").filter({ hasText: "Could not load asset statistics" })).toBeVisible();
        await expect(page.locator(".sp-stat-num")).toHaveCount(0);
        await expect(page.getByRole("dialog")).toHaveCount(0);
      }
    });
  }

  test("a protected API returning 401 resets identity and opens sign-in", async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
    await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
      switch (new URL(route.request().url()).pathname) {
        case "/api/auth/me":
          return route.fulfill({ json: { user: "qa-logger", role: "reader", permissions: ["operation_log:read"] } });
        case "/api/operation-logs":
          return route.fulfill({ status: 401, json: { message: "Session expired" } });
        case "/api/system/public-config":
          return route.fulfill({ json: defaultPublicBranding });
        case "/api/public-catalog/config":
          return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
        default:
          return route.fulfill({ json: { items: [] } });
      }
    });
    await page.goto("/system-management/operation-logs");
    await expect(page.getByRole("dialog")).toContainText("Your session has expired.");
    await expect(page.locator(".page-title")).toHaveCount(0);
    await expect(page).toHaveURL("/system-management/operation-logs");
  });

  test("long branding keeps search and account actions reachable", async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
    await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
      switch (new URL(route.request().url()).pathname) {
        case "/api/auth/me":
          return route.fulfill({ status: 401, json: {} });
        case "/api/public-catalog/config":
          return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
        case "/api/system/public-config":
          return route.fulfill({ json: {
            data: {
              site: { display_name: "AnExtremelyLongUnbrokenBrandedPortalName".repeat(3) },
              login: { hint: "AnExtremelyLongUnbrokenSignInHint".repeat(15) },
              version: "long-branding",
            },
          } });
        default:
          return route.fulfill({ json: { items: [] } });
      }
    });
    await page.goto("/system-management");
    await expect(page.locator(".brand-name")).toContainText("AnExtremelyLong");
    for (const width of [390, 500, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 500 });
      const login = page.locator("header").getByRole("button", { name: "Sign in" });
      await expect(login, `sign-in fully visible at ${width}px`).toBeInViewport({ ratio: 1 });
      await login.click();
      const dialog = page.getByRole("dialog");
      await expect(dialog).toBeInViewport({ ratio: 1 });
      await dialog.getByRole("button", { name: "Continue as guest" }).click();
      if (width <= 768) await page.locator(".mobile-search-toggle").click();
      const search = page.locator("#global-search input");
      await search.fill("fixture");
      await expect(search).toBeInViewport({ ratio: 1 });
      await search.fill("");
      if (width <= 768) await page.keyboard.press("Escape");
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    }
  });

  test("sign-out reloads public catalog data under the anonymous projection", async ({ page }) => {
    const host = "private-metadata.fixture.invalid";
    let signedIn = true;
    let guestCatalogRequests = 0;
    await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
    await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
      switch (new URL(route.request().url()).pathname) {
        case "/api/auth/me":
          return route.fulfill({ json: { user: "qa-reader", role: "reader", permissions: ["upstream:read"] } });
        case "/api/auth/logout":
          signedIn = false;
          return route.fulfill({ status: 204 });
        case "/api/public-catalog/config":
          return route.fulfill({ json: { profile: "strict", exportEnabled: false } });
        case "/api/system/public-config":
          return route.fulfill({ json: defaultPublicBranding });
        case "/api/upstreams/systems":
          if (!signedIn) guestCatalogRequests += 1;
          return route.fulfill({ json: {
            items: [{
              id: "qa-source", abbr: "QA", name: "Fixture source", status: "enabled",
              dbType: "PostgreSQL", unloadTimes: [], ...(signedIn ? { host } : {}),
            }],
            total: 1, page: 1, pageSize: 20,
            facets: { status: {}, dbType: {}, dept: {} },
            options: { dbTypes: [], depts: [] },
            stats: { systemCount: 1 },
          } });
        default:
          return route.fulfill({ json: { items: [] } });
      }
    });
    await page.goto("/upstream");
    await expect(page.getByText(host, { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page.getByText(host, { exact: true })).toHaveCount(0);
    await expect(page.getByText("Fixture source", { exact: true })).toBeVisible();
    await expect(page).toHaveURL("/upstream");
    expect(guestCatalogRequests).toBeGreaterThan(0);
  });

  test("logout confirmation preserves the session on cancel and clears it across history", async ({ page }) => {
    let signedIn = true;
    let logoutRequests = 0;
    await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
    await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
      switch (new URL(route.request().url()).pathname) {
        case "/api/auth/me":
          return signedIn
            ? route.fulfill({ json: { user: "qa-logger", role: "reader", permissions: ["operation_log:read"] } })
            : route.fulfill({ status: 401, json: {} });
        case "/api/auth/logout":
          logoutRequests += 1;
          signedIn = false;
          return route.fulfill({ status: 204 });
        case "/api/system/public-config":
          return route.fulfill({ json: defaultPublicBranding });
        case "/api/public-catalog/config":
          return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
        default: return route.fulfill({ json: { items: [], total: 0, page: 1, pageSize: 20 } });
      }
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/system-management/branding");
    await expect(page.getByRole("heading", { name: "No access to system management" })).toBeVisible();
    await expect(page).toHaveURL(/\/system-management\/branding$/);
    await page.goto("/system-management/logs");
    await expect(page).toHaveURL(/\/system-management\/operation-logs$/);
    await expect(page.locator(".page-title")).toBeVisible();

    const logout = page.getByRole("button", { name: "Sign out", exact: true });
    await logout.click();
    const dialog = page.getByRole("alertdialog", { name: "Sign out?" });
    await expect(dialog.getByRole("button", { name: "Cancel" })).toBeFocused();
    await dialog.getByRole("button", { name: "Cancel" }).click();
    await expect(logout).toBeVisible();
    expect(logoutRequests).toBe(0);

    await logout.click();
    await dialog.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page.locator(".page-title")).toHaveCount(0);
    await expect(page.locator("main").getByRole("button", { name: /sign in/i })).toBeVisible();
    expect(logoutRequests).toBe(1);
    await page.goBack();
    await expect(page.locator("main").getByRole("button", { name: /sign in/i })).toBeVisible();
    await page.goForward();
    await expect(page.locator("main").getByRole("button", { name: /sign in/i })).toBeVisible();
    await page.locator("main").getByRole("button", { name: /sign in/i }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
  });
});

test.describe("Mock UX navigation and layout", () => {
  test("immediate back from lineage restores the portal search and keeps forward history", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const query = "DWS_TRADE_SALES_STAT_1D";
    const search = `/?q=${query}&scope=asset`;
    const input = page.locator(".sp-search-field input");
    await goBackOnFirstGraph(page);
    await page.goto(search);
    await expect(input).toHaveValue(query);
    await Promise.all([
      page.waitForURL(/\/lineage(?:\?|$)/),
      page.getByRole("navigation").getByRole("button", { name: "血缘分析" }).click(),
    ]);
    await expect(page).toHaveURL(search);
    await expect(input).toHaveValue(query);
    await page.goForward();
    await expect(page.locator(".lineage-card-head").first()).toContainText(query);
    await expect(page).toHaveURL(`/lineage?rootId=table%3Adws%3A${query}&direction=both&depth=2`);
    await page.goBack();
    await expect(page).toHaveURL(search);
    await expect(input).toHaveValue(query);
  });

  test("unknown URL survives back and forward and legacy push goes to its list", async ({ page }) => {
    await page.goto("/no-such-page?from=bookmark");
    await expect(page.getByRole("heading", { name: /404/ })).toBeVisible();
    await page.getByRole("button", { name: "返回首页" }).click();
    await expect(page).toHaveURL("/");
    await page.goBack();
    await expect(page).toHaveURL(/\/no-such-page\?from=bookmark$/);
    await expect(page.getByRole("heading", { name: /404/ })).toBeVisible();
    await page.goForward();
    await expect(page).toHaveURL("/");
    await page.goto("/downstream-push");
    await expect(page).toHaveURL("/push");
    await expect(page.locator(".page-title")).toContainText("推送");
  });

  test("a business editor keeps its address while prompting for sign-in", async ({ page }) => {
    await page.goto("/data-warehouse/example/edit");
    await expect(page.getByRole("heading", { name: "登录后才能访问此编辑页面" })).toBeVisible();
    await expect(page).toHaveURL("/data-warehouse/example/edit");
    await page.locator("main").getByRole("button").click();
    await expect(page.getByRole("dialog")).toBeVisible();
  });

  test("system navigation, the search and logout are usable at the requested widths", async ({ page }, testInfo) => {
    await page.addInitScript(() => {
      localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin" }));
      localStorage.setItem("dap-language", "en-US");
    });
    await page.goto("/system-management");
    await expect(page).toHaveURL("/system-management");
    await expect(page.getByRole("button", { name: "Sign out", exact: true })).toBeVisible();

    for (const width of [390, 500, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 844 });
      const sidebarToggle = page.locator(".hamburger");
      if (width <= 768) await sidebarToggle.click();
      const logs = page.locator("#mobile-sidebar").getByRole("button", { name: "Operation logs" });
      await logs.scrollIntoViewIfNeeded();
      await expect(logs).toBeInViewport();
      await logs.click();
      await expect(page).toHaveURL("/system-management/operation-logs");
      const logTable = page.locator(".operation-log-wide-scroll");
      await expect(logTable.locator("tbody tr").first()).toBeVisible();
      if (width > 768) {
        const scrolling = await logTable.evaluate((element) => {
          element.scrollLeft = element.scrollWidth;
          return { left: element.scrollLeft, overflows: element.scrollWidth > element.clientWidth };
        });
        // On widescreens the system tabs moved above the table, freeing
        // horizontal space. Keep the overflow and scrolling contract at 1024.
        if (width === 1024) expect(scrolling.overflows).toBe(true);
        if (scrolling.overflows) expect(scrolling.left).toBeGreaterThan(0);
        else expect(scrolling.left).toBe(0);
      }
      const detail = logTable.locator("tbody tr").first().getByRole("button").last();
      await detail.scrollIntoViewIfNeeded();
      await expect(detail).toBeInViewport();
      if (width <= 768) {
        await page.locator(".mobile-search-toggle").click();
      }
      const search = page.locator("#global-search input");
      await search.fill("test");
      await expect(search).toBeInViewport();
      await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await search.fill("");
      if (width <= 768) await page.keyboard.press("Escape");
      if (width === 390 || width === 1440) {
        await page.screenshot({ path: testInfo.outputPath(`system-${width}.png`), animations: "disabled" });
      }
    }
  });
});

test.describe("Mock UX catalog layout", () => {
  for (const [editor, route, save, first, fourth] of [
    ["report", "/report-assets/new", "创建报表", "报表编码", "报表类型"],
    ["indicator", "/indicator-maintenance/new", "创建指标", "指标 ID", "登记日期"],
  ] as const) {
    test(`${editor} editor keeps keyboard focus above the action bar`, async ({ page, browserName }) => {
      await setTableAdmin(page);
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto(route);
      const submit = page.getByRole("button", { name: save, exact: true });
      await submit.click();
      await expect(page.getByLabel(first, { exact: true })).toBeFocused();
      const tab = browserName === "webkit" && process.platform === "darwin" ? "Alt+Tab" : "Tab";
      for (let i = 0; i < 3; i++) await page.keyboard.press(tab);

      const target = page.getByLabel(fourth, { exact: true });
      await expect(target).toBeFocused();
      await expect(submit).toBeInViewport({ ratio: 1 });
      await expect.poll(() => target.evaluate((field) => {
        const bar = document.querySelector(".form-action-bar");
        return bar && field.getBoundingClientRect().bottom <= bar.getBoundingClientRect().top;
      })).toBe(true);
    });
  }

  test("short report editor keeps the first error visible and the save action reachable", async ({ page }) => {
    await setTableAdmin(page);
    await page.setViewportSize({ width: 568, height: 320 });
    await page.goto("/report-assets/new");
    const submit = page.getByRole("button", { name: "创建报表" });
    await submit.click();
    const code = page.getByLabel("报表编码");
    await expect(code).toBeFocused();
    await expect(code).toHaveAttribute("aria-invalid", "true");
    await expect.poll(() => code.evaluate((field) => {
      const rect = field.getBoundingClientRect();
      return field.contains(document.elementFromPoint(rect.left + rect.width / 2, rect.bottom - 2));
    })).toBe(true);
    await submit.scrollIntoViewIfNeeded();
    await expect(submit).toBeInViewport({ ratio: 1 });
    await submit.click();
    await expect(code).toBeFocused();
  });

  test("indicator and report actions are reachable before scrolling and leave the preceding column accessible", async ({ page, browserName }) => {
    await setTableAdmin(page);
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
      const drawer = page.getByRole("dialog");
      const close = drawer.locator(".indicator-detail-head button");
      await expect(close).toBeFocused();
      await page.keyboard.press(`Shift+${tab}`);
      await expect(drawer.locator(".indicator-detail-foot button").last()).toBeFocused();
      await page.keyboard.press(tab);
      await expect(close).toBeFocused();
      await page.keyboard.press(tab);
      const body = drawer.locator(".indicator-detail-body");
      await expect(body).toBeFocused();
      await page.keyboard.press("PageDown");
      await expect.poll(() => body.evaluate(el => el.scrollTop)).toBeGreaterThan(0);
      await page.keyboard.press("Escape");
      await expect(drawer).toHaveCount(0);
      await expect(actions.first()).toBeFocused();
      await expect(actions.first()).toBeInViewport();
    }
  });

  test("mobile report detail yields to deletion confirmation and returns to the summary", async ({ page }) => {
    await setTableAdmin(page);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/report-assets?view=list");
    const summary = page.locator(".indicator-summary-btn").nth(1);
    await summary.click();
    const drawer = page.getByRole("dialog");
    const remove = drawer.getByRole("button", { name: "删除", exact: true });
    await expect(drawer.locator(".indicator-detail-head button")).toBeFocused();
    await remove.focus();
    await page.keyboard.press("Enter");
    const confirm = page.getByRole("alertdialog");
    await expect(confirm).toBeVisible();
    await expect(confirm.getByRole("textbox")).toHaveValue("");
    await page.keyboard.press("Escape");
    await expect(confirm).toHaveCount(0);
    await expect(remove).toBeFocused();
    await drawer.locator(".indicator-detail-head button").focus();
    await remove.click();
    await expect(confirm.getByRole("textbox")).toHaveValue("");
    await confirm.getByRole("button", { name: "取消", exact: true }).click();
    await expect(confirm).toHaveCount(0);
    await expect(remove).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(drawer).toHaveCount(0);
    await expect(summary).toBeFocused();
  });

  test("Escape before confirmation autofocus leaves the report drawer open", async ({ page }) => {
    await page.clock.install();
    await setTableAdmin(page);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/report-assets?view=list");
    const summary = page.locator(".indicator-summary-btn").nth(1);
    await summary.click();
    const drawer = page.getByRole("dialog");
    const remove = drawer.getByRole("button", { name: "删除", exact: true });
    await expect(drawer.locator(".indicator-detail-head button")).toBeFocused();
    await remove.focus();
    // Keep focus on the trigger until the next animation frame.
    await page.clock.pauseAt(await page.evaluate(() => Date.now() + 1000));
    await page.keyboard.press("Enter");
    const confirm = page.getByRole("alertdialog");
    await expect(confirm).toBeVisible();
    await expect(page.locator(".indicator-detail-foot button").last()).toBeFocused();
    await page.keyboard.press("Escape");
    await page.clock.resume();
    await expect(confirm).toHaveCount(0);
    await expect(remove).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(drawer).toHaveCount(0);
    await expect(summary).toBeFocused();
  });

  test("guest report drawer scrolls the last reference into view on reverse Tab", async ({ page }) => {
    await setMockAuth(page, "guest");
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/report-assets/RPT_AFTERSALE");
    const drawer = page.getByRole("dialog");
    const close = drawer.getByRole("button", { name: "关闭", exact: true });
    await expect(close).toBeFocused();
    await expect(drawer.getByRole("button")).toHaveCount(1);
    await page.keyboard.press("Shift+Tab");
    const last = drawer.getByRole("link").last();
    await expect(last).toBeFocused();
    await expect(last).toBeInViewport({ ratio: 1 });
    await page.keyboard.press("Tab");
    await expect(close).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(drawer).toHaveCount(0);
  });

  test("mobile card labels leave the full value column to grouped content", async ({ page }) => {
    await setTableAdmin(page);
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

  test("catalog drawers advertise filters without adding a second mobile trigger", async ({ page }) => {
    await setMockAuth(page, "admin");
    await page.setViewportSize({ width: 390, height: 844 });
    for (const route of ["/data-warehouse?layout=list", "/indicator-maintenance?view=list", "/report-assets?view=list"]) {
      await page.goto(route);
      const trigger = page.getByRole("button", { name: "打开导航与筛选", exact: true });
      await expect(trigger).toHaveText("筛选");
      await expect(trigger).toBeInViewport({ ratio: 1 });
      await trigger.press("Enter");
      const drawer = page.getByRole("dialog", { name: "模块导航与筛选" });
      await expect(drawer.locator(".side-item").first()).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(trigger).toBeFocused();
    }
    await page.evaluate(() => localStorage.setItem("dap-language", "en-US"));
    await page.reload();
    const english = page.getByRole("button", { name: "Open navigation and filters" });
    await expect(english).toHaveText("Filters");
    for (const width of [390, 769, 959]) {
      await page.setViewportSize({ width, height: 844 });
      await expect(english).toBeInViewport({ ratio: 1 });
      expect(await english.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    await expect(english).toBeHidden();
  });

  test("guest indicator list stays read-only and opens the detail drawer", async ({ page }) => {
    await setMockAuth(page, "guest");
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/indicator-maintenance?view=list");

    await expect(page.locator(".indicator-page .page-title")).toContainText("指标管理", { timeout: 20_000 });
    await expect(page.locator(".indicator-tbl table.dt tbody tr").first()).toBeVisible();
    await expect(page.getByRole("button", { name: "新增指标" })).toHaveCount(0);

    await page.locator(".indicator-summary-btn").first().click();
    const drawer = page.locator(".indicator-detail-drawer");
    await expect(drawer).toBeVisible();
    await expect(drawer.getByRole("heading", { name: "指标详情" })).toBeVisible();
    for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
      await page.setViewportSize(viewport);
      const gaps = await drawer.locator(".indicator-detail-body h3").evaluateAll((headings) =>
        headings.map((heading) => {
          const title = document.createRange();
          title.selectNodeContents(heading.lastChild!);
          return Math.round(title.getBoundingClientRect().left - heading.querySelector("svg")!.getBoundingClientRect().right);
        }),
      );
      expect(gaps.length).toBeGreaterThanOrEqual(3);
      expect(gaps).toEqual(gaps.map(() => 8));
    }
    const closeButton = drawer.getByRole("button", { name: "关闭指标详情" });
    await expect(closeButton).toHaveClass(/dap-ui-button/);
    await expect(closeButton).toBeFocused();
    await closeButton.click();
    await expect(drawer).toHaveCount(0);
    await expect(page.locator(".indicator-summary-btn").first()).toBeFocused();
  });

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

  test("category counts open on demand and support keyboard selection", async ({ page }) => {
    await setMockAuth(page, "admin");
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/root-management");
    const counts = page.locator(".root-page .stats-disclosure");
    const summary = counts.getByRole("button", { name: /分类统计/ });
    await expect(summary).toContainText("分类统计");
    await expect(counts.locator(".stat-row")).toBeHidden();
    await summary.press("Enter");
    await expect(counts.getByText("词根总数")).toBeVisible();
    const category = counts.locator(".stat-row").getByRole("button").first();
    await expect(category).toHaveAttribute("aria-pressed", "false");
    await category.press("Space");
    await expect(category).toHaveAttribute("aria-pressed", "true");
    await summary.press("Space");
    await expect(page.locator(".root-page .chip-active")).toBeVisible();
    await summary.press("Enter");
    await expect(category).toHaveAttribute("aria-pressed", "true");
    await category.press("Enter");
    await expect(category).toHaveAttribute("aria-pressed", "false");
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
});

test.describe("Remote UX lineage", () => {
  const snapshotAt = "2026-07-20T10:00:00+08:00";
  const rootName = "analytics." + "long_table_identifier_".repeat(5);
  const longChineseName = "跨区域业务明细与对应历史记录".repeat(5);
  const rootId = "table:analytics:root";

  async function routeLineage(
    page: Page,
    result: (request: URL) => { status?: number; json: object },
  ) {
    await page.route((url) => url.pathname.startsWith("/api/"), (route) => {
      const url = new URL(route.request().url());
      switch (url.pathname) {
        case "/api/auth/me":
          return route.fulfill({ status: 401, json: {} });
        case "/api/public-catalog/config":
          return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
        case "/api/lineage/initial-view":
          return route.fulfill(result(url));
        case "/api/system/public-config":
          return route.fulfill({ json: defaultPublicBranding });
        default:
          return route.fulfill({ json: { items: [] } });
      }
    });
  }

  function bootstrap(status: string, nodeCount = 0) {
    return {
      mode: "persistent", status, snapshotId: status === "no_active_snapshot" ? "" : "test-snapshot",
      snapshotName: "Lineage test snapshot", snapshotAt, defaultRootId: nodeCount ? rootId : "",
      nodeCount, edgeCount: Math.max(nodeCount - 1, 0),
    };
  }

  test("job detail separates the weekly report input from wires passing it on the way to the daily report", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
    const nodes = [
      [rootId, "table"], ["sales", "indicator"], ["valid-orders", "indicator"], ["delivery", "push_job"],
      ["campaign", "report"], ["weekly", "report"], ["daily", "report"],
    ].map(([id, kind]) => ({ id, name: id, kind, attributes: {} }));
    const edges = [
      [rootId, "sales"], [rootId, "valid-orders"], [rootId, "delivery"],
      ["sales", "campaign"], ["sales", "weekly"], ["sales", "daily"], ["valid-orders", "daily"],
    ].map(([sourceId, targetId]) => ({
      id: sourceId + "-" + targetId, sourceId, targetId,
      kind: sourceId !== rootId ? "report" : targetId === "delivery" ? "push" : "indicator",
    }));
    await routeLineage(page, () => ({ json: { data: {
      bootstrap: { ...bootstrap("ready", nodes.length), edgeCount: edges.length },
      graph: {
        snapshot: { snapshotId: "test-snapshot", generatedAt: snapshotAt, generator: { name: "fixture", version: "1" } },
        rootId, view: "detail", nodes, edges, truncated: false,
      },
    } } }));
    await page.goto("/lineage?view=detail");
    const viewer = page.locator("lineage-viewer");
    const card = (id: string) => viewer.locator(`[data-node-id="${id}"]`);
    const ports = (id: string) => card(id).locator('circle[part~="node-port"]');
    const week = viewer.locator('.edge[data-edge-target="weekly"]');
    const daily = viewer.locator('.edge[data-edge-target="daily"]');
    await expect(viewer.locator(".edge")).toHaveCount(edges.length);
    await expect(week).toHaveAttribute("data-edge-source", "sales");
    expect(await daily.evaluateAll(paths => paths.map(path => path.getAttribute("data-edge-source")).sort()))
      .toEqual(["sales", "valid-orders"]);
    for (const orientation of ["horizontal", "vertical"]) {
      if (orientation === "vertical") await page.getByRole("button", { name: "Switch to vertical layout" }).click();
      await expect(ports("sales")).toHaveCount(4); // One input and three independent outputs.
      await expect(ports("weekly")).toHaveCount(1);
      await expect(ports("daily")).toHaveCount(2);
      // Check the actual arrow tips as well as the number of port markers.
      await expect.poll(() => daily.evaluateAll((paths, horizontal) => {
        const ends = paths.map(el => {
          const path = el as SVGPathElement;
          const point = path.getPointAtLength(path.getTotalLength());
          return horizontal ? point.y : point.x;
        });
        return Math.max(...ends) - Math.min(...ends);
      }, orientation === "horizontal")).toBeGreaterThanOrEqual(12);
      await card("weekly").hover();
      await expect(week).toHaveCSS("opacity", "1");
      await expect(daily.first()).not.toHaveCSS("opacity", "1");
      await expect(daily.last()).not.toHaveCSS("opacity", "1");
      await card("daily").hover();
      await expect(week).not.toHaveCSS("opacity", "1");
      await expect(daily.first()).toHaveCSS("opacity", "1");
      await expect(daily.last()).toHaveCSS("opacity", "1");
      await page.mouse.move(0, 0);
      await expect(week).toHaveCSS("opacity", "1");
      await expect(card(rootId)).toHaveAttribute("data-selected", "");
    }
  });

  test("recommended jobs flow left to right with readable neighbors and keep the root visible in split view", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
    const root = { id: rootId, kind: "table", name: "SALES", displayName: "Sales", schema: "analytics", attributes: {} };
    const nodes = [root, ...Array.from({ length: 10 }, (_, i) => ({
      id: `task:${i}`, kind: "task", name: `JOB_${i}`, attributes: {},
    }))];
    const edges = nodes.slice(1).map((node, i) => ({
      id: `step:${i}`, sourceId: i < 3 ? rootId : nodes[i]!.id, targetId: node.id, kind: "depends_on",
    }));
    await routeLineage(page, () => ({ json: { data: {
      bootstrap: { ...bootstrap("ready", nodes.length), recommendedAssets: [root] },
      graph: {
        snapshot: { snapshotId: "test-snapshot", generatedAt: snapshotAt, generator: { name: "fixture", version: "1" } },
        rootId, view: "detail", nodes, edges, truncated: false, diagnostics: [],
      },
    } } }));
    await page.goto("/lineage");
    const viewer = page.locator("lineage-viewer");
    const card = viewer.locator(`[data-node-id="${rootId}"]`);
    const surface = card.locator('[part~="node-surface"]');
    const width = () => surface.evaluate(el => el.getBoundingClientRect().width);
    await expect.poll(width).toBeGreaterThan(200);
    const initial = await width();
    const neighbor = viewer.locator('[data-node-id="task:0"] [part~="node-surface"]');
    await expect(neighbor).toBeInViewport({ ratio: 1 });
    // The first two hops fit at reading size. A one-hop fit crops the second task.
    await expect(viewer.locator('[data-node-id="task:3"] [part~="node-surface"]')).toBeInViewport({ ratio: 1 });
    const overview = page.locator(".lineage-minimap-slot details");
    await expect(overview).toHaveJSProperty("open", false);
    await overview.locator("summary").click();
    await expect(overview).toHaveJSProperty("open", true);
    expect((await neighbor.boundingBox())!.x).toBeGreaterThan((await surface.boundingBox())!.x + initial);
    for (const part of ["node-icon", "node-context", "node-emphasis", "node-badge"]) {
      await expect(card.locator(`[part~="${part}"]`)).toBeVisible();
    }
    await expect(card.locator('circle[part~="node-port"]').first()).toBeVisible();
    await expect(viewer.locator('[part~="node-emphasis"]')).toHaveCount(1);
    const workbench = page.locator(".lineage-page");
    await expect(workbench.getByRole("button", { name: /palette|demo|调色[板盘]|演示/i })).toHaveCount(0);
    await expect(workbench.locator('input[type="color"]')).toHaveCount(0);
    await page.locator("[aria-controls=lineage-inspector]").click();
    await expect(page.locator(".lineage-detail")).toBeVisible();
    await expect(overview).toHaveJSProperty("open", true);
    await expect(surface).toBeInViewport({ ratio: 1 });
    expect(await width()).toBeCloseTo(initial);
    await page.getByRole("button", { name: "Fit entire graph" }).click();
    await expect.poll(width).toBeLessThan(initial);
  });

  for (const { width, count, language, theme } of [
    { width: 1440, count: 100, language: "en-US", theme: "light" },
    { width: 390, count: 25, language: "zh-CN", theme: "light" },
    { width: 320, count: 100, language: "en-US", theme: "dark" },
  ] as const) {
    test(`fits and navigates ${count} nodes at ${width}px in ${language} / ${theme}`, async ({ page }, testInfo) => {
      const english = language === "en-US";
      await page.emulateMedia({ colorScheme: theme });
      await page.setViewportSize({ width, height: 900 });
      await page.addInitScript((locale) => localStorage.setItem("dap-language", locale), language);
      const root = { id: rootId, kind: "table", name: rootName, displayName: rootName, namespace: "analytics", schema: "analytics", attributes: {} };
      const leaves = Array.from({ length: count - 1 }, (_, index) => {
        const name = index === 0 ? longChineseName : `LEAF_${index}`;
        return { id: `table:billing:${index}`, kind: "table", name, displayName: name, namespace: "billing", schema: "billing", attributes: {} };
      });
      const edges = leaves.map((node, i) => ({
        id: `edge:${i}`, sourceId: rootId, targetId: node.id, kind: "table_lineage",
        evidence: { type: "derived_job_path", description: "Fixture evidence" }, confidence: "high",
      }));
      await routeLineage(page, () => ({ json: { data: {
        bootstrap: bootstrap("ready", count), noticeCode: null,
        graph: {
          snapshot: { snapshotId: "test-snapshot", generatedAt: snapshotAt, generator: { name: "fixture", version: "1" } },
          rootId, view: "table", nodes: [root, ...leaves], edges, truncated: count === 100, diagnostics: [],
        },
      } } }));
      await page.goto("/lineage");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      if (width < 600) {
        await expect(page.locator(".lineage-node-list button")).toHaveCount(count);
        await page.getByRole("button", { name: english ? "Show graph" : "查看图谱" }).click();
      }
      const viewer = page.locator("lineage-viewer");
      const svg = viewer.locator("svg");
      const fit = page.getByRole("button", { name: english ? "Fit entire graph" : "适应全部" });
      await expect(viewer.locator(".node")).toHaveCount(count);
      expect(await viewer.evaluate((el) => {
        const style = getComputedStyle(el);
        return style.getPropertyValue("--lineage-background").trim() === style.getPropertyValue("--surface-2").trim();
      })).toBe(true);
      const readTransform = () => viewer.locator(".viewport").evaluate((el) => {
        const value = (el as SVGGraphicsElement).transform.baseVal.consolidate()?.matrix;
        return { scale: value?.a ?? 0, x: value?.e ?? 0, y: value?.f ?? 0 };
      });
      const initialFit = await readTransform();
      expect(initialFit.scale).toBeGreaterThan(0);
      if (count === 100) expect(initialFit.scale).toBeLessThan(0.1);
      expect(await svg.evaluate((el) => {
        const bounds = el.getBoundingClientRect();
        return Array.from(el.querySelectorAll(".node-surface")).every((node) => {
          const box = node.getBoundingClientRect();
          return box.left >= bounds.left && box.right <= bounds.right
            && box.top >= bounds.top && box.bottom <= bounds.bottom;
        });
      })).toBe(true);

      await page.getByRole("button", { name: english ? "Zoom in" : "放大" }).click();
      await expect.poll(async () => (await readTransform()).scale).toBeCloseTo(initialFit.scale * 1.2, 5);
      await page.getByRole("button", { name: english ? "Zoom out" : "缩小" }).click();
      await expect.poll(async () => (await readTransform()).scale).toBeCloseTo(initialFit.scale, 5);
      await fit.click();
      await svg.scrollIntoViewIfNeeded();
      const box = (await svg.boundingBox())!;
      await page.mouse.move(box.x + 12, box.y + 60);
      await page.mouse.wheel(0, -80);
      await expect.poll(async () => (await readTransform()).scale).toBeCloseTo(initialFit.scale * Math.exp(0.16), 5);
      const afterWheel = await readTransform();
      await page.mouse.down();
      await page.mouse.move(box.x + 48, box.y + 94, { steps: 4 });
      await page.mouse.up();
      await expect.poll(async () => (await readTransform()).x).toBeCloseTo(afterWheel.x + 36, 3);
      await expect.poll(async () => (await readTransform()).y).toBeCloseTo(afterWheel.y + 34, 3);

      await page.getByRole("button", { name: english ? "Focus root neighborhood" : "定位根节点邻域" }).click();
      expect((await readTransform()).scale).toBeLessThan(initialFit.scale);
      await fit.click();
      expect(await readTransform()).toEqual(initialFit);
      await expect(viewer.locator(`g.node[data-node-id="${rootId}"] .node-heading`)).toHaveAttribute("title", new RegExp(rootName));
      await expect(viewer.locator('g.node[data-node-id="table:billing:0"] .node-subtitle')).toHaveText(`billing.${longChineseName}`);
      await page.locator("[aria-controls=lineage-inspector]").click();
      await expect(page.locator(".lineage-detail dd.mono").first()).toHaveText(rootName);
      await expect(page.locator(".lineage-detail button").first()).toBeFocused();
      await page.keyboard.press("Escape");
      await expect(page.locator("[aria-controls=lineage-inspector]")).toBeFocused();
      await expect(page.locator(".lineage-detail")).toHaveCount(0);
      await page.keyboard.press("Enter");
      await page.locator(".lineage-tech summary").click();
      await expect(page.locator(".lineage-detail")).toContainText("2026-07-20 10:00:00 +08:00");
      if (count === 100) await expect(page.locator(".lineage-notice")).toContainText("Results were truncated");
      await expect(page.getByRole("contentinfo").getByRole("link")).toHaveCount(2);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      expect(await page.locator(".lineage-detail-content").evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);

      if (width === 1440) {
        await page.locator(".topbar .hamburger").click();
        const table = page.locator(".lineage-table-item").filter({ hasText: "long_table_identifier_" });
        await expect(table).toHaveAttribute("title", rootName);
        const snapshot = page.locator(".lineage-snapshot-info");
        await snapshot.locator("summary").click();
        await expect(snapshot).toContainText("2026-07-20 10:00:00 +08:00");
        await page.keyboard.press("Escape");
        await expect(page.locator("#mobile-sidebar")).toBeHidden();
      }
      await page.locator(".lineage-card").screenshot({ path: testInfo.outputPath(`lineage-${width}-${language}-${theme}.png`) });
    });
  }

  async function routeSelectedRoot(page: Page) {
    await routeLineage(page, (url) => {
      expect(url.searchParams.get("maxNodes")).toBe("100");
      const id = url.searchParams.get("rootId") || rootId;
      return { json: { data: {
        bootstrap: bootstrap("ready", 2), noticeCode: null,
        graph: {
          snapshot: { snapshotId: "test-snapshot", generatedAt: snapshotAt, generator: { name: "fixture", version: "1" } },
          rootId: id, view: "table", edges: [], truncated: false, diagnostics: [],
          nodes: [{ id, kind: "table", name: id, displayName: id, namespace: "", attributes: {} }],
        },
      } } };
    });
  }

  test("immediate back restores the previous lineage root without replacing it", async ({ page }) => {
    await routeSelectedRoot(page);
    const previous = "/lineage?rootId=other&direction=upstream&depth=1";
    const current = `/lineage?rootId=${encodeURIComponent(rootId)}&direction=both&depth=2`;
    await page.addInitScript((url) => {
      const original = location.href;
      history.replaceState({}, "", url);
      history.pushState({}, "", original);
    }, previous);
    await goBackOnFirstGraph(page);
    await page.goto(current);
    const heading = page.locator(".lineage-card-head").first();
    await expect(heading).toContainText("other");
    await expect(page).toHaveURL(previous);
    await page.goForward();
    await expect(heading).toContainText(rootId);
    await expect(page).toHaveURL(current);
    await page.goBack();
    await expect(heading).toContainText("other");
    await expect(page).toHaveURL(previous);
  });

  test("restoring the displayed root supersedes a pending navigation", async ({ page }) => {
    await routeSelectedRoot(page);
    await page.goto("/lineage?rootId=" + encodeURIComponent(rootId));
    await expect(page.locator(".lineage-card-head").first()).toContainText(rootId);
    const original = page.url();
    let release!: () => void;
    const pending = new Promise<void>(resolve => { release = resolve; });
    // Exercise a late successful response even if the transport cannot cancel
    // an already dispatched request. Verify the real caller did ask to cancel.
    await page.evaluate(() => {
      const send = window.fetch.bind(window);
      window.fetch = (input, init) => {
        const url = new URL(input instanceof Request ? input.url : String(input), location.href);
        if (url.pathname !== "/api/lineage/initial-view" || url.searchParams.get("rootId") !== "other") {
          return send(input, init);
        }
        init?.signal?.addEventListener("abort", () => {
          document.documentElement.dataset.lineageCancelled = "yes";
        }, { once: true });
        return send(input, { ...init, signal: null });
      };
    });
    const requested = page.waitForRequest(request => request.url().includes("rootId=other") && request.url().includes("initial-view"));
    await page.route("**/api/lineage/initial-view?**rootId=other**", async route => {
      await pending;
      await route.fallback();
    });
    await page.evaluate(() => {
      history.pushState({}, "", "/lineage?rootId=other");
      dispatchEvent(new PopStateEvent("popstate"));
    });
    await requested;
    await page.goBack();
    await expect(page).toHaveURL(original);
    await expect(page.locator(".lineage-card")).toHaveAttribute("aria-busy", "false");
    await expect(page.locator("html")).toHaveAttribute("data-lineage-cancelled", "yes");
    const response = page.waitForResponse(result => result.url().includes("rootId=other"));
    release();
    await (await response).finished();
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await expect(page).toHaveURL(original);
    await expect(page.locator(".lineage-card-head").first()).toContainText(rootId);
  });

  for (const status of ["no_active_snapshot", "empty_snapshot", "unavailable", "forbidden"] as const) {
    test(`renders and retries ${status} without falling back to Mock`, async ({ page }) => {
      await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
      let requests = 0;
      await routeLineage(page, () => {
        requests++;
        return status === "forbidden" && requests === 1
          ? { status: 403, json: { message: "Permission denied" } }
          : status === "unavailable" && requests === 1
          ? { status: 503, json: { message: "Fixture snapshot read failed" } }
          : { json: { data: { bootstrap: bootstrap(["unavailable", "forbidden"].includes(status) ? "no_active_snapshot" : status), graph: null, noticeCode: null } } };
      });
      await page.goto("/lineage");
      if (status === "unavailable" || status === "forbidden") {
        await expect(page.getByRole("alert").filter({ hasText: "Could not load lineage" })).toContainText(status === "forbidden" ? "Permission denied" : "Fixture snapshot read failed");
        await expect(page.locator("lineage-viewer")).toHaveCount(0);
        await expect(page.getByText("Demo lineage data", { exact: true })).toHaveCount(0);
      } else {
        const text = status === "empty_snapshot" ? "The active snapshot has no nodes." : "There is no active lineage snapshot.";
        await expect(page.locator(".empty").filter({ hasText: text })).toBeVisible();
      }
      await page.getByRole("button", { name: "Reload" }).click();
      await expect(page.locator(".empty").filter({ hasText: "No lineage snapshot data" })).toBeVisible();
      await expect(page.locator(".state-card-error")).toHaveCount(0);
      await expect(page.locator("lineage-viewer")).toHaveCount(0);
      expect(requests).toBe(2);
    });
  }
});
