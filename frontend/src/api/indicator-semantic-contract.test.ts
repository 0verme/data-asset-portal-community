import assert from "node:assert/strict";
import test from "node:test";

import { getAssetTables } from "./assets.ts";
import { getIndicatorList, normalizeIndicatorPage } from "./indicator.ts";
import { parseCatalogJson } from "../utils/catalogId.ts";

test("mock asset selector exposes deterministic local identities", async () => {
  const tables = await getAssetTables({ layer: "DWM" });
  assert.ok(tables.length > 0);
  assert.ok(tables.every((table) => typeof table.assetId === "number" && Number.isInteger(table.assetId) && table.assetId > 0));
  assert.ok(tables.every((table) => table.fields.every((field) => typeof field.fieldId === "number" && field.fieldId > 0)));
  assert.ok(tables.every((table) => table.fields.every((field) => field.assetId === table.assetId)));
});

test("legacy mock indicators retain snapshots and additive semantic defaults", async () => {
  const indicators = await getIndicatorList();
  assert.ok(indicators.length > 0);
  assert.ok(indicators.every((indicator) => indicator.sourceAssetId === null));
  assert.ok(indicators.every((indicator) => indicator.resultFieldId === null));
  assert.ok(indicators.every((indicator) => indicator.semanticState === "candidate"));
  assert.ok(indicators.every((indicator) => indicator.resultTableName && indicator.resultFieldName));
});

test("indicator pages preserve legacy and nested IDs without stringifying an unsafe number", () => {
  const parse = (item: unknown) => normalizeIndicatorPage({
    items: [item], page: 1, pageSize: 20, total: 1,
    facets: { dimension: {}, status: {} }, stats: { indicatorCount: 1 },
  }).items[0]!;
  const item = parse(parseCatalogJson(
    '{"source_asset_id":9007199254740993,"result_field_id":9223372036854775807,' +
    '"sources":[{"asset_id":9007199254740993,"source_field_id":9223372036854775807,"relation_id":9007199254740994}]}',
  ));
  assert.equal(item.sourceAssetId, "9007199254740993");
  assert.equal(item.resultFieldId, "9223372036854775807");
  assert.equal(item.sources?.[0]?.assetId, item.sourceAssetId);
  assert.equal(item.sources?.[0]?.fieldId, item.resultFieldId);
  assert.equal(item.sources?.[0]?.relationId, "9007199254740994");
  assert.equal(parse({ sourceAssetId: " +007 " }).sourceAssetId, 7);
  for (const bad of [2 ** 53, "9223372036854775808", "1_2", true]) {
    assert.throws(() => parse({ resultFieldId: bad }), /Invalid indicator/);
    assert.throws(() => parse({ sources: [{ assetId: 1, sourceFieldId: bad }] }), /Invalid indicator/);
  }
});
