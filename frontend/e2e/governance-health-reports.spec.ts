import { expect, test } from "@playwright/test";

// Opt in only for the isolated portal seeded by the real MCP acceptance run.
// Never capture a trace or automatic screenshot containing login data.
test.use({ trace: "off", screenshot: "off" });

test("Remote: review a submitted report, edit the linked issue and revisit both histories", async ({ page, baseURL }, info) => {
  const username = process.env["DAP_REPORT_USER"];
  const password = process.env["DAP_REPORT_PASSWORD"];
  test.skip(!username && !password, "Requires a synthetic portal and DAP_REPORT_USER / DAP_REPORT_PASSWORD");
  test.setTimeout(120_000);
  if (!username || !password || process.env["VITE_API_MODE"] !== "remote"
    || ![baseURL, process.env["VITE_BACKEND_URL"]].every(value => value && new URL(value).hostname === "127.0.0.1")
    || (process.env["VITE_API_BASE_URL"] || "/api") !== "/api") {
    throw new Error("Expected a local remote-mode portal, its loopback proxy and an isolated account");
  }
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.name));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?lang=zh-CN");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  const login = page.getByRole("dialog");
  await expect(login.getByPlaceholder("请输入管理员账号")).toBeFocused();
  await login.getByPlaceholder("请输入管理员账号").fill(username);
  await login.getByPlaceholder("请输入密码").fill(password);
  const response = page.waitForResponse(r => r.url().endsWith("/api/auth/login"));
  const menus = page.waitForResponse(r => new URL(r.url()).pathname === "/api/system/menus");
  await login.getByRole("button", { name: "登录", exact: true }).click();
  expect((await response).status()).toBe(200);
  await expect(login).toHaveCount(0);
  await (await menus).finished();

  for (const [locale, width, theme] of [
    ["zh-CN", 1440, "light"], ["en-US", 390, "dark"], ["en-US", 1440, "dark"], ["zh-CN", 390, "light"],
  ] as const) {
    const zh = locale === "zh-CN";
    await page.setViewportSize({ width, height: width < 768 ? 844 : 900 });
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    await page.goto("/governance-todos?lang=" + locale);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    const dialog = page.getByRole("dialog");
    async function capture(name: string) {
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      expect(await dialog.locator(".todo-detail").evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
      await page.screenshot({ path: info.outputPath([locale, width, theme, name].join("-") + ".png"), animations: "disabled" });
    }
    await page.getByRole("button", { name: zh ? "体检报告" : "Health reports", exact: true }).click();
    await dialog.getByRole("searchbox").fill("Warehouse review");
    const report = dialog.getByRole("button", { name: /Warehouse review/ }).first();
    await expect(report).toBeVisible();
    await capture("reports");
    await report.click();
    await expect(dialog.locator(".report-unchecked").first()).toContainText(zh ? "未检查" : "Not checked");
    const issue = dialog.locator(".report-finding").filter({ hasText: "MISSING_OWNER" }).first();
    await expect(issue).toContainText("owner_name");
    await capture("scope");
    await issue.scrollIntoViewIfNeeded();
    await capture("evidence");
    await issue.getByRole("button", { name: zh ? "查看待办" : "View to-do" }).click();
    await expect(dialog.locator(".todo-detail h2")).toContainText("MISSING_OWNER");
    if (zh && width > 768) {
      await dialog.getByRole("button", { name: "编辑", exact: true }).click();
      await expect(dialog.locator(".todo-picker .todo-asset")).toBeVisible();
      await expect(dialog.locator(".todo-picker button")).toHaveCount(0);
      const priority = dialog.getByRole("combobox", { name: "优先级" });
      const target = (await priority.innerText()).includes("紧急") ? "高" : "紧急";
      await priority.click();
      await page.getByRole("option", { name: target, exact: true }).click();
      await dialog.getByRole("textbox", { name: "处理备注" }).fill("Owner verification in progress");
      await dialog.getByRole("textbox", { name: "整改说明" }).fill("Pending warehouse team confirmation");
      await dialog.getByRole("button", { name: "保存", exact: true }).click();
      await expect(dialog.locator(".todo-facts")).toContainText(target);
      await expect(dialog.locator(".todo-history li").first()).toContainText("优先级");
    }
    await expect(dialog.locator(".todo-detail")).toContainText("Owner verification in progress");
    await expect(dialog.locator(".todo-detail")).toContainText("Pending warehouse team confirmation");
    await capture("todo");
    await dialog.getByRole("button", { name: zh ? "同一问题的报告" : "Reports for this issue" }).click();
    await expect(dialog.locator(".health-report-list li").nth(1)).toBeVisible();
    await capture("history");
    await report.click();
    await issue.getByRole("button", { name: zh ? "资产体检历史" : "Asset health history" }).click();
    await expect(dialog.locator(".health-report-list li").nth(1)).toBeVisible();
    await report.click();
    const asset = issue.locator("button.todo-asset");
    const tableName = await asset.locator("span:not(.todo-id)").innerText();
    await asset.click();
    await expect(page).toHaveURL(/\/data-warehouse\/.+\?assetId=\d+/);
    await expect(page.locator(".asset-detail-page h1")).toHaveText(tableName);
  }
  expect(errors).toEqual([]);
});
