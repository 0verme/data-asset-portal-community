import { expect, test } from "@playwright/test";
import { observeLocaleSwitch } from "./fixtures/locale-switch";

const remote = process.env["VITE_API_MODE"] === "remote";

test("Mock: upstream validation, schedule draft and delete confirmation follow the language", async ({ page }) => {
  test.skip(remote, "Uses the Mock upstream catalog.");
  await page.addInitScript(() => localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin" })));
  const switchLocale = await observeLocaleSwitch(page, false);
  await page.goto("/upstream/up_member/edit");
  await page.getByLabel("系统名称", { exact: true }).fill("");
  await page.getByRole("button", { name: "新增时间点" }).click();
  const times = page.locator('input[type="time"]');
  await times.last().fill("00:09");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByLabel("系统名称", { exact: true })).toHaveAccessibleDescription("系统名称不能为空");
  await switchLocale("en-US", async () => {
    await expect(page.getByLabel("System name", { exact: true })).toHaveAccessibleDescription("System name is required");
    await expect(times.last()).toHaveValue("00:09");
  });
  await page.getByRole("button", { name: "Delete upstream system" }).click();
  const dialog = page.getByRole("alertdialog");
  await dialog.getByLabel("Enter the system ID to confirm").fill("up_mem");
  await switchLocale("zh-CN", async () => {
    await expect(dialog.getByLabel("请输入系统标识二次确认")).toHaveValue("up_mem");
    await expect(dialog).toContainText("删除前必须校验");
  }, { modalOpen: true });
});

