import { expect, test, type Page, type Route } from "@playwright/test";

type Options = (route: Route, path: string, params: URLSearchParams) => Promise<void>;
type Source = {
  assetId: number | null; fieldId: number | null; tableName: string; fieldName: string;
  fieldCn?: string; availability: string;
};

test.beforeEach(() => {
  test.skip(process.env["VITE_API_MODE"] !== "remote", "Uses the remote indicator editor.");
});

async function editor(page: Page, sources: Source[], options: Options) {
  const item = {
    id: "TEST_42", name: "指标", registrar: "tester", registeredAt: "2026-01-01",
    path: "PRD", status: "enabled", sources,
  };
  const legacy: string[] = [];
  const saved: Array<typeof item> = [];
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const request = route.request();
    const { pathname: path, searchParams } = new URL(request.url());
    if (path === "/api/auth/me") return route.fulfill({ json: { data: {
      role: "admin", user: "tester", permissions: ["indicator:read", "indicator:write", "asset:read"],
    } } });
    if (path === "/api/public-catalog/config") return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
    if (path === "/api/indicator-path/tree") return route.fulfill({ json: [{ label: "PRD", value: "PRD" }] });
    if (path.startsWith("/api/indicators") && request.method() !== "GET") {
      saved.push(request.postDataJSON());
      return route.fulfill({ status: 409, json: { message: "Keep draft" } });
    }
    if (path === "/api/indicators/TEST_42") return route.fulfill({ json: { data: item } });
    if (path === "/api/indicators" && searchParams.has("page")) return route.fulfill({ json: {
      items: [item], total: 1, page: 1, pageSize: 20,
      facets: { dimension: {}, status: {} }, stats: { indicatorCount: 1 },
    } });
    if (path.startsWith("/api/assets/references/")) return options(route, path, searchParams);
    if (path === "/api/assets/tables" || path.endsWith("/fields") || path === "/api/indicators") legacy.push(path);
    return route.fulfill({ json: { items: [] } });
  });
  return { legacy, saved };
}

const table = (assetId: number) => ({
  assetId, tableName: "orders", tableCn: "订单", schemaName: "s" + assetId, qualifiedName: "s" + assetId + ".orders",
});
const field = (assetId: number, fieldId = 1000 + assetId) => ({
  assetId, fieldId, name: "f" + fieldId, cn: "字段" + fieldId,
});

test("Remote strict collection response batches indicator display by ID and preserves missing snapshots", async ({ page }) => {
  let release!: () => void;
  const firstPage = new Promise<void>(resolve => { release = resolve; });
  const batches: number[][] = [];
  const sources = Array.from({ length: 101 }, (_, i) => ({
    assetId: i + 1, fieldId: 1001 + i, tableName: "old_" + i, fieldName: "old_f" + i,
    availability: i === 100 ? "available" : "unknown",
  }));
  const { legacy, saved } = await editor(page, [...sources, sources[0]!], async (route, path, query) => {
    const ids = query.getAll("ids").map(Number);
    batches.push(ids);
    if (ids.length === 100) await firstPage;
    const items = ids.filter(id => id !== 101 && id !== 1101).map(id => path.endsWith("/tables") ? table(id) : field(id - 1000));
    await route.fulfill({ json: { items, page: 1, pageSize: ids.length, total: items.length } });
  });
  await page.goto("/indicator-maintenance/TEST_42/edit", { waitUntil: "domcontentloaded" });
  try {
    await expect(page.getByRole("combobox", { name: "来源表 102", exact: true })).toBeVisible();
    await expect.poll(() => batches.map(ids => ids.length)).toEqual([100, 100]);
    await expect(page.getByRole("combobox", { name: "来源表 101", exact: true })).toHaveText("old_100");
    await expect(page.getByRole("combobox", { name: "来源字段 101", exact: true })).toHaveText("old_f100");
  } finally {
    release();
  }
  // Rendering all rows doesn't imply that the next ID batches have finished.
  await expect.poll(() => batches.length).toBe(4);
  await expect(page.getByRole("combobox", { name: "来源表 100", exact: true })).toHaveText("订单 · s100 · orders");
  await expect(page.getByRole("combobox", { name: "来源字段 102", exact: true })).toHaveText("字段1001 · f1001");
  await expect(page.getByRole("combobox", { name: "来源表 101", exact: true })).toContainText("old_100（当前关系不可解析）");
  await expect(page.getByRole("combobox", { name: "来源字段 101", exact: true })).toContainText("old_f100（当前关系不可解析）");
  expect(legacy).toEqual([]);
  expect(batches.map(ids => ids.length).sort((a, b) => a - b)).toEqual([1, 1, 100, 100]);
  expect(batches.flat().sort((a, b) => a - b)).toEqual([
    ...sources.map(source => source.assetId),
    ...sources.map(source => source.fieldId),
  ]);
  await page.getByRole("button", { name: "移除来源" }).last().click();
  await page.getByRole("button", { name: "保存修改", exact: true }).click();
  await expect.poll(() => saved.length).toBe(1);
  expect(saved[0]!.sources).toHaveLength(101);
  expect(saved[0]!.sources[100]).toMatchObject(sources[100]!);
  expect(batches).toHaveLength(4);
});

