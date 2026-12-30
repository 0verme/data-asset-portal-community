import { expect, test, type Page } from "@playwright/test";
import { MENU_ITEMS } from "../src/data/menus.ts";
import { defaultPublicBranding } from "./fixtures/public-branding";
import { setMockAuth } from "./fixtures/mock-auth";

const remote = process.env["VITE_API_MODE"] === "remote";
const user = "QA 示例";
const task = {
  id: "a1", title: "复核经营日报", version: 4, updatedAt: "2026-02-26 12:30:00",
  dueDate: "2026-03-01", assignee: user, description: "", note: "", priority: "high",
  status: "review", source: "manual", resolution: "", deleted: false, overdue: false,
  createdBy: user, updatedBy: user, createdAt: "2026-02-24 12:30:00", assets: [],
};

async function fixtures(page: Page, governance = true) {
  const state = { signedIn: true, rejectRead: false, rejectNextList: false, writes: 0, changes: 0 };
  const messages = [
    { id: "password", title: "Account update", kind: "password", version: 1, read: false, updatedAt: "2026-03-01 00:00:00" },
    ...Array.from({ length: 20 }, (_, i) => ({
      ...task, kind: "todo", read: i > 0, id: i ? "a1-" + i : task.id, title: i ? "完成检查 " + i : task.title,
    })),
  ];
  await page.route("**/api/**", async route => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (!path.startsWith("/api/")) return route.continue();
    const json = (body: unknown, status = 200) => route.fulfill({ json: body, status });
    if (path.startsWith("/api/account/notifications") || path === "/api/auth/change-password") {
      expect(request.headers()["x-dap-account"]).toBe(encodeURIComponent(user));
    }
    switch (path) {
      case "/api/auth/me": return state.signedIn
        ? json({ data: { user, role: "custom", name: user, permissions: governance ? ["governance_todo:read"] : [] } })
        : json({}, 401);
      case "/api/public-catalog/config": return json({ profile: "internal", exportEnabled: false });
      case "/api/system/public-config": return json(defaultPublicBranding);
      case "/api/system/menus": return json({ items: MENU_ITEMS });
      case "/api/ai/status": return json({ enabled: false });
      case "/api/account/library": return json({ recent: [], saved: [] });
      case "/api/account/notifications": {
        if (state.rejectNextList) {
          state.rejectNextList = false;
          return json({}, 503);
        }
        const p = Number(url.searchParams.get("page"));
        const size = Number(url.searchParams.get("pageSize"));
        const allowed = governance ? messages : messages.filter(message => message.kind !== "todo");
        const unread = allowed.filter(message => !message.read);
        const rows = url.searchParams.get("unreadOnly") === "true" ? unread : allowed;
        return json({
          page: p, pageSize: size, total: rows.length, unread: unread.length,
          items: rows.slice((p - 1) * size, p * size),
        });
      }
      case "/api/account/notifications/read": {
        state.writes++;
        expect(request.method()).toBe("POST");
        const body = request.postDataJSON();
        if (state.rejectRead) return json({}, 409);
        if (body.all) messages.forEach(message => { message.read = true; });
        else {
          const match = messages.find(message => message.id === body.id && message.version === body.version);
          expect(match).toBeDefined();
          match!.read = true;
        }
        return json({ unread: messages.filter(message => !message.read).length });
      }
      case "/api/governance-todos": return json({
        items: [task], page: 1, pageSize: 20, total: 1,
        counts: { all: 1, mine: 1, review: 1, completed: 0, overdue: 0, deleted: 0 },
      });
      case "/api/governance-todos/a1": return json({ data: task });
      case "/api/governance-todos/a1/history": return json({ items: [], page: 1, pageSize: 20, total: 0 });
      case "/api/auth/change-password": {
        state.changes++;
        const body = request.postDataJSON();
        expect(Object.keys(body).sort()).toEqual(["currentPassword", "newPassword"]);
        if (state.changes === 1) {
          return json({ error: { code: "CURRENT_PASSWORD_INCORRECT", message: "Do not echo this text." } }, 403);
        }
        state.signedIn = false;
        return json({ message: "ok" });
      }
      default: return json({ items: [] });
    }
  });
  return state;
}

async function account(page: Page, label: RegExp) {
  await page.locator(".authbar .user-chip").click();
  await page.getByRole("dialog").getByRole("button", { name: label }).click();
}

