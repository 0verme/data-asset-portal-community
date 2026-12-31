import assert from "node:assert/strict";
import test from "node:test";

import { hasBusinessAnswer } from "../components/portal/aiAskHistory.ts";
import { parseAiAskExecutionEvent } from "./aiAskExecution.ts";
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

test("code tables use an approved header and never navigate by reusable table code", () => {
  const header = { assetType: "code_table" as const, assetId: id, source: "dap_catalog" };
  const candidate = {
    ...header, retrievalSource: "external", displayName: "月相分类", name: "CT_PHASE",
    matchReason: "获准的表头", description: "", relevance: "direct", domain: "", layer: "",
  };
  const response = {
    status: "answered", answer: "已核验", candidates: [candidate], citations: [header],
    retrievalStatus: "available", generationStatus: "completed", resultsTruncated: false,
    elapsedMs: 10, reasonCode: null,
  };
  const parsed = parseAiAskResponse(response);
  assert.ok(parsed.candidates[0]);
  assert.equal(businessEvidenceLink(parsed.candidates[0]), `/?evidence=code_table.${id}`);
  assert.equal(businessEvidenceLink({ ...header, assetId: candidate.name }), null);
  for (const extra of [{ retrievalSource: "local" }, { description: "unapproved" }]) {
    assert.throws(() => parseAiAskResponse({ ...response, candidates: [{ ...candidate, ...extra }] }));
  }
});

test("registration choices are transient and limited to one verified business partition", () => {
  const option = { kind: "report", name: "观测日报", code: "RPT_MOON", locator: id };
  const parse = (choices: unknown[], step = "business-evidence", status = "clarification") => parseAiAskExecutionEvent({
    event: "step_complete",
    data: JSON.stringify({
      request_id: "ffffaaaa", timestamp: "2026-01-01T00:00:00Z", message: "请选择",
      step_id: step, data: { status, choices },
    }),
  });
  const frame = parse([option]);
  assert.deepEqual(frame.data?.choices, [option]);
  assert.equal(hasBusinessAnswer([frame]), true);
  assert.throws(() => parse([option], "planning"));
  assert.throws(() => parse([option], "business-evidence", "available"));
  for (const invalid of [
    [], [option, option], [{ ...option, locator: "RPT_MOON" }], [{ ...option, path: "/internal" }],
    [{ ...option, name: "invalid\nname" }], [{ ...option, kind: "indicator" }],
    [option, { ...option, kind: "api", locator: id.slice(0, -1) + "b" }],
  ]) assert.throws(() => parse(invalid));
});

test("a reviewed metric reference cannot be redirected or saved as replayable Ask history", () => {
  const citation = { assetType: "indicator", assetId: "SYN_ONE", source: "dap_catalog" };
  const candidate = {
    ...citation, retrievalSource: "external", name: "SYN_ONE", displayName: "Sample",
    matchReason: "Source", description: "", relevance: "direct", domain: "", layer: "",
    indicatorReference: "b".repeat(64),
  };
  const response = {
    status: "answered", answer: "Sample", candidates: [candidate], citations: [citation],
    retrievalStatus: "available", generationStatus: "completed", resultsTruncated: false,
    elapsedMs: 10, reasonCode: null,
  };
  const parsed = parseAiAskResponse(response);
  assert.equal(parsed.candidates[0]?.indicatorReference, candidate.indicatorReference);
  assert.throws(() => parseAiAskResponse({ ...response, candidates: [{ ...candidate, indicatorReference: "../" }] }));
  const bound = { ...citation, indicatorReference: candidate.indicatorReference };
  assert.equal(parseAiAskResponse({ ...response, citations: [bound] }).citations[0]?.indicatorReference, candidate.indicatorReference);
  assert.equal(parseAiAskResponse({ ...response, citations: [bound],
    candidates: [{ ...candidate, indicatorReference: undefined }] }).candidates[0]?.indicatorReference, candidate.indicatorReference);
  for (const indicatorReference of ["../", "c".repeat(64)]) {
    assert.throws(() => parseAiAskResponse({ ...response, citations: [{ ...citation, indicatorReference }] }));
  }
  assert.ok(hasBusinessAnswer([{
    event: "answer", data: { response: parsed }, stepId: "answer", requestId: "turn",
    timestamp: "2020-01-01T00:00:00.000Z", message: "Sample",
  }]));
});
