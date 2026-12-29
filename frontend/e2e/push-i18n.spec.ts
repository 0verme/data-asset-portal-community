import { expect, test, type Page } from "@playwright/test";
import { observeLocaleSwitch } from "./fixtures/locale-switch";

const remote = process.env["VITE_API_MODE"] === "remote";

test("Mock: push system validation, connection and latest output time survive a locale switch", async ({ page }) => {
  test.skip(remote, "Uses the Mock push catalog.");
  await page.addInitScript(() => localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin" })));
  const switchLocale = await observeLocaleSwitch(page, false);
  await page.goto("/push/new");
  await page.getByLabel("系统名称", { exact: true }).fill("未翻译系统");
  await page.getByLabel("系统编号", { exact: true }).fill("SYS_KEEP");
  await page.getByLabel("系统缩写", { exact: true }).fill("KEEP");
  await page.getByRole("combobox", { name: "重要程度" }).click();
  await page.getByRole("option", { name: "重要", exact: true }).click();
  await page.getByLabel("最晚出数时间").fill("00:07");
  await page.getByLabel("端口", { exact: true }).fill("0022");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("服务器地址不能为空。");
  await switchLocale("en-US", async () => {
    await expect(page.getByRole("alert")).toContainText("Enter a server address.");
    await expect(page.getByLabel("Latest output time")).toHaveValue("00:07");
    await expect(page.getByLabel("Port", { exact: true })).toHaveValue("0022");
    await expect(page.getByLabel("System name", { exact: true })).toHaveValue("未翻译系统");
  });
  await page.getByLabel("Server address", { exact: true }).fill("push.example.invalid");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.locator(".push-title")).toHaveText("未翻译系统");
  await page.getByRole("button", { name: "Edit system", exact: true }).click();
  await expect(page.getByLabel("Latest output time")).toHaveValue("00:07");
  await expect(page.getByLabel("Port", { exact: true })).toHaveValue("22");
});

test("Mock: push system keeps the first character entered as the editor opens", async ({ page }) => {
  test.skip(remote, "Uses the Mock push catalog.");
  await page.addInitScript(() => {
    localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin" }));
    // Deliver the first input on insertion, before a locator's polling delay can hide a reset.
    const observer = new MutationObserver(() => {
      const name = document.querySelector<HTMLInputElement>('.push-system-editor input[aria-label="系统名称"]');
      if (!name) return;
      observer.disconnect();
      name.setRangeText("B", 0, 0, "end");
      name.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: "B" }));
    });
    observer.observe(document, { childList: true, subtree: true });
  });
  const switchLocale = await observeLocaleSwitch(page, false);
  await page.goto("/push/new");
  await page.getByLabel("系统编号", { exact: true }).fill("SYS_FIRST");
  const name = page.getByLabel("系统名称", { exact: true });
  await expect(name).toHaveValue("B");
  await name.press("ArrowRight");
  await page.keyboard.insertText("2B");
  await switchLocale("en-US", async () => {
    await expect(page.getByLabel("System name", { exact: true })).toHaveValue("B2B");
  });
});

async function installRemotePushFixture(page: Page) {
  const publicJob = {
    id: "JOB_KEEP", cn: "业务作业", sourceFileName: "source.dat", targetFileName: "renamed.dat",
    freqType: "每周", freq: "7", enabled: true, desc: "业务说明",
    fields: [{ name: "amount", cn: "金额", meaning: "", type: "decimal(10,4)", src: "DWM" }],
  };
  const job = {
    ...publicJob, sourcePath: "/dw/${dt}", targetPath: "/incoming", delimiter: "^", encoding: "GBK", rowCnt: "00042",
  };
  const publicSystem = {
    systemId: 42, id: "SYS_KEEP", name: "业务系统", abbr: "KEEP", protocol: "CUSTOM_HTTPS", status: "enabled",
    dept: "业务部", desc: "", importanceLevel: "important", latestOutputTime: "00:07",
    downstreamContact: "", dataDeveloperContact: "", jobs: [publicJob],
  };
  const system = {
    ...publicSystem, auth: "AUTH_CERT", host: "push.example.invalid", port: 22, account: "user_01", jobs: [job],
  };
  const option = (value: string, name = value) => ({ code: value, value, name });
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/me") return route.fulfill({ json: { data: { user: "editor", role: "admin", permissions: ["push:write", "push:read"] } } });
    if (path === "/api/public-catalog/config") return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
    if (path === "/api/push/options") return route.fulfill({ json: {
      categories: { UPSTREAM_DEPT: [option(system.dept)], PUSH_PROTOCOL: [option(system.protocol, "传输协议")], PUSH_AUTH_TYPE: [option(system.auth, "证书认证")],
        PUSH_DELIMITER: [option("^", "指定分隔符")], FILE_ENCODING: [option("GBK")], FREQ_TYPE: [option("每周", "周报计划")] },
      missingCategories: [],
    } });
    if (path === "/api/push/systems") return route.fulfill({ json: {
      items: [publicSystem], total: 1, page: 1, pageSize: 20, facets: { dept: {}, status: {}, protocol: {}, importanceLevel: {} },
      options: { protocols: [system.protocol], depts: [], freqTypes: ["每周"], systemIds: [system.id] }, stats: { systemCount: 1, jobCount: 1 },
    } });
    const method = route.request().method();
    const systemPath = "/api/push/systems/SYS_KEEP";
    if (method === "GET" && (path === systemPath || path === `${systemPath}/admin-detail`)) {
      const item = path === systemPath ? publicSystem : system;
      const view = new URL(route.request().url()).searchParams.get("view");
      return route.fulfill({ json: { data: { ...item, jobs: view === "summary" ? [] : item.jobs,
        jobCount: 1, ...(view === "jobs" && { page: 1, pageSize: 20, total: 1 }) } } });
    }
    if (method === "PUT" && (path === `${systemPath}/metadata` || path === `${systemPath}/jobs/JOB_KEEP`))
      return route.fulfill({ json: { data: route.request().postDataJSON() } });
    return route.fulfill({ json: { items: [] } });
  });
  return { job, system };
}

