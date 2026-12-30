import assert from "node:assert/strict";
import test from "node:test";

import { getAssetTablePage, getAssetTables } from "./assets.ts";
import { DWM_TABLES } from "../data/tables.ts";
import {
  buildMockSearchResult,
  disabledRagRecommendations,
  parseRagRecommendationsResponse,
  type SearchResult,
} from "./search.ts";

const ALL_MODULES: ReadonlySet<string> = new Set([
  "dwm",
  "upstream",
  "mapping",
  "root",
  "indicator",
  "report",
  "apiAsset",
  "push",
  "codeTable",
]);

/** Field-only business words of the mock dataset (absent from table metadata). */
const FIELD_ONLY_KEYWORD = "SKU 标识";
const MULTI_FIELD_KEYWORD = "标识";

function assetGroup(result: SearchResult) {
  const group = result.groups.find((item) => item.type === "asset");
  assert.ok(group, "asset group is expected");
  return group;
}

test("RAG-disabled responses are explicit and never fabricate recommendations", () => {
  assert.deepEqual(disabledRagRecommendations("  业务概念  "), {
    query: "业务概念",
    status: "disabled",
    recommendations: [],
    count: 0,
    elapsedMs: 0,
    reasonCode: "disabled",
  });
});

test("RAG response parsing rejects malformed optional payloads", () => {
  const valid = {
    query: "业务概念",
    status: "available",
    recommendations: [{
      assetId: 42,
      assetType: "table",
      name: "canonical_table",
      displayName: "规范表名",
      description: "",
      domain: "",
      layer: "",
      evidence: ["字段语义匹配"],
    }],
    count: 1,
    elapsedMs: 12,
  };
  assert.deepEqual(parseRagRecommendationsResponse(valid, "业务概念"), valid);
  for (const assetId of [0, -1, "42", Number.MAX_SAFE_INTEGER + 1, "9223372036854775808"]) {
    const recommendations = [{ ...valid.recommendations[0], assetId }];
    assert.throws(() => parseRagRecommendationsResponse({ ...valid, recommendations }, valid.query));
  }
  assert.throws(
    () => parseRagRecommendationsResponse({ ...valid, recommendations: undefined }, "业务概念"),
    /Invalid RAG recommendations response/,
  );
  assert.throws(
    () => parseRagRecommendationsResponse({ ...valid, query: "other" }, "业务概念"),
    /Invalid RAG recommendations response/,
  );
});

test("mock asset search recalls an asset through a field-only keyword", () => {
  const result = buildMockSearchResult(FIELD_ONLY_KEYWORD, "asset", 5, ALL_MODULES);
  const group = assetGroup(result);

  assert.equal(result.scope, "asset");
  assert.deepEqual(result.groups.map((item) => item.type), ["asset"]);
  assert.equal(group.count, 9);
  assert.equal(group.items.length, 5);
  assert.equal(group.hasMore, true);
  assert.equal(result.total, 9);
  assert.equal(result.hasMore, true);
  for (const item of group.items) {
    assert.equal(item.type, "asset");
    assert.ok(
      item.matchedFields.some((match) => match.label === "字段"),
      "a field-only hit must be explained by a field matchedFields entry",
    );
  }
});

test("mock asset search returns an asset once when several fields match", () => {
  const result = buildMockSearchResult(MULTI_FIELD_KEYWORD, "asset", 50, ALL_MODULES);
  const group = assetGroup(result);
  const ids = group.items.map((item) => item.id);

  assert.equal(new Set(ids).size, ids.length, "assets must not be duplicated");
  assert.equal(group.count, ids.length);
  assert.equal(group.hasMore, false);

  const multi = group.items.find((item) => item.id === "dwm_product_sku_detail_di");
  assert.ok(multi, "expected a mock asset with several matching fields");
  const fieldMatches = multi.matchedFields.filter((match) => match.label === "字段");
  assert.ok(fieldMatches.length >= 2);
  assert.ok(fieldMatches.length <= 3, "matchedFields must stay light");
  assert.equal(fieldMatches[0]?.value, "sku_id SKU 标识");
});

