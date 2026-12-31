import { expect, test, type Page } from "@playwright/test";
import { observeLocaleSwitch } from "./fixtures/locale-switch";

test.beforeEach(async ({ page }) => {
  test.skip(process.env["VITE_API_MODE"] !== "remote", "Governance registration uses the remote API.");
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/me") return route.fulfill({ json: { data: {
      role: "admin", user: "admin", permissions: ["code_table:read", "code_table:write", "asset:read", "lineage:read", "operation_log:read"],
    } } });
    if (path === "/api/system/public-config") return route.fulfill({ json: { data: { site: { show_footer_external_links: true } } } });
    if (path === "/api/public-catalog/config") return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
    if (path === "/api/manual-code-tables/registrations/page") return route.fulfill({ json: {
      items: [], total: 0, page: 1, pageSize: 20,
      stats: { total: 0, enabled: 0, disabled: 0, styleCount: 0, bound: 0, legacy: 0, standards: 0 },
      facets: { styleTotal: 0, statusTotal: 0, styles: {}, statuses: { enabled: 0, disabled: 0 } },
    } });
    return route.fulfill({ json: { items: [], hasMore: false } });
  });
});

test("Remote: governance registration keeps its draft, validation and asset search across language changes", async ({ page }) => {
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.goto("/code-table-maintenance");
  await page.getByRole("button", { name: "登记物理资产", exact: true }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("查找数仓资产").fill("prod.dim_地区");
  await dialog.getByRole("combobox", { name: "码表分类" }).click();
  await page.getByRole("option", { name: "业务码表" }).click();
  await dialog.getByRole("combobox", { name: "维护方式" }).click();
  await page.getByRole("option", { name: "待核实" }).click();
  await dialog.getByLabel("码表用途").fill("业务枚举 / V2");
  await dialog.getByRole("button", { name: "确认保存" }).click();
  await expect(dialog.getByRole("alert")).toHaveText("请填写操作原因。");
  await page.waitForLoadState("networkidle");
  await switchLocale("en-US", async () => {
    await expect(dialog.getByRole("heading", { name: "Register physical asset" })).toBeVisible();
    await expect(dialog.getByRole("alert")).toHaveText("Enter a reason for this change.");
    await expect(dialog.getByRole("combobox", { name: "Code table classification" })).toContainText("Business code table");
    await expect(dialog.getByRole("combobox", { name: "Maintenance source" })).toContainText("Pending verification");
    await expect(dialog.getByLabel("Code table purpose")).toHaveValue("业务枚举 / V2");
    await expect(dialog.getByLabel("Find a warehouse asset")).toHaveValue("prod.dim_地区");
  }, { modalOpen: true });
});

test("Remote: candidate classification switches language and preserves unknown history codes", async ({ page }) => {
  const candidate = {
    key: "region", sourceTable: "dim_地区", sourceAssetId: 1, relationCount: 0, reviewState: "CONFIRMED",
    version: 2, canConfirm: true, classification: "STATIC_REFERENCE", evidenceRevision: "rev-2",
  };
  await page.route(url => url.pathname.startsWith("/api/reference-candidates"), route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/decision")) return route.fulfill({ json: { data: {} } });
    if (path.endsWith("/history")) return route.fulfill({ json: { data: { total: 1, items: [
      { version: 1, classification: "LEGACY_REFERENCE", reason: "历史原因", actor: "admin", assetId: 1 },
    ] } } });
    if (path.endsWith("/region")) return route.fulfill({ json: { data: { ...candidate, evidence: [] } } });
    return route.fulfill({ json: { data: { items: [candidate], total: 1, state: "READY", scope: null } } });
  });
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.goto("/code-table-maintenance");
  await page.getByRole("button", { name: "静态来源候选" }).click();
  await page.getByRole("button", { name: candidate.sourceTable }).click();
  await expect(page.getByText(/静态参考表/)).toBeVisible();
  await page.getByRole("button", { name: "治理历史" }).click();
  await expect(page.getByRole("button", { name: /版本 1 · LEGACY_REFERENCE/ })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await switchLocale("en-US", async () => {
    await expect(page.getByText(/Confirmed · Static reference table/)).toBeVisible();
    await expect(page.getByRole("button", { name: /Version 1 · LEGACY_REFERENCE/ })).toBeVisible();
  });
  await page.getByRole("button", { name: "Confirm classification" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("combobox", { name: "Source classification" }).click();
  await page.getByRole("option", { name: "External input" }).click();
  await dialog.getByLabel("Reason for the decision").fill("人工核实");
  const decision = page.waitForRequest(request => request.url().endsWith("/region/decision") && request.method() === "PUT");
  await dialog.getByRole("button", { name: "Confirm and save" }).click();
  expect((await decision).postDataJSON()).toMatchObject({ classification: "EXTERNAL_INPUT", reason: "人工核实" });
});

function boundRegistration(tableId: number, assetId: number) {
  return {
    tableId, assetId, tableCode: "CODE_" + tableId, tableName: "Example " + tableId, status: "enabled",
    bindingState: "BOUND", version: 3, governanceKind: "BUSINESS_CODE", maintenanceSourceKind: "UNKNOWN",
    identity: { assetId, sourceKey: "fixture", schema: "sales", assetType: "table",
      externalId: "table_" + assetId, tableName: "wide_" + assetId },
  };
}

test("Remote: registered columns page independently from governance history", async ({ page }) => {
  const switchLocale = await observeLocaleSwitch(page, true);
  const registration = boundRegistration(8, 42);
  const reads: string[] = [];
  const register = "/api/manual-code-tables/registrations";
  const versionQueries: string[] = [];
  const valueReads: string[] = [];
  await page.route(url => url.pathname.startsWith("/api/manual-code-tables/") || url.pathname.startsWith("/api/assets/"), route => {
    const { pathname, searchParams } = new URL(route.request().url());
    const number = Number(searchParams.get("page") || "1");
    if (pathname === register + "/page") return route.fulfill({ json: {
      items: [{ ...registration, id: "8", governance: registration, style: "enum" }], total: 1, page: 1, pageSize: 20,
      stats: { total: 1, enabled: 1, disabled: 0, styleCount: 1, bound: 1, legacy: 0, standards: 0 },
      facets: { styleTotal: 1, statusTotal: 1, styles: { enum: 1 }, statuses: { enabled: 1, disabled: 0 } },
    } });
    if (pathname.endsWith("/items/page")) {
      const keyword = searchParams.get("keyword") || "";
      valueReads.push(keyword + "/" + number);
      return route.fulfill({ json: {
        items: [{ id: String(number), code: "LEVEL_" + number, label: "level " + number, status: "enabled" }],
        total: keyword ? 2 : 3, stats: { total: 3 }, page: number, pageSize: 1,
      } });
    }
    if (pathname === register + "/8") {
      reads.push("registration");
      return route.fulfill({ json: { data: registration } });
    }
    if (pathname === register + "/8/standards") {
      versionQueries.push(searchParams.get("page") + "/" + searchParams.get("pageSize"));
      return route.fulfill({ json: {
        items: [{ id: number, edition: "edition-" + number, status: "active", evidenceRef: "note-" + number }],
        page: number, pageSize: 1, hasMore: number < 2,
      } });
    }
    if (pathname === register + "/8/history") {
      reads.push("history" + number);
      return route.fulfill({ json: { items: [{ id: number, summary: "change-" + number, version: 4 - number }], hasMore: number < 2 } });
    }
    reads.push(pathname + "/" + searchParams.get("view") + "/" + number + "/" + searchParams.get("pageSize"));
    if (pathname !== "/api/assets/42/catalog") return route.fulfill({ status: 400, json: {} });
    const items = Array.from({ length: number === 1 ? 20 : 1 }, (_, i) => ({
      fieldId: 20 * (number - 1) + i + 1, assetId: 42, name: "field_" + number + "_" + i, type: "INTEGER",
      cn: "字段", pk: i === 0, part: false, nullable: false,
    }));
    return route.fulfill({ json: { assetId: 42, name: "wide_42", items, page: number, pageSize: 20, total: 21 } });
  });
  await page.goto("/code-table-maintenance");
  await page.locator(".governance-table tr").filter({ hasText: "wide_42" }).getByRole("button").first().click();
  await expect(page.getByRole("heading", { name: "表结构 · 21 个字段" })).toBeVisible();
  await expect(page.getByText("field_1_19", { exact: true })).toBeVisible();
  await expect(page.getByText("field_2_0", { exact: true })).toHaveCount(0);
  await expect(page.getByText(/note-1/)).toBeVisible();
  expect(versionQueries).toEqual(["1/20"]);
  expect(valueReads).toEqual([]);
  await page.getByRole("navigation", { name: /标准/ }).getByRole("button", { name: "下一页" }).click();
  await expect(page.getByText(/note-2/)).toBeVisible();
  await page.getByRole("button", { name: "更早记录" }).click();
  await expect(page.getByText("change-2 · v2")).toBeVisible();
  await page.getByRole("navigation", { name: "物理字段结构" }).getByRole("button", { name: "下一页" }).click();
  await expect(page.getByText("field_2_0", { exact: true })).toBeVisible();
  await switchLocale("en-US", async () => {
    await expect(page.getByRole("heading", { name: "Table structure · 21 fields" })).toBeVisible();
    await expect(page.getByText("change-2 · v2")).toBeVisible();
    await expect(page.getByText("field_2_0", { exact: true })).toBeVisible();
  });
  expect(versionQueries).toEqual(["1/20", "2/1"]);
  await expect(page.getByText(/note-2/)).toBeVisible();
  expect(valueReads).toEqual([]);
  const summary = page.locator(".code-table-page details > summary").last();
  await summary.press("Enter");
  await expect(page.getByText("LEVEL_1", { exact: true })).toBeVisible();
  const search = page.getByLabel("Search code entries", { exact: true });
  await search.fill("level");
  await expect.poll(() => valueReads).toEqual(["/1", "level/1"]);
  await page.getByRole("navigation", { name: "Code entry pagination" }).getByRole("button", { name: "Next" }).click();
  const second = page.getByText("LEVEL_2", { exact: true });
  await expect(second).toBeVisible();
  await summary.click();
  await expect(second).toBeHidden();
  await summary.press("Space");
  await expect(second).toBeVisible();
  await expect(search).toHaveValue("level");
  await expect(page.getByText(/note-2/)).toBeVisible();
  expect(valueReads).toEqual(["/1", "level/1", "level/2"]);
  expect(reads.sort()).toEqual(["registration", "history1", "history2",
    "/api/assets/42/catalog/manual/1/20", "/api/assets/42/catalog/manual/2/20"].sort());
});

async function mockRegisteredMapping(page: Page) {
  const requests: string[] = [];
  const saves: unknown[] = [];
  let registrationReads = 0;
  const mapping = { tablePk: 31, sourceTable: "SRC", sourceField: "SKU",
    targetTable: "DWF", targetField: "sku_id", rule: "direct" };
  await page.route(url => url.pathname.startsWith("/api/"), route => {
    const request = route.request();
    const { pathname: path, searchParams: params } = new URL(request.url());
    const send = (json: object) => route.fulfill({ json });
    if (path === "/api/auth/me") return send({ data: {
      role: "admin", user: "tester", permissions: ["field_mapping:read", "field_mapping:write",
        "code_table:read", "code_table:write", "asset:read", "system:menu:read"],
    } });
    if (path === "/api/field-mappings/source-systems") return send({
      page: 1, pageSize: 20, total: 1,
      items: [{ id: "1", sourceSystemId: "1", name: "Example", systemCode: "SYS" }],
    });
    if (path === "/api/field-mappings/stats") return send({
      sourceSystemCount: 1, sourceTableCount: 1, fieldCount: 1, mappedFieldCount: 1, unmappedFieldCount: 0,
      configuredTableCount: 1, incompleteTableCount: 0, emptyCommentCount: 0, coverage: 100, tableConfigCoverage: 100,
    });
    if (path === "/api/field-mappings/fields") return send({
      page: 1, pageSize: 50, total: 1, items: [{ tablePk: 31, fieldPk: 17, sourceSystemId: "1",
        upstreamSystemId: "1", srcSystem: "Example", srcTable: "SRC", srcField: "SKU", srcType: "VARCHAR",
        srcComment: "sku", targetLayer: "DWF", targetTable: "DWF", targetField: "sku_id", mappingRule: "direct" }],
    });
    if (path === "/api/field-mappings/fields/17/references") return send({
      mapping, mappingRevision: "rev-1", items: [], hasMore: false,
    });
    if (path.startsWith("/api/field-mappings/fields/17/references/") && request.method() === "PUT") {
      saves.push(request.postDataJSON());
      return send({});
    }
    if (path === "/api/manual-code-tables/registrations") {
      registrationReads++;
      return send({ items: [boundRegistration(8, 42), boundRegistration(9, 43)], total: 2 });
    }
    if (path.endsWith("/standards")) {
      requests.push(path);
      return send({ items: [] });
    }
    if (path.startsWith("/api/assets/") && path.endsWith("/catalog") && params.get("view") === "mapping") {
      const assetId = Number(path.split("/")[3]);
      const number = Number(params.get("page"));
      const keyword = params.get("keyword") || "";
      requests.push([assetId, number, params.get("pageSize"), keyword].join("/"));
      if (keyword === "missing") return route.fulfill({
        status: 404, json: { error: { message: "Fixture asset no longer exists" } },
      });
      const total = keyword || assetId === 43 ? 1 : 21;
      return send({ assetId, name: "wide_" + assetId, total, page: number, pageSize: 20, items: Array.from({ length: number === 1 ? Math.min(total, 20) : 1 },
        (_, i) => ({ assetId, fieldId: number === 2 || keyword ? 21 : i + 1,
          name: number === 2 || keyword ? "sku" : i ? "col_" + i : " ", cn: "" })) });
    }
    if (path.startsWith("/api/assets/")) requests.push(path);
    return route.fallback();
  });
  return { requests, saves, mapping, registrationReads: () => registrationReads };
}

test("Remote: registered mapping fields keep a selection across pages and reset on asset change", async ({ page }) => {
  const { requests, saves, registrationReads } = await mockRegisteredMapping(page);
  await page.goto("/field-mapping?tab=field&tablePk=31");
  await page.getByRole("button", { name: "辅助引用" }).click();
  const dialog = page.getByRole("dialog");
  const asset = dialog.getByRole("combobox", { name: "已登记资产" });
  const field = dialog.getByRole("combobox", { name: "辅助字段" });
  const search = dialog.getByRole("searchbox", { name: "查找辅助字段" });
  await asset.click();
  await page.getByRole("option", { name: /wide_42/ }).click();
  await dialog.getByRole("button", { name: "下一页" }).click();
  await field.click();
  await page.getByRole("option", { name: "sku #21" }).click();
  await dialog.getByRole("button", { name: "上一页" }).click();
  await expect(dialog.getByRole("button", { name: "下一页" })).toBeEnabled();
  await expect(field).toContainText("sku #21");
  await search.fill("sku");
  await expect.poll(() => requests.includes("42/1/20/sku")).toBe(true);
  await expect(field).toContainText("sku #21");
  await asset.click();
  await page.getByRole("option", { name: /wide_43/ }).click();
  await expect(search).toHaveValue("");
  await expect(field).toContainText("整表引用");
  await expect.poll(() => requests.includes("43/1/20/")).toBe(true);
  await dialog.getByLabel("加工说明").fill("join");
  await search.fill("missing");
  await expect(dialog.getByRole("alert")).toContainText("Fixture asset no longer exists");
  await expect(dialog.getByRole("button", { name: "保存辅助引用" })).toBeDisabled();
  await search.clear();
  await dialog.getByRole("button", { name: "保存辅助引用" }).click();
  await expect.poll(() => saves.length).toBe(1);
  await expect.poll(registrationReads).toBe(2);
  expect(saves[0]).toMatchObject({ tableId: 9, assetId: 43, fieldId: null, registrationVersion: 3 });
  expect(requests.sort()).toEqual(["42/1/20/", "42/2/20/", "42/1/20/", "42/1/20/sku", "43/1/20/", "43/1/20/missing", "43/1/20/",
    "/api/manual-code-tables/registrations/8/standards", "/api/manual-code-tables/registrations/9/standards"].sort());
});

test("Remote: revoking an uncertain write retires only its own retry ID", async ({ page }) => {
  const { mapping } = await mockRegisteredMapping(page);
  const base = "/api/field-mappings/fields/17/references";
  const puts: string[] = [];
  const revoked: string[] = [];
  const unrelated = "20000000-1111-2222-3333-444444444444";
  let rejectDelete = true;
  await page.route(url => url.pathname.startsWith(base), route => {
    const request = route.request();
    const { pathname, searchParams } = new URL(request.url());
    const fail = () => route.fulfill({ status: 503, json: { error: { message: "retry" } } });
    if (request.method() === "PUT") {
      puts.push(pathname.slice(base.length + 1));
      return puts.length < 4 ? fail() : route.fulfill({ json: {} });
    }
    if (request.method() === "DELETE") {
      const id = pathname.slice(base.length + 1);
      if (id === puts[0] && rejectDelete) {
        rejectDelete = false;
        return fail();
      }
      revoked.push(id);
      return route.fulfill({ json: {} });
    }
    const second = searchParams.get("page") === "2";
    const items = second && puts[0] ? [unrelated, puts[0]].map(id => ({
      id, fieldPk: 17, mapping, mappingAvailable: true, assetId: 43, assetName: "wide_43",
      sourceRole: "AUX_LOOKUP", status: revoked.includes(id) ? "REVOKED" : "ACTIVE",
      processingNote: id === unrelated ? "other" : "retry test",
    })) : [];
    return route.fulfill({ json: { mapping, mappingRevision: "rev-1", items, hasMore: !second } });
  });
  await page.goto("/field-mapping?tab=field&tablePk=31");
  await page.getByRole("button", { name: "辅助引用" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("combobox", { name: "已登记资产" }).click();
  await page.getByRole("option", { name: /wide_43/ }).click();
  const note = dialog.getByLabel("加工说明");
  await note.fill("retry test");
  const save = dialog.getByRole("button", { name: "保存辅助引用" });
  await save.click();
  await expect(dialog.getByRole("alert")).toBeVisible();
  await dialog.getByRole("button", { name: "下一页" }).click();
  const revoke = async (text: string) => {
    await dialog.getByRole("article").filter({ hasText: text }).getByRole("button", { name: "撤销引用" }).click();
    await page.getByRole("button", { name: "确认撤销" }).click();
  };
  await revoke("other");
  await expect.poll(() => revoked).toEqual([unrelated]);
  await save.click();
  await expect.poll(() => puts.length).toBe(2);
  await revoke("retry test");
  await expect.poll(() => rejectDelete).toBe(false);
  await save.click();
  await expect.poll(() => puts.length).toBe(3);
  expect(puts).toEqual([puts[0], puts[0], puts[0]]);
  await revoke("retry test");
  await expect.poll(() => revoked).toEqual([unrelated, puts[0]]);
  await expect(note).toHaveValue("retry test");
  await save.click();
  await expect.poll(() => puts.length).toBe(4);
  expect(puts[3]).not.toBe(puts[0]);
  await expect(note).toHaveValue("");
});

for (const outcome of ["UNBOUND", "REVOKED", "MOVED"] as const) {
  test(`Remote: partial reference writes recheck a terminal ${outcome} row before retry`, async ({ page }) => {
    const { mapping } = await mockRegisteredMapping(page);
    const base = "/api/field-mappings/fields/17/references";
    const puts: string[] = [];
    let status = outcome === "UNBOUND" ? "UNBOUND" : "ACTIVE";
    let lostRead = false;
    await page.route(url => url.pathname.startsWith(base), route => {
      const request = route.request();
      const { pathname, searchParams } = new URL(request.url());
      const fail = (code = 503) => route.fulfill({ status: code, json: { error: { message: "fixture" } } });
      if (request.method() === "PUT") {
        puts.push(pathname.slice(base.length + 1));
        if (puts.length === 1) return fail();
        if (puts[1] !== puts[0] && status === "UNBOUND") return fail(409);
        return route.fulfill({ json: {} });
      }
      if (request.method() === "DELETE") {
        status = "REVOKED";
        lostRead = true;
        return fail();
      }
      if (lostRead) {
        lostRead = false;
        return fail();
      }
      const number = Number(searchParams.get("page"));
      const moved = outcome === "MOVED" && status === "REVOKED";
      const other = moved && number === 2;
      return route.fulfill({ json: { mapping, mappingRevision: "rev-1", hasMore: number < (moved ? 3 : 2), items: number > 1 ? [{
        id: other ? "00000000-0000-0000-0000-000000000000" : puts[0],
        fieldPk: 17, mapping, mappingAvailable: true, assetId: 43, assetName: "wide_43",
        sourceRole: "AUX_LOOKUP", status: other ? "ACTIVE" : status, processingNote: other ? "other" : "check",
      }] : [] } });
    });
    await page.goto("/field-mapping?tab=field&tablePk=31");
    await page.getByRole("button", { name: "辅助引用" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("combobox", { name: "已登记资产" }).click();
    await page.getByRole("option", { name: /wide_43/ }).click();
    const note = dialog.getByLabel("加工说明");
    const save = dialog.getByRole("button", { name: "保存辅助引用" });
    await note.fill("check");
    await save.click();
    await expect(dialog.getByRole("alert")).toBeVisible();
    await dialog.getByRole("button", { name: "下一页" }).click();
    if (outcome !== "UNBOUND") {
      await dialog.getByRole("button", { name: "撤销引用" }).click();
      await page.getByRole("button", { name: "确认撤销" }).click();
      const retry = dialog.getByRole("button", { name: "重新加载辅助引用" });
      await expect(retry).toBeVisible();
      await expect(save).toBeDisabled();
      await retry.click();
    }
    if (outcome === "MOVED") {
      await expect(dialog.getByRole("article")).toContainText("other");
      await expect(dialog.getByRole("button", { name: "重试撤销" })).toBeVisible();
      await expect(save).toBeDisabled();
      await expect(note).toHaveValue("check");
      await dialog.getByRole("button", { name: "下一页" }).click();
    }
    await expect(dialog.getByRole("article")).toContainText(outcome === "UNBOUND" ? "登记已解绑" : "已撤销");
    await expect(note).toHaveValue("check");
    await save.click();
    await expect.poll(() => puts.length).toBe(2);
    expect(puts[1]).not.toBe(puts[0]);
    if (outcome === "UNBOUND") await expect(dialog.getByRole("alert")).toBeVisible();
    await expect(note).toHaveValue(outcome === "UNBOUND" ? "check" : "");
  });
}

test("Remote: registration edits use the exact header and physical field IDs", async ({ page }) => {
  await editRegistration(page, "WIDE");
});

test("Remote: overlapping asset and revision numbers preserve fields and cancel stale page recovery", async ({ page }) => {
  await page.route(url => url.pathname === "/api/auth/me", route => route.fulfill({ json: { data: {
    role: "admin", user: "admin", permissions: ["code_table:read", "code_table:write", "asset:read", "field_mapping:read"],
  } } }));
  await editRegistration(page, 1);
});

async function editRegistration(page: Page, assetId: 1 | "WIDE") {
  const high = "9007199254740993";
  const base = "/api/manual-code-tables/registrations";
  const identity = { assetId, tableName: "dim_exact", sourceKey: "demo", schema: "shop" };
  let releaseFields!: () => void;
  const pendingFields = new Promise<void>(done => { releaseFields = done; });
  const registration = {
    tableId: "WIDE", tableName: "精确编号", tableCode: "REF_TEST", status: "enabled", identity,
    bindingState: "BOUND", version: 1, governanceKind: "HIERARCHY", maintenanceSourceKind: "UPSTREAM",
    maintainer: "tester", purpose: "之前",
  };
  const changed: string[] = [];
  const fields: string[] = [];
  const unbound = { ...registration, version: 3, identity: null, bindingState: "UNBOUND" };
  let reads = 0;
  let entries = 0;
  let releaseRetry!: () => void;
  let releaseUnbind!: () => void;
  const retry = new Promise<void>(done => { releaseRetry = done; });
  const unbinding = new Promise<void>(done => { releaseUnbind = done; });
  const wire = (data: unknown) => ({
    contentType: "application/json", body: JSON.stringify(data).replaceAll('"WIDE"', high),
  });
  await page.route(url => url.pathname.endsWith("/items/page"), route => {
    entries++;
    return route.fulfill(wire({ page: 1, pageSize: 20, total: 0, items: [], stats: { total: 0 } }));
  });
  await page.route(url => url.pathname.startsWith(base) || url.pathname.endsWith("/catalog"), async route => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "PATCH") {
      changed.push(url.pathname);
      return route.fulfill(wire({ data: { ...registration, version: 2 } }));
    }
    if (req.method() === "POST" && url.pathname === base + "/" + high + "/unbind") {
      changed.push(url.pathname);
      return route.fulfill(wire({ data: unbound }));
    }
    // The unbound row has left the current list filter.
    if (url.pathname === base + "/page" && changed.length === 2) return route.fallback();
    if (url.pathname === base + "/page") return route.fulfill(wire({
      items: [{ id: high, tableCode: "REF_TEST", tableName: "精确编号", status: "enabled", style: "custom",
        bindingState: "BOUND", governance: registration }],
      total: 1, page: 1, pageSize: 20,
      stats: { total: 1, enabled: 1, disabled: 0, styleCount: 1, bound: 1, legacy: 0, standards: 0 },
      facets: { styleTotal: 1, statusTotal: 1, styles: { HIERARCHY: 1 }, statuses: { enabled: 1, disabled: 0 } },
    }));
    if (url.pathname === base + "/" + high) {
      reads++;
      if (reads === 2) return route.fulfill({ status: 503, json: {} });
      if (reads === 3) await retry;
      if (reads === 4) await unbinding;
      const latest = changed.length === 2 ? unbound : { ...registration, version: 2, purpose: "更新" };
      return route.fulfill(wire({ data: changed.length ? latest : registration }));
    }
    if (url.pathname.endsWith("/standards")) return route.fulfill(wire({ items: [] }));
    if (url.pathname.endsWith("/catalog")) {
      const number = Number(url.searchParams.get("page"));
      fields.push(url.pathname + "?" + url.searchParams.get("view") + "/" + number);
      if (number === 2 && fields.length === 4) {
        await pendingFields;
        return route.fulfill(wire({ assetId, name: "dim_exact", page: 2, pageSize: 1, total: 1, items: [] }));
      }
      return route.fulfill(wire({
        assetId, name: "dim_exact", schema: "shop", page: number, pageSize: 1, total: 2,
        items: [{ assetId, fieldId: number === 1 ? 1 : "WIDE", name: "exact_field_" + number, type: "int",
          nullable: false, pk: true, part: false }],
      }));
    }
    return route.fallback();
  });
  await page.goto("/code-table-maintenance");
  await page.locator(".governance-table tr").filter({ hasText: "dim_exact" }).getByRole("button").first().click();
  const link = page.getByRole("link", { name: "查看数仓资产详情" });
  const header = page.getByText("dim_exact · 登记 #" + high, { exact: true });
  const field = page.getByText("exact_field_2", { exact: true });
  const expected = [1, 2].map(n => "/api/assets/" + (assetId === 1 ? 1 : high) + "/catalog?manual/" + n);
  const nav = page.getByRole("navigation", { name: "物理字段结构" });
  await expect(header).toBeVisible();
  await expect(link).toBeVisible();
  await expect(page.getByText("exact_field_1", { exact: true })).toBeVisible();
  await nav.getByRole("button", { name: "下一页" }).click();
  await expect(field).toBeVisible();
  await expect(page.locator("tr").filter({ has: field })).toContainText(high);
  expect(fields).toEqual(expected);
  await page.getByRole("button", { name: "编辑治理信息", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("码表用途").fill("更新");
  await dialog.getByLabel("操作原因").fill("核对登记");
  await dialog.getByRole("button", { name: "确认保存" }).click();
  await expect.poll(() => changed).toEqual([base + "/" + high]);
  await expect(dialog).toBeHidden();
  const error = page.getByRole("alert").filter({ hasText: "治理信息读取失败" });
  await error.getByRole("button").click();
  try {
    await expect.poll(() => reads).toBe(3);
    await expect.soft(link).toHaveCount(0, { timeout: 1000 });
    await expect.soft(header).toHaveCount(0, { timeout: 1000 });
    expect.soft(entries).toBe(0);
    expect.soft(fields).toEqual(expected);
  } finally {
    releaseRetry();
  }
  await expect(page.getByText("更新", { exact: true })).toBeVisible();
  await expect(field).toBeVisible();
  await expect(link).toBeVisible();
  if (assetId === 1) {
    // The second page disappears while an unbind is being confirmed.
    await nav.getByRole("button", { name: "上一页" }).click();
    await nav.getByRole("button", { name: "下一页" }).click();
    expected.push(...expected);
    await expect.poll(() => fields).toEqual(expected);
  }
  await page.getByRole("button", { name: "解除绑定", exact: true }).click();
  await dialog.getByLabel("操作原因").fill("解除物理关联");
  await dialog.getByRole("button", { name: "确认保存" }).click();
  try {
    await expect.poll(() => reads).toBe(4);
    releaseFields();
    await expect.soft(link).toHaveCount(0, { timeout: 1000 });
    await expect.soft(field).toHaveCount(0);
    expect.soft(entries).toBe(0);
  } finally {
    releaseFields();
    releaseUnbind();
  }
  await expect(page.getByText(/治理关联已解除/)).toBeVisible();
  await expect(link).toHaveCount(0);
  await expect(header).toHaveCount(0);
  await expect.poll(() => entries).toBe(1);
  await expect(page.locator(".code-table-page details").last()).toHaveAttribute("open", "");
  expect(fields).toEqual(expected);
}

test("Remote: retrying an unavailable registration picker preserves draft and query", async ({ page }) => {
  await page.clock.install();
  const seen: string[] = [];
  await page.route(url => url.pathname.endsWith("/registrations/assets"), route => {
    const q = new URL(route.request().url()).searchParams.get("q") || "";
    if (q) seen.push(q);
    if (q === "dim_exact") {
      if (seen.length === 1) return route.fulfill({ status: 503, json: { error: { message: "offline" } } });
    }
    return route.fulfill({ json: { items: [], hasMore: false } });
  });
  await page.goto("/code-table-maintenance");
  await page.getByRole("button", { name: "登记物理资产", exact: true }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("码表用途").fill("保留这个草稿");
  await page.clock.pauseAt(await page.evaluate(() => Date.now() + 5000));
  await dialog.getByLabel("查找数仓资产").pressSequentially("dim_exact");
  await page.clock.resume();
  await dialog.getByRole("button", { name: "重试" }).click();
  await expect.poll(() => seen).toEqual(["dim_exact", "dim_exact"]);
  await expect(dialog.getByRole("alert")).toHaveCount(0);
  await expect(dialog.getByLabel("查找数仓资产")).toHaveValue("dim_exact");
  await expect(dialog.getByLabel("码表用途")).toHaveValue("保留这个草稿");
});

test("Remote: inspection preserves exact mapping and reference IDs, retries reads and leaves missing keys read-only", async ({ page }) => {
  const [table, field, registration, asset, column, edition] = [
    "9007199254740993", "9007199254740995", "9007199254740997", "9007199254740999", "9007199254741001", "9007199254741003",
  ] as const;
  const target = "DWF SALES";
  const fixture = {
    tablePk: table, sourceSystemId: "1", upstreamSystemId: "1", srcSystem: "Example", srcTable: "SRC", srcType: "VARCHAR",
    srcComment: "sku", targetLayer: "DWF", targetTable: target, targetField: "sku_id", mappingRule: "trim(SKU)",
  };
  let refs = 0;
  let revision = "rev-1";
  let choices = 0;
  let editions = 0;
  const editionQueries: string[] = [];
  const attempts: string[] = [];
  let finishSave!: () => void;
  const saving = new Promise<void>(resolve => { finishSave = resolve; });
  let body: unknown;
  await page.route(url => url.pathname.startsWith("/api/"), route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const send = (json: object) => route.fulfill({ contentType: "application/json",
      body: JSON.stringify(json).replace(/"(9\d{15})"/g, "$1") });
    const fail = () => route.fulfill({ status: 503, json: { error: { message: "retry fixture" } } });
    if (path === "/api/auth/me") return send({ data: {
      role: "admin", user: "tester", permissions: ["field_mapping:read", "field_mapping:write",
        "code_table:read", "code_table:write", "asset:read", "system:menu:read"],
    } });
    if (path === "/api/field-mappings/source-systems") return send({
      page: 1, pageSize: 20, total: 1,
      items: [{ id: "1", sourceSystemId: "1", name: "Example", systemCode: "SYS" }],
    });
    if (path === "/api/field-mappings/stats") return send({
      sourceSystemCount: 1, sourceTableCount: 1, fieldCount: 3, mappedFieldCount: 3, unmappedFieldCount: 0,
      configuredTableCount: 1, incompleteTableCount: 0, emptyCommentCount: 0, coverage: 100, tableConfigCoverage: 100,
    });
    if (path === "/api/field-mappings/fields") return send({ page: 1, pageSize: 50, total: 3, items: [
      { ...fixture, fieldPk: field, srcField: "SKU" }, { ...fixture, fieldPk: 0, srcField: "ZERO" },
      { ...fixture, fieldPk: null, srcField: "MISSING" },
    ] });
    const base = "/api/field-mappings/fields/" + field + "/references";
    const params = new URL(request.url()).searchParams;
    const number = Number(params.get("page") || "1");
    if (path === base) {
      refs++;
      if (refs === 1 || refs === 3) return fail();
      return send({
        mapping: { tablePk: table, sourceTable: "SRC", sourceField: "SKU", targetTable: target, targetField: "sku_id" },
        mappingRevision: revision, items: [], hasMore: number < 2,
      });
    }
    if (path.startsWith(base + "/") && request.method() === "PUT") {
      attempts.push(path + " " + request.postData());
      if (attempts.length === 1) return fail();
      body = request.postDataJSON();
      return saving.then(() => send({}));
    }
    if (path === "/api/manual-code-tables/registrations") return choices++ ? send({
      items: [{ ...boundRegistration(8, 42), tableId: registration, identity: {
        assetId: asset, sourceKey: "demo", schema: "shop", tableName: "dim_sku",
      } }], total: 1,
    }) : fail();
    if (path.endsWith("/" + registration + "/standards")) {
      editionQueries.push(["page", "pageSize", "status", "summary"].map(k => params.get(k)).join("/"));
      editions++;
      if (editions === 1) return fail();
      if (editions === 2) return send({ page: 1, pageSize: null, hasMore: false, items: [] });
      return send({ page: number, pageSize: 1, hasMore: number < 2, items: [
        { id: number === 1 ? 2 : edition, status: "active", edition: number === 1 ? "2026B" : "2026A",
          authority: "demo", scheme: "sku", standardCode: "D1" },
      ] });
    }
    if (path === "/api/assets/" + asset + "/catalog") return send({
      assetId: asset, name: "dim_sku", total: 1, page: 1, pageSize: 20,
      items: [{ assetId: asset, fieldId: column, name: "code", cn: "" }],
    });
    return route.fallback();
  });
  await page.goto("/field-mapping?tab=field&tablePk=" + table);
  await expect(page.getByRole("row").filter({ hasText: "ZERO" }).getByRole("button", { name: "辅助引用" })).toBeVisible();
  const dialog = page.getByRole("dialog");
  await page.getByRole("button", { name: "查看字段映射明细 · MISSING" }).click();
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("button", { name: "查看辅助引用" })).toHaveCount(0);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "查看字段映射明细 · SKU" }).click();
  await expect(dialog).toContainText(table);
  await expect(dialog).toContainText(field);
  await expect(dialog).toContainText("trim(SKU)");
  await expect(dialog.getByRole("link", { name: "搜索目标表" })).toHaveAttribute("href", "/?q=DWF%20SALES&scope=asset");
  await dialog.getByRole("button", { name: "查看辅助引用" }).click();
  await dialog.getByRole("button", { name: "重新加载辅助引用" }).click();
  await dialog.getByRole("button", { name: "重新加载登记资产" }).click();
  await dialog.getByRole("combobox", { name: "已登记资产" }).click();
  await page.getByRole("option", { name: /dim_sku/ }).click();
  await dialog.getByLabel("加工说明").fill("test");
  await expect(dialog.getByRole("button", { name: "保存辅助引用" })).toBeDisabled();
  const retryEditions = dialog.getByRole("button", { name: "重新加载标准版次" });
  await retryEditions.click();
  await expect.poll(() => editions).toBe(2);
  await expect(retryEditions).toBeVisible();
  await expect(dialog.getByRole("button", { name: "保存辅助引用" })).toBeDisabled();
  await retryEditions.click();
  await dialog.getByRole("combobox", { name: "辅助字段" }).click();
  await page.getByRole("option", { name: /code #/ }).click();
  const editionsNav = dialog.getByRole("navigation", { name: /标准/ });
  await editionsNav.getByRole("button", { name: "下一页" }).click();
  await dialog.getByRole("combobox", { name: /版次/ }).click();
  await page.getByRole("option", { name: /2026A/ }).click();
  await editionsNav.getByRole("button", { name: "上一页" }).click();
  for (const id of [registration, edition, column]) await expect(dialog.locator(".std-reference-identity")).toContainText(id);
  await dialog.getByRole("button", { name: "保存辅助引用" }).click();
  await expect.poll(() => attempts.length).toBe(1);
  await expect(dialog.getByRole("alert")).toBeVisible();
  await dialog.getByRole("button", { name: "下一页" }).first().click();
  const retry = dialog.getByRole("button", { name: "重新加载辅助引用" });
  await expect(retry).toBeVisible();
  await expect(dialog.getByRole("button", { name: "保存辅助引用" })).toBeDisabled();
  await retry.click();
  await expect.poll(() => refs).toBe(4);
  await expect(dialog.getByLabel("加工说明")).toHaveValue("test");
  await expect(dialog.getByRole("combobox", { name: /版次/ })).toContainText("2026A");
  await expect(dialog.getByRole("button", { name: "保存辅助引用" })).toBeEnabled();
  expect(choices).toBe(2);
  expect(editionQueries).toEqual([
    "1/20/active/true", "1/20/active/true", "1/20/active/true", "2/1/active/true", "1/1/active/true",
  ]);
  await dialog.getByRole("button", { name: "保存辅助引用" }).click();
  try {
    await expect.poll(() => attempts).toEqual([attempts[0], attempts[0]]);
    await expect(dialog.getByLabel("加工说明")).toBeDisabled();
    await expect(dialog.getByRole("combobox", { name: "已登记资产" })).toBeDisabled();
    await expect(dialog.getByRole("button", { name: "保存辅助引用" })).toBeDisabled();
  } finally {
    finishSave();
  }
  await expect.poll(() => body).toMatchObject({ tableId: registration, assetId: asset, fieldId: column,
    standardVersionId: edition, mappingRevision: "rev-1", processingNote: "test" });
  await expect.poll(() => choices).toBe(3);
  const newNote = dialog.getByLabel("加工说明");
  await expect(newNote).toHaveValue("");
  await newNote.fill("new draft");
  revision = "rev-2";
  await dialog.getByRole("button", { name: "下一页" }).click();
  await expect(newNote).toHaveValue("");
  await expect.poll(() => choices).toBe(4);
  await expect(dialog.getByRole("button", { name: "保存辅助引用" })).toBeDisabled();
  expect(refs).toBe(6);
});

test("Remote: a completed registration refreshes the list without closing a newer draft", async ({ page }) => {
  const base = "/api/manual-code-tables/registrations";
  let reads = 0;
  let release!: () => void;
  const hold = new Promise<void>(done => { release = done; });
  await page.route(url => url.pathname.startsWith(base), async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === base + "/page") reads++;
    if (path === base + "/assets") return route.fulfill({ json: {
      items: [{ assetId: 22, tableName: "DIM_REGION" }], hasMore: false,
    } });
    if (path === base && route.request().method() === "POST") {
      await hold;
      return route.fulfill({ status: 201, json: { data: { tableId: 1, version: 1 } } });
    }
    return route.fallback();
  });
  const open = page.getByRole("button", { name: "登记物理资产", exact: true }).first();
  const dialog = page.getByRole("dialog");
  const navigate = (url: string) => page.evaluate(target => {
    history.pushState(null, "", target);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, url);
  try {
    await page.goto("/code-table-maintenance");
    await open.click();
    for (const [label, value] of [["物理资产", "DIM_REGION"], ["码表分类", "业务码表"], ["维护方式", "待核实"]] as const) {
      await dialog.getByRole("combobox", { name: label }).click();
      await page.getByRole("option", { name: new RegExp(value) }).click();
    }
    await dialog.getByLabel("码表用途").fill("first");
    await dialog.getByLabel("维护负责人").fill("ops");
    await dialog.getByLabel("操作原因").fill("first saved");
    const request = page.waitForRequest(req => req.method() === "POST" && new URL(req.url()).pathname === base);
    await dialog.getByRole("button", { name: "确认保存" }).click();
    await request;
    await navigate("/portal");
    await expect(dialog).toHaveCount(0);
    await navigate("/code-table-maintenance");
    await open.click();
    await dialog.getByLabel("码表用途").fill("new draft");
    await expect.poll(() => reads).toBe(2);
    release();
    await expect.poll(() => reads).toBe(3);
    await expect(dialog.getByLabel("码表用途")).toHaveValue("new draft");
  } finally {
    release();
  }
});
