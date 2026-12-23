import assert from "node:assert/strict";
import test from "node:test";

import { businessEvidenceLink, getBusinessEvidence, parseAiAskResponse } from "./aiAsk.ts";

const id = `b1.7a175c93-5800-4589-9932-310baaf4fa1d.${"a".repeat(64)}`;

test("business evidence uses the immutable locator and the original approved kind", () => {
  assert.equal(businessEvidenceLink({ assetType: "report", assetId: id }), `/?evidence=report.${id}`);
  assert.equal(businessEvidenceLink({ assetType: "api", assetId: id }), `/?evidence=api.${id}`);
  assert.equal(businessEvidenceLink({ assetType: "api", assetId: "API_ORBIT" }), null);
  assert.equal(businessEvidenceLink({ assetType: "indicator", assetId: id }), null);
  assert.equal(businessEvidenceLink({ assetType: "report", assetId: "RPT_DAILY" }), null);
  assert.equal(businessEvidenceLink({ assetType: "table", assetId: 42 }), null);
});

test("unbound or damaged references cannot navigate or request an ordinary detail", async () => {
  for (const assetId of [id.slice(1), id.slice(0, -1), `${id}/other`, `${id}#`, id.toUpperCase()]) {
    assert.equal(businessEvidenceLink({ assetType: "report", assetId }), null);
    await assert.rejects(getBusinessEvidence(`report.${assetId}`), /Unavailable business reference/);
  }
});

test("the root categories abbreviation never selects the category-list route", () => {
  const root = { assetType: "root" as const, assetId: id, source: "dap_catalog" };
  const candidate = {
    ...root, retrievalSource: "external", displayName: "观测分类", name: "categories",
    matchReason: "获准的词根", description: "", relevance: "direct", domain: "", layer: "",
  };
  const response = {
    status: "answered", answer: "已核验", candidates: [candidate], citations: [root],
    retrievalStatus: "available", generationStatus: "completed", resultsTruncated: false,
    elapsedMs: 10, reasonCode: null,
  };
  const parsed = parseAiAskResponse(response);
  assert.ok(parsed.candidates[0]);
  assert.equal(businessEvidenceLink(parsed.candidates[0]), `/?evidence=root.${id}`);
  assert.equal(businessEvidenceLink({ ...root, assetId: "categories" }), null);
  assert.throws(() => parseAiAskResponse({ ...response, candidates: [{ ...candidate, retrievalSource: "local" }] }));
  assert.throws(() => parseAiAskResponse({
    ...response, candidates: [{ ...candidate, assetId: "categories" }],
    citations: [{ ...root, assetId: "categories" }],
  }));
});
