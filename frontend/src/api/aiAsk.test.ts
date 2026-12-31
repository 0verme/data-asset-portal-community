import assert from "node:assert/strict";
import test from "node:test";

import {
  parseAiAskAvailability,
  parseAiAskProgressStep,
  parseAiAskResponse,
} from "./aiAsk.ts";
import { createMockAiAnswer } from "../mock/aiAsk.ts";

const validCandidate = {
  assetId: 42,
  fieldId: 99,
  assetType: "field",
  tableName: "SYNTHETIC_ACCOUNT",
  tableDisplayName: "合成账户表",
  tableDescription: "合成表说明",
  fieldName: "BALANCE_AMT",
  fieldDisplayName: "余额金额",
  fieldDescription: "合成字段说明",
  domain: "合成域",
  layer: "DWS",
  source: "dap_catalog",
  retrievalSource: "local",
  matchEvidence: ["BALANCE_AMT 余额金额"],
  matchReason: "字段、父表和稳定 ID 已由当前 DAP 目录校验。",
  relevance: "direct",
};

const validResponse = {
  status: "answered",
  answer: "请查看下方已校验候选。",
  citations: [{ assetId: 42, fieldId: 99, source: "dap_catalog" }],
  candidates: [validCandidate],
  retrievalStatus: "available",
  generationStatus: "completed",
  resultsTruncated: false,
  reasonCode: null,
  elapsedMs: 10,
};

const validMetadataCountResponse = {
  status: "metadata_count_answered",
  answer: "当前 DAP 目录中，合成主题域、数据集市层共有 73 张数据表。",
  citations: [],
  candidates: [],
  metadataCount: {
    metric: "table_count",
    value: 73,
    filters: {
      domain: { code: "SYN521", displayName: "合成主题域", matchedAs: "catalog_value", inferred: false },
      layer: { code: "DM", displayName: "数据集市层", matchedAs: "catalog_alias", inferred: true },
    },
    source: "dap_catalog",
    complete: true,
    catalogProfile: "strict",
    sourceLink: "/data-warehouse?domain=%E5%90%88%E6%88%90%E4%B8%BB%E9%A2%98%E5%9F%9F&layer=DM",
  },
  retrievalStatus: "not_run",
  generationStatus: "not_run",
  resultsTruncated: false,
  reasonCode: null,
  elapsedMs: 3,
};

test("AI availability accepts only bounded capabilities and no deployment material", () => {
  assert.deepEqual(parseAiAskAvailability({ enabled: false, baseUrl: "must-not-be-used" }), { enabled: false });
  assert.throws(() => parseAiAskAvailability({ enabled: "true" }), /Invalid AI ask availability/);
  assert.deepEqual(parseAiAskAvailability({
    enabled: true, indicatorRetrieval: { ask: "stale", development: "configured", serviceUrl: "private" },
  }), { enabled: true, indicatorRetrieval: { ask: "stale", development: "configured" } });
  assert.deepEqual(parseAiAskAvailability({
    enabled: true, indicatorRetrieval: { ask: "private", development: { token: "private" } },
  }), { enabled: true });
});

test("Ask has an independent signed-in invalidation tag even with development disabled", () => {
  const tag = "signed_in:" + "b".repeat(64);
  const disabled = { enabled: true, indicatorDevelopmentEnabled: false, indicatorDevelopmentVisible: false,
    indicatorDevelopmentState: "disabled", indicatorAskScope: tag };
  assert.deepEqual(parseAiAskAvailability(disabled), {
    enabled: true, indicatorDevelopmentState: "disabled", indicatorAskScope: tag,
  });
  for (const value of [null, true, "strict", "internal", tag.toUpperCase(), tag.slice(1), tag + "0", undefined]) {
    assert.equal(parseAiAskAvailability({ ...disabled, indicatorAskScope: value }).indicatorAskScope, undefined);
  }
  assert.equal(parseAiAskAvailability({ ...disabled, enabled: false }).indicatorAskScope, undefined);
  assert.equal(parseAiAskAvailability({
    enabled: true, indicatorDevelopment: true, indicatorDevelopmentScope: tag,
  }).indicatorAskScope, undefined);
});

