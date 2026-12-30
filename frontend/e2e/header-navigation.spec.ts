import { expect, test, type Page } from "@playwright/test";

// A fixed menu count depends on fonts, translations, branding and the current session.
async function expectMaximalNavigation(page: Page) {
  await expect.poll(() => page.locator(".topbar-nav-slot").evaluate((slot) => {
    const nav = slot.querySelector<HTMLElement>(".mainnav")!;
    const measure = slot.querySelector<HTMLElement>(".mainnav-measure")!;
    const items = [...measure.querySelectorAll<HTMLElement>("[data-nav-measure-item]")];
    const visible = nav.querySelectorAll("button:not(.more-nav-trigger)").length;
    if (!items.length || nav.scrollWidth > nav.clientWidth + 1) return false;
    if (visible === items.length) return true;

    const more = measure.querySelector<HTMLElement>("[data-nav-measure-more]")!;
    const style = getComputedStyle(measure);
    const chrome = [style.paddingLeft, style.paddingRight, style.borderLeftWidth, style.borderRightWidth]
      .reduce((sum, value) => sum + parseFloat(value), 0);
    const needed = (count: number) => {
      const widths = items.slice(0, count).map((item) => item.getBoundingClientRect().width);
      if (count < items.length) widths.push(more.getBoundingClientRect().width);
      return chrome + widths.reduce((sum, width) => sum + width, 0) + (widths.length - 1) * parseFloat(style.columnGap);
    };
    const available = slot.getBoundingClientRect().width + 0.5;
    return needed(visible) <= available && needed(visible + 1) > available;
  })).toBe(true);
}

