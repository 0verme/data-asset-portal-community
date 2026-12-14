import assert from "node:assert/strict";
import test from "node:test";

import type { AiAskCandidate, AiAskCitation } from "../api/aiAsk.ts";
import { askCandidateTarget, askCitationLabels, selectVerifiedCitedCandidates } from "./aiAskSources.ts";

function candidate(assetId: number, fieldId: number | null = null): AiAskCandidate {
  return {
    assetId,
    fieldId,
    assetType: fieldId === null ? "table" : "field",
    name: fieldId === null ? `table_${assetId}` : `field_${fieldId}`,
    displayName: fieldId === null ? `表 ${assetId}` : `字段 ${fieldId}`,
    description: "",
    tableName: `table_${assetId}`,
    tableDisplayName: `表 ${assetId}`,
    tableDescription: "",
    fieldName: fieldId === null ? null : `field_${fieldId}`,
    fieldDisplayName: fieldId === null ? null : `字段 ${fieldId}`,
    fieldDescription: "",
    domain: "测试主题域",
    layer: "DWS",
    source: "dap_catalog",
    matchReason: "经目录核实",
    relevance: "direct",
  };
}

function citation(assetId: number, fieldId: number | null = null): AiAskCitation {
  return { assetId, assetType: fieldId === null ? "table" : "field", fieldId, source: "dap_catalog" };
}

test("source section includes only DAP catalog candidates explicitly cited by the answer", () => {
  const citedTable = candidate(12);
  const citedField = candidate(12, 34);
  const uncited = candidate(99);
  const untrustedSource = { ...candidate(88), source: "unknown" } as unknown as AiAskCandidate;

  assert.deepEqual(
    selectVerifiedCitedCandidates(
      [citedTable, citedField, uncited, untrustedSource],
      [citation(12), citation(12, 34), { assetId: 88, assetType: "table", fieldId: null, source: "dap_catalog" }],
    ),
    [citedTable, citedField],
  );
});

test("type-qualified citations do not collide when catalog codes are equal", () => {
  const report: AiAskCandidate = { ...candidate(1), assetId: "SHARED-001", assetType: "report" };
  const indicator: AiAskCandidate = { ...report, assetType: "indicator" };
  const api: AiAskCandidate = { ...report, assetType: "api" };
  const citations: AiAskCitation[] = [
    { assetId: "SHARED-001", assetType: "indicator", fieldId: null, source: "dap_catalog" },
    { assetId: "SHARED-001", assetType: "api", fieldId: null, source: "dap_catalog" },
  ];
  for (const [source, module] of [[report, "report"], [indicator, "indicator"], [api, "apiAsset"]] as const) {
    const target = askCandidateTarget(source);
    assert.equal(target.module, module);
    assert.equal(target.type, source.assetType);
    assert.equal(target.ref, source.assetId);
    assert.equal(target.fieldId, undefined);
  }
  assert.deepEqual(selectVerifiedCitedCandidates([report, indicator, api], citations), [indicator, api]);
});

test("field citations do not accidentally cite their containing table", () => {
  const table = candidate(42);
  const field = candidate(42, 7);

  assert.deepEqual(selectVerifiedCitedCandidates([table, field], [citation(42, 7)]), [field]);
  assert.deepEqual(selectVerifiedCitedCandidates([table, field], []), []);
});

test("source navigation keeps sibling field IDs and leaves table citations unqualified", () => {
  const [first, second, parent] = [candidate(42, 99), candidate(42, 100), candidate(42)].map(askCandidateTarget);
  for (const target of [first, second, parent]) {
    assert.equal(target?.module, "dwm");
    assert.equal(target.ref, "table_42");
    assert.equal(target.assetId, 42);
  }
  assert.equal(first?.fieldId, 99);
  assert.equal(second?.fieldId, 100);
  assert.notEqual(first?.id, second?.id);
  assert.equal(parent?.fieldId, undefined);
});

test("same display title only qualifies cited peers of the same type, independent of order", () => {
  const first = { ...candidate(12, 3), fieldDisplayName: "数量", fieldName: "qty" };
  const second = { ...first, assetId: 22, tableName: "table_22", fieldId: 4, relevance: "related" as const };
  const parent = { ...candidate(12), tableDisplayName: "数量" };
  const cited = selectVerifiedCitedCandidates([first, second, parent], [citation(12, 3), citation(12)]);
  assert.deepEqual(askCitationLabels(cited).map(row => row.qualifier), ["", ""]);
  const all = [second, first, parent];
  const rows = askCitationLabels(all);
  assert.deepEqual(rows.map(row => askCandidateTarget(row.item)), all.map(askCandidateTarget));
  assert.deepEqual(rows.map(row => row.qualifier), ["table_22.qty", "table_12.qty", ""]);
  assert.ok(rows.every(row => row.repeatedTitle));
  assert.deepEqual(askCitationLabels([...all].reverse()), [...rows].reverse());
});

test("citations distinguish sibling fields and use stable IDs when their qualified names also match", () => {
  const field = { ...candidate(10, 1), fieldDisplayName: "编号" };
  const sibling = { ...candidate(10, 2), fieldDisplayName: "编号" };
  const other = { ...field, assetId: 15, fieldId: 8 };
  const rows = askCitationLabels([field, sibling, other]);
  assert.deepEqual(rows.map(row => row.qualifier), [
    "table_10.field_1 · #10/1", "table_10.field_2", "table_10.field_1 · #15/8",
  ]);
});

test("same-name typed sources use catalog codes without changing unique labels", () => {
  const metric: AiAskCandidate = { ...candidate(12), assetType: "indicator", assetId: "C1",
    name: "short", displayName: "人数", tableName: null };
  const next = { ...metric, assetId: "C2" };
  const unique = candidate(3);
  const rows = askCitationLabels([metric, next, unique]);
  assert.deepEqual(rows.map(row => row.qualifier), ["C1", "C2", ""]);
  assert.equal(rows[2]?.repeatedTitle, false);
  assert.equal(rows[2]?.item, unique);
});
