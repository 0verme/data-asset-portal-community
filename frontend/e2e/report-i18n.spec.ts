import { expect, test } from "@playwright/test";
import { observeLocaleSwitch } from "./fixtures/locale-switch";

const remote = process.env["VITE_API_MODE"] === "remote";

test("Mock: the report editor keeps the draft and translates active validation errors", async ({ page }) => {
  test.skip(remote, "Uses the Mock report catalog.");
  await page.addInitScript(() => localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin" })));
  const switchLocale = await observeLocaleSwitch(page, false);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/report-assets/new");
  await page.getByLabel("报表名称", { exact: true }).fill("业务报表 / Q4");
  await page.getByRole("button", { name: "创建报表" }).click();
  await expect(page.getByLabel("报表编码", { exact: true })).toHaveAttribute("aria-invalid", "true");
  await switchLocale("en-US", async () => {
    await expect(page.getByRole("button", { name: /Report code.*Enter a report code/ })).toBeVisible();
    await expect(page.getByLabel("Report name", { exact: true })).toHaveValue("业务报表 / Q4");
  });
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toHaveAccessibleName("Discard unsaved changes?");
  await expect(dialog).toContainText("Discard your unsaved changes and go back?");
  await expect(dialog.getByRole("button", { name: "Discard changes" })).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Continue editing" })).toBeFocused();
  await switchLocale("zh-CN", async () => {
    await expect(dialog).toHaveAccessibleName("放弃未保存修改？");
    await expect(dialog).toContainText("当前表单存在未保存内容，确认放弃并返回吗？");
    await expect(dialog.getByRole("button", { name: "放弃修改" })).toBeVisible();
    await expect(dialog.getByRole("button", { name: "继续编辑" })).toBeFocused();
  }, { modalOpen: true });
  await dialog.getByRole("button", { name: "继续编辑" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByLabel("报表名称", { exact: true })).toHaveValue("业务报表 / Q4");
});

test("Remote: option failures keep the raw diagnostic and the draft across locale changes", async ({ page }) => {
  test.skip(!remote, "Uses the Remote report contract.");
  const diagnostic = "REPORT_TYPE / 租户 42";
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/me") return route.fulfill({ json: { data: {
      role: "report_editor", user: "editor", permissions: ["report:write", "asset:read", "indicator:read"],
    } } });
    if (path === "/api/public-catalog/config") return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
    if (path.includes("/references/")) return route.fulfill({ json: { page: 1, pageSize: 20, total: 0, items: [] } });
    if (path === "/api/reports/options") return route.fulfill({ status: 503, json: { error: { message: diagnostic } } });
    if (path === "/api/reports") return route.fulfill({ json: {
      items: [], total: 0, page: 1, pageSize: 20, facets: { type: {}, status: {}, ownerDept: {} }, stats: { reportCount: 0 },
    } });
    return route.fulfill({ json: { items: [] } });
  });
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/report-assets/new");
  const alert = page.getByRole("alert").filter({ hasText: diagnostic });
  await expect(alert).toContainText("报表候选加载失败");
  await page.getByLabel("报表编码", { exact: true }).fill("RPT_KEEP");
  await page.waitForLoadState("networkidle");
  await switchLocale("en-US", async () => {
    await expect(alert).toContainText("Could not load report options.");
    await expect(alert.getByRole("button", { name: "Retry loading report options" })).toBeVisible();
    await expect(page.getByLabel("Report code", { exact: true })).toHaveValue("RPT_KEEP");
  });
});