test("progress parser accepts real states and counts but rejects answer/token payloads", () => {
  assert.deepEqual(parseAiAskProgressStep({
    id: "analyzing", status: "running", intent: "metadata_count", elapsedMs: 14.5,
  }), {
    id: "analyzing", status: "running", intent: "metadata_count", elapsedMs: 14.5,
  });
  assert.deepEqual(parseAiAskProgressStep({
    id: "counting", status: "completed", elapsedMs: 14.5, tableCount: 2, fieldCount: 7,
  }), {
    id: "counting", status: "completed", elapsedMs: 14.5, tableCount: 2, fieldCount: 7,
  });
  assert.deepEqual(parseAiAskProgressStep({
    id: "counting", status: "completed", intent: "report_count", reportCount: 0,
  }), {
    id: "counting", status: "completed", intent: "report_count", elapsedMs: 0, reportCount: 0,
  });
  for (const errorCode of ["invalid_model_output", "invalid_citation"] as const) {
    assert.equal(
      parseAiAskProgressStep({ id: "generating", status: "failed", errorCode }).errorCode,
      errorCode,
    );
  }
  assert.deepEqual(parseAiAskProgressStep({
    id: "analyzing", status: "running", intent: "metadata_count", elapsedMs: 3,
  }), {
    id: "analyzing", status: "running", intent: "metadata_count", elapsedMs: 3,
  });
  assert.throws(
    () => parseAiAskProgressStep({ id: "analyzing", status: "running", intent: "unknown" }),
    /Invalid AI ask progress event/,
  );
  assert.throws(
    () => parseAiAskProgressStep({ id: "generating", status: "running", answer: "must-not-stream" }),
    /Unexpected data in AI ask progress event/,
  );
  assert.throws(
    () => parseAiAskProgressStep({ id: "counting", status: "completed", tableCount: -1 }),
    /Invalid AI ask progress event/,
  );
  assert.throws(
    () => parseAiAskProgressStep({ id: "analyzing", status: "running", intent: "model_guess" }),
    /Invalid AI ask progress event/,
  );
  assert.throws(
    () => parseAiAskProgressStep({ id: "counting", status: "completed", intent: "report_count", tableCount: 1 }),
    /Invalid AI ask progress event/,
  );
});

test("AI ask response preserves DAP stable IDs and validates citations against candidates", () => {
  const parsed = parseAiAskResponse(validResponse);
  assert.equal(parsed.status, "answered");
  assert.equal(parsed.citations[0]?.assetId, 42);
  assert.equal(parsed.candidates[0]?.fieldId, 99);
  assert.equal(parsed.candidates[0]?.retrievalSource, "local");
  assert.deepEqual(parsed.candidates[0]?.matchEvidence, ["BALANCE_AMT 余额金额"]);
  assert.equal(parsed.resultsTruncated, false);

  assert.throws(
    () => parseAiAskResponse({
      ...validResponse,
      citations: [{ assetId: 99, fieldId: 42, source: "dap_catalog" }],
    }),
    /Invalid AI ask citation/,
  );
  assert.throws(() => parseAiAskResponse({ ...validResponse, internalReasoning: "must-not-be-exposed" }), /Unexpected data in AI ask response/);
  assert.throws(() => parseAiAskResponse({
    ...validResponse,
    candidates: [{ ...validCandidate, retrievalSource: "fallback" }],
  }), /Invalid AI ask candidate/);
  assert.throws(() => parseAiAskResponse({
    ...validResponse,
    candidates: [{ ...validCandidate, matchEvidence: Array.from({ length: 9 }, () => "term") }],
  }), /Invalid AI ask candidate/);
  assert.throws(
    () => parseAiAskResponse({
      ...validResponse,
      citations: [{ assetId: 42, fieldId: 100, source: "dap_catalog" }],
    }),
    /Invalid AI ask citation/,
  );
});

test("a numeric citation must keep the exact parent and field IDs in the browser", () => {
  const max = Number.MAX_SAFE_INTEGER;
  const fieldAnswer = (assetId: number, fieldId: number) => ({
    ...validResponse,
    candidates: [{ ...validCandidate, assetId, fieldId }],
    citations: [{ assetId, fieldId, source: "dap_catalog" }],
  });
  const edge = parseAiAskResponse(fieldAnswer(max, max));
  assert.equal(edge.citations[0]?.assetId, max);
  assert.equal(edge.citations[0]?.fieldId, max);
  // After JSON parsing, adjacent IDs above the safe range can look identical.
  assert.throws(() => parseAiAskResponse(fieldAnswer(max + 1, 99)), /Invalid AI ask candidate/);
  assert.throws(() => parseAiAskResponse(fieldAnswer(42, max + 1)), /Invalid AI ask candidate/);
});

