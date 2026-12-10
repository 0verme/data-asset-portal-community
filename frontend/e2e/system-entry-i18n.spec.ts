import { expect, test } from "@playwright/test";
import { observeLocaleSwitch } from "./fixtures/locale-switch";

const remote = process.env["VITE_API_MODE"] === "remote";

test("Mock: system management entry keeps its sign-in gate on language switch", async ({ page }) => {
  test.skip(remote, "Exercises the guest entry in Mock mode.");
  const switchLocale = await observeLocaleSwitch(page, false);
  await page.goto("/system-management/users");
  const gate = page.getByRole("status").filter({ has: page.getByRole("heading") });
  await expect(gate.getByRole("heading")).toHaveText("登录后访问系统管理");
  await switchLocale("en-US", async () => {
    await expect(gate.getByRole("heading")).toHaveText("Sign in to access system management");
    await expect(gate.getByRole("button", { name: "Sign in", exact: true })).toBeVisible();
    await expect(page.locator(".main table")).toHaveCount(0);
  });
});

test("Remote: system management entry translates loading and retry without changing diagnostics or requests", async ({ page }) => {
  test.skip(!remote, "Exercises a synthetic HTTP failure.");
  await page.addInitScript(() => {
    localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "entry-tester", name: "Entry Tester" }));
  });
  let releaseUsers!: () => void;
  const pendingUsers = new Promise<void>(resolve => { releaseUsers = resolve; });
  const diagnostic = "FIXTURE: 系统目录暂不可用 (SYS_42)";
  let transportError = false;
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    switch (new URL(route.request().url()).pathname) {
      case "/api/auth/me":
        return route.fulfill({ json: { data: { role: "admin", user: "entry-tester", name: "Entry Tester",
          permissions: ["system:user:read"] } } });
      case "/api/public-catalog/config":
        return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
      case "/api/system/users/page":
        await pendingUsers;
        if (transportError) return route.fulfill({ contentType: "text/html", body: "<html></html>" });
        return route.fulfill({ status: 503, json: { error: { code: "FIXTURE", message: diagnostic } } });
      default:
        return route.fulfill({ json: { items: [] } });
    }
  });
  const switchLocale = await observeLocaleSwitch(page, true);
  const usersRequest = page.waitForRequest(url => new URL(url.url()).pathname === "/api/system/users/page");
  try {
    await page.goto("/system-management/users");
    await usersRequest;
    const loading = page.locator(".main [role=status]").filter({ has: page.getByRole("heading") });
    await expect(loading).toContainText("加载系统管理模块");
    await switchLocale("en-US", async () => {
      await expect(loading).toContainText("Loading system management");
    });
  } finally {
    releaseUsers();
  }
  const failure = page.locator(".main [role=alert]").filter({ hasText: diagnostic });
  await expect(failure.getByRole("heading")).toHaveText("Could not load system management");
  await expect(failure.getByRole("button", { name: "Reload", exact: true })).toBeVisible();
  await switchLocale("zh-CN", async () => {
    await expect(failure.getByRole("heading")).toHaveText("系统管理加载失败");
    await expect(failure.getByRole("button", { name: "重新加载", exact: true })).toBeVisible();
  });

  transportError = true;
  await failure.getByRole("button", { name: "重新加载", exact: true }).click();
  const alert = page.locator(".main [role=alert]");
  await expect(alert).toContainText("接口返回的是 HTML 页面而不是 JSON");
  await switchLocale("en-US", async () => {
    await expect(alert).toContainText("The API returned HTML instead of JSON");
  });
});
