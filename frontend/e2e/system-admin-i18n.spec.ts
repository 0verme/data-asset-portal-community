import { expect, test, type Page } from "@playwright/test";
import { observeLocaleSwitch } from "./fixtures/locale-switch";

const remote = process.env["VITE_API_MODE"] === "remote";
test.use({ viewport: { width: 1440, height: 960 } });

const audit = {
  id: 873, userId: "fixture-873", userName: "测试审阅员", deptName: "样例部门",
  moduleName: "数据仓库", operationType: "编辑", operationObject: "FIXTURE_873",
  operationDesc: "编辑原始记录", requestMethod: "PUT", requestUrl: "/fixture/873",
  requestParams: '{"模块":"数据仓库","action":"编辑"}', resultStatus: "failed",
  errorMessage: "FIXTURE_42：样例错误", remark: "用户备注", ipAddress: "192.0.2.1",
  userAgent: "FixtureAgent/873", costTimeMs: 17, createdAt: "2026-01-01 10:11:12",
};
const customAudit = { ...audit, id: 874, resultStatus: "复核中", moduleName: "自定义模块", operationType: "自定义动作", operationObject: "CUSTOM_874" };
const category = { code: "FIXTURE", name: "样例分类", status: "enabled", configured: true, count: 1 };
const parameter = { id: "873", categoryCode: category.code, categoryName: category.name, code: "ITEM_873",
  name: "样例参数", value: "original", desc: "样例说明", status: "enabled", updatedAt: "" };
const role = { roleCode: "fixture-review", name: "样例角色", description: "测试范围", builtin: false,
  enabled: "enabled", permissionCodes: ["system:role:read"], userCount: 2 };

async function installRemote(page: Page, permissions: string[]) {
  const writes: { method: string; path: string; body: unknown }[] = [];
  const reads: URL[] = [];
  let saved = { ...parameter };
  const auth = { role: "fixture-review", user: audit.userId, name: audit.userName, permissions };
  await page.addInitScript(value => localStorage.setItem("dap_auth", JSON.stringify(value)), auth);
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.slice("/api".length);
    const method = request.method();
    if (method !== "GET") {
      const body = request.postDataJSON();
      writes.push({ method, path, body });
      if (method === "PUT" && path === "/system/param-dicts/873") {
        saved = { ...saved, ...body };
        return route.fulfill({ json: { data: saved } });
      }
      return route.fulfill({ status: 405, json: { message: "Unexpected fixture write" } });
    }

    reads.push(url);
    switch (path) {
      case "/auth/me": return route.fulfill({ json: { data: auth } });
      case "/public-catalog/config": return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
      case "/system/users/page": return route.fulfill({ json: { items: [{
        id: "USR081", username: "reader_081", displayName: "合同审查", status: "enabled", role: "reviewer",
        createdAt: "2026-01-01 10:11:12", lastLoginAt: "", email: "reader@example.invalid", remark: "仅限只读查询",
      }], page: 1, pageSize: 20, total: 1 } });
      case "/system/roles/page": return route.fulfill({ json: { items: [role], page: 1, pageSize: 20, total: 1 } });
      case "/system/param-dicts/categories": return route.fulfill({ json: { items: [category] } });
      case "/system/param-dicts/page": return route.fulfill({ json: { items: [saved], page: 1, pageSize: 20, total: 1 } });
      case "/operation-logs": {
        const module = url.searchParams.get("module");
        const items = [audit, customAudit].filter(row => !module || row.moduleName === module);
        return route.fulfill({ json: { items, page: 1, pageSize: 20, total: items.length } });
      }
      case "/operation-logs/873": return route.fulfill({ json: { data: audit } });
      case "/system/ai-llm-daily-quota": return route.fulfill({ json: { data: {
        parameterCode: "AI_LLM_DAILY_LIMIT", dailyLimit: 50, used: 4, remaining: 46,
        businessDate: "2026-01-01", timezone: "Asia/Shanghai",
      } } });
      case "/system/rag-search-config": return route.fulfill({ json: { data: {
        retrievalMode: "local", enabled: false, serviceUrl: "", strategy: "auto", topK: 5, timeoutMs: 2000, tokenConfigured: false,
      } } });
      case "/system/rag-search-config/diagnostics": return route.fulfill({ json: { data: {
        status: "disabled", ready: false, health: "unknown", dapMode: "local", eligibleBranches: ["local"],
        externalStrategy: "auto", tokenConfigured: false,
      } } });
      default: return route.fulfill({ json: { items: [] } });
    }
  });
  return { reads, writes, switchLocale: await observeLocaleSwitch(page, true) };
}

