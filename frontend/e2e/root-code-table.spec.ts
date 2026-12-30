import { expect, test } from "@playwright/test";
import { setMockAuth } from "./fixtures/mock-auth";

test("guest root and code-table lists stay read-only", async ({ page }) => {
  await setMockAuth(page, "guest");
  await page.setViewportSize({ width: 1440, height: 900 });

  await page.goto("/root-management");
  await expect(page.locator(".root-page .page-title")).toContainText("词根库", { timeout: 20_000 });
  await expect(page.getByText("当前没有词根数据")).toBeVisible();
  await expect(page.getByRole("button", { name: "批量导入" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "新增词根" })).toHaveCount(0);

  await page.goto("/code-table-maintenance");
  await expect(page.locator(".code-table-page .page-title")).toContainText("手工码表管理", { timeout: 20_000 });
  await expect(page.locator(".code-table-page table.dt tbody tr").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "新增码值表" })).toHaveCount(0);
});

test("admin root editor and import preview consume adapter controls", async ({ page }) => {
  await setMockAuth(page, "admin");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/root-management");
  await expect(page.locator(".root-page .page-title")).toContainText("词根库", { timeout: 20_000 });

  const newRoot = page.locator(".root-page .page-head").getByRole("button", { name: "新增词根" });
  await newRoot.click();
  const abbrInput = page.getByLabel("词根缩写");
  await expect(abbrInput).toHaveClass(/dap-ui-input/);
  await expect(abbrInput).toHaveClass(/inp/);
  const catSelect = page.getByRole("combobox", { name: "分类" });
  await expect(catSelect).toHaveClass(/sel/);
  const descArea = page.getByLabel("用途说明");
  await expect(descArea).toHaveClass(/dap-ui-textarea/);
  await expect(page.getByLabel("示例字段名")).toHaveClass(/dap-ui-textarea/);
  await page.getByRole("button", { name: "取消", exact: true }).click();
  await expect(page.locator(".root-page .page-title")).toContainText("词根库");

  await page.getByRole("main").getByRole("button", { name: "批量导入" }).click();
  const paste = page.getByLabel("批量导入内容");
  await expect(paste).toHaveClass(/dap-ui-textarea/);
  await expect(paste).toHaveClass(/paste-ta/);
  await paste.fill("abbr,en,cn,cat,desc,example\nabc,confirmed term,示例含义,业务对象,synthetic fixture,abc_id");
  await expect(page.locator(".imp-summary").first()).toBeVisible();
  await page.getByRole("button", { name: "清空" }).click();
  await expect(page.locator(".imp-summary")).toHaveCount(0);
  await page.getByRole("button", { name: "返回", exact: true }).click();
  await expect(page.locator(".root-page .page-title")).toContainText("词根库");
});

test("admin code-table status filter and form use their intended controls", async ({ page }, testInfo) => {
  await setMockAuth(page, "admin");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/code-table-maintenance");
  await expect(page.locator(".code-table-page .page-title")).toContainText("手工码表管理", { timeout: 20_000 });
  await page.screenshot({ path: testInfo.outputPath("code-table-status-desktop-1440-light.png"), fullPage: true });

  const sidebar = page.locator(".sidebar");
  const allStatus = sidebar.getByRole("button", { name: /全部状态/ });
  const enabled = sidebar.getByRole("button", { name: /启用/ });
  await expect(allStatus).toHaveAttribute("aria-pressed", "true");
  await expect(allStatus).toContainText("11");
  await expect(enabled).toContainText("10");
  await expect(sidebar.getByRole("button", { name: /禁用/ })).toContainText("1");
  await expect(page.getByRole("combobox", { name: "状态筛选" })).toHaveCount(0);
  await expect(page.locator(".code-table-status-filter")).toHaveCount(0);

  const statusMutations: string[] = [];
  page.on("request", (request) => {
    if (
      ["POST", "PUT", "PATCH", "DELETE"].includes(request.method()) &&
      request.url().includes("/manual-code-tables")
    ) {
      statusMutations.push(`${request.method()} ${request.url()}`);
    }
  });
  await enabled.click();
  await expect(enabled).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".code-table-page table.dt tbody tr")).toHaveCount(10);
  await expect(page.getByRole("button", { name: "清除状态筛选：启用" })).toBeVisible();
  await expect(page.locator(".code-table-page .status-action-disable").first()).toBeVisible();
  expect(new URL(page.url()).searchParams.has("status")).toBe(false);
  expect(statusMutations).toEqual([]);
  await page.getByRole("button", { name: "清除状态筛选：启用" }).click();
  await expect(page.locator(".code-table-page table.dt tbody tr")).toHaveCount(11);

  await page.getByRole("main").getByRole("button", { name: "新增码值表" }).click();
  const codeInput = page.getByLabel("表编码");
  await expect(codeInput).toHaveClass(/dap-ui-input/);
  const styleSelect = page.getByRole("combobox", { name: "表样式" });
  await expect(styleSelect).toHaveClass(/inp/);
  await expect(styleSelect).toHaveText("请选择表样式");
  const remark = page.getByLabel("说明");
  await expect(remark).toHaveClass(/dap-ui-textarea/);
  await expect(remark).toHaveClass(/ta/);
  await page.getByRole("button", { name: "取消", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "状态筛选" })).toHaveCount(0);
});

