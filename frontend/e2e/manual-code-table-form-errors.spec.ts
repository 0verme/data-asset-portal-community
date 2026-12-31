import { expect, test, type Locator, type Page } from "@playwright/test";

import { mockManualCodeTableApi, openCodeTablePage } from "./fixtures/manual-code-tables";

async function expectFieldWithinModalBody(field: Locator, dialog: Locator): Promise<void> {
  const body = dialog.locator(".system-modal-body");
  await expect.poll(async () => field.evaluate((element) => {
    const fieldBounds = element.getBoundingClientRect();
    const bodyBounds = element.closest(".system-modal-body")!.getBoundingClientRect();
    return fieldBounds.top >= bodyBounds.top && fieldBounds.bottom <= bodyBounds.bottom;
  })).toBe(true);
  await expect(body).toBeVisible();
}

async function chooseDefaultStyle(page: Page, dialog: Locator): Promise<void> {
  const style = dialog.getByRole("combobox", { name: "表样式" });
  const standardOption = page.getByRole("option", { name: "标准枚举" });
  await style.focus();
  await page.keyboard.press("ArrowDown");
  for (let index = 0; index < 7 && await standardOption.getAttribute("data-highlighted") === null; index += 1) {
    await page.keyboard.press("ArrowDown");
  }
  await expect(standardOption).toHaveAttribute("data-highlighted", "");
  await page.keyboard.press("Enter");
  await expect(style).toContainText("标准枚举");
}

for (const viewport of [
  { name: "desktop", width: 1280, height: 800 },
  { name: "390px narrow viewport", width: 390, height: 540 },
]) {
  test(`manual code table form feedback maps local and server errors and preserves values (${viewport.name})`, async ({ page }) => {
    test.setTimeout(90_000);
    let releaseFirstSave!: () => void;
    const firstSaveGate = new Promise<void>((resolve) => { releaseFirstSave = resolve; });
    let editCount = 0;
    const api = await mockManualCodeTableApi(page, async (path, method) => {
      if (path === "/manual-code-tables/42" && method === "PUT") {
        editCount += 1;
        if (editCount === 1) {
          await firstSaveGate;
          return {
            status: 422,
            payload: {
              error: {
                code: "MANUAL_CODE_TABLE_VALIDATION_FAILED",
                message: "private validation response",
                details: [
                  { field: "tableName", message: "private table name detail" },
                  { field: "remark", message: "private remark detail" },
                ],
              },
            },
          };
        }
      }
      return null;
    }, [{id:"42", tableCode:"", tableName:"", style:"", owner:"", status:"enabled", remark:"", updatedAt:""}]);

    await openCodeTablePage(page, viewport);
    await page.locator(".code-table-page table.dt tbody tr").getByRole("button", { name: "编辑", exact: true }).click();
    const dialog = page.locator(".system-modal-card").filter({
      has: page.getByRole("heading", { name: "编辑码值表" }),
    });
    const tableCode = dialog.getByLabel("表编码");
    const tableName = dialog.getByLabel("表名称");
    const style = dialog.getByRole("combobox", { name: "表样式" });
    const owner = dialog.getByLabel("负责人");
    const remark = dialog.getByLabel("说明");
    const save = dialog.getByRole("button", { name: /保存修改|保存中/ });
    const summary = dialog.locator(".dap-ui-form-error-summary");

    await save.click();
    await expect(summary).toContainText("表编码");
    await expect(summary).toContainText("表名称不能为空");
    await expect(summary).toContainText("请选择表样式");
    await expect(tableCode).toHaveAttribute("aria-invalid", "true");
    await expect(tableCode).toBeFocused();
    await expect(tableCode).toHaveAccessibleDescription(/表编码须以大写字母开头/);
    expect(api.saves).toHaveLength(0);

    const styleSummaryItem = summary.getByRole("button").filter({ hasText: "表样式" });
    await styleSummaryItem.focus();
    await styleSummaryItem.press("Enter");
    await expect(style).toBeFocused();
    await expectFieldWithinModalBody(style, dialog);

    await tableCode.fill("DIM_STATUS");
    await tableName.fill("运行状态码表");
    await chooseDefaultStyle(page, dialog);
    await owner.fill("数据治理组");
    await remark.fill("保留的码表说明");
    await expect(summary).toHaveCount(0);

    await save.click();
    await expect(save).toBeDisabled();
    await expect(save).toContainText("保存中");
    await expect.poll(() => api.saves.length).toBe(1);
    expect(api.saves[0]).toMatchObject({
      path: "/manual-code-tables/42",
      method: "PUT",
      payload: {
        tableCode: "DIM_STATUS",
        tableName: "运行状态码表",
        style: "enum",
        owner: "数据治理组",
        status: "enabled",
        remark: "保留的码表说明",
      },
    });
    releaseFirstSave();

    await expect(summary).toContainText("表名称：服务端校验未通过，请检查此字段。");
    await expect(summary).toContainText("说明：服务端校验未通过，请检查此字段。");
    await expect(summary).not.toContainText("private validation response");
    await expect(summary).not.toContainText("private table name detail");
    await expect(summary).not.toContainText("private remark detail");
    await expect(tableName).toHaveAttribute("aria-invalid", "true");
    await expect(tableName).toBeFocused();
    await expect(tableName).toHaveAccessibleDescription("服务端校验未通过，请检查此字段。");
    await expect(tableCode).toHaveValue("DIM_STATUS");
    await expect(tableName).toHaveValue("运行状态码表");
    await expect(owner).toHaveValue("数据治理组");
    await expect(remark).toHaveValue("保留的码表说明");
    await expectFieldWithinModalBody(tableName, dialog);

    const remarkSummaryItem = summary.getByRole("button").filter({ hasText: "说明" });
    await remarkSummaryItem.focus();
    await remarkSummaryItem.press("Enter");
    await expect(remark).toBeFocused();
    await expectFieldWithinModalBody(remark, dialog);
    await tableName.fill("已修正码表名称");
    await expect(summary).not.toContainText("表名称：");
    await expect(summary).toContainText("说明：");
    await expect(tableName).not.toHaveAttribute("aria-invalid", "true");
    await remark.fill("已修正说明");
    await expect(summary).toHaveCount(0);

    await save.click();
    await expect(dialog).toHaveCount(0);
    await expect.poll(() => api.saves.length).toBe(2);
    expect(api.saves[1]).toMatchObject({
      path: "/manual-code-tables/42",
      method: "PUT",
      payload: {
        tableCode: "DIM_STATUS",
        tableName: "已修正码表名称",
        style: "enum",
        owner: "数据治理组",
        status: "enabled",
        remark: "已修正说明",
      },
    });
  });
}