test("primary navigation fits its available space and preserves browser history", async ({ page }) => {
  await page.addInitScript(() => localStorage.removeItem("dap_auth"));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/data-warehouse?layout=list");

  const navigation = page.locator(".topbar-nav-slot > .mainnav:not(.mainnav-measure)");
  const primaryButtons = navigation.locator("button.dap-ui-button:not(.more-nav-trigger)");
  for (const width of [2560, 1920, 1501, 1500, 1440, 1280, 1200, 1199, 1181, 1180, 1025, 1024]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(navigation.getByRole("button", { name: width >= 1200 ? "全部功能" : "更多" })).toBeVisible();
    if (width < 1200) await expectMaximalNavigation(page);
    else {
      await expect(page.locator(".workspace-rail")).toBeVisible();
      await expect(page.locator(".workspace-rail [aria-current=page]")).toHaveText("数据仓库");
      await expect(primaryButtons).toHaveCount(0);
    }
    const metrics = await page.evaluate(() => {
      const nav = document.querySelector<HTMLElement>(".topbar-nav-slot > .mainnav:not(.mainnav-measure)")!;
      const slot = document.querySelector<HTMLElement>(".topbar-nav-slot")!;
      const brand = document.querySelector<HTMLElement>(".topbar-brand")!.getBoundingClientRect();
      const actions = document.querySelector<HTMLElement>(".topbar-actions")!.getBoundingClientRect();
      const small = document.querySelector<HTMLElement>(".brand-name small")!;
      const navRect = nav.getBoundingClientRect();
      return {
        documentWidth: document.documentElement.scrollWidth,
        navWidth: navRect.width,
        navScrollWidth: nav.scrollWidth,
        navClientWidth: nav.clientWidth,
        slotWidth: slot.clientWidth,
        navLeft: navRect.left,
        navRight: navRect.right,
        brandRight: brand.right,
        actionsLeft: actions.left,
        taglineFits: getComputedStyle(small).display === "none" || small.getBoundingClientRect().right <= brand.right + 0.5,
      };
    });
    expect(metrics.documentWidth, `no horizontal overflow at ${width}px`).toBeLessThanOrEqual(width + 1);
    expect(metrics.navScrollWidth, `nav contents fit at ${width}px`).toBeLessThanOrEqual(metrics.navClientWidth + 1);
    expect(metrics.navWidth, `nav container stays compact at ${width}px`).toBeLessThanOrEqual(metrics.slotWidth + 1);
    expect(metrics.navLeft).toBeGreaterThanOrEqual(metrics.brandRight);
    expect(metrics.navRight).toBeLessThanOrEqual(metrics.actionsLeft);
    expect(metrics.taglineFits).toBe(true);
  }

  await page.setViewportSize({ width: 960, height: 900 });
  // WebKit may still show the previous fit until the resize observer runs.
  await expect.poll(() => page.evaluate(() => window.innerWidth)).toBe(960);
  await expectMaximalNavigation(page);
  await expect.poll(() => primaryButtons.count()).toBeGreaterThan(1);
  const unfocusedCount = await primaryButtons.count();
  const search = page.getByRole("textbox", { name: "全局搜索" });
  await search.focus();
  await expect.poll(() => primaryButtons.count()).toBeLessThan(unfocusedCount);
  const focusedMetrics = await page.evaluate(() => {
    const nav = document.querySelector<HTMLElement>(".topbar-nav-slot > .mainnav:not(.mainnav-measure)")!;
    return { clientWidth: nav.clientWidth, scrollWidth: nav.scrollWidth, documentWidth: document.documentElement.scrollWidth };
  });
  expect(focusedMetrics.scrollWidth).toBeLessThanOrEqual(focusedMetrics.clientWidth + 1);
  expect(focusedMetrics.documentWidth).toBeLessThanOrEqual(961);
  await search.blur();
  await expect(primaryButtons).toHaveCount(unfocusedCount);

  await expect(navigation.getByRole("button", { name: "数据仓库" })).toHaveClass(/active/);
  await expect(navigation.getByRole("button", { name: "上游卸数" })).toHaveClass(/dap-ui-button/);
  await navigation.getByRole("button", { name: "上游卸数" }).click();
  await expect(page).toHaveURL(/\/upstream(?:\?|$)/);
  await expect(navigation.getByRole("button", { name: "上游卸数" })).toHaveClass(/active/);

  await page.goBack();
  await expect(page).toHaveURL(/\/data-warehouse$/);
  await expect(navigation.getByRole("button", { name: "数据仓库" })).toHaveClass(/active/);

  await page.goForward();
  await expect(page).toHaveURL(/\/upstream(?:\?|$)/);
  await expect(navigation.getByRole("button", { name: "上游卸数" })).toHaveClass(/active/);
  await page.goBack();
  await expect(page).toHaveURL(/\/data-warehouse$/);
  await expect(navigation.getByRole("button", { name: "数据仓库" })).toHaveClass(/active/);
});

test("header geometry and mobile drawer stay responsive at all requested widths", async ({ page }, testInfo) => {
  await page.addInitScript(() => localStorage.removeItem("dap_auth"));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/data-warehouse");
  await expect(page.locator(".main")).toContainText("共 224 张表");

  const navigation = page.locator(".topbar-nav-slot > .mainnav:not(.mainnav-measure)");
  for (const width of [2560, 1920, 1440, 1280, 1024, 960, 959, 769, 768, 390, 352, 320]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth), `no document overflow at ${width}px`).toBeLessThanOrEqual(width + 1);

    if (width >= 960) {
      await expect(navigation).toBeVisible();
      if (width < 1200) await expectMaximalNavigation(page);
      else await expect(page.locator(".workspace-filter-switch")).toBeVisible();
      const metrics = await page.evaluate(() => {
        const nav = document.querySelector<HTMLElement>(".topbar-nav-slot > .mainnav:not(.mainnav-measure)")!;
        const navRect = nav.getBoundingClientRect();
        const slot = document.querySelector<HTMLElement>(".topbar-nav-slot")!;
        return {
          navWidth: navRect.width,
          navScrollWidth: nav.scrollWidth,
          navClientWidth: nav.clientWidth,
          slotWidth: slot.clientWidth,
        };
      });
      expect(metrics.navScrollWidth).toBeLessThanOrEqual(metrics.navClientWidth + 1);
      expect(metrics.navWidth).toBeLessThanOrEqual(metrics.slotWidth + 1);
      await expect(page.locator(".hamburger")).toBeHidden();
      await page.screenshot({ path: testInfo.outputPath(`header-${width}-light.png`), animations: "disabled" });
    } else {
      await expect(navigation).toBeHidden();
      await expect(page.getByRole("button", { name: "打开导航" })).toBeVisible();
      if (width > 768) {
        await expect(page.locator(".mobile-search-toggle")).toBeHidden();
        await expect(page.getByRole("textbox", { name: "全局搜索" })).toBeVisible();
      } else {
        await expect(page.locator(".mobile-search-toggle")).toBeVisible();
        const hamburger = page.getByRole("button", { name: "打开导航" });
        await hamburger.click();
        await expect(page.getByRole("button", { name: "关闭导航" })).toHaveAttribute("aria-expanded", "true");
        await expect(page.locator("#mobile-sidebar .mobile-module-link.active")).toContainText("数据仓库");
        await page.screenshot({ path: testInfo.outputPath(`header-${width}-drawer-open.png`), animations: "disabled" });
        await page.keyboard.press("Escape");
        await expect(page.getByRole("button", { name: "打开导航" })).toHaveAttribute("aria-expanded", "false");
        await expect(hamburger).toBeFocused();
      }
    }
  }
});

