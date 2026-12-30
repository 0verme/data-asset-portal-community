import { MENU_ITEMS } from "../src/data/menus.ts";
import { expect, test } from "@playwright/test";

const logoHash = "a".repeat(64);
const faviconHash = "b".repeat(64);

function publicBranding(language: string) {
  const english = language === "en-US";
  return {
    data: {
      site: {
        title: english ? "DAP QA English" : "DAP QA 中文",
        display_name: english ? "QA Portal" : "测试门户",
        announcement: english ? "QA announcement" : "测试公告",
        logo_url: `/static/branding/${logoHash}.svg`,
        favicon_url: `/static/branding/${faviconHash}.svg`,
      },
      hero: {
        title: english ? "QA home title" : "测试首页标题",
        subtitle: english ? "QA subtitle" : "测试副标题",
        search_placeholder: english ? "Search QA catalog" : "搜索测试目录",
      },
      login: {
        hint: english ? "Contact your QA administrator." : "请联系测试管理员。",
        quick_demo_login_enabled: false,
      },
      version: english ? "qa-en-v1" : "qa-zh-v1",
    },
  };
}

async function installRemoteFixtures(page: import("@playwright/test").Page, failBranding = false, loggedIn = false) {
  await page.addInitScript(() => {
    localStorage.removeItem("dap-auth");
    localStorage.removeItem("dap_auth");
    localStorage.removeItem("dap-language");
    sessionStorage.removeItem("dap_auth");
  });
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    if (path.startsWith("/static/branding/")) {
      return route.fulfill({
        status: 200,
        contentType: "image/svg+xml",
        body: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#123456"/></svg>',
      });
    }
    if (!path.startsWith("/api/")) return route.continue();
    if (path === "/api/auth/me") {
      if (loggedIn) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ data: { user: "qa-admin", role: "admin", permissions: ["system:param:read", "system:param:write"] } }),
        });
      }
      return route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ message: "anonymous" }) });
    }
    if (path === "/api/public-catalog/config") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ profile: "internal", exportEnabled: false }) });
    }
    if (path === "/api/system/public-config") {
      if (failBranding) return route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ message: "unavailable" }) });
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(publicBranding(url.searchParams.get("lang") || "zh-CN")) });
    }
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [] }) });
  });
}