test("code-table facet counts combine search, style, and status and clear independently", async ({ page }) => {
  await setMockAuth(page, "admin");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/code-table-maintenance");
  await expect(page.locator(".code-table-page .page-title")).toContainText("手工码表管理", { timeout: 20_000 });

  const sidebar = page.locator(".sidebar");
  const allStatus = sidebar.getByRole("button", { name: /全部状态/ });
  const dimension = sidebar.getByRole("button", { name: /维度字典/ });
  const disabled = sidebar.getByRole("button", { name: /禁用/ });
  await dimension.click();
  await expect(dimension).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".code-table-page table.dt tbody tr")).toHaveCount(2);
  await expect(allStatus).toContainText("2");
  await expect(sidebar.getByRole("button", { name: /启用/ })).toContainText("2");
  await expect(disabled).toContainText("0");

  await disabled.click();
  await expect(page.getByText("暂无匹配的手工码值表")).toBeVisible();
  await expect(page.getByRole("button", { name: "清除状态筛选：禁用" })).toBeVisible();
  await expect(page.getByRole("button", { name: "清除样式筛选：维度字典" })).toBeVisible();
  await page.getByRole("button", { name: "清除状态筛选：禁用" }).click();
  await expect(page.locator(".code-table-page table.dt tbody tr")).toHaveCount(2);
  await expect(dimension).toHaveAttribute("aria-pressed", "true");
  await expect(allStatus).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "清除样式筛选：维度字典" }).click();
  await expect(page.locator(".code-table-page table.dt tbody tr")).toHaveCount(11);

  await page.goto("/code-table-maintenance?q=DELIVERY");
  await expect(page.locator(".code-table-page table.dt tbody tr")).toHaveCount(1);
  await expect(allStatus).toContainText("1");
  await expect(sidebar.getByRole("button", { name: /启用/ })).toContainText("0");
  await expect(disabled).toContainText("1");
  await disabled.click();
  await expect(page.locator(".code-table-page table.dt tbody tr")).toHaveCount(1);
  const mappingStyle = sidebar.getByRole("button", { name: /业务映射/ });
  await expect(mappingStyle).toContainText("1");
  expect(new URL(page.url()).searchParams.get("q")).toBe("DELIVERY");
  expect(new URL(page.url()).searchParams.has("status")).toBe(false);

  await mappingStyle.click();
  await expect(mappingStyle).toHaveAttribute("aria-pressed", "true");
  await allStatus.click();
  await expect(page.locator(".code-table-page table.dt tbody tr")).toHaveCount(1);
  await expect(mappingStyle).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("button", { name: "清除状态筛选：禁用" })).toHaveCount(0);
});

test("form error presenter blocks invalid root saves, focuses, and clears corrections", async ({ page }) => {
  await setMockAuth(page, "admin");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/root-management");
  await expect(page.locator(".root-page .page-title")).toContainText("词根库", { timeout: 20_000 });

  const newRoot = page.locator(".root-page .page-head").getByRole("button", { name: "新增词根" });
  await newRoot.click();
  const abbrInput = page.getByLabel("词根缩写");
  const chineseNameInput = page.getByLabel("中文名");
  const summary = page.locator(".dap-ui-form-error-summary");

  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(summary).toContainText("词根缩写不能为空");
  await expect(summary).toContainText("中文名不能为空");
  await expect(abbrInput).toHaveAttribute("aria-invalid", "true");
  await expect(abbrInput).toBeFocused();
  expect(await abbrInput.getAttribute("aria-describedby")).toBeTruthy();
  await expect(page.getByRole("button", { name: "保存", exact: true })).toBeVisible();

  await abbrInput.fill("newroot");
  await chineseNameInput.fill("临时词根");
  await expect(summary).toHaveCount(0);
  await expect(abbrInput).not.toHaveAttribute("aria-invalid", "true");
  await expect(chineseNameInput).toHaveValue("临时词根");
  await page.getByRole("button", { name: "保存", exact: true }).click();

  await expect(page.locator(".root-page .page-title")).toContainText("词根库");
  await expect(page.locator(".root-page table.dt tbody tr").filter({ hasText: "newroot" })).toContainText("临时词根");
});