test("Remote: switching push job language preserves the confirmation, draft and submitted configuration", async ({ page }) => {
  test.skip(!remote, "Uses the Remote push HTTP contract.");
  const { job } = await installRemotePushFixture(page);
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.goto("/push/SYS_KEEP/JOB_KEEP/edit");
  await page.getByLabel("作业名称", { exact: true }).fill("修改后的作业");
  await page.getByRole("button", { name: "删除推送接口" }).click();
  const dialog = page.getByRole("alertdialog");
  await dialog.getByRole("textbox").fill("JOB_");
  await page.waitForLoadState("networkidle");
  await switchLocale("en-US", async () => {
    await expect(dialog.getByLabel("Enter the interface ID to confirm")).toHaveValue("JOB_");
    await expect(dialog).toContainText("Check for downstream dependencies.");
    await expect(dialog.getByRole("button", { name: "Confirm deletion" })).toBeDisabled();
  }, { modalOpen: true });
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByLabel("Job name", { exact: true })).toHaveValue("修改后的作业");
  await expect(page.getByLabel("Push frequency", { exact: true })).toContainText("周报计划");
  await expect(page.getByLabel("Day of week", { exact: true })).toContainText("Sunday");
  await expect(page.getByLabel("Field delimiter", { exact: true })).toContainText("指定分隔符");
  const submitted = page.waitForRequest(request => request.method() === "PUT" && request.url().endsWith("/jobs/JOB_KEEP"));
  await page.getByRole("button", { name: "Save", exact: true }).click();
  expect((await submitted).postDataJSON()).toEqual({ ...job, cn: "修改后的作业" });
});

test("Remote: editing in English submits configured system codes and exact deadline", async ({ page }) => {
  test.skip(!remote, "Uses the Remote push HTTP contract.");
  const { system } = await installRemotePushFixture(page);
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.goto("/push/SYS_KEEP/edit");
  await page.waitForLoadState("networkidle");
  const latestOutputTime = page.getByLabel("最晚出数时间");
  await expect(latestOutputTime).toHaveValue("00:07");
  await latestOutputTime.fill("03:05");
  await page.getByLabel("端口", { exact: true }).fill("00080");
  await expect(latestOutputTime).toHaveValue("03:05");
  await switchLocale("en-US", async () => {
    await expect(page.getByLabel("Latest output time")).toHaveValue("03:05");
    await expect(page.getByLabel("Port", { exact: true })).toHaveValue("00080");
    await expect(page.getByLabel("Connection protocol", { exact: true })).toContainText("传输协议");
    await expect(page.getByLabel("Authentication method", { exact: true })).toContainText("证书认证");
  });
  const submitted = page.waitForRequest(request => request.method() === "PUT" && request.url().endsWith("/systems/SYS_KEEP/metadata"));
  await page.getByRole("button", { name: "Save", exact: true }).click();
  const { jobs: _jobs, ...metadata } = system;
  expect((await submitted).postDataJSON()).toEqual({
    ...metadata, latestOutputTime: "03:05", port: 80, desc: "暂无说明",
  });
});

test("Remote: push option parser errors switch language and server diagnostics stay verbatim", async ({ page }) => {
  test.skip(!remote, "Uses the Remote push options endpoint.");
  await installRemotePushFixture(page);
  const optionsPath = "**/api/push/options";
  await page.route(optionsPath, route => route.fulfill({ json: { categories: {}, missingCategories: [] } }));
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.goto("/push/new");
  const diagnostic = "业务候选分类响应无效: PUSH_PROTOCOL";
  await expect(page.getByText(diagnostic, { exact: true })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await switchLocale("en-US", async () => {
    await expect(page.getByText("Invalid option category: PUSH_PROTOCOL", { exact: true })).toBeVisible();
  });
  await page.route(optionsPath, route => route.fulfill({ status: 422, json: { error: { message: diagnostic } } }));
  await page.getByRole("button", { name: "Reload", exact: true }).click();
  await expect(page.getByText(diagnostic, { exact: true })).toBeVisible();
});

test("Mock: saving and deleting a system refreshes the list and sidebar", async ({ page }) => {
  test.skip(remote, "Uses the Mock push catalog.");
  await page.addInitScript(() => localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin" })));
  await page.goto("/push/DEMO_BI/edit");
  const name = page.getByLabel("系统名称", { exact: true });
  await expect(name).toHaveValue("零售经营看板", { timeout: 20_000 });
  const count = page.getByRole("button", { name: /全部协议/ }).locator(".count");
  await expect(count).toHaveText(/^[1-9]\d*$/);
  const initial = Number(await count.textContent());
  await name.fill("新演示看板");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.locator(".push-title")).toHaveText("新演示看板");
  await expect(count).toHaveText(String(initial));
  await page.getByRole("button", { name: "系统列表", exact: true }).click();
  const card = page.locator(".sys-card").filter({ hasText: "DEMO_BI" });
  await expect(card).toContainText("新演示看板");
  await card.click();
  await page.getByRole("button", { name: "编辑系统", exact: true }).click();
  await page.getByRole("button", { name: "删除下游系统", exact: true }).click();
  const confirmation = page.getByRole("alertdialog");
  await confirmation.getByRole("textbox").fill("DEMO_BI");
  await confirmation.getByRole("button", { name: "确认删除", exact: true }).click();
  await expect(count).toHaveText(String(initial - 1));
  await expect(card).toHaveCount(0);
});