test.describe("Remote account panels", () => {
  test.skip(!remote, "Requires the HTTP adapter.");

  test("read state, retry, paging and the task destination use the current account", async ({ page }, info) => {
    const state = await fixtures(page);
    await page.goto("/");
    await account(page, /通知中心/);
    const inbox = page.getByRole("dialog", { name: "通知中心" });
    await expect(inbox.getByRole("article")).toHaveCount(20);
    await expect(inbox.getByText("登录密码已修改")).toBeVisible();
    await page.screenshot({ path: info.outputPath("inbox.png") });
    await inbox.getByRole("button", { name: "下一页" }).click();
    await expect(inbox.getByRole("article")).toHaveCount(1);
    await inbox.getByRole("button", { name: /^未读/ }).click();
    await expect(inbox.getByRole("article")).toHaveCount(2);
    await page.setViewportSize({ width: 360, height: 740 });
    await page.screenshot({ path: info.outputPath("inbox-phone.png") });
    expect(await inbox.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    state.rejectRead = true;
    const mark = inbox.getByRole("button", { name: /登录密码已修改.*标为已读/ });
    await mark.click();
    await expect(inbox.getByRole("alert")).toContainText("暂时无法更新");
    await expect(mark).toBeVisible();
    state.rejectRead = false;
    await mark.click();
    await expect(inbox.getByRole("article")).toHaveCount(1);
    await inbox.getByRole("button", { name: /^治理任务/ }).click();
    await expect(page).toHaveURL(/governance-todos/);
    await expect(page.getByRole("dialog")).toContainText(task.title);
    expect(state.writes).toBe(3);
  });

  test("English dark mode supports refresh, mark all and an empty unread list after re-entry", async ({ page }, info) => {
    const state = await fixtures(page);
    await page.emulateMedia({ colorScheme: "dark" });
    await page.goto("/?lang=en-US");
    await account(page, /Notifications/);
    const inbox = page.getByRole("dialog", { name: "Notifications" });
    await expect(inbox.getByRole("article")).toHaveCount(20);
    await page.setViewportSize({ width: 320, height: 678 });
    await page.screenshot({ path: info.outputPath("inbox-en.png") });
    expect(await inbox.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    expect(await inbox.locator(".dap-ui-dialog-title").evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    state.rejectNextList = true;
    await inbox.getByRole("button", { name: "Refresh" }).click();
    await expect(inbox.getByRole("alert")).toBeVisible();
    await inbox.getByRole("alert").getByRole("button").click();
    await inbox.getByRole("button", { name: "Mark all as read" }).click();
    await expect(inbox.getByRole("button", { name: "Unread 0" })).toBeVisible();
    await expect(inbox.getByRole("button", { name: "Mark all as read" })).toBeDisabled();
    await page.keyboard.press("Escape");
    await expect(inbox).toHaveCount(0);
    await page.reload();
    await account(page, /Notifications/);
    await inbox.getByRole("button", { name: /^Unread/ }).click();
    await expect(inbox.getByText("No unread notifications")).toBeVisible();
    expect(state.writes).toBe(1);
  });

  test("an account without governance access receives its security alert without task actions", async ({ page }) => {
    await fixtures(page, false);
    await page.setViewportSize({ width: 360, height: 740 });
    await page.goto("/?lang=en-US");
    await account(page, /Notifications/);
    const inbox = page.getByRole("dialog", { name: "Notifications" });
    await expect(inbox.getByRole("article")).toHaveCount(1);
    await expect(inbox.getByRole("button", { name: /Assigned to me/ })).toHaveCount(0);
    await expect(inbox.getByText("Sign-in password changed")).toBeVisible();
    await expect(inbox.locator(".account-message-open")).toHaveCount(0);
  });

  test("password validation is local and server errors do not echo credentials before sign-out", async ({ page }, info) => {
    const state = await fixtures(page);
    await page.goto("/");
    await account(page, /修改密码/);
    const dialog = page.getByRole("dialog", { name: "修改密码" });
    const current = dialog.getByLabel("当前密码", { exact: true });
    const next = dialog.getByLabel("新密码", { exact: true });
    const repeat = dialog.getByLabel("确认新密码", { exact: true });
    const submit = dialog.getByRole("button", { name: "确认修改并退出" });
    await expect(current).toBeFocused();
    await page.setViewportSize({ width: 320, height: 720 });
    await page.screenshot({ path: info.outputPath("password-phone.png") });
    expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    const first = crypto.randomUUID();
    const second = crypto.randomUUID();
    await current.fill(first);
    await next.fill("x");
    await submit.click();
    await expect(next).toBeFocused();
    await next.fill(first);
    await submit.click();
    await expect(dialog.getByRole("alert")).toContainText("不能与当前密码相同");
    await next.fill(second);
    await submit.click();
    await expect(repeat).toBeFocused();
    expect(state.changes).toBe(0);
    await repeat.fill(second);
    await submit.click();
    await expect(dialog.getByRole("alert")).toContainText("当前密码不正确");
    await expect(dialog).not.toContainText("Do not echo");
    await expect(current).toHaveValue("");
    await current.fill(first);
    await repeat.press("Enter");
    await expect(page.locator(".login-cta")).toBeVisible();
    await expect(dialog).toHaveCount(0);
    expect(state.changes).toBe(2);
  });
});

test("Mock account notifications keep read versions after reload and never collect a password", async ({ page }) => {
  test.skip(remote, "Mock only.");
  await setMockAuth(page, "admin");
  await page.setViewportSize({ width: 320, height: 760 });
  await page.goto("/");
  await page.locator(".authbar .user-chip").click();
  const profile = page.getByRole("dialog", { name: "账号与权限" });
  await expect(profile.locator(".library-person code")).toHaveText("系统管理员");
  await expect(profile.locator(".library-mobile-logout")).toBeInViewport();
  await profile.getByRole("button", { name: /通知中心/ }).click();
  const inbox = page.getByRole("dialog", { name: "通知中心" });
  await inbox.getByRole("button", { name: "全部已读" }).click();
  await expect(inbox.locator(".account-message[data-unread=true]")).toHaveCount(0);
  await page.reload();
  await account(page, /通知中心/);
  await inbox.getByRole("button", { name: /^未读/ }).click();
  await expect(inbox.getByText("暂无未读通知")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.goto("/");
  await account(page, /修改密码/);
  const password = page.getByRole("dialog", { name: "修改密码" });
  await expect(password).toContainText("模拟环境");
  await expect(password.locator("input")).toHaveCount(0);
});