test("manual code table edit keeps the PUT contract and presents safe form-level failures", async ({ page }) => {
  const existing = {
    id: "42",
    tableCode: "DIM_EXISTING",
    tableName: "已有码表",
    style: "enum",
    owner: "维护组",
    status: "enabled",
    remark: "已有说明",
    updatedAt: "2026-10-29 08:00:00",
  };
  const api = await mockManualCodeTableApi(page, (_path, method, _payload, count) => {
    if (method !== "PUT") return null;
    if (count === 1) {
      return {
        status: 409,
        payload: { error: { code: "MANUAL_CODE_TABLE_ALREADY_EXISTS", message: "private duplicate code" } },
      };
    }
    if (count === 2) {
      return { status: 403, payload: { error: { code: "FORBIDDEN", message: "private permission detail" } } };
    }
    if (count === 3) {
      return { status: 500, payload: { error: { code: "INTERNAL_ERROR", message: "database credential detail" } } };
    }
    if (count === 4) return { abort: true };
    return null;
  }, [existing]);

  await openCodeTablePage(page, { width: 1280, height: 800 });
  const row = page.locator(".code-table-page table.dt tbody tr").filter({ hasText: "DIM_EXISTING" });
  await row.getByRole("button", { name: "编辑" }).click();
  const dialog = page.locator(".system-modal-card").filter({
    has: page.getByRole("heading", { name: "编辑码值表" }),
  });
  const tableCode = dialog.getByLabel("表编码");
  const tableName = dialog.getByLabel("表名称");
  const save = dialog.getByRole("button", { name: /保存修改|保存中/ });
  const summary = dialog.locator(".dap-ui-form-error-summary");

  await expect(tableCode).toHaveValue("DIM_EXISTING");
  await expect(tableName).toHaveValue("已有码表");
  await tableName.fill("修改后的码表");
  await save.click();
  await expect(summary).toContainText("当前数据存在冲突，请检查后重试。");
  await expect(summary).not.toContainText("private duplicate code");
  await expect(tableCode).not.toHaveAttribute("aria-invalid", "true");
  await expect(tableName).toHaveValue("修改后的码表");
  expect(api.saves[0]).toMatchObject({
    path: "/manual-code-tables/42",
    method: "PUT",
    payload: { tableCode: "DIM_EXISTING", tableName: "修改后的码表", style: "enum" },
  });

  await tableName.fill("继续保留的名称");
  await expect(summary).toContainText("当前数据存在冲突，请检查后重试。");
  await save.click();
  await expect(summary).toContainText("当前账号没有执行此操作的权限。");
  await expect(summary).not.toContainText("private permission detail");
  await expect(tableName).toHaveValue("继续保留的名称");

  await save.click();
  await expect(summary).toContainText("服务暂时不可用，请稍后重试。");
  await expect(summary).not.toContainText("database credential detail");
  await expect(tableName).toHaveValue("继续保留的名称");

  await save.click();
  await expect(summary).toContainText("网络连接失败，请检查网络后重试。");
  await expect(tableName).toHaveValue("继续保留的名称");
  expect(api.saves).toHaveLength(4);
  expect(api.saves.every((request) => request.method === "PUT" && request.path === "/manual-code-tables/42")).toBe(true);

  await save.click();
  await expect(dialog).toHaveCount(0);
  await expect.poll(() => api.saves.length).toBe(5);
  expect(api.saves[4]).toMatchObject({
    path: "/manual-code-tables/42",
    method: "PUT",
    payload: {
      tableCode: "DIM_EXISTING",
      tableName: "继续保留的名称",
      style: "enum",
      owner: "维护组",
      status: "enabled",
      remark: "已有说明",
    },
  });
});