test("Remote: upstream edit keeps configured values and submits identical schedules across languages", async ({ page }) => {
  test.skip(!remote, "Uses the Remote upstream HTTP contract.");
  const system = {
    upstreamSystemId: 42, id: "up_0042", abbr: "DB42", name: "来源系统", owner: "数据组", dept: "OPS_004",
    dbType: "DRIVER_01", host: "db.demo.invalid", db: "0042", schema: "SC_001", status: "enabled",
    desc: "原始说明", unloadTimes: ["02:05", "23:59"],
  };
  const diagnostic = "此连接暂时不可用";
  const privateDiagnostic = "private upstream diagnostic";
  const writes: unknown[] = [];
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/me") return route.fulfill({ json: { data: {
      user: "editor", role: "admin", permissions: ["upstream:write", "asset:read", "indicator:read"],
    } } });
    if (path === "/api/public-catalog/config") return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
    if (path === "/api/upstreams/options") return route.fulfill({ json: { categories: {
      UPSTREAM_DB_TYPE: [{ code: "DB01", name: "租户数据库", value: system.dbType }],
      UPSTREAM_DEPT: [{ code: "D004", name: "运营部门", value: system.dept }],
    }, missingCategories: [] } });
    if (path === "/api/upstreams/systems") return route.fulfill({ json: {
      items: [system], total: 1, page: 1, pageSize: 20, stats: { systemCount: 1 },
      facets: { status: { enabled: 1 }, dbType: { DRIVER_01: 1 }, dept: { OPS_004: 1 } },
      options: { dbTypes: [system.dbType], depts: [system.dept] },
    } });
    if (path === "/api/upstreams/systems/up_0042" && route.request().method() === "GET") return route.fulfill({ json: system });
    if (path === "/api/upstreams/systems/up_0042/admin-detail") return route.fulfill({ json: system });
    if (path === "/api/upstreams/systems/up_0042" && route.request().method() === "PUT") {
      writes.push(route.request().postDataJSON());
      return route.fulfill({ status: 422, json: { error: { code: "UPSTREAM_VALIDATION_FAILED",
        message: privateDiagnostic, details: [
          { field: "host", message: diagnostic },
          { field: "dbType", message: "dbType is not allowed: DRIVER_01" },
          { field: "owner", message: "owner is required" },
          { field: "privateField", message: privateDiagnostic },
        ] } } });
    }
    return route.fulfill({ json: { items: [] } });
  });
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.goto("/upstream?view=list");
  const row = page.getByRole("row", { name: "查看来源系统详情" });
  await expect(row).toBeVisible();
  await page.waitForLoadState("networkidle");
  await switchLocale("en-US", async () => {
    await expect(page.getByRole("heading", { name: "Upstream ingestion systems" })).toBeVisible();
    await expect(page.getByRole("combobox", { name: "Sort upstream systems" })).toHaveText("Abbreviation, ascending");
    await expect(page.getByRole("row", { name: "View details for 来源系统" })).toContainText(system.dbType);
  });
  await page.getByRole("row", { name: "View details for 来源系统" }).click();
  await expect(page.getByRole("list", { name: "Unload schedule timeline" })).toContainText("02:05");
  await page.waitForLoadState("networkidle");
  await switchLocale("zh-CN", async () => {
    await expect(page.getByRole("list", { name: "卸数计划时间轴" })).toContainText("23:59");
    await expect(page.getByRole("heading", { name: "数据库连接" })).toBeVisible();
  });
  await page.getByRole("button", { name: "编辑", exact: true }).click();
  await page.getByLabel("系统名称", { exact: true }).fill("系统 0042");
  await page.getByLabel("卸数时间点 1", { exact: true }).fill("00:07");
  await page.waitForLoadState("networkidle");
  await switchLocale("en-US", async () => {
    await expect(page.getByLabel("System name", { exact: true })).toHaveValue("系统 0042");
    await expect(page.getByLabel("Unload time 1", { exact: true })).toHaveValue("00:07");
    await page.getByRole("combobox", { name: "Database type" }).click();
    await expect(page.getByRole("option", { name: "租户数据库", exact: true })).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("Escape");
    await page.getByRole("combobox", { name: "Business department" }).click();
    await expect(page.getByRole("option", { name: "运营部门", exact: true })).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("Escape");
  });
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByLabel("JDBC address")).toHaveAccessibleDescription(diagnostic);
  const databaseTypeError = page.locator('[data-form-field="dbType"] .upstream-field-error');
  await expect(databaseTypeError).toContainText(/choose another value/i);
  await expect(page.getByText("Could not save. Check your entries.", { exact: true })).toBeVisible();
  await expect(page.getByText("Owner is required", { exact: true })).toBeVisible();
  await expect(page.locator("body")).not.toContainText(privateDiagnostic);
  await switchLocale("zh-CN", async () => {
    await expect(page.getByLabel("JDBC 地址")).toHaveAccessibleDescription(diagnostic);
    await expect(databaseTypeError).toContainText("重新选择");
    const banner = page.getByRole("alert").filter({ hasText: "保存失败，请检查填写内容。" });
    await expect(banner).toContainText("还有 4 项需要修改");
    await expect(banner).toContainText("负责人不能为空");
    await expect(page.locator("body")).not.toContainText(privateDiagnostic);
    await expect(page.getByLabel("卸数时间点 2", { exact: true })).toHaveValue("23:59");
  });
  await page.getByRole("button", { name: "保存", exact: true }).click();
  const expected = { ...system, name: "系统 0042", unloadInterval: null, unloadTimes: ["00:07", "23:59"] };
  await expect.poll(() => writes).toEqual([expected, expected]);
});

test("Remote: upstream option item errors keep their category across a language switch", async ({ page }) => {
  test.skip(!remote, "Uses the Remote upstream options endpoint.");
  await page.route(url => url.pathname.startsWith("/api/"), route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/me") return route.fulfill({ json: { data: {
      user: "editor", role: "admin", permissions: ["upstream:write", "asset:read", "indicator:read"],
    } } });
    if (path === "/api/public-catalog/config") return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
    if (path === "/api/upstreams/options") return route.fulfill({ json: {
      categories: { UPSTREAM_DB_TYPE: [], UPSTREAM_DEPT: [null] }, missingCategories: [],
    } });
    return route.fulfill({ json: { items: [] } });
  });
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.goto("/upstream/new");
  await expect(page.getByText("业务候选项响应无效: UPSTREAM_DEPT", { exact: true })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await switchLocale("en-US", async () => {
    await expect(page.getByText("Invalid option item in category: UPSTREAM_DEPT", { exact: true })).toBeVisible();
  });
});