test("each Ask match evidence term is limited to 256 Unicode code points", () => {
  const response = (term: unknown) => ({
    ...validResponse,
    candidates: [{ ...validCandidate, matchEvidence: ["余额", term] }],
  });
  for (const term of ["表".repeat(256), "𠮷安".repeat(128), "𠮷".repeat(256)]) {
    assert.deepEqual(parseAiAskResponse(response(term)).candidates[0]?.matchEvidence, ["余额", term]);
    assert.throws(() => parseAiAskResponse(response(term + "表")), /Invalid AI ask candidate/);
  }
  assert.throws(() => parseAiAskResponse(response(123)), /Invalid AI ask candidate/);
});

test("Ask answers accept 2000 Unicode code points and reject 2001", () => {
  for (const answer of ["表".repeat(2000), "𠮷安门店。".repeat(400), "𠮷".repeat(2000)]) {
    const response = { ...validResponse, answer };
    assert.equal(parseAiAskResponse(response).answer, answer);
    assert.throws(() => parseAiAskResponse({ ...response, answer: answer + "表" }), /Invalid AI ask response/);
  }
});

test("cited answers require both a body and a retrieval result, including partial answers", () => {
  for (const status of ["answered", "partial_answer"]) {
    const response = { ...validResponse, status };
    for (const retrievalStatus of ["available", "degraded"]) {
      assert.equal(parseAiAskResponse({ ...response, retrievalStatus }).status, status);
    }
    for (const retrievalStatus of ["not_run", "unavailable"]) {
      assert.throws(() => parseAiAskResponse({ ...response, retrievalStatus }));
    }
    assert.throws(() => parseAiAskResponse({ ...response, answer: " \n " }));
  }
});

test("AI ask parser rejects independent statistical results without authoritative metadataCount", () => {
  assert.throws(() => parseAiAskResponse({
    status: "statistical_answer",
    answer: "",
    retrievalStatus: "available",
    generationStatus: "not_run",
    elapsedMs: 4,
    statisticalResult: {
      metric: "table_count",
      value: 118,
      filters: [
        { dimension: "domain", value: "国业", displayName: "主题域" },
        { dimension: "layer", value: "DM", displayName: "数据分层" },
      ],
      source: "dap_catalog",
      complete: true,
      sourceLink: "/data-warehouse?domain=%E5%9B%BD%E4%B8%9A&layer=DM",
    },
  }), /statisticalResult is a presentation adapter/);
});

test("AI ask parser keeps equal string IDs distinct across report indicator and API citations", () => {
  const candidates = (["report", "indicator", "api"] as const).map((assetType) => ({
    assetId: "SHARED-001",
    fieldId: null,
    assetType,
    name: "SHARED-001",
    displayName: `权威${assetType}`,
    description: "已核实的目录详情",
    tableName: null,
    fieldName: null,
    domain: "资产域",
    layer: "",
    source: "dap_catalog",
    retrievalSource: "local",
    matchReason: "类型化稳定 ID 已核实",
    relevance: "direct",
  }));
  const parsed = parseAiAskResponse({
    ...validResponse,
    citations: candidates.map(({ assetType, assetId }) => ({
      assetType, assetId, fieldId: null, source: "dap_catalog",
    })),
    candidates,
  });
  assert.equal(parsed.candidates.length, 3);
  assert.deepEqual(new Set(parsed.citations.map((item) => item.assetType)), new Set(["report", "indicator", "api"]));
  assert.throws(() => parseAiAskResponse({
    ...validResponse,
    citations: [
      { assetType: "api", assetId: "SHARED-001", fieldId: null, source: "dap_catalog" },
      { assetType: "indicator", assetId: "SHARED-001", fieldId: null, source: "dap_catalog" },
      { assetType: "api", assetId: "SHARED-001", fieldId: null, source: "dap_catalog" },
    ],
    candidates,
  }), /Duplicate AI ask citation/);
  assert.throws(() => parseAiAskResponse({
    ...validResponse,
    citations: [{ assetId: "SHARED-001", fieldId: null, source: "dap_catalog" }],
    candidates: [candidates[0]],
  }), /Invalid AI ask citation/);
});