test("mock groups keep the remote count/hasMore/items contract", () => {
  const result = buildMockSearchResult(FIELD_ONLY_KEYWORD, "all", 5, ALL_MODULES);

  for (const group of result.groups) {
    assert.deepEqual(Object.keys(group).sort(), [
      "count",
      "hasMore",
      "items",
      "label",
      "module",
      "type",
    ]);
    assert.equal(group.count > group.items.length, group.hasMore);
  }
  assert.equal(
    result.total,
    result.groups.reduce((sum, group) => sum + group.count, 0),
  );
  assert.equal(result.estimatedTotal, result.total);
  assert.equal(
    result.hasMore,
    result.groups.some((group) => group.hasMore),
  );
});

test("mock asset scope is repeatable and keeps a non-matching group", () => {
  const first = buildMockSearchResult(FIELD_ONLY_KEYWORD, "asset", 5, ALL_MODULES);
  const second = buildMockSearchResult(FIELD_ONLY_KEYWORD, "asset", 5, ALL_MODULES);
  assert.deepEqual(first, second);

  const empty = buildMockSearchResult("完全不存在的业务词", "asset", 5, ALL_MODULES);
  assert.deepEqual(empty.groups.map((group) => group.type), ["asset"]);
  assert.equal(empty.groups[0]?.count, 0);
  assert.equal(empty.groups[0]?.hasMore, false);
  assert.equal(empty.total, 0);
});

test("mock asset scope follows the enabled module set", () => {
  const withoutDwm = buildMockSearchResult(
    FIELD_ONLY_KEYWORD,
    "asset",
    5,
    new Set(["upstream"]),
  );
  assert.deepEqual(withoutDwm.groups, []);
});

test("mock asset search results are always recallable by the mock asset list", async () => {
  // The mock asset list also expands the base catalog into layer variants, so
  // the list may return more assets; the search results must never be a dead end.
  for (const keyword of [FIELD_ONLY_KEYWORD, "会员", "DWM"]) {
    const result = buildMockSearchResult(keyword, "asset", 50, ALL_MODULES);
    const group = assetGroup(result);
    const page = await getAssetTablePage({ keyword, page: 1, pageSize: 200 });
    const listed = new Set(page.items.map((item) => item.name));

    for (const item of group.items) {
      assert.ok(
        listed.has(item.id),
        `search result ${item.id} must be recallable in the asset list (${keyword})`,
      );
    }
    assert.ok(page.total >= group.count);
    assert.ok(group.count > 0);
  }
});

test("expanded asset results stay reachable through the original keyword and explicit mode", async () => {
  const keyword = "用户";
  const result = buildMockSearchResult(keyword, "asset", 50, ALL_MODULES);
  const group = assetGroup(result);
  assert.equal(result.expandedFrom, keyword);
  assert.ok(group.count > 0);
  assert.equal((await getAssetTablePage({ keyword })).total, 0);

  const params = { keyword, keywordMode: "expanded" } as const;
  const rows = await getAssetTables(params);
  const listed = new Set(rows.map((row) => row.name));
  for (const item of group.items) assert.ok(listed.has(item.id));
  const page = await getAssetTablePage({ ...params, page: 2, pageSize: 1 });
  assert.ok(page.total > 1);
  assert.equal(page.total, rows.length);
  assert.deepEqual(page.items.map((row) => row.name), rows.slice(1, 2).map((row) => row.name));
  assert.deepEqual(page.items[0]?.fields, []);
  const unmapped = { keyword: FIELD_ONLY_KEYWORD };
  assert.deepEqual(
    await getAssetTablePage({ ...unmapped, keywordMode: "expanded" }),
    await getAssetTablePage(unmapped),
  );
});

test("mock non-asset entities keep their existing contract", () => {
  const result = buildMockSearchResult("会员", "system", 5, ALL_MODULES);
  const group = result.groups[0];
  assert.ok(group);
  assert.equal(group.type, "system");
  assert.deepEqual(Object.keys(group).sort(), [
    "count",
    "hasMore",
    "items",
    "label",
    "module",
    "type",
  ]);
  for (const item of group.items) {
    assert.equal(item.type, "system");
    assert.equal(item.assetId, undefined);
    assert.deepEqual(Object.keys(item).sort(), [
      "category",
      "id",
      "matchedFields",
      "meta",
      "module",
      "ref",
      "subtitle",
      "title",
      "type",
    ]);
  }
});