test.describe("Unload schedule timeline", () => {
  test.use({ timezoneId: "Asia/Shanghai" });

  test("Mock: interval slots roll at the minute boundary and preserve the selected hour across locales", async ({ page }) => {
    test.skip(remote, "Uses the Mock upstream catalog.");
    const switchLocale = await observeLocaleSwitch(page, false);
    await page.clock.install({ time: new Date("2026-01-01T14:23:00+08:00") });
    await page.goto("/upstream/up_stock_events");
    const card = page.locator(".schedule-card");
    const scroll = card.locator(".schedule-stepper-scroll");
    const next = card.locator('[aria-current="step"]');
    await expect(card).toContainText("每 5 分钟一次 · 全天 288 次");
    await expect(card).toContainText("Asia/Shanghai");
    await expect(card.locator(".schedule-step-time")).toHaveText(["14:15", "14:20", "14:25", "14:30", "14:35"]);
    await expect(next).toHaveAccessibleName("14:25，下次计划");
    await expect(card).not.toContainText(/已完成|✓|执行成功/);

    await page.clock.fastForward(120_000);
    await expect(next).toHaveAccessibleName("14:30，下次计划");
    await expect(card.locator(".schedule-step").nth(1)).toHaveAccessibleName("14:25，已到点");
    await card.getByRole("button", { name: "按小时查看" }).press("Enter");
    const hour = card.getByRole("combobox", { name: "选择小时" });
    await expect(hour).toHaveText("14:00");
    await hour.press("Enter");
    await expect(page.getByRole("option", { name: "14:00", exact: true })).toBeFocused();
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("Enter");
    const slots = card.locator(".schedule-hourly-times li");
    await expect(slots).toHaveCount(12);
    await expect(slots.first()).toHaveText("15:00");
    await expect(slots.last()).toHaveText("15:55");
    await switchLocale("en-US", async () => {
      await expect(next).toHaveAccessibleName("14:30, Next slot");
      await expect(card.getByRole("combobox", { name: "Select hour" })).toHaveText("15:00");
      await expect(slots.first()).toHaveText("15:00");
      await expect(card).not.toContainText(/Completed|✓|successful/i);
    });

    await page.setViewportSize({ width: 390, height: 844 });
    await page.clock.fastForward((9 * 60 + 33) * 60_000);
    await expect(card.locator(".schedule-next-value")).toHaveText("Tomorrow 00:00");
    await expect(card.locator(".schedule-step-time")).toHaveText([
      "23:50", "23:55", "Tomorrow 00:00", "Tomorrow 00:05", "Tomorrow 00:10",
    ]);
    await card.scrollIntoViewIfNeeded();
    await expect(next).toBeInViewport({ ratio: 0.95 });
    await expect(card.locator(".schedule-step-time").nth(3)).toBeInViewport({ ratio: 0.95 });
    await expect(scroll).toHaveAttribute("tabindex", "0");
    await expect(slots.first()).toHaveText("15:00");
    await card.getByRole("button", { name: "Hide hourly view" }).press("Space");
    await expect(slots).toHaveCount(0);
    await page.clock.fastForward(120_000);
    await expect(card.locator(".schedule-step-time").first()).toHaveText("Yesterday 23:55");
    await expect(next).toHaveAccessibleName("00:05, Next slot");
  });

  test("Mock: paused schedules expose configured times without an active next slot", async ({ page }) => {
    test.skip(remote, "Uses the Mock upstream catalog.");
    await page.goto("/upstream/up_service");
    const card = page.locator(".schedule-card");
    await expect(card.locator(".schedule-next-value")).toHaveText("已暂停");
    await expect(card.locator(".schedule-step-paused")).toHaveCount(4);
    await expect(card.locator('[aria-current="step"]')).toHaveCount(0);
    await expect(card).not.toContainText(/下次计划|已完成|✓/);
  });
});