test("public branding updates the portal, login, favicon, and responsive announcement", async ({ page }) => {
  await installRemoteFixtures(page);
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/");

  await expect(page).toHaveTitle("DAP QA 中文");
  await expect(page.locator(".brand-name")).toContainText("测试门户");
  await expect(page.getByRole("heading", { name: "测试首页标题" })).toBeVisible();
  await expect(page.getByText("测试副标题")).toBeVisible();
  await expect(page.getByPlaceholder("搜索测试目录")).toBeVisible();
  await expect(page.getByRole("img", { name: "测试门户" }).first()).toHaveAttribute("src", `/static/branding/${logoHash}.svg`);
  await expect(page.locator('link[rel~="icon"]').first()).toHaveAttribute("href", `/static/branding/${faviconHash}.svg?v=qa-zh-v1`);
  const announcement = page.getByRole("status").filter({ hasText: "测试公告" });
  await expect(announcement).toBeVisible();
  await announcement.getByRole("button").click();
  await expect(announcement).toBeHidden();

  await page.getByRole("button", { name: "切换到英文" }).click();
  await expect(page).toHaveTitle("DAP QA English");
  await expect(page.getByRole("heading", { name: "QA home title" })).toBeVisible();
  await expect(page.getByPlaceholder("Search QA catalog")).toBeVisible();
  await expect(page.getByText("QA announcement")).toBeVisible();
  await expect(page.locator('link[rel~="icon"]').first()).toHaveAttribute("href", `/static/branding/${faviconHash}.svg?v=qa-en-v1`);

  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.locator(".login-desc")).toHaveText("Contact your QA administrator.");
  await expect(page.locator(".login-brand .lb-name")).toHaveText("QA Portal");

  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator(".login-x").click();
  const widths = await page.evaluate(() => ({ viewport: innerWidth, document: document.documentElement.scrollWidth }));
  expect(widths.document).toBeLessThanOrEqual(widths.viewport);
  await page.getByRole("button", { name: "Switch to dark theme" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});

test("public branding request failure preserves the default anonymous experience", async ({ page }) => {
  await installRemoteFixtures(page, true);
  await page.goto("/");
  await expect(page).toHaveTitle("数据资产门户");
  await expect(page.locator(".brand-name")).toContainText("数据资产门户");
  await expect(page.getByRole("heading", { name: "数据资产门户" })).toBeVisible();
  await expect(page.getByRole("contentinfo").getByRole("link")).toHaveCount(0);
  await expect(page.getByRole("textbox", { name: "搜索数据资产" })).toBeVisible();
  await expect(page.locator(".app-announcement")).toHaveCount(0);
  const logo = page.locator(".topbar-brand .brand-mark img");
  await expect(logo).toHaveAttribute("src", "/brand/logo-96.png");
  await expect.poll(() => logo.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0);
  await expect(page.locator('link[rel="icon"]')).toHaveAttribute("href", /^\/brand\/favicon\.ico\?v=/);


  await page.getByRole("button", { name: "切换到英文" }).click();
  await expect(page).toHaveTitle("Data Asset Portal");
  await expect(page.locator(".brand-name")).toContainText("Data Asset Portal");
  await expect(page.getByRole("heading", { name: "Data Asset Portal" })).toBeVisible();
});

test("public branding remains applied after an authenticated session loads", async ({ page }) => {
  await installRemoteFixtures(page, false, true);
  await page.goto("/");
  await expect(page).toHaveTitle("DAP QA 中文");
  await expect(page.locator(".brand-name")).toContainText("测试门户");
  await expect(page.locator(".uc-name")).toHaveText("qa-admin");
});

test("a saved hidden footer policy does not flash links on first load or language change", async ({ page }) => {
  await installRemoteFixtures(page);
  let finishChinese!: () => void;
  let finishEnglish!: () => void;
  const chinese = new Promise<void>((resolve) => { finishChinese = resolve; });
  const english = new Promise<void>((resolve) => { finishEnglish = resolve; });
  await page.route("**/api/system/public-config?*", async (route) => {
    const language = new URL(route.request().url()).searchParams.get("lang")!;
    await (language === "en-US" ? english : chinese);
    const branding = publicBranding(language);
    await route.fulfill({ json: { data: {
      ...branding.data,
      site: { ...branding.data.site, show_footer_external_links: false },
    } } });
  });
  const footer = page.getByRole("contentinfo");
  await page.goto("/");
  await expect(footer).toHaveText(/数据资产门户 v\d+\.\d+\.\d+/);
  await expect(footer.getByRole("link")).toHaveCount(0);
  finishChinese();
  await expect(footer).toHaveText(/测试门户 v\d+\.\d+\.\d+/);
  await page.getByRole("button", { name: "切换到英文" }).click();
  await expect(page.locator("html")).toHaveAttribute("lang", "en-US");
  await expect(footer.getByRole("link")).toHaveCount(0);
  finishEnglish();
  await expect(footer).toHaveText(/QA Portal v\d+\.\d+\.\d+/);
  await expect(footer.getByRole("link")).toHaveCount(0);

  for (const invalidResponse of [
    {
      fallback: true,
      data: { site: { show_footer_external_links: true, display_name: "Fallback brand" } },
    },
    { data: null },
    { data: { site: { show_footer_external_links: "false" } } },
  ]) {
    await page.route("**/api/system/public-config?*", (route) => route.fulfill({ json: invalidResponse }), { times: 1 });
    const fallbackProcessed = page.waitForEvent("console", {
      predicate: (message) => message.text().includes("Failed to refresh public site branding."),
    });
    await page.evaluate(() => window.dispatchEvent(new Event("dap:branding-config-changed")));
    await fallbackProcessed;
    await expect(footer).toHaveText(/QA Portal v\d+\.\d+\.\d+/);
    await expect(footer.getByRole("link")).toHaveCount(0);
  }
});

test("custom branding fits its column across login, language, menu and brand changes", async ({ page }) => {
  await installRemoteFixtures(page);
  let name = "见远资产门户";
  let menus = MENU_ITEMS.filter((menu) => !menu.adminOnly);
  await page.route("**/api/system/public-config?*", (route) => {
    const config = publicBranding(new URL(route.request().url()).searchParams.get("lang")!);
    config.data.site.display_name = name;
    return route.fulfill({ json: config });
  });
  await page.route("**/api/system/menus", (route) => route.fulfill({ json: { items: menus } }));
  const username = "qa_" + "long_account_".repeat(4);
  await page.route("**/api/auth/login", (route) => route.fulfill({
    json: { data: { user: username, role: "maintainer", permissions: [] } },
  }));

  await page.setViewportSize({ width: 1440, height: 1024 });
  await page.goto("/");
  const header = page.locator(".portal-home-topbar");
  const brand = header.locator(".brand");
  const tagline = brand.locator("small");
  const assertFits = async () => {
    await expect(brand).toHaveAttribute("title", name);
    // Neither the guest nor this signed-in fixture has the private governance grant.
    await expect(header.locator('[data-nav-measure-item="governanceTodos"]')).toHaveCount(0);
    await expect(header.locator("[data-nav-measure-item]")).toHaveCount(menus.filter((menu) => menu.code !== "governanceTodos").length);
    await expect.poll(() => header.evaluate((node) => {
      const rect = (selector: string) => node.querySelector(selector)!.getBoundingClientRect();
      const button = rect(".brand");
      const group = rect(".workspace-rail");
      const nav = rect(".mainnav");
      const tools = rect(".topbar-actions");
      const frame = node.getBoundingClientRect();
      return button.right <= group.right + 0.5
        && group.right < nav.left && nav.right < tools.left
        && tools.right <= frame.right + 0.5
        && group.right === frame.left
        && rect(".authbar").right <= group.right
        && rect(".authbar").left >= 0
        && document.documentElement.scrollWidth <= innerWidth;
    })).toBe(true);
  };

  await assertFits();
  await expect(tagline).toBeVisible();
  name = "见远而行数据资产门户软件";
  await page.evaluate(() => window.dispatchEvent(new Event("dap:branding-config-changed")));
  await assertFits();
  await expect(tagline).toBeHidden();
  await expect(brand).toHaveAccessibleName(name);
  const initial = await header.locator(".mainnav").first().innerText();
  await header.locator(".login-cta").click();
  await page.locator("[autocomplete=username]").fill(username);
  await page.locator("[autocomplete=current-password]").fill("test");
  await page.locator(".login-btn").click();
  await expect(header.locator(".uc-name")).toHaveText(username);
  await assertFits();

  await header.locator(".language-switcher").click();
  await expect(page.locator("html")).toHaveAttribute("lang", "en-US");
  name = "Enterprise Custom Data Asset Portal ".repeat(3).trim();
  await page.evaluate(() => window.dispatchEvent(new Event("dap:branding-config-changed")));
  await assertFits();
  await expect(tagline).toBeHidden();
  await expect.poll(() => brand.locator(".brand-name").evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true);

  menus = menus.slice(1).map((menu, index) => index === 0 ? { ...menu, name: "Custom warehouse navigation" } : menu);
  await page.evaluate(() => window.dispatchEvent(new Event("data-asset-portal:menus-changed")));
  await assertFits();

  name = "见远资产门户";
  menus = MENU_ITEMS.filter((menu) => !menu.adminOnly);
  await header.locator(".language-switcher").click();
  await header.locator(".logout-btn").click();
  await page.getByRole("alertdialog").getByRole("button", { name: "退出登录" }).click();
  await expect(header.locator(".login-cta")).toBeVisible();
  await assertFits();
  await expect(tagline).toBeVisible();
  await expect(header.locator(".mainnav").first()).toHaveText(initial, { useInnerText: true });
});
