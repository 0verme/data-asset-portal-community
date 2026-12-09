import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { roles, states } from "../../api/mappingReferences.ts";
import { i18n, i18nReady } from "../../i18n/index.ts";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

test("reference controls translate every wire role and status and retain the registered notes", async () => {
  await i18nReady;
  for (const lng of ["en-US", "zh-CN"] as const) {
    const t = i18n.getFixedT(lng, "fieldMapping");
    for (const [group, codes] of [["roles", roles], ["states", states]] as const) {
      const labels = i18n.getResource(lng, "fieldMapping", `references.${group}`);
      assert.deepEqual(Object.keys(labels).sort(), Object.keys(codes).sort());
      for (const [code, original] of Object.entries(codes)) {
        if (lng === "zh-CN") assert.equal(labels[code], original);
        else assert.match(labels[code], /^[A-Za-z]/);
      }
    }
    const note = "客户.分类 = ref.code";
    assert.ok(t("references.processingNote", { note }).endsWith(note));
  }
});

test("field reference links retain the authorized asset and field identity across locales", () => {
  const references = read("./MappingReferences.tsx");
  const view = read("../views/AssetView.tsx");
  assert.match(references, /encodeURIComponent\(item\.assetName \?\? ""\)\s*\+\s*"\?assetId="\s*\+\s*item\.assetId\s*\+\s*\(item\.fieldId \? "&fieldId=" \+ item\.fieldId : ""\)/);
  assert.match(references, /item\.assetAvailable && item\.assetName \? <a href=\{link\}>\{asset\}<\/a> : asset/);
  assert.match(view, /detailAsset\.assetId === route\.assetId[\s\S]*?field\.fieldId === route\.fieldId && field\.assetId === route\.assetId/);
  assert.match(view, /if \(route\.fieldId != null && !targetField\)[\s\S]*?title=\{t\("fieldUnavailableTitle"\)\}[\s\S]*?desc=\{t\("fieldUnavailableDescription"\)\}/);
});