test("AI ask parser adapts the authoritative metadata count contract and keeps it separate from RAG", () => {
  const parsed = parseAiAskResponse(validMetadataCountResponse);
  assert.equal(parsed.status, "metadata_count_answered");
  assert.equal(parsed.metadataCount?.value, 73);
  assert.equal(parsed.metadataCount?.filters.domain?.matchedAs, "catalog_value");
  assert.equal(parsed.metadataCount?.filters.layer?.inferred, true);
  assert.deepEqual(parsed.metadataCount, validMetadataCountResponse.metadataCount);
  assert.equal(parsed.statisticalResult?.value, 73);
  assert.deepEqual(parsed.statisticalResult?.filters, [
    { dimension: "domain", value: "合成主题域" },
    { dimension: "layer", value: "数据集市层" },
  ]);
  assert.equal(parsed.retrievalStatus, "not_run");
  assert.equal(parsed.generationStatus, "not_run");
  assert.deepEqual(parsed.candidates, []);
  assert.deepEqual(parsed.citations, []);

  assert.throws(() => parseAiAskResponse({
    ...validMetadataCountResponse,
    metadataCount: { ...validMetadataCountResponse.metadataCount, sourceLink: "https://example.com/data-warehouse" },
  }), /Invalid AI metadata count evidence/);
  assert.throws(() => parseAiAskResponse({
    ...validMetadataCountResponse,
    metadataCount: { ...validMetadataCountResponse.metadataCount, complete: false },
  }), /Invalid AI metadata count evidence/);
  assert.throws(() => parseAiAskResponse({
    ...validMetadataCountResponse,
    statisticalResult: { metric: "table_count", value: 0, filters: [], source: "dap_catalog", complete: true },
  }), /statisticalResult is a presentation adapter/);
});

test("count filters preserve the server's Unicode code point limits", () => {
  const { metadataCount } = validMetadataCountResponse;
  const parse = (code: string, displayName: string) => parseAiAskResponse({
    ...validMetadataCountResponse,
    metadataCount: {
      ...metadataCount,
      filters: { ...metadataCount.filters, domain: { ...metadataCount.filters.domain, code, displayName } },
    },
  });
  const code = "X".repeat(63) + "𠮷";
  const name = "𠮷" + "甲".repeat(169) + "p".repeat(86);
  const result = parse(code, name);
  assert.equal(result.metadataCount?.filters.domain?.code, code);
  assert.equal(result.statisticalResult?.filters[0]?.value, name);
  assert.throws(() => parse(code + "X", name), /Invalid AI metadata count filter/);
  assert.throws(() => parse(code, name + "甲"), /Invalid AI metadata count filter/);
  assert.throws(() => parse(" ", name), /Invalid AI metadata count filter/);
  assert.throws(() => parse(code, " "), /Invalid AI metadata count filter/);
});

test("unresolved metadata count statuses remain failures without numeric evidence", () => {
  for (const status of ["ambiguous_scope", "metadata_count_unavailable"] as const) {
    const parsed = parseAiAskResponse({
      ...validMetadataCountResponse,
      status,
      answer: "未返回统计数。",
      metadataCount: undefined,
      reasonCode: status,
    });
    assert.equal(parsed.status, status);
    assert.equal(parsed.metadataCount, null);
    assert.equal(parsed.statisticalResult, undefined);
    assert.deepEqual(parsed.candidates, []);
    assert.deepEqual(parsed.citations, []);
  }
  assert.throws(() => parseAiAskResponse({
    ...validMetadataCountResponse,
    status: "ambiguous_scope",
  }), /Unresolved metadata count/);
});

test("AI ask parser rejects malformed field parent identity, source and duplicate citations", () => {
  assert.throws(
    () => parseAiAskResponse({
      ...validResponse,
      candidates: [{ ...validCandidate, fieldId: null }],
    }),
    /Invalid AI ask field candidate/,
  );
  assert.throws(
    () => parseAiAskResponse({
      ...validResponse,
      candidates: [{ ...validCandidate, source: "rag_service" }],
    }),
    /Invalid AI ask candidate/,
  );
  assert.throws(
    () => parseAiAskResponse({
      ...validResponse,
      citations: [validResponse.citations[0], validResponse.citations[0]],
    }),
    /Duplicate AI ask citation/,
  );
  assert.throws(
    () => parseAiAskResponse({
      ...validResponse,
      status: "partial_answer",
      answer: "仅确认部分资产。",
      reasonCode: "partial_results",
      citations: [],
    }),
    /must contain verified citations/,
  );
  assert.equal(parseAiAskResponse({
    ...validResponse,
    status: "partial_answer",
    answer: "仅确认部分资产，不代表完整清单。",
    resultsTruncated: true,
    reasonCode: "partial_results",
  }).resultsTruncated, true);
  assert.equal(parseAiAskResponse({ ...validResponse, resultsTruncated: true }).status, "answered");
  assert.throws(
    () => parseAiAskResponse({ ...validResponse, resultsTruncated: undefined }),
    /Invalid AI ask response/,
  );
});