for (const method of ["PATCH", "DELETE"]) {
  test(`manual table ${method} finishing after navigation only refreshes its current scope`, async ({ page }) => {
    test.skip(process.env["VITE_API_MODE"] !== "remote", "Uses remote manual tables.");
    const tables = ["1", "2"].map(id => ({
      id, tableCode: "HEADER_" + id, tableName: "Synthetic " + id, style: "enum", owner: "Tester",
      bindingState: "LEGACY", status: "enabled", remark: "",
    }));
    const entry = (id: string) => ({
      id: id + "1", code: "ENTRY_" + id, label: "Synthetic value " + id, description: "", status: "enabled",
    });
    await mockManualCodeTableApi(page, () => null, tables);
    const writes: string[] = [];
    const metrics: string[] = [];
    page.on("request", request => {
      const url = new URL(request.url());
      if (url.pathname === "/api/portal/readiness") metrics.push(url.searchParams.get("module") || "");
    });
    const reads: string[] = [];
    let release!: () => void;
    const defer = () => new Promise<void>(resolve => { release = resolve; });
    let wait = defer();
    await page.route("**/api/manual-code-tables/**", async route => {
      const request = route.request();
      const url = new URL(request.url());
      const path = url.pathname.slice("/api/manual-code-tables/".length);
      if (request.method() === method) {
        if (method === "PATCH") expect(request.postDataJSON()).toEqual({ status: "disabled" });
        writes.push(path);
        await wait;
        if (path.includes("items")) return route.fulfill({ json: { data: { ...entry("1"), status: "disabled" } } });
        if (method === "DELETE") tables.shift();
        else tables[0]!.status = "disabled";
        return route.fulfill({ json: { data: tables[0] } });
      }
      expect(request.method()).toBe("GET");
      if (path === "page") {
        const status = url.searchParams.get("status");
        reads.push("page/" + (status || "all"));
        if (!status) return route.fallback();
        const items = tables.filter(item => item.status === status);
        const disabled = tables.filter(item => item.status === "disabled").length;
        return route.fulfill({ json: { items, total: items.length, page: 1, pageSize: 20,
          stats: { total: 2, enabled: 2 - disabled, disabled, styleCount: 1 },
          facets: { styleTotal: items.length, styles: { enum: items.length }, statusTotal: 2, statuses: { enabled: 2 - disabled, disabled } },
        } });
      }
      reads.push(path);
      const data = entry(path.charAt(0));
      return route.fulfill({ json: path.endsWith("/page")
        ? { items: [data], total: 1, page: 1, pageSize: 20, stats: { total: 1 } } : { data } });
    });
    const row = (text: string) => page.getByRole("row").filter({ hasText: text });
    const modal = page.locator('[role="dialog"][aria-modal="true"]');
    const mutate = async (text: string, n: number) => {
      const action = method === "PATCH" ? "禁用" : n === 1 ? "查看" : "编辑";
      await row(text).getByRole("button", { name: action, exact: true }).click();
      if (method === "DELETE") await modal.locator(".danger-zone button").click();
      const confirm = page.getByRole("alertdialog");
      if (method === "DELETE") await confirm.getByRole("textbox").fill(text);
      await confirm.getByRole("button").filter({ hasText: /禁用|确认|确定/ }).last().click();
      await expect.poll(() => writes.length).toBe(n);
      await expect(confirm).toHaveCount(0);
      if (method === "DELETE") await page.keyboard.press("Escape");
      await expect(modal).toHaveCount(0);
    };
    const finish = async () => {
      const done = page.waitForResponse(r => r.request().method() === method);
      release();
      await done;
      await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
    };
    const back = () => page.getByRole("button", { name: "返回码值表列表" }).click();
    try {
      await openCodeTablePage(page, { width: 1366, height: 920 });
      await row("HEADER_1").getByRole("button", { name: "查看" }).click();
      await mutate("ENTRY_1", 1);
      await back();
      await row("HEADER_2").getByRole("button", { name: "查看" }).click();
      await expect(row("ENTRY_2")).toBeVisible();
      if (method === "DELETE") {
        await row("ENTRY_2").getByRole("button", { name: "查看" }).click();
        await expect(modal).toContainText("ENTRY_2");
      }
      const previous = reads.slice();
      await finish();
      if (method === "DELETE") {
        await expect(modal).toContainText("ENTRY_2");
        await page.keyboard.press("Escape");
      }
      await expect(row("ENTRY_2")).toBeVisible();
      expect(reads).toEqual(previous);
      expect(metrics).toEqual(["codeTable"]);
      await back();
      wait = defer();
      await mutate("HEADER_1", 2);
      if (method === "DELETE") {
        await row("HEADER_2").getByRole("button", { name: "编辑" }).click();
        await modal.getByLabel("表名称").fill("Unsaved name");
      } else {
        await page.locator(".sidebar").getByRole("button", { name: /^禁用/ }).click();
        await expect(row("HEADER_2")).toHaveCount(0);
        await expect.poll(() => reads.at(-1)).toBe("page/disabled");
      }
      const prior = reads.length;
      await finish();
      await expect.poll(() => reads.length).toBe(prior + 1);
      if (method === "DELETE") {
        await expect(page.locator("main tbody")).not.toContainText("HEADER_1");
        await expect(modal.getByLabel("表名称")).toHaveValue("Unsaved name");
      } else {
        await expect(row("HEADER_1")).toBeVisible();
        await expect(row("HEADER_2")).toHaveCount(0);
      }
      expect(reads.slice(prior)).toEqual([method === "DELETE" ? "page/all" : "page/disabled"]);
      const suffix = method === "DELETE" ? "" : "/status";
      expect(writes).toEqual(["1/items/11" + suffix, "1" + suffix]);
      expect(metrics).toEqual(["codeTable", "codeTable"]);
    } finally {
      release();
    }
  });
}