test("mock system search mirrors the remote internal locator fields", () => {
  for (const keyword of ["FUL", "up_fulfillment", "ful.demo.invalid", "DEMO_FUL_OWNER"]) {
    const result = buildMockSearchResult(keyword, "system", 5, ALL_MODULES);
    const group = result.groups[0];
    assert.ok(group, `system group is expected for ${keyword}`);
    assert.ok(group.count >= 1, `keyword ${keyword} must hit the system group`);
    const item = group.items.find((entry) => entry.id === "up_fulfillment");
    assert.ok(item, `keyword ${keyword} must recall up_fulfillment`);
    assert.equal(item.meta, "演示数据维护组");
  }
});

test("mock asset search does not infer a schema from its layer", () => {
  const result = buildMockSearchResult("DWS_DWM", "asset", 5, ALL_MODULES);
  const group = assetGroup(result);

  assert.equal(group.count, 0);
});

test("asset search results retain the row grain and description", () => {
  const table = DWM_TABLES[0];
  assert.ok(table);
  const result = buildMockSearchResult(table.name, "asset", 5, ALL_MODULES);
  const group = assetGroup(result);
  const item = group.items.find((entry) => entry.id === table.name);

  assert.ok(item);
  assert.match(item.meta, new RegExp(table.grain));
  assert.match(item.meta, new RegExp(table.desc));
});

test("expanded totals and evidence use the full record union even when the preview is full", () => {
  const saved = DWM_TABLES.slice();
  const table = (name: string, cn: string) => ({
    name, cn, domain: "", layer: "", owner: "", grain: "", cycle: "", desc: "", fields: [],
  });
  const sources = [
    table("inventory", "late term"),
    table("stock_inventory", "both"),
    table("stock_inventory", "same name"),
    { ...table("other", "field only"), fields: ["stock_code", "inventory_status"].map((name) => ({
      name, cn: "", type: "varchar", nullable: true, pk: false, part: false, enum: null,
    })) },
  ];
  try {
    DWM_TABLES.splice(0, DWM_TABLES.length, ...sources);
    for (const limit of [1, 1.5, 2, 5]) {
      const result = buildMockSearchResult("库存", "asset", limit, ALL_MODULES);
      const group = assetGroup(result);
      assert.equal(result.total, 4);
      assert.equal(result.estimatedTotal, 4);
      assert.equal(group.count, 4);
      assert.equal(result.hasMore, limit < 4);
      assert.equal(group.hasMore, limit < 4);
      assert.deepEqual(result.expandedTerms, ["stock", "inventory"]);
      assert.deepEqual(group.items.map(item => item.subtitle),
        ["both", "same name", "field only", "late term"].slice(0, limit));
      assert.deepEqual(group.items.map(item => item.matchedFields[0]?.value),
        ["库存 → stock", "库存 → stock", "库存 → stock", "库存 → inventory"].slice(0, limit));
      if (limit === 5) {
        assert.deepEqual(group.items[2]?.matchedFields.slice(1), [{ label: "字段", value: "stock_code" }]);
      }
    }
    DWM_TABLES.push(table("库存", "exact"));
    const exact = buildMockSearchResult("库存", "asset", 5, ALL_MODULES);
    assert.equal(exact.total, 1);
    assert.equal(exact.expandedTerms, undefined);
    DWM_TABLES.splice(0, DWM_TABLES.length, table("stock_inventory", "both"));
    const overlap = buildMockSearchResult("库存", "asset", 1, ALL_MODULES);
    assert.equal(overlap.total, 1);
    assert.deepEqual(overlap.expandedTerms, ["stock", "inventory"]);
  } finally {
    DWM_TABLES.splice(0, DWM_TABLES.length, ...saved);
  }
});

test("mock search expands generic synonyms and English aliases when exact search has zero hits", () => {
  const gmv = buildMockSearchResult("gmv", "all", 10, ALL_MODULES);
  assert.ok(gmv.total > 0);
  assert.equal(gmv.expandedFrom, "gmv");
  assert.ok(Array.isArray(gmv.expandedTerms) && gmv.expandedTerms.length > 0);
  const gmvItems = gmv.groups.flatMap((group) => group.items);
  assert.ok(
    gmvItems.some((item) => item.matchedFields.some((match) => match.label === "别名扩展")),
  );

  const user = buildMockSearchResult("用户", "all", 10, ALL_MODULES);
  assert.ok(user.total > 0);
  assert.equal(user.expandedFrom, "用户");
  assert.ok(user.expandedTerms?.includes("会员"));

  const exactOrder = buildMockSearchResult("订单", "all", 10, ALL_MODULES);
  assert.ok(exactOrder.total > 0);
  assert.equal(exactOrder.expandedFrom, undefined);
});
