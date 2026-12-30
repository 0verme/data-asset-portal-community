import assert from "node:assert/strict";
import test from "node:test";

import { assetResourcePath } from "../api/assets.ts";
import { parseCatalogJson, positiveCatalogId } from "./catalogId.ts";

test("catalog resource paths use canonical decimal IDs and fail closed for an already rounded number", () => {
  assert.equal(positiveCatalogId("  +00042 "), 42);
  assert.equal(positiveCatalogId("9007199254740991"), Number.MAX_SAFE_INTEGER);
  assert.equal(positiveCatalogId("009007199254740993"), "9007199254740993");
  assert.equal(assetResourcePath({ assetId: "9223372036854775807" }, "/ddl"), "/assets/9223372036854775807/ddl");
  for (const invalid of [0, -1, 1.9, true, "", "0x10", "1e10", "9223372036854775808", 2 ** 53]) {
    assert.equal(positiveCatalogId(invalid), null);
  }
  assert.throws(() => assetResourcePath({ assetId: 2 ** 53, tableName: "orders" }));
});

test("a runtime without JSON token access must never round a wide ID into a neighbor", t => {
  const native = JSON.parse;
  t.mock.method(JSON, "parse", (text: string, revive?: (key: string, value: unknown) => unknown) =>
    native(text, revive ? (key, value: unknown) => revive(key, value) : undefined));
  assert.deepEqual(parseCatalogJson('{"assetId":42}'), { assetId: 42 });
  assert.throws(() => parseCatalogJson('{"assetId":9007199254740993}'), /imprecise/);
});