test("Remote strict collection response pages indicator tables and fields only on demand", async ({ page }) => {
  const queries: string[] = [];
  const { legacy, saved } = await editor(page, [], async (route, path, params) => {
    const tables = path.endsWith("/tables");
    const page = Number(params.get("page"));
    const size = Number(params.get("pageSize"));
    const keyword = params.get("keyword") || "";
    const parent = Number(params.get("assetId"));
    queries.push([tables ? "table" : "field", parent, page, size, keyword].join("/"));
    const ids = keyword ? [44] : page === 1 ? Array.from({ length: 20 }, (_, i) => i + 1) : [21];
    const items = ids.map(id => tables ? table(id) : field(parent, 1000 + id));
    await route.fulfill({ json: { items, page, pageSize: size, total: keyword ? 1 : 21 } });
  });
  await page.goto("/indicator-maintenance/new", { waitUntil: "networkidle" });
  await expect(page.getByRole("heading", { name: "新增指标" })).toBeVisible();
  expect(legacy).toEqual([]);
  expect(queries).toEqual([]);
  await page.getByLabel("指标 ID", { exact: true }).fill("TEST_42");
  await page.getByLabel("指标中文名", { exact: true }).fill("订单量");
  await page.getByLabel("登记人", { exact: true }).fill("tester");
  await page.locator(".indicator-path-trigger").click();
  await page.locator(".indicator-path-option").filter({ hasText: "PRD" }).click();
  await page.getByRole("button", { name: "添加来源表" }).click();
  const source = page.getByRole("combobox", { name: "来源表 1" });
  const fieldSelect = page.getByRole("combobox", { name: "来源字段 1" });
  await expect(fieldSelect).toBeDisabled();
  await page.getByRole("button", { name: "来源表 1 下一页" }).click();
  await source.click();
  await page.getByRole("option", { name: "订单 · s21 · orders" }).click();
  await page.getByRole("button", { name: "来源字段 1 下一页" }).click();
  await fieldSelect.click();
  await page.getByRole("option", { name: "字段1021 · f1021" }).click();
  await page.getByLabel("检索来源字段 1").fill("f1044");
  await fieldSelect.click();
  await page.getByRole("option", { name: "字段1044 · f1044" }).click();
  await expect(fieldSelect).toHaveText("字段1044 · f1044");
  await page.getByLabel("检索来源表 1").fill("s44");
  await source.click();
  await page.getByRole("option", { name: "订单 · s44 · orders" }).click();
  await expect(source).toHaveText("订单 · s44 · orders");
  await expect(fieldSelect).toHaveText("整表来源 / 未指定字段");
  await expect(page.getByLabel("检索来源字段 1")).toHaveValue("");
  await fieldSelect.click();
  await page.getByRole("option", { name: "字段1003 · f1003" }).click();
  await page.getByRole("button", { name: "创建指标", exact: true }).click();
  await expect.poll(() => saved.length).toBe(1);
  expect(saved[0]).toMatchObject({
    sourceAssetId: 44, resultFieldId: 1003, resultTableName: "orders", resultFieldName: "f1003",
    sources: [{ assetId: 44, schemaName: "s44", qualifiedName: "s44.orders", fieldId: 1003, fieldName: "f1003" }],
  });
  expect(queries).toEqual(["table/0/1/20/", "table/0/2/20/", "field/21/1/20/", "field/21/2/20/",
    "field/21/1/20/f1044", "table/0/1/20/s44", "field/44/1/20/"]);
  expect(legacy).toEqual([]);
});