test("manual value mutation refreshes a later visit to the same table without reopening its old modal", async ({ page }) => {
  test.skip(process.env["VITE_API_MODE"] !== "remote", "Uses remote table pages.");
  const row = { id: "5", tableCode: "TYPE_A", tableName: "Type A", owner: "Test", style: "enum", status: "enabled" };
  const entry = { id: "9", code: "CODE_A", label: "Synthetic", status: "enabled" };
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  let reads = 0;
  let metrics = 0;
  await mockManualCodeTableApi(page, () => null, [row]);
  page.on("request", request => {
    if (new URL(request.url()).pathname === "/api/portal/readiness") metrics++;
  });
  await page.route("**/api/manual-code-tables/5/items/**", async route => {
    if (route.request().method() === "PATCH") {
      await pending;
      entry.status = "disabled";
      return route.fulfill({ json: { data: entry } });
    }
    reads++;
    return route.fulfill({ json: { items: [entry], total: 1, page: 1, pageSize: 20, stats: { total: 1 } } });
  });
  const open = () => page.getByRole("row").filter({ hasText: "TYPE_A" }).getByRole("button", { name: "查看" }).click();
  const action = (name: string) => page.getByRole("row").filter({ hasText: "CODE_A" }).getByRole("button", { name, exact: true });
  try {
    await openCodeTablePage(page, { width: 1366, height: 920 });
    await open();
    await action("禁用").click();
    const started = page.waitForRequest(r => r.method() === "PATCH");
    await page.getByRole("alertdialog").getByRole("button").filter({ hasText: /禁用|确认|确定/ }).last().click();
    await started;
    await page.getByRole("button", { name: "返回码值表列表" }).click();
    await open();
    await expect(action("禁用")).toBeVisible();
    expect(reads).toBe(2);
    release();
    await expect(action("启用")).toBeVisible();
    expect(reads).toBe(3);
    expect(metrics).toBe(1);
    await expect(page.getByRole("alertdialog")).toHaveCount(0);
  } finally {
    release();
  }
});