test("mobile status drawer leaves a keyboard-accessible summary and clear action", async ({ page }, testInfo) => {
  await setMockAuth(page, "admin");

  for (const [width, theme] of [[768, "light"], [390, "dark"]] as const) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/code-table-maintenance");
    await page.evaluate((themeMode) => {
      localStorage.setItem("dap-appearance:v1:%2F", JSON.stringify({
        version: 1, themeMode, accent: { kind: "preset", preset: "green" },
        effects: "subtle", density: "comfortable",
      }));
    }, theme);
    await page.reload();
    await expect(page.locator(".code-table-page .page-title")).toContainText("手工码表管理", { timeout: 20_000 });
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);

    const sidebar = page.locator(".sidebar");
    await page.locator(".hamburger").click();
    await expect(sidebar).toHaveClass(/open/);
    const disabled = sidebar.getByRole("button", { name: /禁用/ });
    await disabled.focus();
    await expect(disabled).toBeFocused();
    await disabled.press("Enter");

    await expect(sidebar).not.toHaveClass(/open/);
    await expect(page.getByRole("button", { name: "清除状态筛选：禁用" })).toBeVisible();
    await expect(page.getByRole("combobox", { name: "状态筛选" })).toHaveCount(0);
    await expect(page.locator(".code-table-page table.dt tbody tr")).toHaveCount(1);
    const layout = await page.evaluate(() => ({
      viewportWidth: window.innerWidth,
      documentWidth: document.documentElement.scrollWidth,
      hasStatusSummary: Boolean(document.querySelector(".code-table-active-filters")),
    }));
    expect(layout.documentWidth).toBeLessThanOrEqual(layout.viewportWidth);
    expect(layout.hasStatusSummary).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`code-table-status-${width}-${theme}.png`), fullPage: true });

    const clearStatus = page.getByRole("button", { name: "清除状态筛选：禁用" });
    await clearStatus.focus();
    await expect(clearStatus).toBeFocused();
    await clearStatus.press("Enter");
    await expect(page.locator(".code-table-page table.dt tbody tr")).toHaveCount(11);
    expect(new URL(page.url()).searchParams.has("status")).toBe(false);
  }
});

test("standards filters separate proposed and applied mapping changes", async ({ page }, testInfo) => {
  await setMockAuth(page, "admin");
  await page.setViewportSize({ width: 1680, height: 960 });
  await page.goto("/field-mapping");
  const source = page.getByLabel("源系统表名", { exact: true });
  const field = page.getByLabel("源字段名", { exact: true });
  await expect(page.locator(".fm-table tbody tr").first()).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("field-mapping-wide.png") });
  await source.fill("MEMBER_PROFILE");
  await source.press("Enter");
  await field.fill("NEW");
  await page.locator(".fm-toggle").click();
  await page.getByRole("button", { name: "移除条件：源系统表名" }).click();
  await page.locator(".fm-toggle").click();
  await expect(source).toHaveValue("");
  await expect(field).toHaveValue("NEW");
  await page.getByRole("button", { name: "撤销修改" }).click();
  await expect(field).toHaveValue("");
});

test("standards filters reset manual entry search and retain the list scope", async ({ page }) => {
  await setMockAuth(page, "admin");
  await page.goto("/code-table-maintenance?q=DELIVERY");
  await page.locator(".std-table-name").first().click();
  const search = page.locator(".code-table-list input").first();
  await search.fill("absent");
  await page.getByRole("button", { name: "清除码值筛选" }).click();
  await expect(search).toHaveValue("");
  await page.getByRole("button", { name: "返回码值表列表" }).click();
  await expect(page.locator(".std-table-name")).toHaveCount(1);
});