test("metadata count response preserves exact zero/count evidence and a same-filter catalog link", () => {
  const countResponse = parseAiAskResponse({
    status: "metadata_count_answered",
    answer: "当前 DAP 目录中，合成主题域、数据集市层共有 0 张数据表。",
    citations: [],
    candidates: [],
    metadataCount: {
      metric: "table_count",
      value: 0,
      filters: {
        domain: { code: "SYNTH", displayName: "合成主题域", matchedAs: "catalog_value", inferred: false },
        layer: { code: "DM", displayName: "数据集市层", matchedAs: "catalog_alias", inferred: true },
      },
      source: "dap_catalog",
      complete: true,
      catalogProfile: "strict",
      sourceLink: "/data-warehouse?domain=%E5%90%88%E6%88%90%E4%B8%BB%E9%A2%98%E5%9F%9F&layer=DM",
    },
    retrievalStatus: "not_run",
    generationStatus: "not_run",
    resultsTruncated: false,
    reasonCode: null,
    elapsedMs: 3,
  });
  assert.equal(countResponse.metadataCount?.value, 0);
  assert.equal(countResponse.statisticalResult?.value, 0);
  assert.equal(countResponse.metadataCount?.filters.layer?.code, "DM");
  assert.equal(countResponse.generationStatus, "not_run");

  for (const invalid of [
    { value: -1 },
    { complete: false },
    { sourceLink: "https://example.invalid/data-warehouse" },
  ]) {
    assert.throws(() => parseAiAskResponse({
      status: "metadata_count_answered",
      answer: "bad",
      citations: [],
      candidates: [],
      metadataCount: {
        metric: "table_count", value: 4,
        filters: { domain: null, layer: null },
        source: "dap_catalog", complete: true,
        catalogProfile: "strict", sourceLink: "/data-warehouse",
        ...invalid,
      },
      retrievalStatus: "not_run",
      generationStatus: "not_run",
      resultsTruncated: false,
      elapsedMs: 0,
    }));
  }
  assert.equal(parseAiAskResponse({
    status: "ambiguous_scope",
    answer: "请明确统计范围。",
    citations: [],
    candidates: [],
    metadataCount: null,
    retrievalStatus: "not_run",
    generationStatus: "not_run",
    resultsTruncated: false,
    reasonCode: "ambiguous_scope",
    elapsedMs: 1,
  }).metadataCount, null);
});

test("report-count metadata adapts zero precisely and only links to the report-asset list", () => {
  const parsed = parseAiAskResponse({
    status: "metadata_count_answered",
    answer: "当前 DAP 报表资产目录共有 0 个报表资产。",
    citations: [],
    candidates: [],
    metadataCount: {
      metric: "report_count",
      value: 0,
      filters: { domain: null, layer: null },
      source: "dap_catalog",
      complete: true,
      catalogProfile: "strict",
      sourceLink: "/report-assets",
    },
    retrievalStatus: "not_run",
    generationStatus: "not_run",
    resultsTruncated: false,
    reasonCode: null,
    elapsedMs: 1,
  });
  assert.equal(parsed.metadataCount?.metric, "report_count");
  assert.equal(parsed.metadataCount?.value, 0);
  assert.equal(parsed.statisticalResult?.metric, "report_count");
  assert.equal(parsed.statisticalResult?.value, 0);
  assert.equal(parsed.statisticalResult?.sourceLink, "/report-assets");

  for (const invalid of [
    { sourceLink: "/data-warehouse" },
    { filters: { domain: { code: "FIN", displayName: "财务", matchedAs: "catalog_value", inferred: false }, layer: null } },
  ]) {
    assert.throws(() => parseAiAskResponse({
      status: "metadata_count_answered",
      answer: "非法统计。",
      citations: [], candidates: [],
      metadataCount: {
        metric: "report_count", value: 2,
        filters: { domain: null, layer: null }, source: "dap_catalog",
        complete: true, catalogProfile: "strict", sourceLink: "/report-assets",
        ...invalid,
      },
      retrievalStatus: "not_run", generationStatus: "not_run",
      resultsTruncated: false, elapsedMs: 0,
    }), /Invalid AI metadata count evidence|unsupported filters/);
  }
});