for (const target of ["filtered header", "open value", "pending value"]) {
  test("manual status commit refreshes the " + target, async ({ page }) => {
    test.skip(process.env["VITE_API_MODE"] !== "remote", "Remote status and detail contract.");
    const header = { id: "5", tableCode: "TYPE_A", tableName: "Type A", owner: "Test", style: "enum", status: "enabled" };
    const entry = { id: "9", code: "CODE_A", label: "Synthetic", status: "enabled" };
    const table = target === "filtered header";
    await mockManualCodeTableApi(page, () => null, [header]);
    let commit!: () => void;
    let finishRead!: () => void;
    const write = new Promise<void>(resolve => { commit = resolve; });
    const read = new Promise<void>(resolve => { finishRead = resolve; });
    let refreshed = false;
    let detailReads = 0;
    await page.route("**/api/manual-code-tables/**", async route => {
      const req = route.request();
      const url = new URL(req.url());
      if (req.method() === "PATCH") {
        await write;
        const data = table ? header : entry;
        data.status = "disabled";
        return route.fulfill({ json: { data } });
      }
      if (url.pathname.endsWith("/items/9")) {
        const data = { ...entry };
        detailReads++;
        if (target === "pending value" && detailReads === 1) await read;
        return route.fulfill({ json: { data } });
      }
      if (url.pathname.endsWith("/items/page")) {
        if (entry.status === "disabled") refreshed = true;
        return route.fulfill({ json: { items: [entry], total: 1, page: 1, pageSize: 20, stats: { total: 1 } } });
      }
      if (header.status === "disabled" && url.pathname.endsWith("/page")) {
        expect(url.searchParams.get("status")).toBe("enabled");
        refreshed = true;
        return route.fulfill({ json: { items: [], total: 0, page: 1, pageSize: 20,
          stats: { total: 1, enabled: 0, disabled: 1, styleCount: 1 },
          facets: { styleTotal: 0, styles: {}, statusTotal: 1, statuses: { enabled: 0, disabled: 1 } } } });
      }
      return route.fallback();
    });
    const action = (key: string, name: string) =>
      page.getByRole("row").filter({ hasText: key }).getByRole("button", { name, exact: true });
    try {
      await openCodeTablePage(page, { width: 1366, height: 920 });
      if (table) {
        const filter = page.waitForResponse(r => new URL(r.url()).searchParams.get("status") === "enabled");
        await page.locator(".sidebar").getByRole("button", { name: /^启用/ }).click();
        await filter;
      } else {
        await action("TYPE_A", "查看").click();
      }
      const key = table ? "TYPE_A" : "CODE_A";
      await action(key, "禁用").click();
      const started = page.waitForRequest(r => r.method() === "PATCH");
      await page.getByRole("alertdialog").getByRole("button").filter({ hasText: /禁用|确认|确定/ }).last().click();
      await started;
      const opened = page.waitForRequest(r => new URL(r.url()).pathname.endsWith(table ? "/items/page" : "/items/9"));
      await action(key, "查看").click();
      await opened;
      const detail = table ? page.locator(".code-table-page details .indicator-detail-grid").first()
        : page.locator('[role="dialog"][aria-modal="true"]');
      if (target !== "pending value") await expect(detail).toContainText("启用");
      commit();
      await expect.poll(() => refreshed).toBe(true);
      await expect(detail).toContainText("禁用");
      if (target === "pending value") {
        await page.keyboard.press("Escape");
        await expect(detail).toHaveCount(0);
        await action(key, "查看").click();
        await expect.poll(() => detailReads).toBe(2);
        finishRead();
        await expect(detail).toContainText("禁用");
        await expect(detail).not.toContainText("启用");
      }
    } finally {
      commit();
      finishRead();
    }
  });
}