test("Remote strict collection response rejects out-of-scope references and keeps a draft through retry", async ({ page }) => {
  let hydration = 0;
  let fields = 0;
  const source = { assetId: 1, fieldId: 1001, tableName: "stored", fieldName: "snapshot", availability: "unknown" };
  const { legacy, saved } = await editor(page, [source], async (route, path, query) => {
    const byId = query.has("ids");
    if (path.endsWith("/tables")) {
      const items = byId ? [table(1)] : [table(2), { ...table(3), tableName: "[已隐藏]" }];
      return route.fulfill({ json: { items, page: 1, pageSize: byId ? 1 : 20, total: items.length } });
    }
    const items = byId ? [[field(2, 1001)], [field(1, 999)], [field(1)]][hydration++]!
      : fields++ === 0 ? [field(1)] : [field(2), { ...field(2, 1003), name: "[已隐藏]" }];
    return route.fulfill({ json: { items, page: 1, pageSize: byId ? 1 : 20, total: items.length } });
  });
  await page.goto("/indicator-maintenance/TEST_42/edit");
  const retry = page.getByRole("button", { name: "重试加载字段" });
  const name = page.getByLabel("指标中文名", { exact: true });
  const column = page.getByRole("combobox", { name: "来源字段 1" });
  const parent = page.getByRole("combobox", { name: "来源表 1" });
  await expect(retry).toBeVisible();
  await name.fill("draft");
  await expect(column).toContainText("snapshot");
  await retry.click();
  await expect.poll(() => hydration).toBe(2);
  await expect(retry).toBeVisible();
  await retry.click();
  await expect(column).toHaveText("字段1001 · f1001");
  await parent.click();
  const second = page.getByRole("option", { name: "订单 · s2 · orders" });
  await expect(second).toBeVisible();
  await expect(page.getByRole("option", { name: /已隐藏/ })).toHaveCount(0);
  await second.click();
  await expect(retry).toBeVisible();
  await expect(column).toHaveText("整表来源 / 未指定字段");
  await retry.click();
  await column.click();
  const choice = page.getByRole("option", { name: "字段1002 · f1002" });
  await expect(choice).toBeVisible();
  await expect(page.getByRole("option", { name: /已隐藏|f1001/ })).toHaveCount(0);
  await choice.click();
  await expect(column).toHaveText("字段1002 · f1002");
  await expect(name).toHaveValue("draft");
  await page.getByRole("button", { name: "保存修改", exact: true }).click();
  await expect.poll(() => saved.length).toBe(1);
  expect(saved[0]).toMatchObject({ name: "draft", sources: [{ assetId: 2, fieldId: 1002 }] });
  expect([hydration, fields, legacy.length]).toEqual([3, 2, 0]);
});