test("global-search adapters preserve value, clear, and mobile focus behavior", async ({ page }, testInfo) => {
  await page.addInitScript(() => localStorage.removeItem("dap_auth"));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/data-warehouse");

  const searchContainer = page.locator("#global-search");
  const input = page.getByRole("textbox", { name: "全局搜索" });
  const clear = page.getByRole("button", { name: "清除全局搜索" });
  await expect(input).toBeVisible();
  await expect(input).toHaveClass(/dap-ui-input/);
  await expect(input).toHaveCSS("border-radius", "999px");
  expect(Math.round((await searchContainer.boundingBox())?.width ?? 0)).toBe(160);
  await input.focus();
  expect(Math.round((await searchContainer.boundingBox())?.width ?? 0)).toBe(270);
  await input.fill("warehouse");
  await input.blur();
  expect(Math.round((await searchContainer.boundingBox())?.width ?? 0)).toBe(270);
  await clear.click();
  await expect(input).toHaveValue("");
  await clear.blur();
  expect(Math.round((await searchContainer.boundingBox())?.width ?? 0)).toBe(160);

  const toggle = page.locator(".mobile-search-toggle");
  for (const width of [960, 768, 480, 390]) {
    await page.setViewportSize({ width, height: 844 });
    if (width > 768) {
      await expect(toggle).toBeHidden();
      await expect(input).toBeVisible();
      await input.fill(`desktop query ${width}`);
      await clear.click();
      await expect(input).toHaveValue("");
      continue;
    }

    await expect(toggle).toBeVisible();
    await expect(input).toBeHidden();
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    await expect(input).toBeVisible();
    await expect(input).toBeFocused();
    if (width === 390) {
      await page.screenshot({ path: testInfo.outputPath("mobile-search-open-390.png"), animations: "disabled" });
    }
    await input.fill(`mobile query ${width}`);
    await clear.click();
    await expect(input).toHaveValue("");
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await expect(input).toBeHidden();
  }
});