test("Mock: interval editor previews, validates, saves and switches back to fixed times", async ({ page }) => {
  test.skip(remote, "Uses the Mock upstream catalog.");
  await page.addInitScript(() => localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin" })));
  const switchLocale = await observeLocaleSwitch(page, false);
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  const preview = page.locator(".upstream-schedule-preview");
  await page.goto("/upstream/up_member/edit");
  await button("固定间隔").press("Enter");
  await expect(preview).toContainText("每日 288 次");
  await page.getByLabel("起始时间").fill("00:03");
  await expect(preview.locator(".mono")).toHaveText(["00:03", "00:08", "00:13", "00:18", "00:23"]);
  await button("指定时段").press("Space");
  const frequency = page.getByRole("combobox", { name: "间隔", exact: true });
  await frequency.click();
  await page.getByRole("option", { name: "10 分钟", exact: true }).click();
  await expect(preview).toContainText("每日 84 次");
  await page.getByLabel("结束时间").fill("08:00");
  await button("保存").click();
  await expect(page.getByLabel("结束时间")).toHaveAccessibleDescription(/必须晚于/);
  await expect(preview).toBeEmpty();
  await page.getByLabel("结束时间").fill("22:00");
  await frequency.click();
  await page.getByRole("option", { name: "自定义", exact: true }).click();
  await page.getByLabel("间隔分钟数").fill("0");
  await button("保存").click();
  await expect(page.getByLabel("间隔分钟数")).toBeFocused();
  await switchLocale("en-US", async () => {
    await expect(page.getByLabel("Interval in minutes")).toHaveAccessibleDescription(/positive whole number/);
    await expect(page.getByLabel("Start time")).toHaveValue("08:00");
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByLabel("Interval in minutes").fill("17");
  await expect(preview.locator(".mono")).toHaveText(["08:00", "08:17", "08:34", "08:51", "09:08"]);
  await button("Fixed times").click();
  await expect(page.locator(".time-row")).toHaveCount(4);
  await button("Fixed interval").click();
  await expect(page.getByLabel("Interval in minutes")).toHaveValue("17");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await button("Save").click();
  await expect(page.locator(".schedule-card")).toContainText("Every 17 min · 08:00–22:00 · 50/day");
  await button("Edit").click();
  await expect(page.getByLabel("Interval in minutes")).toHaveValue("17");
  await expect(page.getByLabel("End time")).toHaveValue("22:00");
  await button("Fixed times").click();
  await page.getByLabel("Unload time 1", { exact: true }).fill("20:30");
  await button("Add time").click();
  await page.getByLabel("Unload time 2", { exact: true }).fill("20:30");
  await button("Add time").click();
  await page.getByLabel("Unload time 3", { exact: true }).fill("10:30");
  await expect(preview.locator(".mono")).toHaveText(["10:30", "20:30"]);
  await button("Save").click();
  await expect(page.locator(".schedule-step-time")).toHaveText(["10:30", "20:30"]);
});

test("Mock: list and cards share a bounded interval summary in both languages", async ({ page }) => {
  test.skip(remote, "Uses the Mock upstream catalog.");
  const switchLocale = await observeLocaleSwitch(page, false);
  await page.goto("/upstream?view=list");
  const table = page.locator(".upstream-wide-table");
  await expect(table.locator(".upstream-interval-summary")).toHaveText("每 5 分钟一次 · 全天 288 次");
  await page.locator(".upstream-list-page .seg").getByRole("button", { name: "卡片", exact: true }).click();
  const card = page.locator(".tcard").filter({ hasText: "可售库存事件" });
  await expect(card.locator(".time-chip")).toHaveCount(0);
  await expect(card.locator(".upstream-interval-summary")).toHaveText("每 5 分钟一次 · 全天 288 次");
  await switchLocale("en-US", async () => {
    await expect(card.locator(".upstream-interval-summary")).toHaveText("Every 5 min · All day · 288/day");
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(card).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});