test("Remote strict collection response drops late field pages and reuses complete field labels", async ({ page }) => {
  let finish!: () => void;
  const pending = new Promise<void>(resolve => { finish = resolve; });
  const requested: string[] = [];
  const sources = [1, 2].map(id => ({
    assetId: id, fieldId: 1000 + id, tableName: "orders", fieldName: "f" + id, fieldCn: "当前字段" + id,
    availability: "available",
  }));
  const { legacy } = await editor(page, sources, async (route, path, params) => {
    if (path.endsWith("/tables")) return route.fulfill({ json: { items: [table(1), table(2)], page: 1, pageSize: 2, total: 2 } });
    const parent = Number(params.get("assetId"));
    requested.push(params.toString());
    if (parent === 1) await pending;
    await route.fulfill({ json: { items: [field(parent, parent + 2000)], page: 1, pageSize: 20, total: 1 } });
  });
  await page.goto("/indicator-maintenance/TEST_42/edit", { waitUntil: "networkidle" });
  const first = page.getByRole("combobox", { name: "来源字段 1" });
  const second = page.getByRole("combobox", { name: "来源字段 2" });
  await expect(first).toHaveText("当前字段1 · f1");
  expect(requested).toEqual([]);
  try {
    await first.click();
    await expect.poll(() => requested.length).toBe(1);
    await page.keyboard.press("Escape");
    await second.click();
    await expect(page.getByRole("option", { name: "字段2002 · f2002" })).toBeVisible();
  } finally {
    finish();
  }
  await page.waitForLoadState("networkidle");
  await expect(page.getByRole("option", { name: /f2001/ })).toHaveCount(0);
  await page.getByRole("option", { name: "字段2002 · f2002" }).click();
  await expect(second).toHaveText("字段2002 · f2002");
  await expect(second).toBeFocused();
  await page.getByRole("button", { name: "移除来源" }).first().click();
  await expect(first).toHaveText("字段2002 · f2002");
  expect(requested.map(q => new URLSearchParams(q).get("assetId"))).toEqual(["1", "2"]);
  expect(legacy).toEqual([]);
});

test("Remote strict collection response marks an active-looking historical indicator field missing", async ({ page }) => {
  const source = { assetId: 1, fieldId: 1001, tableName: "stored", fieldName: "missing", availability: "available" };
  const { saved } = await editor(page, [source], async (route, path) => {
    const items = path.endsWith("/tables") ? [table(1)] : [];
    await route.fulfill({ json: { items, page: 1, pageSize: 1, total: items.length } });
  });
  await page.goto("/indicator-maintenance/TEST_42/edit", { waitUntil: "networkidle" });
  await expect(page.getByRole("combobox", { name: "来源字段 1" })).toHaveText("missing（当前关系不可解析）");
  await page.getByRole("button", { name: "保存修改", exact: true }).click();
  await expect.poll(() => saved.length).toBe(1);
  expect(saved[0]!.sources[0]).toMatchObject(source);
});

test("Remote strict collection response retries only remaining indicator sources after a late failure", async ({ page }) => {
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  const batches: string[][] = [];
  const sources = [1, 2].map(id => ({
    assetId: id, fieldId: 1000 + id, tableName: "orders", fieldName: "f" + id, availability: "unknown",
  }));
  await editor(page, sources, async (route, path, query) => {
    const ids = query.getAll("ids");
    if (path.endsWith("/tables")) return route.fulfill({ json: { items: [table(1), table(2)], page: 1, pageSize: 2, total: 2 } });
    batches.push(ids);
    if (batches.length === 1) await pending;
    await route.fulfill({ status: 503, json: { message: "Temporarily unavailable" } });
  });
  await page.goto("/indicator-maintenance/TEST_42/edit", { waitUntil: "domcontentloaded" });
  try {
    await expect.poll(() => batches.length).toBe(1);
    await page.getByRole("button", { name: "移除来源" }).first().click();
  } finally {
    release();
  }
  const retry = page.getByRole("button", { name: "重试加载字段" });
  await retry.click();
  await expect.poll(() => batches.length).toBe(2);
  await expect(retry).toBeVisible();
  expect(batches).toEqual([["1001", "1002"], ["1002"]]);
  await page.getByRole("button", { name: "移除来源" }).click();
  await page.getByRole("button", { name: "添加来源表" }).click();
  await page.waitForLoadState("networkidle");
  await expect(retry).toHaveCount(0);
  expect(batches).toHaveLength(2);
});