test("guest AuthBar DAP Button preserves login modal behavior", async ({ page }) => {
  await page.addInitScript(() => localStorage.removeItem("dap_auth"));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/data-warehouse");

  const login = page.getByRole("button", { name: "登录", exact: true });
  await expect(login).toHaveClass(/dap-ui-button/);
  await login.click();
  const loginDialog = page.getByRole("dialog");
  await expect(loginDialog.getByRole("heading", { name: "管理员登录" })).toBeVisible();
  await loginDialog.getByRole("button", { name: "暂不登录" }).click();
  await expect(loginDialog).toHaveCount(0);

  // The touch target can be visible while both the icon and caption are hidden.
  for (const width of [769, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    await expect(login.locator("svg")).toBeInViewport({ ratio: 1 });
    await expect(login).toHaveText(width >= 769 ? "登录" : "", { useInnerText: true });
    if (width < 769) {
      await expect(login).toHaveCSS("width", "44px");
      await expect(login).toHaveCSS("height", "44px");
    }
  }
  await page.goto("/");
  await expect(login.locator("svg")).toBeInViewport({ ratio: 1 });
  await login.press("Enter");
  await expect(loginDialog.getByRole("heading", { name: "管理员登录" })).toBeVisible();
});

test("sign-in dialog keeps keyboard focus after moving to the next input", async ({ page }) => {
  await page.clock.install();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/data-warehouse");
  const login = page.getByRole("button", { name: "登录", exact: true });
  await expect(login).toBeVisible();

  // Keep the first Tab ahead of any delayed focus, even on a slow worker.
  await page.clock.pauseAt(await page.evaluate(() => Date.now() + 5000));
  await login.press("Enter");
  const dialog = page.getByRole("dialog");
  const account = dialog.locator('input[autocomplete="username"]');
  const password = dialog.locator('input[autocomplete="current-password"]');
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Tab");
  await page.clock.runFor(250);
  await expect(password).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(account).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await login.press("Enter");
  await expect(account).toBeFocused();
});

test("remember choice shows keyboard focus and follows Space in both states", async ({ page, browserName }) => {
  // Forced colors can paint a check mark even when its text color is transparent.
  if (browserName === "chromium") await page.emulateMedia({ forcedColors: "active" });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/data-warehouse");
  await page.getByRole("button", { name: "登录", exact: true }).press("Enter");
  const dialog = page.getByRole("dialog");
  const remember = dialog.getByRole("checkbox", { name: "记住登录" });
  const box = dialog.locator(".rm-box");
  const check = box.locator("svg");
  const tab = browserName === "webkit" && process.platform === "darwin" ? "Alt+Tab" : "Tab";

  await dialog.getByRole("button", { name: "显示密码" }).press(tab);
  await expect(remember).toBeFocused();
  await expect(remember).toBeChecked();
  await expect(check).toBeVisible();
  await expect.soft(box).toHaveCSS("outline-style", "solid");
  await page.keyboard.press("Space");
  await expect(remember).not.toBeChecked();
  await expect(check).toBeHidden();
  await expect(box).toHaveCSS("outline-style", "solid");
  await page.keyboard.press(tab);
  await expect(dialog.getByRole("button", { name: "登录", exact: true })).toBeFocused();
  await expect(box).toHaveCSS("outline-style", "none");
});

for (const [width, height] of [[390, 844], [320, 318]] as const) {
  test(`sign-in dialog keeps actions visible through Tab and returns on Escape at ${width}×${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.goto("/data-warehouse");
    const login = page.getByRole("button", { name: "登录", exact: true });
    await login.press("Enter");
    const dialog = page.getByRole("dialog");
    const close = dialog.getByRole("button", { name: "关闭", exact: true });
    const skip = dialog.getByRole("button", { name: "暂不登录", exact: true });
    await expect(dialog.locator('input[autocomplete="username"]')).toBeFocused();
    await close.press("Shift+Tab");
    await expect(skip).toBeFocused();
    await expect(skip).toBeInViewport({ ratio: 1 });
    await page.keyboard.press("Tab");
    await expect(close).toBeFocused();
    await expect(close).toBeInViewport({ ratio: 1 });
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(login).toBeFocused();
  });
}

test("sign-in dialog returns to the page action after dismissal", async ({ page }) => {
  await page.goto("/data-warehouse?readiness=incomplete");
  const opener = page.getByRole("button", { name: "登录后继续", exact: true });
  const dialog = page.getByRole("dialog");
  await opener.click();
  await dialog.getByRole("button", { name: "暂不登录", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(opener).toBeFocused();

  await opener.press("Enter");
  await expect(dialog).toBeVisible();
  await page.mouse.click(8, 8);
  await expect(dialog).toHaveCount(0);
  await expect(opener).toBeFocused();
  await expect(page).toHaveURL(/\/data-warehouse\?readiness=incomplete$/);
});

test("authenticated AuthBar DAP IconButton preserves logout behavior", async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin", name: "管理员" }));
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/data-warehouse");

  const logout = page.getByRole("button", { name: "退出登录" });
  await expect(logout).toHaveClass(/dap-ui-icon-button/);
  await expect(page.locator(".user-chip")).toContainText("admin");
  await logout.click();
  await page.getByRole("alertdialog").getByRole("button", { name: "退出登录" }).click();
  await expect(page.getByRole("button", { name: "登录", exact: true })).toBeVisible();
  await expect(page.locator(".user-chip")).toHaveCount(0);
});

test("theme trigger DAP IconButton preserves labels, persistence, and mobile sizing", async ({ page }) => {
  await page.addInitScript(() => localStorage.removeItem("dap_auth"));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/data-warehouse");

  const root = page.locator("html");
  const wrapper = page.locator(".theme-toggle-wrapper");
  const lightToggle = page.getByRole("button", { name: "切换到深色主题" });
  await expect(lightToggle).toHaveClass(/dap-ui-icon-button/);
  await expect(lightToggle).toHaveClass(/theme-toggle/);
  await expect(wrapper).toHaveAttribute("title", "切换到深色主题");
  await expect(root).toHaveAttribute("data-theme", "light");
  await expect(root).toHaveAttribute("data-mode", "system");
  const desktopBounds = await lightToggle.boundingBox();
  expect(desktopBounds?.width).toBe(39);
  expect(desktopBounds?.height).toBe(39);

  await lightToggle.click();
  const darkToggle = page.getByRole("button", { name: "切换到浅色主题" });
  await expect(darkToggle).toBeVisible();
  await expect(wrapper).toHaveAttribute("title", "切换到浅色主题");
  await expect(root).toHaveAttribute("data-theme", "dark");
  await expect(root).toHaveAttribute("data-mode", "dark");
  await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem("dap-appearance:v1:%2F") ?? "{}").themeMode)).toBe("dark");

  await page.reload();
  await expect(root).toHaveAttribute("data-theme", "dark");
  await expect(root).toHaveAttribute("data-mode", "dark");
  const persistedDarkToggle = page.getByRole("button", { name: "切换到浅色主题" });
  await expect(persistedDarkToggle).toBeVisible();
  await expect(wrapper).toHaveAttribute("title", "切换到浅色主题");

  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(async () => (await persistedDarkToggle.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44);
  const mobileBounds = await persistedDarkToggle.boundingBox();
  expect(mobileBounds?.width).toBeGreaterThanOrEqual(44);
  expect(mobileBounds?.height).toBeGreaterThanOrEqual(44);
  await persistedDarkToggle.click();
  await expect(root).toHaveAttribute("data-theme", "light");
  await expect(root).toHaveAttribute("data-mode", "light");
  await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem("dap-appearance:v1:%2F") ?? "{}").themeMode)).toBe("light");
});

test("More DropdownMenu preserves the current item, keyboard close, and route selection", async ({ page }, testInfo) => {
  await page.addInitScript(() => localStorage.removeItem("dap_auth"));
  await page.setViewportSize({ width: 1024, height: 900 });
  await page.goto("/push");
  await expect(page.locator(".main")).toContainText("下游系统推送");

  const navigation = page.locator(".topbar-nav-slot > .mainnav:not(.mainnav-measure)");
  const trigger = navigation.getByRole("button", { name: "更多" });
  await expect(trigger).toHaveClass(/dap-ui-button/);
  await expect(trigger).toHaveClass(/active/);
  await trigger.click();
  await expect(trigger).toHaveAttribute("aria-expanded", "true");

  const menu = page.getByRole("menu");
  await expect(menu).toBeVisible();
  const currentItem = menu.getByRole("menuitem", { name: "下游推送" });
  await expect(currentItem).toHaveAttribute("aria-current", "page");
  await expect(menu.getByRole("menuitem", { name: "报表资产" })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("more-root-current-item.png"), animations: "disabled" });
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
  await expect(trigger).toBeFocused();

  await page.getByRole("button", { name: "切换到深色主题" }).click();
  await trigger.click();
  await expect(menu).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("more-root-current-item-dark.png"), animations: "disabled" });
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();

  await trigger.click();
  const previousUrl = page.url();
  await menu.getByRole("menuitem", { name: "报表资产" }).click();
  await expect(trigger).toHaveAttribute("aria-expanded", "false");
  await expect(menu).toBeHidden();
  await expect(page).not.toHaveURL(previousUrl);
  await expect(page).toHaveURL(/\/report-assets(?:\?|$)/);
});

test("guest More menu keeps administrator-only navigation hidden", async ({ page }) => {
  await page.addInitScript(() => localStorage.removeItem("dap_auth"));
  await page.setViewportSize({ width: 1024, height: 900 });
  await page.goto("/data-warehouse");

  const navigation = page.locator(".topbar-nav-slot > .mainnav:not(.mainnav-measure)");
  const primaryButtons = navigation.locator("button.dap-ui-button:not(.more-nav-trigger)");
  const trigger = navigation.getByRole("button", { name: "更多" });
  await trigger.click();
  const guestMenu = page.getByRole("menu");
  const primaryCount = await primaryButtons.count();
  await expect(guestMenu.getByRole("menuitem")).toHaveCount(10 - primaryCount);
  await expect(guestMenu.getByRole("menuitem", { name: "资产治理" })).toHaveCount(0);
  await expect(guestMenu.getByRole("menuitem", { name: "系统管理" })).toHaveCount(0);
});

test("administrator More menu exposes authorized system navigation", async ({ page }, testInfo) => {
  await page.addInitScript(() => {
    localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin", name: "管理员" }));
  });
  await page.setViewportSize({ width: 1024, height: 900 });
  await page.goto("/data-warehouse");
  await expect(page.locator(".main")).toContainText("共 224 张表");

  const navigation = page.locator(".topbar-nav-slot > .mainnav:not(.mainnav-measure)");
  const primaryButtons = navigation.locator("button.dap-ui-button:not(.more-nav-trigger)");
  await navigation.getByRole("button", { name: "更多" }).click();
  const adminMenu = page.getByRole("menu");
  const primaryCount = await primaryButtons.count();
  await expect(adminMenu.getByRole("menuitem")).toHaveCount(12 - primaryCount);
  await expect(adminMenu.getByRole("menuitem", { name: "资产治理" })).toBeVisible();
  await expect(adminMenu.getByRole("menuitem", { name: "系统管理" })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("more-admin-menu.png"), animations: "disabled" });
});


for (const administrator of [false, true]) {
  test(`homepage keeps the workspace rail, centered tablet navigation and shared mobile navigation available to ${administrator ? "administrators" : "guests"}`, async ({ page }) => {
    test.setTimeout(60_000);
    await page.addInitScript((admin) => {
      localStorage.removeItem("dap_auth");
      if (admin) localStorage.setItem("dap_auth", JSON.stringify({
        role: "admin", user: "admin", name: "管理员 · 较长的显示名称",
      }));
    }, administrator);
    await page.setViewportSize({ width: 1440, height: 1024 });
    await page.goto("/");

    const header = page.locator("header.topbar");
    const nav = header.getByRole("navigation", { name: "主导航" });
    const rail = header.getByRole("navigation", { name: "工作空间导航" });
    await expect(header).toHaveClass(/portal-home-topbar/);
    await expect(rail.getByRole("button", { name: "数据仓库" })).toBeVisible();
    await expect(rail.getByRole("button", { name: "系统管理" })).toHaveCount(administrator ? 1 : 0);
    await header.getByRole("button", { name: "收起侧栏" }).click();
    await expect(rail).toHaveCSS("width", "68px");
    await expect(rail.getByRole("button", { name: "数据仓库" })).toBeInViewport();
    await header.getByRole("button", { name: "展开侧栏" }).click();
    const allActions = header.getByRole("button", { name: "全部功能" });
    await allActions.click();
    await expect(page.getByRole("menuitem", { name: "数据仓库" })).toBeVisible();
    const query = page.locator("#portal-search-query");
    const homeButton = rail.getByRole("button", { name: "首页" });
    await page.keyboard.press("Escape");
    await expect(page.getByRole("menu")).toBeHidden();
    await expect(allActions).toBeFocused();
    await homeButton.focus();
    await page.keyboard.press("Control+k");
    await expect(query).toBeFocused();
    await homeButton.focus();
    await homeButton.dispatchEvent("keydown", { ctrlKey: true, code: "KeyK", key: "\u000b" });
    await expect(query).toBeFocused();

    for (const width of [2560, 1920, 1440, 1200, 1199, 1024, 861, 860]) {
      await page.setViewportSize({ width, height: 1024 });
      // Wait for matchMedia to re-render the header before measuring either layout.
      await expect(rail).toHaveCount(width >= 1200 ? 1 : 0);
      await expect.poll(() => nav.evaluate((element) => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(1);
      const frame = (await header.boundingBox())!;
      const capsule = (await nav.boundingBox())!;
      const brand = (await header.locator(".topbar-brand").boundingBox())!;
      const tools = (await header.locator(".topbar-actions").boundingBox())!;
      if (width >= 1200) {
        await expect(rail).toBeVisible();
        const sidebar = (await rail.boundingBox())!;
        expect(frame.x).toBe(sidebar.width);
        expect(frame.width).toBe(width - sidebar.width);
        expect(frame.height).toBe(64);
        await expect(header.locator(".authbar")).toBeInViewport({ ratio: 1 });
      } else {
        await expect(rail).toHaveCount(0);
        expect(capsule.x + capsule.width / 2).toBeCloseTo(width / 2, 0);
        expect(frame.height).toBe(68);
        expect(capsule.height).toBe(44);
      }
      expect(capsule.x).toBeGreaterThanOrEqual(brand.x + brand.width);
      expect(capsule.x + capsule.width).toBeLessThanOrEqual(tools.x);
    }

    const hamburger = header.locator(".hamburger");
    const drawer = page.locator("#mobile-sidebar");
    for (const width of [320, 375, 380, 390, 430, 768]) {
      await page.setViewportSize({ width, height: 844 });
      const measureMobileHeader = async () => {
        await expect(nav).toBeHidden();
        const menu = (await hamburger.boundingBox())!;
        const logo = (await header.locator(".brand-mark").boundingBox())!;
        const brand = (await header.locator(".topbar-brand").boundingBox())!;
        const actions = (await header.locator(".topbar-actions").boundingBox())!;
        const frame = (await header.boundingBox())!;
        expect(menu.width).toBe(44);
        expect(menu.height).toBe(44);
        expect(menu.x).toBe(12);
        expect(logo.x).toBeGreaterThan(menu.x + menu.width);
        expect(brand.x + brand.width).toBeLessThan(actions.x);
        expect(actions.x + actions.width).toBeLessThanOrEqual(width);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
        const buttons = header.locator(".topbar-actions").getByRole("button");
        for (const button of await buttons.all()) {
          await expect(button).toBeInViewport({ ratio: 1 });
          const bounds = (await button.boundingBox())!;
          expect(bounds.width).toBeGreaterThanOrEqual(44);
          expect(bounds.height).toBeGreaterThanOrEqual(44);
        }
        return { menu, logo, height: frame.height };
      };

      const home = await measureMobileHeader();
      await expect(header.getByRole("button", { name: "切换到英文" })).toBeVisible();
      await hamburger.focus();
      await page.keyboard.press("Enter");
      await expect(drawer.getByRole("button", { name: "数据仓库" })).toBeVisible();
      await expect(drawer.getByRole("button", { name: "资产治理" })).toHaveCount(administrator ? 1 : 0);
      await expect(drawer.getByRole("button", { name: "系统管理" })).toHaveCount(administrator ? 1 : 0);
      await page.keyboard.press("Escape");
      await expect(drawer).toBeHidden();
      await expect(hamburger).toBeFocused();

      await hamburger.click();
      await drawer.getByRole("button", { name: "数据仓库" }).click();
      await expect(page).toHaveURL(/\/data-warehouse$/);
      await expect(hamburger).toHaveAttribute("aria-expanded", "false");
      expect(await measureMobileHeader()).toEqual(home);
      await expect(header.locator(".mobile-search-toggle")).toBeVisible();
      if (width === 320) {
        await expect(header.getByRole("button", { name: "切换到英文" })).toBeHidden();
        await hamburger.click();
        await expect(drawer.getByRole("button", { name: "切换到英文" })).toBeInViewport();
        await page.keyboard.press("Escape");
      } else {
        await expect(header.getByRole("button", { name: "切换到英文" })).toBeVisible();
      }
      await header.locator(".brand").click();
      await expect(header).toHaveClass(/portal-home-topbar/);
      expect(await measureMobileHeader()).toEqual(home);
    }

    await page.goto("/no-such-page");
    await expect(page.getByRole("heading", { name: /404/ })).toBeVisible();
    await expect(header).not.toHaveClass(/portal-home-topbar/);
    await expect(header.getByRole("navigation")).toBeHidden();
    const notFoundFrame = (await header.boundingBox())!;
    const notFoundLogo = (await header.locator(".brand-mark").boundingBox())!;
    expect(notFoundFrame.height).toBe(58);
    expect(notFoundLogo.width).toBe(32);
    expect(notFoundLogo.height).toBe(32);
    await page.getByRole("button", { name: "返回首页" }).click();
    await expect(page).toHaveURL(/\/$/);
    await expect(header).toHaveClass(/portal-home-topbar/);
  });
}

for (const path of ["/", "/data-warehouse", "/no-such-page"]) {
  test(`the header contains a long signed-in username on ${path}`, async ({ page }) => {
    await page.addInitScript(() => {
      localStorage.setItem(
        "dap_auth",
        JSON.stringify({
          role: "admin",
          user: "admin_super_long_enterprise_account_identifier_2026",
          name: "超长企业数据治理管理员账号名称测试",
        }),
      );
    });

    for (const width of [1440, 1024, 390]) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto(path);
      const metrics = await page.evaluate(() => {
        const header = document.querySelector<HTMLElement>("header.topbar")!;
        const brand = header.querySelector<HTMLElement>(".topbar-brand")!.getBoundingClientRect();
        const brandName = header.querySelector<HTMLElement>(".brand-name")!;
        const actions = header.querySelector<HTMLElement>(".topbar-actions")!.getBoundingClientRect();
        const userName = header.querySelector<HTMLElement>(".uc-name")!;
        const brandNameStyle = getComputedStyle(brandName);
        const userNameStyle = getComputedStyle(userName);
        return {
          documentWidth: document.documentElement.scrollWidth,
          brandRight: brand.right,
          actionsLeft: actions.left,
          actionsRight: actions.right,
          brandOverflow: brandNameStyle.textOverflow,
          brandWhiteSpace: brandNameStyle.whiteSpace,
          userOverflow: userNameStyle.textOverflow,
          userWhiteSpace: userNameStyle.whiteSpace,
        };
      });

      expect(metrics.documentWidth).toBeLessThanOrEqual(width + 1);
      expect(metrics.brandRight).toBeLessThanOrEqual(metrics.actionsLeft);
      expect(metrics.actionsRight).toBeLessThanOrEqual(width + 1);
      expect(metrics.brandOverflow).toBe("ellipsis");
      expect(metrics.brandWhiteSpace).toBe("nowrap");
      expect(metrics.userOverflow).toBe("ellipsis");
      expect(metrics.userWhiteSpace).toBe("nowrap");
    }
  });
}