test("failure and no-evidence statuses remain explicit and cannot carry model citations", () => {
  for (const response of [
    {
      status: "insufficient_evidence",
      answer: "当前元数据不足以确认。",
      citations: [],
      candidates: [],
      retrievalStatus: "available",
      generationStatus: "not_run",
      resultsTruncated: false,
      reasonCode: "insufficient_evidence",
      elapsedMs: 4,
    },
    {
      status: "retrieval_unavailable",
      answer: "检索暂不可用。",
      citations: [],
      candidates: [],
      retrievalStatus: "unavailable",
      generationStatus: "not_run",
      resultsTruncated: false,
      reasonCode: "retrieval_unavailable",
      elapsedMs: 4,
    },
    {
      status: "generation_unavailable",
      answer: "模型暂不可用。",
      citations: [],
      candidates: [],
      retrievalStatus: "available",
      generationStatus: "unavailable",
      resultsTruncated: false,
      reasonCode: "llm_timeout",
      elapsedMs: 4,
    },
  ]) {
    assert.equal(parseAiAskResponse(response).status, response.status);
  }
  assert.throws(
    () => parseAiAskResponse({
      ...validResponse,
      status: "generation_unavailable",
    }),
    /Unanswered AI response/,
  );
});

test("mock mode refuses remote AI and never invents table or report counts", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = (() => { throw new Error("Mock mode must not call the remote API."); }) as typeof fetch;
  try {
    const mockReportCount = await createMockAiAnswer("报表资产总数是多少？");
    assert.equal(mockReportCount.metadataCount, null);
    assert.notEqual(mockReportCount.status, "metadata_count_answered");
    assert.match(mockReportCount.answer, /不会编造表数量/);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("metric entry and execution require separate, consistent server grants", () => {
  const ready = {
    enabled: true, indicatorDevelopmentEnabled: true, indicatorDevelopmentVisible: true,
    indicatorDevelopmentState: "ready", indicatorDevelopment: true, indicatorDevelopmentScope: "internal",
  };
  const accepted = parseAiAskAvailability(ready);
  assert.equal(accepted.indicatorDevelopment, true);
  assert.equal(accepted.indicatorDevelopmentVisible, true);
  for (const partial of [
    { indicatorDevelopmentEnabled: false }, { indicatorDevelopmentVisible: false },
    { indicatorDevelopmentVisible: "true" }, { indicatorDevelopmentState: "future" },
    { indicatorDevelopmentState: "denied" }, { indicatorDevelopmentScope: "not-an-identity" },
    { indicatorDevelopmentVisible: undefined }, { indicatorDevelopmentEnabled: undefined },
    { indicatorDevelopmentState: undefined },
  ]) {
    const closed = parseAiAskAvailability({ ...ready, ...partial });
    assert.equal(closed.indicatorDevelopment, undefined);
    assert.equal(closed.indicatorDevelopmentVisible, undefined);
    assert.equal(closed.indicatorDevelopmentScope, undefined);
  }
  for (const enabled of [false, true]) {
    for (const state of ["pending", "unavailable"]) {
      const status = parseAiAskAvailability({ ...ready, enabled, indicatorDevelopmentState: state });
      assert.equal(status.indicatorDevelopmentVisible, true);
      assert.equal(status.indicatorDevelopmentState, state);
      assert.equal(status.indicatorDevelopment, undefined);
    }
  }
  for (const partial of [{ enabled: false }, { indicatorDevelopment: "true" }]) {
    const status = parseAiAskAvailability({ ...ready, ...partial });
    assert.equal(status.indicatorDevelopmentState, "unavailable");
    assert.equal(status.indicatorDevelopment, undefined);
  }
  assert.equal(parseAiAskAvailability({
    ...ready, indicatorDevelopmentState: "disabled", indicatorDevelopmentEnabled: false, indicatorDevelopmentVisible: false,
  }).indicatorDevelopmentState, "disabled");
});
