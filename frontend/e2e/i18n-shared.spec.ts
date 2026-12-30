import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

const existingAsset = "dwm_trade_order_item_di";
const remote = process.env["VITE_API_MODE"] === "remote";
const warehouseMenu = {
  id: "1", code: "dwm", name: "数据仓库", path: "/data-warehouse", icon: "database",
  order: 1, status: "enabled", adminOnly: false, navPlacement: "primary",
};

function recordApi(page: Page) {
  const requests: string[] = [];
  page.on("request", request => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/")) requests.push(`${request.method()} ${url.pathname}${url.search}`);
  });
  return requests;
}

async function toEnglish(page: Page) {
  const switcher = page.locator('button[data-locale-target="en-US"]:visible');
  if (await switcher.count() === 0) {
    await page.getByRole("button", { name: /^打开导航(?:与筛选)?$/ }).click();
  }
  await switcher.click();
  await expect(page.locator("html")).toHaveAttribute("lang", "en-US");
  if (await page.locator("#mobile-sidebar.open").count()) await page.keyboard.press("Escape");
}

test("Mock: language preserves a warehouse filter, next page, and displayed rows", async ({ page }) => {
  test.skip(remote, "Uses the Mock catalog.");
  const requests = recordApi(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto(`/data-warehouse?domain=${encodeURIComponent("交易")}`);
  const rows = page.locator(".asset-page table.dt tbody tr");
  const pager = page.locator(".dap-table-pagination__page-index");
  await page.getByRole("button", { name: "下一页" }).click();
  await expect(pager).toHaveText(/^2 \/ \d+$/);
  const rowLinks = rows.locator("td:first-child");
  const rowNames = await rowLinks.allTextContents();
  expect(rowNames.length).toBeGreaterThan(0);
  const url = page.url();
  expect(new URL(url).searchParams.get("domain")).toBe("交易");

  await toEnglish(page);
  await expect(pager).toHaveText(/^2 \/ \d+$/);
  await expect(page).toHaveURL(url);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  expect(await rowLinks.allTextContents()).toEqual(rowNames);
  expect(requests).toEqual([]);
});

test("Mock: mobile dark homepage relabels the twelve cards and default examples", async ({ page }, testInfo) => {
  test.skip(remote, "Uses built-in Mock portal data.");
  const requests = recordApi(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/");
  const cards = page.locator(".sp-stat-card:not(.sp-stat-placeholder)");
  const values = cards.locator(".sp-stat-num");
  await expect(cards).toHaveCount(12);
  await expect(page.getByRole("button", { name: "订单", exact: true })).toBeVisible();
  const originalValues = await values.allTextContents();
  await page.screenshot({ path: testInfo.outputPath("p1-6-home-mobile-zh.png"), fullPage: true });
  await toEnglish(page);
  await expect(cards.locator(".sp-stat-label")).toHaveText([
    "Source Systems", "Source Tables", "Fields", "Metrics", "Downstream Systems", "Downstream Pushes",
    "Subject Areas", "Subject Tables", "Reports", "APIs", "Term Roots", "Code Tables",
  ]);
  await expect(values).toHaveText(originalValues);
  await expect(page.getByRole("button", { name: "Orders", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Which table and metric should I use to track daily sales?" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  expect(requests).toEqual([]);
  await page.screenshot({ path: testInfo.outputPath("p1-6-home-mobile-en.png"), fullPage: true });
});

test("Mock: mobile dark portal keeps the active Ask AI result and its original answer", async ({ page }) => {
  test.skip(remote, "Uses built-in Mock AI and does not call an external model.");
  const requests = recordApi(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto(`/?q=${existingAsset}&scope=asset`);
  await expect(page.locator(".sp-hit-title").filter({ hasText: existingAsset }).first()).toBeVisible();
  const query = page.locator(".sp-search-field input");
  const question = "订单金额在哪张表？";
  await query.fill(question);
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect(page.locator(".sp-ai-candidate").first()).toBeVisible();
  const answer = page.locator(".sp-ai-summary");
  await expect(answer).toContainText("模拟演示");
  const original = await answer.innerText();
  const url = page.url();
  await expect(page.locator("#sp-ai-tab")).toHaveAttribute("aria-selected", "true");

  await toEnglish(page);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("#sp-ai-tab")).toHaveAttribute("aria-selected", "true");
  await expect(query).toHaveValue(question);
  await expect(answer).toHaveText(original);
  await expect(page).toHaveURL(url);
  expect(requests).toEqual([]);
});

test("Remote: edit draft and shared confirmation keep original values across both locales", async ({ page }) => {
  test.skip(!remote, "Uses intercepted HTTP routes for Remote.");
  const requests = recordApi(page);
  const table = {
    assetId: 42, name: "order_items", schema: "commerce", cn: "合成业务表",
    domain: "Commerce", layer: "DWD", owner: "Warehouse team", fieldCount: 1,
    fields: [{ fieldId: 99, name: "order_id", cn: "订单编号", type: "BIGINT", pk: true, nullable: false }],
  };
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const url = new URL(route.request().url());
    switch (url.pathname) {
      case "/api/auth/me": return route.fulfill({ json: { data: {
        user: "reviewer", role: "admin", permissions: ["asset:read", "asset:write"],
      } } });
      case "/api/public-catalog/config":
        return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
      case "/api/system/public-config":
        return route.fulfill({ json: { data: { site: { display_name: url.searchParams.get("lang") === "en-US" ? "English portal" : "中文门户" } } } });
      case "/api/system/menus":
        return route.fulfill({ json: { items: [warehouseMenu] } });
      case "/api/assets/42": return route.fulfill({ json: { data: table } });
      case "/api/assets/42/ddl":
        return route.fulfill({ json: { ddl: "CREATE TABLE commerce.order_items (order_id BIGINT);" } });
      case "/api/assets/domains": return route.fulfill({ json: { items: [{ name: "Commerce", count: 1 }] } });
      case "/api/assets/layers": return route.fulfill({ json: { items: [{ code: "DWD", cn: "明细数据", count: 1 }] } });
      case "/api/assets/tables": return route.fulfill({ json: { items: [table], total: 1 } });
      default: return route.fulfill({ json: { items: [] } });
    }
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/data-warehouse/order_items/edit?assetId=42");
  // Use the existing label to establish the editor is ready before collecting switch traffic.
  const ownerInChinese = page.getByRole("textbox", { name: "负责人" });
  await expect(ownerInChinese).toHaveValue("Warehouse team");
  const draft = "未保存的负责人";
  await ownerInChinese.fill(draft);
  await expect(page.locator(".brand-name")).toContainText("中文门户");
  const url = page.url();
  requests.length = 0;
  await toEnglish(page);
  await expect(page.locator(".brand-name")).toContainText("English portal");
  await expect(page.getByRole("textbox", { name: "Owner" })).toHaveValue(draft);
  await expect(page).toHaveURL(url);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

  // Use the shipping dialog service. The modal intentionally traps focus, so
  // change the locale via the same action used by the language switcher.
  const name = "财务表<保留原文>";
  await page.evaluate(async (assetName) => {
    const servicePath = "/src/ui/index.ts";
    const { confirmDeleteAction } = await import(servicePath);
    void confirmDeleteAction({ name: assetName, confirmKeyword: assetName });
  }, name);
  const dialog = page.getByRole("alertdialog");
  const keyword = dialog.getByRole("textbox");
  await expect(dialog).toContainText(`Deleting this item “${name}” cannot be undone.`);
  await keyword.fill(name.slice(0, 3));
  await expect(dialog.getByRole("button", { name: "Confirm deletion" })).toBeDisabled();
  await page.evaluate(async () => {
    const localePath = "/src/i18n/index.ts";
    const { changeLanguage } = await import(localePath);
    await changeLanguage("zh-CN");
  });
  await expect(dialog).toContainText(`“${name}”删除后将无法恢复`);
  await expect(keyword).toHaveValue(name.slice(0, 3));
  await keyword.fill(name);
  await expect(dialog.getByRole("button", { name: "确认删除" })).toBeEnabled();
  await dialog.getByRole("button", { name: "取消" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("textbox", { name: "负责人" })).toHaveValue(draft);
  await expect(page.locator(".brand-name")).toContainText("中文门户");
  expect(requests).toEqual([
    "GET /api/system/public-config?lang=en-US",
    "GET /api/system/public-config?lang=zh-CN",
  ]);
});

test("Mock: mobile keyword results retain the original scope, query and complete result list", async ({ page }) => {
  test.skip(remote, "Uses the built-in Mock search.");
  const requests = recordApi(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto(`/?q=${existingAsset}&scope=asset`);
  const panel = page.locator("#sp-search-panel");
  const titles = panel.locator(".sp-hit-title");
  await expect(titles.first()).toBeVisible();
  await expect(panel.locator(".sp-group-title").first()).toHaveText("资产");
  await expect(panel.locator(".sp-hit-match").first()).toContainText("命中：");
  const rows = await titles.allTextContents();
  const count = await panel.locator(".sp-result-summary b").innerText();
  const url = page.url();
  await toEnglish(page);
  await expect(panel.locator(".sp-business-group-title")).toHaveText("Asset search results");
  await expect(panel.locator(".sp-group-title").first()).toHaveText("Assets");
  await expect(panel.locator(".sp-hit-match").first()).toContainText(`Matched: Asset table ${existingAsset}`);
  await expect(panel.locator(".sp-result-summary b")).toHaveText(count);
  await expect(page.locator(".sp-search-field input")).toHaveValue(existingAsset);
  await expect(page.getByRole("button", { name: "Assets", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page).toHaveURL(url);
  expect(await titles.allTextContents()).toEqual(rows);
  expect(requests).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("Mock: live switch keeps the editor draft and relocalizes existing validation", async ({ page }) => {
  test.skip(remote, "Uses Mock auth and warehouse metadata.");
  await page.addInitScript(() => localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin" })));
  const requests = recordApi(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/data-warehouse/${existingAsset}/edit`);
  const field = page.getByPlaceholder("field_name").first();
  await expect(field).not.toHaveValue("");
  await page.getByRole("textbox", { name: "负责人" }).fill("草稿 owner");
  await field.fill("");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(field).toHaveAttribute("aria-invalid", "true");
  const validationId = await field.getAttribute("aria-describedby");
  const validation = page.locator(`[id="${validationId?.split(" ")[0]}"]`);
  await expect(validation).toContainText("字段名");
  const url = page.url();
  await toEnglish(page);
  await expect(page.getByRole("textbox", { name: "Owner" })).toHaveValue("草稿 owner");
  await expect(field).toHaveValue("");
  await expect(field).toHaveAttribute("aria-invalid", "true");
  await expect(validation).toHaveText("Enter a field name");
  await expect(page.getByRole("button", { name: "Cancel", exact: true })).toBeVisible();
  await expect(page).toHaveURL(url);
  expect(requests).toEqual([]);
});

test("Mock: mobile warehouse fields retain the filter, visible field and horizontal scroll", async ({ page }) => {
  test.skip(remote, "Uses Mock warehouse detail.");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/data-warehouse/${existingAsset}`);
  const scroll = page.locator(".field-table-scroll");
  const firstField = "order_item_id";
  await page.getByRole("textbox", { name: "在当前表内筛选字段" }).fill(firstField);
  const field = scroll.locator("tbody .c-name").first();
  await expect(field).toContainText(firstField);
  const left = await scroll.evaluate(element => {
    element.scrollLeft = 100;
    return element.scrollLeft;
  });
  expect(left).toBeGreaterThan(0);
  const url = page.url();
  await toEnglish(page);
  await expect(page.getByRole("textbox", { name: "Filter fields in this table" })).toHaveValue(firstField);
  await expect(field).toContainText(firstField);
  await expect(page).toHaveURL(url);
  expect(await scroll.evaluate(element => element.scrollLeft)).toBe(left);
});

test("Mock: the detail tab and its original SQL survive a live language switch", async ({ page }) => {
  test.skip(remote, "Uses the Mock warehouse detail.");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/data-warehouse/${existingAsset}`);
  await page.getByRole("tab", { name: "建表语句" }).click();
  const sql = page.locator(".ddl-code");
  await expect(sql).toContainText(existingAsset);
  const original = await sql.textContent();
  const url = page.url();
  await toEnglish(page);
  await expect(page.getByRole("tab", { name: "Create statement" })).toHaveAttribute("aria-selected", "true");
  await expect(page).toHaveURL(url);
  expect(await sql.textContent()).toBe(original);
});

test("Remote: search keeps adjacent 64-bit assets and same-name mapping rows distinct", async ({ page }) => {
  test.skip(!remote, "Checks the raw integer tokens from the HTTP API.");
  const requests = recordApi(page);
  const conflicts: string[] = [];
  page.on("console", message => {
    if (/same key|unique .?key|duplicate key/i.test(message.text())) conflicts.push(message.text());
  });
  const asset = { id: "shared", title: "shared", meta: "", module: "dwm", ref: "shared", type: "asset",
    category: "资产", matchedFields: [] };
  const field = { ...asset, id: "shared.key", title: "key", type: "field", module: "mapping", category: "字段" };
  const group = { type: "asset", label: "资产", module: "dwm", count: 2, hasMore: false };
  const recommendation = { assetType: "table", name: "shared", description: "", domain: "", layer: "", evidence: [] };
  // Serialize the integer tokens without rounding them in the test runner.
  const body = (payload: object) => JSON.stringify(payload).replace(/"(900719925474099[2-5])"/g, "$1");
  await page.route(url => url.pathname.startsWith("/api/"), route => {
    switch (new URL(route.request().url()).pathname) {
      case "/api/auth/me": return route.fulfill({ status: 401, json: {} });
      case "/api/public-catalog/config": return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
      case "/api/system/public-config": return route.fulfill({ json: { data: { site: { display_name: "Portal" } } } });
      case "/api/system/menus": return route.fulfill({ json: { items: [warehouseMenu, { ...warehouseMenu,
        id: "2", code: "mapping", name: "映射", path: "/mapping" }] } });
      case "/api/ai/status": return route.fulfill({ json: { enabled: false } });
      case "/api/search/recommendations": return route.fulfill({ contentType: "application/json", body: body({
        query: "shared", status: "available", count: 2, elapsedMs: 1, recommendations: [
          { ...recommendation, assetId: "9007199254740993", displayName: "Already shown" },
          { ...recommendation, assetId: "9007199254740995", displayName: "Another asset" },
        ],
      }) });
      case "/api/search": return route.fulfill({ contentType: "application/json", body: body({
        query: "shared", scope: "all", total: 4, groups: [
          { ...group, items: [
            { ...asset, assetId: "9007199254740992", subtitle: "Adjacent row" },
            { ...asset, assetId: "9007199254740993", subtitle: "Exact row" },
          ] },
          { ...group, type: "field", label: "字段", module: "mapping",
            items: [{ ...field, subtitle: "First field" }, { ...field, subtitle: "Second field" }] },
        ],
      }) });
      default: return route.fulfill({ json: { items: [] } });
    }
  });
  await page.goto("/?q=shared&scope=all");
  const hits = page.locator(".sp-group-stack .sp-hit");
  await expect(hits).toHaveCount(4);
  await expect(page.locator(".sp-rag-group")).toContainText("Another asset");
  await toEnglish(page);
  await expect(hits.locator(".sp-hit-sub")).toContainText(["Adjacent row", "Exact row", "First field", "Second field"]);
  await expect(page.locator(".sp-rag-group")).not.toContainText("Already shown");
  expect(requests.filter(request => request.startsWith("GET /api/search?"))).toHaveLength(1);
  expect(requests.filter(request => request.startsWith("GET /api/search/recommendations?"))).toHaveLength(1);
  expect(conflicts).toEqual([]);
  await hits.filter({ hasText: "Exact row" }).click();
  await expect(page).toHaveURL(url => url.pathname.startsWith("/data-warehouse")
    && url.searchParams.get("assetId") === "9007199254740993");
});

test("Remote: loading, truncated partial results, no matches and failure use fixed keyword copy", async ({ page }) => {
  test.skip(!remote, "Exercises HTTP result and error contracts without a live service.");
  let release = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  const query = "营业额 <total>& {{total}}";
  const requests = recordApi(page);
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const url = new URL(route.request().url());
    const term = url.searchParams.get("q");
    switch (url.pathname) {
      case "/api/auth/me": return route.fulfill({ status: 401, json: {} });
      case "/api/public-catalog/config": return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
      case "/api/system/public-config": return route.fulfill({ json: { data: { site: { display_name: url.searchParams.get("lang") === "en-US" ? "English portal" : "中文门户" } } } });
      case "/api/system/menus": return route.fulfill({ json: { items: [warehouseMenu] } });
      case "/api/ai/status": return route.fulfill({ json: { enabled: false } });
      case "/api/search/recommendations": return route.fulfill({ json: {
        query: term, status: term === "partial-empty" ? "degraded" : "disabled",
        count: term === "partial-empty" ? 1 : 0, elapsedMs: 1,
        reasonCode: term === "partial-empty" ? "timeout" : "disabled",
        recommendations: term === "partial-empty" ? [{
          assetType: "field", assetId: 99, fieldId: 77, name: "member_id", displayName: "会员编码",
          description: "真实目录文案不翻译", domain: "Membership", layer: "DWD",
          relatedTable: { assetId: 99, name: "members", displayName: "会员表", description: "会员目录", domain: "Membership", layer: "DWD" },
          evidence: ["已通过当前共享目录校验", "业务证据原文"],
        }] : [],
      } });
      case "/api/search": {
        if (term === "denied") return route.fulfill({ status: 403, json: { error: { message: "当前角色不可访问业务目录。" } } });
        if (term === "gateway") return route.fulfill({ status: 503, contentType: "text/plain", body: "Unavailable" });
        if (term === "retry") return route.fulfill({ status: 500, json: { error: { code: "SEARCH_DATA_SOURCE_ERROR", message: "搜索模块暂时不可用，请稍后重试。" } } });
        if (term === "proxy") return route.fulfill({ contentType: "text/html", body: "<!doctype html><title>Proxy</title>" });
        if (term === "database-config" || term === "custom-error") return route.fulfill({ status: 500, json: {
          error: { code: "SEARCH_DATA_SOURCE_ERROR", message: term === "database-config" ? "数据库配置文件不存在" : "Custom diagnostic" },
        } });
        const scope = url.searchParams.get("scope");
        if (term === "absent" || term === "partial-empty") return route.fulfill({ json: {
          query: term, scope, total: 0, partial: term === "partial-empty",
          groups: scope === "asset" ? [{ type: "asset", label: "资产", module: "dwm", count: 0, hasMore: false, items: [] }] : [],
        } });
        await gate;
        return route.fulfill({ json: {
          query: term, scope: "asset", partial: true, total: 8, expandedTerms: ["交易额", "GMV"],
          groups: [{ type: "asset", label: "资产", module: "dwm", count: 8, hasMore: true,
            items: [{ id: "42", assetId: 42, title: "order_items", subtitle: "合成业务表", meta: "DWD", module: "dwm",
              ref: "order_items", type: "asset", category: "资产", matchedFields: [{ label: "字段", value: "订单编号" }] }] }],
        } });
      }
      default: return route.fulfill({ json: { items: [] } });
    }
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto(`/?${new URLSearchParams({ q: query, scope: "asset" })}`);
  const panel = page.locator("#sp-search-panel");
  const initialUrl = page.url();
  try {
    await expect(panel.getByText(`正在搜索 “${query}”…`, { exact: true })).toBeVisible();
    await toEnglish(page);
    await expect(panel.getByText(`Searching for “${query}”…`, { exact: true })).toBeVisible();
  } finally {
    release();
  }
  await expect(panel).toContainText("Search results are incomplete");
  await expect(panel.locator(".sp-result-summary")).toContainText(`8 results for “${query}” in the available categories`);
  await expect(panel.locator(".sp-result-summary b")).toHaveText("8");
  await expect(panel).toContainText("including synonyms or aliases: 交易额, GMV");
  await expect(panel).toContainText("Showing 1 of 8");
  await expect(panel).toContainText("合成业务表 · Assets");
  await expect(panel).toContainText("Matched: Field 订单编号");
  await expect(panel.getByRole("button", { name: "View all results for Assets" })).toHaveText("View all 8 results");
  await expect(page).toHaveURL(initialUrl);
  await expect(page.locator(".sp-search-field input")).toHaveValue(query);
  expect(requests.filter(request => request.startsWith("GET /api/search?"))).toHaveLength(1);
  expect(requests.filter(request => !request.startsWith("GET "))).toEqual([]);

  const input = page.locator(".sp-search-field input");
  await input.fill("absent");
  await input.press("Enter");
  await expect(panel.locator(".sp-group-count")).toHaveText("0 results");
  await expect(panel.locator(".sp-hit")).toHaveCount(0);
  await expect(panel.getByRole("heading", { name: "No exact asset matches found" })).toBeVisible();
  await expect(panel.getByRole("button", { name: "Clear search" })).toBeVisible();
  await expect(panel).not.toContainText("Ask AI");
  await input.fill("partial-empty");
  await input.press("Enter");
  await expect(panel.getByText("No matches in the available categories")).toBeVisible();
  await expect(panel.getByText("No exact asset matches found")).toHaveCount(0);
  await expect(panel.getByRole("region", { name: "Related Asset Recommendations" })).toBeVisible();
  await page.getByRole("group", { name: "Search scope" }).getByRole("button", { name: "All", exact: true }).click();
  for (const [term, copy] of [
    ["absent", "No exact asset matches found"],
    ["partial-empty", "No matches in the available categories"],
    ["denied", "Check your access to the selected search scope."],
    ["gateway", "The search request returned HTTP 503. Use Search to try again."],
    ["proxy", "The search API returned HTML instead of JSON. Check the API proxy and backend service."],
    ["database-config", "The database configuration file is missing. Contact your administrator."],
    ["custom-error", "Custom diagnostic"],
    ["retry", "Search failed"],
  ] as const) {
    await input.fill(term);
    await input.press("Enter");
    await expect(panel.getByText(copy, { exact: true })).toBeVisible();
    if (term === "partial-empty") {
      const related = panel.getByRole("region", { name: "Related Asset Recommendations" });
      await expect(related).toContainText("Some recommendations are unavailable.");
      await expect(related).toContainText("1 result");
      await expect(related.getByRole("button")).toContainText("会员编码");
      await expect(related).toContainText("Parent table: 会员表");
      await expect(related).toContainText("Matched on: Verified against the current shared catalog, 业务证据原文");
    }
  }
  await expect(panel.getByRole("alert")).toContainText("Use Search to try again.");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(panel.getByRole("alert")).toContainText("Search failed");
  expect(requests.filter(request => request.startsWith("GET /api/search?") && new URLSearchParams(request.split("?")[1]).get("q") === "retry")).toHaveLength(2);
});

for (const [record, name, count] of [
  ["legacy", "multi_query_rag", 3],
  ["contract", "external_answered", 1],
] as const) {
  test(`Remote: live switching never replays a completed search or AI request (${record})`, async ({ page }) => {
    test.skip(!remote, "Replays the committed backend SSE contract over the Remote HTTP transport.");
    const fixture: { scenarios: { name: string; query: string; events: { event: string; data: string }[] }[] } =
      JSON.parse(readFileSync(new URL(`../../backend/tests/fixtures/ai_ask_stream_${record}.json`, import.meta.url), "utf8"));
    const scenario = fixture.scenarios.find(item => item.name === name);
    const answerFrame = scenario?.events.find(item => item.event === "answer");
    if (!scenario || !answerFrame) throw new Error("The backend fixture must include an answered SSE scenario.");
    const answer = JSON.parse(answerFrame.data).data.response.answer as string;
    const stream = scenario.events.map(({ event, data }) => `event: ${event}\ndata: ${data}\n\n`).join("");
    const requests = recordApi(page);
    const hit = "REMOTE_LOCALE_SEARCH_ROW";
    await page.route(url => url.pathname.startsWith("/api/"), route => {
      const url = new URL(route.request().url());
      switch (url.pathname) {
        case "/api/auth/me": return route.fulfill({ status: 401, json: {} });
        case "/api/public-catalog/config": return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
        case "/api/system/public-config":
          return route.fulfill({ json: { data: { site: { display_name: url.searchParams.get("lang") === "en-US" ? "English portal" : "中文门户" } } } });
        case "/api/system/menus": return route.fulfill({ json: { items: [warehouseMenu] } });
        case "/api/ai/status": return route.fulfill({ json: { enabled: true } });
        case "/api/ai/ask/stream": return route.fulfill({ contentType: "text/event-stream", body: stream });
        case "/api/search": return route.fulfill({ json: {
          query: url.searchParams.get("q"), scope: url.searchParams.get("scope"),
          total: 1, partial: false, failedGroups: [],
          groups: [{ type: "asset", label: "资产", module: "dwm", count: 1, hasMore: false,
            items: [{ id: "asset:42", assetId: 42, title: hit, subtitle: "合成测试表", meta: "", module: "dwm",
              ref: hit, type: "asset", category: "资产", matchedFields: [] }] }],
        } });
        default: return route.fulfill({ json: { items: [] } });
      }
    });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.emulateMedia({ colorScheme: "light" });
    await page.goto("/");
    const query = page.getByRole("textbox", { name: "搜索数据资产" });
    await page.getByRole("group", { name: "搜索范围" }).getByRole("button", { name: "资产", exact: true }).click({ timeout: 10_000 });
    await query.fill(scenario.query);
    await query.press("Enter");
    const searchRow = page.locator(".sp-hit-title").filter({ hasText: hit });
    await expect(searchRow).toBeVisible();
    await page.getByRole("button", { name: "问 AI", exact: true }).click();
    const answerText = page.locator(".sp-ai-summary");
    await expect(answerText).toContainText(answer.split("\n")[0]!);
    const original = await answerText.innerText();
    const process = page.locator(".sp-ai-execution");
    await process.locator(":scope > summary").click();
    await process.getByText("查看完整执行步骤", { exact: true }).click();
    await expect(process).toContainText(`实际 HTTP 检索请求 ${count} 次`);
    await expect(process).toContainText(record === "legacy" ? "排名融合：RRF" : "同一身份只保留第一次命中");
    expect(requests.filter(request => request.startsWith("POST /api/ai/ask/stream"))).toHaveLength(1);
    expect(requests.filter(request => request.startsWith("GET /api/search?"))).toHaveLength(1);

    const url = page.url();
    requests.length = 0;
    await toEnglish(page);
    await expect(page.locator(".brand-name")).toContainText("English portal");
    await expect(page.locator("#sp-ai-tab")).toHaveAttribute("aria-selected", "true");
    await expect(answerText).toHaveText(original);
    await expect(process.getByText("Full execution steps", { exact: true })).toBeVisible();
    await expect(process.getByText(record === "legacy" ? /3 HTTP retrieval requests sent/ : /1 HTTP retrieval request sent/).first()).toBeVisible();
    await expect(process.getByText(record === "legacy" ? /Candidates merged and deduplicated/ : /Candidates deduplicated by catalog identity/)).toBeVisible();
    if (record === "contract") {
      await expect(process).toContainText("The first result for each identity was kept without reranking.");
      await expect(process).not.toContainText("RRF");
      await expect(process).toContainText("Search complete.");
    } else {
      await expect(process).toContainText("Rank fusion: RRF");
    }
    await expect(page.locator(".sp-search-field input")).toHaveValue(scenario.query);
    await expect(page).toHaveURL(url);
    await page.locator("#sp-search-tab").click();
    await expect(searchRow).toBeVisible();
    await expect(page.locator(".sp-result-summary")).toHaveText(`1 result for “${scenario.query}”`);
    expect(requests).toEqual(["GET /api/system/public-config?lang=en-US"]);
  });
}

for (const mode of ["Mock", "Remote"] as const) {
  test(`${mode}: login errors switch languages without resubmitting or clearing the form`, async ({ page }, info) => {
    test.skip(remote !== (mode === "Remote"), "Requires the matching API mode.");
    const requests = recordApi(page);
    if (remote) {
      await page.route(url => url.pathname.startsWith("/api/"), route => {
        switch (new URL(route.request().url()).pathname) {
          case "/api/auth/me": return route.fulfill({ status: 401, json: {} });
          case "/api/auth/login": return route.fulfill({ status: 401, json: {
            error: { code: "INVALID_CREDENTIALS", message: "账号或密码不正确，请重试。" },
          } });
          case "/api/public-catalog/config": return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
          case "/api/system/public-config": return route.fulfill({ json: { data: { site: {} } } });
          case "/api/system/menus": return route.fulfill({ json: { items: [warehouseMenu] } });
          default: return route.fulfill({ json: { items: [] } });
        }
      });
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");
    await page.getByRole("button", { name: "登录", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: /管理员登录|Administrator sign in/ });
    // Wait for LoginModal's initial focus before moving to the password field.
    const username = dialog.getByPlaceholder("请输入管理员账号");
    await expect(username).toBeFocused();
    await username.fill("example");
    await dialog.getByPlaceholder("请输入密码").fill("example");
    await dialog.getByRole("button", { name: "登录", exact: true }).click();
    await expect(dialog.locator(".login-err")).toHaveText("账号或密码不正确，请重试");
    await dialog.screenshot({ path: info.outputPath("login-zh.png") });
    // The modal covers the switcher. Use the same locale action as the header.
    await page.evaluate(async () => {
      const localePath = "/src/i18n/index.ts";
      const { changeLanguage } = await import(localePath);
      await changeLanguage("en-US");
    });
    await expect(dialog.locator(".login-err")).toHaveText("Incorrect username or password. Try again.");
    await expect(dialog.getByPlaceholder("Enter the administrator username")).toHaveValue("example");
    await expect(dialog.getByPlaceholder("Enter the password")).toHaveValue("example");
    expect(requests.filter(value => value.startsWith("POST "))).toEqual(remote ? ["POST /api/auth/login"] : []);
    await dialog.screenshot({ path: info.outputPath("login-en.png") });
  });
}

test("Remote: reconciliation snapshot captions relabel without changing technical evidence", async ({ page }) => {
  test.skip(!remote, "Uses intercepted Remote reconciliation evidence.");
  const observed = "2026-12-01T00:00:00Z";
  const requests = recordApi(page);
  await page.route(url => url.pathname.startsWith("/api/"), route => {
    switch (new URL(route.request().url()).pathname) {
      case "/api/auth/me": return route.fulfill({ json: { data: {
        role: "admin", user: "reviewer", permissions: ["asset:read", "system:param:read"],
      } } });
      case "/api/public-catalog/config": return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
      case "/api/system/public-config": return route.fulfill({ json: { data: { site: {} } } });
      case "/api/system/menus": return route.fulfill({ json: { items: [warehouseMenu, {
        ...warehouseMenu, id: "10", code: "lineage", path: "/lineage", name: "血缘分析",
      }] } });
      case "/api/lineage/initial-view": return route.fulfill({ json: { data: {
        bootstrap: { mode: "persistent", status: "no_active_snapshot" }, graph: null,
      } } });
      case "/api/lineage/reconciliation/current": return route.fulfill({ json: { data: {
        state: "ready", batch: "public-comparison", summary: {}, coverage: "FULL", visibility: "complete",
        snapshots: {
          environment: "DEMO", generated_at: observed,
          sql_source_profile: "SQL", sql_snapshot: { batch_id: "sql-42", observed_at: observed },
          schedule_source_profile: "调度来源", schedule_snapshot: { batch_id: "batch-17", observed_at: observed },
        },
      } } });
      case "/api/lineage/reconciliation/rows": return route.fulfill({ json: { data: { items: [], total: 0 } } });
      default: return route.fulfill({ json: { items: [] } });
    }
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/lineage");
  await page.getByRole("button", { name: "依赖对账", exact: true }).click();
  const snapshots = page.locator(".rec-snapshots");
  await snapshots.locator("summary").click();
  await expect(snapshots).toContainText("调度 · ACTIVE");
  const schema = page.getByRole("textbox", { name: "Schema", exact: true });
  await schema.fill("DWD");
  await expect(page.locator(".rec-panel .impact-inventory [role=status]").first()).toContainText("当前条件下没有可见关系");
  const before = requests.filter(value => value.includes("/lineage/reconciliation/"));
  await toEnglish(page);
  await expect(snapshots).toContainText("Schedule · ACTIVE");
  await expect(snapshots).toContainText("调度来源 · batch-17");
  await expect(schema).toHaveValue("DWD");
  expect(requests.filter(value => value.includes("/lineage/reconciliation/"))).toEqual(before);
});
