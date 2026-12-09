import { expect, type Page } from "@playwright/test";

// Branding is fetched per locale. Every other API call belongs in the
// pre-switch snapshot, including writes and requests for sidebar options.
export async function observeLocaleSwitch(page: Page, remote: boolean) {
  const businessRequests: string[] = [];
  page.on("request", request => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/") &&
        !(remote && request.method() === "GET" && url.pathname === "/api/system/public-config" &&
          ["en-US", "zh-CN"].includes(url.searchParams.get("lang") ?? ""))) {
      businessRequests.push(`${request.method()} ${url.pathname}${url.search}`);
    }
  });
  if (remote) {
    await page.route(url => url.pathname === "/api/system/public-config", route => {
      const locale = new URL(route.request().url()).searchParams.get("lang");
      return route.fulfill({ json: { data: { site: { display_name: `Portal ${locale}` } } } });
    });
  }
  return async (locale: "en-US" | "zh-CN", verify: () => Promise<void>, { modalOpen = false } = {}) => {
    const before = remote ? [...businessRequests] : [];
    const url = page.url();
    if (modalOpen) {
      // Modal focus trapping makes the header switcher unreachable.
      await page.evaluate(async language => {
        const modulePath = "/src/i18n/index.ts";
        const { changeLanguage } = await import(modulePath);
        await changeLanguage(language);
      }, locale);
    } else {
      await page.locator(`button[data-locale-target="${locale}"]:visible`).click();
    }
    await expect(page.locator("html")).toHaveAttribute("lang", locale);
    if (remote) await expect(page.locator(".brand-name")).toContainText(`Portal ${locale}`);
    await verify();
    await expect(page).toHaveURL(url);
    expect(businessRequests).toEqual(before);
  };
}
