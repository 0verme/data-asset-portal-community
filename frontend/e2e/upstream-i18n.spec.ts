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
  const diagnostic = "系统标识不能为空";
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
        message: "DB42 / E007", details: [{ field: "host", message: diagnostic }] } } });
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
  await expect(page.getByRole("list", { name: "Unload schedule progress" })).toContainText("02:05");
  await page.waitForLoadState("networkidle");
  await switchLocale("zh-CN", async () => {
    await expect(page.getByRole("list", { name: "卸数计划执行状态" })).toContainText("23:59");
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
  await switchLocale("zh-CN", async () => {
    await expect(page.getByLabel("JDBC 地址")).toHaveAccessibleDescription(diagnostic);
    await expect(page.getByRole("alert").filter({ hasText: "DB42 / E007" })).toContainText("还有 1 项需要修改");
    await expect(page.getByLabel("卸数时间点 2", { exact: true })).toHaveValue("23:59");
  });
  await page.getByRole("button", { name: "保存", exact: true }).click();
  const expected = { ...system, name: "系统 0042", unloadTimes: ["00:07", "23:59"] };
  await expect.poll(() => writes).toEqual([expected, expected]);
});