test("Remote strict collection response skips removed indicator IDs before starting the next batch", async ({ page }) => {
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  const batches: string[][] = [];
  const sources = Array.from({ length: 101 }, (_, index) => ({
    assetId: 1, fieldId: index + 1, tableName: "orders", fieldName: "column", availability: "unknown",
  }));
  await editor(page, sources, async (route, path, query) => {
    if (path.endsWith("/tables")) return route.fulfill({ json: { items: [table(1)], page: 1, pageSize: 1, total: 1 } });
    const ids = query.getAll("ids");
    batches.push(ids);
    await pending;
    await route.fulfill({ json: { items: ids.map(id => field(1, Number(id))), page: 1, pageSize: ids.length, total: ids.length } });
  });
  await page.goto("/indicator-maintenance/TEST_42/edit", { waitUntil: "domcontentloaded" });
  try {
    await expect.poll(() => batches.length).toBe(1);
    await page.getByRole("button", { name: "移除来源" }).last().click();
  } finally {
    release();
  }
  await expect(page.getByRole("combobox", { name: "来源字段 100", exact: true })).toHaveText("字段100 · f100");
  await page.waitForLoadState("networkidle");
  expect(batches.map(ids => ids.length)).toEqual([100]);
});

test("Remote strict collection response retains the first indicator batch when only the second fails", async ({ page }) => {
  const batchSizes: number[] = [];
  const sources = Array.from({ length: 101 }, (_, index) => ({
    assetId: 1, fieldId: index + 1, tableName: "orders", fieldName: "column", availability: "unknown",
  }));
  await editor(page, sources, async (route, path, query) => {
    if (path.endsWith("/tables")) return route.fulfill({ json: { items: [table(1)], page: 1, pageSize: 1, total: 1 } });
    const ids = query.getAll("ids");
    batchSizes.push(ids.length);
    if (batchSizes.length === 2) return route.fulfill({ status: 503, json: { message: "Retry" } });
    await route.fulfill({ json: { items: ids.map(id => field(1, Number(id))), page: 1, pageSize: ids.length, total: ids.length } });
  });
  await page.goto("/indicator-maintenance/TEST_42/edit", { waitUntil: "networkidle" });
  await expect(page.getByRole("combobox", { name: "来源字段 100", exact: true })).toHaveText("字段100 · f100");
  await page.getByRole("button", { name: "重试加载字段" }).click();
  await expect(page.getByRole("combobox", { name: "来源字段 101", exact: true })).toHaveText("字段101 · f101");
  expect(batchSizes).toEqual([100, 1, 1]);
});