test.describe("Mock system directory", () => {
  test.skip(remote, "Uses the seeded Mock directory");
  test("personal audit scope includes only the owner's seeded records", async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem("dap_auth", JSON.stringify({ role: "maintainer", user: "USR001" })));
    await page.goto("/system-management/operation-logs");
    await expect(page.locator(".page-sub")).toContainText("仅展示本人操作记录");
    const rows = page.locator("table.dt tbody tr");
    await expect(rows).toHaveCount(3);
    await rows.first().getByRole("button", { name: "详情" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("#2016");
    await expect(dialog).toContainText("USR001");
  });

  for (const editor of [
    { page: "users", button: "新增用户", field: "用户名", english: /user\s*name/i, draft: "fixture_873" },
    { page: "menus", button: "新增菜单", field: "菜单名称", english: /menu name/i, draft: "目录草稿 873" },
  ]) {
    test(`${editor.page} editor keeps its unsaved field through a language round trip`, async ({ page }, testInfo) => {
      await page.addInitScript(() => localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin", name: "Fixture Admin" })));
      const switchLocale = await observeLocaleSwitch(page, false);
      const narrow = editor.page === "menus";
      if (narrow) await page.setViewportSize({ width: 390, height: 844 });
      await page.goto(`/system-management/${editor.page}`);
      if (narrow) await page.getByRole("button", { name: "切换到深色主题" }).click();
      await page.locator(".head-actions").getByRole("button", { name: editor.button }).click();
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel(editor.field, { exact: true }).fill(editor.draft);
      await page.screenshot({ path: testInfo.outputPath(`p1-5-${editor.page}-draft-zh.png`), animations: "disabled" });
      if (narrow) await page.setViewportSize({ width: 320, height: 760 });
      await switchLocale("en-US", async () => {
        const field = dialog.getByRole("textbox", { name: editor.english });
        await expect(field).toHaveValue(editor.draft);
        await expect(field).toBeFocused();
        await expect(dialog.getByRole("button", { name: "Cancel", exact: true })).toBeVisible();
        await expect(page.locator("html")).toHaveAttribute("data-theme", narrow ? "dark" : "light");
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(page.viewportSize()?.width);
      }, { modalOpen: true });
      if (narrow) await page.setViewportSize({ width: 390, height: 844 });
      await page.screenshot({ path: testInfo.outputPath(`p1-5-${editor.page}-draft-en.png`), animations: "disabled" });
      await switchLocale("zh-CN", async () => {
        await expect(dialog.getByLabel(editor.field, { exact: true })).toHaveValue(editor.draft);
      }, { modalOpen: true });
    });
  }
});

test.describe("Remote system administration", () => {
  test.skip(!remote, "Requires intercepted Remote HTTP");
  test("read-only role directory keeps custom role data and write controls gated", async ({ page }, testInfo) => {
    const api = await installRemote(page, ["system:role:read"]);
    await page.goto("/system-management/roles");
    const row = page.getByRole("row").filter({ hasText: role.roleCode });
    const assertReadOnly = async () => {
      await expect(row).toContainText(role.name);
      await expect(row.getByRole("button")).toHaveCount(0);
      await expect(page.locator(".page-head button")).toHaveCount(0);
    };
    await expect(row.getByRole("cell", { name: "自定义", exact: true })).toBeVisible();
    await assertReadOnly();
    await page.screenshot({ path: testInfo.outputPath("p1-5-roles-readonly-zh.png"), animations: "disabled" });
    await api.switchLocale("en-US", async () => {
      await expect(row.getByRole("cell", { name: "Custom", exact: true })).toBeVisible();
      await assertReadOnly();
    });
    await page.screenshot({ path: testInfo.outputPath("p1-5-roles-readonly-en.png") });
    expect(api.writes).toEqual([]);
  });

  test("open role deletion confirmation translates and retains the typed role code", async ({ page }) => {
    const api = await installRemote(page, ["system:role:read", "system:role:write"]);
    await page.goto("/system-management/roles");
    const row = page.getByRole("row").filter({ hasText: role.roleCode });
    await row.getByRole("button", { name: "删除", exact: true }).click();

    const dialog = page.getByRole("alertdialog");
    const chineseInput = dialog.getByRole("textbox", { name: "请输入角色编码二次确认" });
    await expect(dialog).toHaveAccessibleName("删除角色");
    await chineseInput.fill(role.roleCode.slice(0, -1));
    await expect(dialog.getByRole("button", { name: "确认删除", exact: true })).toBeDisabled();
    await api.switchLocale("en-US", async () => {
      await expect(dialog).toHaveAccessibleName("Delete role");
      const input = dialog.getByRole("textbox", { name: "Enter the role code to confirm" });
      await expect(input).toHaveAccessibleDescription(`Enter ${role.roleCode} to confirm deletion.`);
      await expect(input).toHaveValue(role.roleCode.slice(0, -1));
      const confirm = dialog.getByRole("button", { name: "Confirm deletion", exact: true });
      await expect(confirm).toBeDisabled();
      await input.fill(role.roleCode);
      await expect(confirm).toBeEnabled();
    }, { modalOpen: true });
    await api.switchLocale("zh-CN", async () => {
      await expect(dialog).toHaveAccessibleName("删除角色");
      await expect(chineseInput).toHaveValue(role.roleCode);
      await expect(dialog.getByRole("button", { name: "确认删除", exact: true })).toBeEnabled();
    }, { modalOpen: true });
    await dialog.getByRole("button", { name: "取消", exact: true }).click();
    await expect(dialog).toHaveCount(0);
    expect(api.writes).toEqual([]);
  });

  test("instant audit responses dispatch once across mount replay", async ({ page }) => {
    const api = await installRemote(page, ["operation_log:all:read"]);
    // Finish before the browser yields back to React. An ordinary route can
    // hide a second dispatch because the first GET is still in flight.
    await page.addInitScript(entry => {
      const fetch = window.fetch.bind(window);
      window.fetch = async (input, init) => {
        const url = new URL(input instanceof Request ? input.url : String(input), location.href);
        if (url.pathname !== "/api/operation-logs" || (init?.method ?? "GET") !== "GET") {
          return fetch(input, init);
        }
        const key = "audit-reads";
        sessionStorage.setItem(key, String(Number(sessionStorage.getItem(key)) + 1));
        return Response.json({ items: [entry], total: 1 });
      };
    }, audit);
    await page.goto("/system-management/operation-logs");
    const row = page.getByRole("row").filter({ hasText: audit.operationObject });
    await expect(row).toBeVisible();
    await row.getByRole("button").click();
    await expect(page.getByRole("dialog")).toContainText(audit.remark);
    expect(await page.evaluate(() => sessionStorage.getItem("audit-reads"))).toBe("1");
    expect(api.writes).toEqual([]);
  });

  test("audit summaries respect the server cap and a pending change of page size", async ({ page }) => {
    const api = await installRemote(page, ["operation_log:all:read"]);
    const queries: string[][] = [];
    let resume!: () => void;
    const pause = new Promise<void>(resolve => { resume = resolve; });
    await page.route(url => url.pathname.startsWith("/api/operation-logs"), async route => {
      const url = new URL(route.request().url());
      const q = url.searchParams;
      queries.push([url.pathname, q.get("summary") ?? "", q.get("page") ?? "", q.get("pageSize") ?? "", q.get("result") ?? ""]);
      const size = Math.min(2, Number(q.get("pageSize")));
      const first = (Number(q.get("page")) - 1) * size;
      if (q.get("pageSize") === "10") await pause;
      const items = Array.from({ length: size }, (_, i) => ({
        id: first + i, userName: audit.userName, deptName: audit.deptName, moduleName: audit.moduleName,
        operationType: audit.operationType, operationObject: "PAGE_ITEM_" + (first + i), operationDesc: audit.operationDesc,
        resultStatus: "failure", ipAddress: audit.ipAddress, costTimeMs: 2, createdAt: audit.createdAt,
      }));
      await route.fulfill({ json: { items, total: 6 } });
    });

    await page.goto("/system-management/operation-logs");
    const pager = page.locator(".dap-table-pagination");
    const next = pager.getByRole("button", { name: "下一页" });
    const row = (id: number) => page.getByRole("row").filter({ hasText: "PAGE_ITEM_" + id });
    await expect(row(0)).toContainText("失败");
    await expect(pager).toContainText("1 / 3");
    await next.click();
    await expect(row(2)).toBeVisible();
    await expect(row(0)).toHaveCount(0);
    await pager.getByRole("combobox").click();
    await page.getByRole("option", { name: "10", exact: true }).click();
    try {
      await expect.poll(() => queries.at(-1)?.[3]).toBe("10");
      await expect(next).toBeDisabled();
    } finally {
      resume();
    }
    await expect(row(0)).toBeVisible();
    await next.click();
    await expect(row(2)).toBeVisible();
    await page.getByRole("combobox", { name: "操作结果" }).click();
    await page.getByRole("option", { name: "失败", exact: true }).click();
    await expect(row(0)).toBeVisible();
    expect(queries).toEqual([
      ["/api/operation-logs", "true", "1", "20", ""],
      ["/api/operation-logs", "true", "2", "2", ""],
      ["/api/operation-logs", "true", "1", "10", ""],
      ["/api/operation-logs", "true", "2", "2", ""],
      ["/api/operation-logs", "true", "1", "2", "failure"],
    ]);
    expect(api.writes).toEqual([]);
  });

  test("audit details retain adjacent 64-bit IDs from the list and the response", async ({ page }) => {
    const api = await installRemote(page, ["operation_log:read"]);
    const first = "9007199254740993";
    const next = "9007199254740992";
    // Send the integer tokens from the API without rounding them in the fixture.
    const entry = (id: string, detail = false) => JSON.stringify({
      ...audit, id: "log-id", operationObject: "ITEM_" + id, remark: detail ? "RAW_" + id : "",
    }).replace('"log-id"', id);
    const details: string[] = [];
    await page.route(url => url.pathname.startsWith("/api/operation-logs"), async route => {
      if (route.request().method() !== "GET") return route.fallback();
      const url = new URL(route.request().url());
      if (url.pathname === "/api/operation-logs") {
        return route.fulfill({
          contentType: "application/json",
          body: '{"items":[' + entry(first) + ',' + entry(next) + '],"page":1,"pageSize":20,"total":2}',
        });
      }
      const id = url.pathname.split("/").at(-1)!;
      details.push(id);
      if (id !== first && id !== next) return route.fulfill({ status: 404 });
      return route.fulfill({ contentType: "application/json", body: '{"data":' + entry(id, true) + '}' });
    });

    await page.goto("/system-management/operation-logs");
    const dialog = page.getByRole("dialog");
    for (const id of [first, next]) {
      await page.getByRole("row").filter({ hasText: "ITEM_" + id }).getByRole("button").click();
      await expect(dialog.getByText("RAW_" + id, { exact: true })).toBeVisible();
      await expect(dialog).toContainText("#" + id);
      await page.keyboard.press("Escape");
      await expect(dialog).toHaveCount(0);
    }
    expect(details).toEqual([first, next]);
    expect(api.writes).toEqual([]);
  });

  test("a user administrator without asset or role grants opens the user editor without another login", async ({ page }) => {
    const api = await installRemote(page, ["system:user:read", "system:user:write"]);
    await page.goto("/system-management/users");
    const row = page.getByRole("row").filter({ hasText: "reader_081" });
    await row.getByRole("button", { name: "编辑", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByLabel("用户名", { exact: true })).toHaveValue("reader_081");
    await dialog.getByRole("button", { name: "取消", exact: true }).click();
    await page.locator(".head-actions").getByRole("button", { name: "新增用户" }).click();
    await expect(dialog.getByLabel("用户名", { exact: true })).toHaveValue("");
    await expect(page.locator("[autocomplete=current-password]")).toHaveCount(0);
    expect(api.reads.some(url => url.pathname.startsWith("/api/system/roles"))).toBe(false);
    expect(api.writes).toEqual([]);
  });

  test("read-only user details keep account values and offer no maintenance actions", async ({ page }, testInfo) => {
    const api = await installRemote(page, ["system:user:read"]);
    await page.goto("/system-management/users");
    await page.getByRole("button", { name: "查看 reader_081 的账号详情" }).press("Enter");
    const detail = page.getByRole("dialog", { name: "用户详情" });
    await expect(detail).toContainText("reader@example.invalid");
    await expect(detail).toContainText("reviewer");
    await expect(detail).toContainText("仅限只读查询");
    await expect(detail.getByRole("textbox")).toHaveCount(0);
    await page.screenshot({ path: testInfo.outputPath("reader-account.png") });
    await page.keyboard.press("Escape");
    await expect(detail).toHaveCount(0);
    await expect(page.getByRole("button", { name: /新增用户|编辑|重置密码|禁用/ })).toHaveCount(0);
    expect(api.writes).toEqual([]);
  });

  test("invalid audit ranges avoid requests and failed detail reads retry without resetting filters", async ({ page }) => {
    const api = await installRemote(page, ["operation_log:read"]);
    await page.goto("/system-management/operation-logs");
    const log = page.getByRole("row").filter({ hasText: audit.operationObject });
    await expect(log).toBeVisible();
    const start = page.getByLabel("开始时间", { exact: true });
    const end = page.getByLabel("结束时间", { exact: true });
    await start.fill("2026-01-01T10:11");
    const reads = () => api.reads.filter(url => url.pathname === "/api/operation-logs");
    await expect.poll(() => reads().at(-1)?.searchParams.get("startTime")).toBe("2026-01-01 10:11:00");
    const count = reads().length;
    await end.fill("2025-12-31T14:00");
    await expect(page.getByRole("alert")).toContainText("开始时间不能晚于结束时间");
    await expect(end).toHaveAttribute("aria-invalid", "true");
    await expect(log).toHaveCount(0);
    await end.fill("2026-01-01T10:11");
    await expect(log).toBeVisible();
    expect(reads()).toHaveLength(count + 1);
    expect(reads().at(-1)?.searchParams.get("endTime")).toBe("2026-01-01 10:11:59.999999");
    expect(reads().every(url => url.searchParams.get("summary") === "true")).toBe(true);
    let resume!: () => void;
    const pause = new Promise<void>(resolve => { resume = resolve; });
    await page.route("**/api/operation-logs/873", async route => {
      await pause;
      await route.fulfill({ status: 503, json: {} });
    }, { times: 1 });
    await log.getByRole("button", { name: "详情" }).click();
    const details = page.getByRole("dialog");
    try {
      await expect(details).toContainText("加载日志详情");
      await expect(details).toContainText("#873");
    } finally {
      resume();
    }
    await expect(details.getByRole("button", { name: "重新加载" })).toBeVisible();
    await expect(details).toContainText("#873");
    await details.getByRole("button", { name: "重新加载" }).click();
    await expect(details).toContainText(audit.operationDesc);
    await page.keyboard.press("Escape");
    await expect(start).toHaveValue("2026-01-01T10:11");
    expect(api.writes).toEqual([]);
  });

  test("audit labels translate while custom values, query and recorded body stay verbatim", async ({ page }, testInfo) => {
    const api = await installRemote(page, ["operation_log:read"]);
    await page.goto("/system-management/operation-logs");
    const known = page.getByRole("row").filter({ hasText: audit.operationObject });
    const custom = page.getByRole("row").filter({ hasText: customAudit.operationObject });
    await expect(known).toContainText(audit.moduleName);
    await expect(page.locator(".page-sub")).toContainText("仅展示本人操作记录");
    await api.switchLocale("en-US", async () => {
      await expect(known.getByRole("cell", { name: "Failed", exact: true })).toBeVisible();
      await expect(custom).toContainText(customAudit.resultStatus);
      await expect(page.locator(".page-sub")).toContainText("Showing only your operations");
      await expect(custom).toContainText(customAudit.moduleName);
      await expect(custom).toContainText(customAudit.operationType);
      await expect(known).toContainText(audit.operationDesc);
    });
    const lists = () => api.reads.filter(url => url.pathname === "/api/operation-logs");
    const beforeFilter = lists().length;
    await page.getByRole("combobox", { name: /^module$/i }).click();
    await page.getByRole("option", { name: /warehouse/i }).click();
    await expect(custom).toHaveCount(0);
    expect(lists()).toHaveLength(beforeFilter + 1);
    expect(lists().at(-1)?.searchParams.get("module")).toBe(audit.moduleName);
    await known.getByRole("button").click();
    const dialog = page.getByRole("dialog");
    const assertRaw = async () => {
      await expect(dialog.locator("pre").filter({ hasText: audit.requestParams })).toHaveJSProperty("textContent", audit.requestParams);
      for (const text of [audit.userName, audit.moduleName, audit.operationType, audit.requestUrl, audit.errorMessage, audit.remark, audit.userAgent]) {
        await expect(dialog.getByText(text, { exact: true })).toBeVisible();
      }
    };
    await expect(dialog.getByRole("heading", { name: "Operation log details" })).toBeVisible();
    await assertRaw();
    await page.screenshot({ path: testInfo.outputPath("p1-5-audit-detail-en.png") });
    await api.switchLocale("zh-CN", async () => {
      await expect(dialog.getByRole("heading", { name: "操作日志详情" })).toBeVisible();
      await assertRaw();
    }, { modalOpen: true });
    await page.screenshot({ path: testInfo.outputPath("p1-5-audit-detail-zh.png"), animations: "disabled" });
    await dialog.getByRole("button", { name: "关闭" }).click();
    await expect(page.getByRole("combobox", { name: "模块", exact: true })).toContainText(audit.moduleName);
    expect(api.reads.filter(url => url.pathname === "/api/operation-logs/873")).toHaveLength(1);
    expect(api.writes).toEqual([]);
  });

  test("parameter editor retains draft and saves one canonical payload", async ({ page }, testInfo) => {
    const api = await installRemote(page, ["system:param:read", "system:param:write"]);
    await page.goto("/system-management/param-dicts");
    const row = page.getByRole("row").filter({ hasText: parameter.code });
    await row.getByRole("button", { name: "编辑", exact: true }).click();
    const dialog = page.getByRole("dialog");
    const draft = "原始 value/873";
    await dialog.getByLabel("参数值", { exact: true }).fill(draft);
    await page.screenshot({ path: testInfo.outputPath("p1-5-parameter-draft-zh.png"), animations: "disabled" });
    await api.switchLocale("en-US", async () => {
      await expect(dialog.getByRole("textbox", { name: /value/i })).toHaveValue(draft);
      await expect(dialog.getByRole("textbox", { name: /code/i })).toHaveValue(parameter.code);
      await expect(dialog.getByRole("combobox")).toContainText(category.name);
    }, { modalOpen: true });
    await page.screenshot({ path: testInfo.outputPath("p1-5-parameter-draft-en.png") });
    await dialog.getByRole("button", { name: /save/i }).click();
    await expect(dialog).toHaveCount(0);
    await expect(row).toContainText(draft);
    expect(api.writes).toEqual([{ method: "PUT", path: "/system/param-dicts/873", body: {
      categoryCode: category.code, code: parameter.code, name: parameter.name, value: draft, status: parameter.status, desc: parameter.desc,
    } }]);
  });

  test("AI configuration keeps the edited daily limit without rereading or saving", async ({ page }, testInfo) => {
    const api = await installRemote(page, ["system:param:read", "system:param:write"]);
    await page.setViewportSize({ width: 960, height: 900 });
    await page.goto("/system-management/ai");
    const panel = page.locator(".llm-quota-panel");
    const limit = panel.getByRole("spinbutton", { name: /每日 AI 问答上限/ });
    await expect(limit).toHaveValue("50");
    await limit.fill("73");
    await page.screenshot({ path: testInfo.outputPath("p1-5-ai-config-draft-zh.png"), animations: "disabled" });
    await api.switchLocale("en-US", async () => {
      await expect(panel.getByRole("spinbutton", { name: /daily AI question limit/i })).toHaveValue("73");
    });
    await page.screenshot({ path: testInfo.outputPath("p1-5-ai-config-draft-en.png") });
    expect(api.writes).toEqual([]);
  });
});