test("Remote strict collection response keeps adjacent BIGINT sources distinct on edit", async ({ page }) => {
  const low = "9007199254740992";
  const high = "9007199254740993";
  const top = "9223372036854775807";
  const body = (data: object) => ({
    contentType: "application/json",
    body: JSON.stringify(data).replace(/"(900719925474099[23]|9223372036854775807)"/g, "$1"),
  });
  const queries: string[] = [];
  const { legacy, saved } = await editor(page, [], async (route, path, query) => {
    const tables = path.endsWith("/tables");
    const ids = query.getAll("ids");
    const parent = query.get("assetId");
    queries.push([tables ? "table" : "field", parent, ...ids].join("/"));
    const keys = ids.length ? ids : [top];
    const items = keys.map(key => tables
      ? { assetId: key, tableName: "t_" + key, schemaName: "warehouse" }
      : { assetId: parent ?? key, fieldId: key, name: "f_" + key });
    await route.fulfill(body({ items, total: items.length, page: 1, pageSize: ids.length || 20 }));
  });
  await page.route("**/api/indicators/TEST_42", route => {
    if (route.request().method() !== "GET") return route.fallback();
    return route.fulfill(body({ data: {
      id: "TEST_42", name: "指标", registrar: "tester", registeredAt: "2026-01-01", path: "PRD",
      status: "enabled", source_asset_id: high, result_field_id: high,
      sources: [high, low].map(key => ({ sourceAssetId: key, sourceFieldId: key, tableName: "old", fieldName: "old" })),
    } }));
  });
  await page.goto("/indicator-maintenance/TEST_42/edit");
  await expect(page.getByRole("combobox", { name: "来源表 1" })).toContainText("t_" + high);
  await expect(page.getByRole("combobox", { name: "来源字段 2" })).toHaveText("f_" + low);
  expect(queries.slice().sort()).toEqual(["field//" + high + "/" + low, "table//" + high + "/" + low]);
  await page.getByRole("button", { name: "添加来源表" }).click();
  await page.getByRole("combobox", { name: "来源表 3" }).click();
  await page.getByRole("option", { name: "warehouse · t_" + top }).click();
  await page.getByRole("combobox", { name: "来源字段 3" }).click();
  await page.getByRole("option", { name: "f_" + top }).click();
  await page.getByRole("button", { name: "保存修改", exact: true }).click();
  await expect.poll(() => saved.length).toBe(1);
  expect(saved[0]).toMatchObject({
    sourceAssetId: high, resultFieldId: high,
    sources: [high, low, top].map(key => ({ assetId: key, fieldId: key })),
  });
  expect(queries.slice(2)).toEqual(["table/", "field/" + top]);
  expect(legacy).toEqual([]);
});

test("Remote strict collection response historical placeholder keys require repair and do not trigger catalog lookups", async ({ page }) => {
  const requests: string[][] = [];
  const sources = [
    { relationId: 0, assetId: 1, fieldId: 1001, tableName: "orders", fieldName: "current", availability: "available" },
    { relationId: -2, assetId: 1, fieldId: -2, tableName: "orders", fieldName: "stale", availability: "unknown" },
    { relationId: -1, assetId: 0, fieldId: -1, tableName: "old_table", fieldName: "old_field", availability: "unknown" },
    { relationId: 3, assetId: null, fieldId: null, tableName: "bad_key", fieldName: "snapshot", availability: "unknown" },
    { relationId: 4, assetId: null, fieldId: null, tableName: "", fieldName: "", availability: "unknown" },
  ];
  const { saved, legacy } = await editor(page, sources, async (route, path, params) => {
    requests.push(params.getAll("ids"));
    const items = [path.endsWith("/tables") ? table(1) : field(1)];
    await route.fulfill({ json: { items, page: 1, pageSize: 1, total: 1 } });
  });
  await page.goto("/indicator-maintenance/TEST_42/edit", { waitUntil: "domcontentloaded" });
  await expect(page.getByRole("combobox", { name: "来源表 3", exact: true })).toContainText("old_table");
  await expect(page.getByRole("combobox", { name: "来源字段 3", exact: true })).toContainText("old_field");
  await expect(page.getByRole("combobox", { name: "来源字段 1", exact: true })).toContainText("f1001");
  const save = page.getByRole("button", { name: "保存修改", exact: true });
  await expect(page.getByText(/bad_key · snapshot/)).toBeVisible();
  for (const name of ["来源字段 2", "来源表 2", "来源表 2", "来源表 2"]) {
    await save.click();
    const invalid = page.getByRole("combobox", { name, exact: true });
    await expect(invalid).toBeFocused();
    await page.getByRole("button", { name: /第 2 条来源编号无效/ }).click();
    await expect(invalid).toBeFocused();
    expect(saved).toEqual([]);
    await page.getByRole("button", { name: "移除来源" }).nth(1).click();
  }
  await save.click();
  await expect.poll(() => saved.length).toBe(1);
  expect(saved[0]!.sources).toMatchObject([{ assetId: 1, fieldId: 1001 }]);
  expect(requests.flat().sort()).toEqual(["1", "1001"]);
  expect(legacy).toEqual([]);
});
