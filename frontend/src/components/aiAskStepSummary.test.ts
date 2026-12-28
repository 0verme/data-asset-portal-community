import assert from "node:assert/strict";
import test from "node:test";

import type { AiAskResponse } from "../api/aiAsk.ts";
import { displayStepStatus, formatCompletedSummary, groupSteps, type AiAskRawStep } from "./aiAskStepSummary.ts";

function stage(id: string, rawSteps: readonly unknown[]) {
  const result = groupSteps(rawSteps).find((item) => item.id === id);
  assert.ok(result, `missing stage ${id}`);
  return result;
}

function groupedStage(id: string, grouped: ReturnType<typeof groupSteps>) {
  const result = grouped.find((item) => item.id === id);
  assert.ok(result, `missing stage ${id}`);
  return result;
}

test("groups known execution step identifiers into four ordered business stages", () => {
  const steps: AiAskRawStep[] = [
    { id: "planning", status: "completed", data: { keyConcepts: ["订单表"] } },
    { id: "search-a1", status: "completed", data: { resultCount: 7 } },
    { id: "catalog-a1", status: "completed", data: { verifiedAssetCount: 4 } },
    { id: "rag-round-1", status: "completed" },
    { id: "merge", status: "running" },
    { id: "asset-12", status: "completed", data: { source: "dap_authoritative_metadata" } },
    { id: "field-12-34", status: "completed", data: { source: "dap_authoritative_metadata" } },
    { id: "generating", status: "running" },
    { id: "execution", status: "failed", data: { errorCode: "timeout" } },
    { id: "future-unrecognized", status: "completed", data: { candidateCount: 100 } },
  ];

  const grouped = groupSteps(steps);
  assert.deepEqual(grouped.map(({ id }) => id), ["understanding", "retrieval", "verification", "answer"]);
  assert.equal(grouped[0]?.label, "理解问题");
  assert.deepEqual(grouped[0]?.concepts, ["订单表"]);
  assert.equal(grouped[0]?.status, "completed");
  assert.equal(grouped[1]?.status, "running");
  assert.equal(grouped[1]?.candidateCount, null, "a raw hit count is not the fused candidate count");
  assert.equal(grouped[2]?.status, "running", "catalog checks precede authoritative detail verification");
  assert.equal(grouped[2]?.verifiedTableCount, 1);
  assert.equal(grouped[2]?.verifiedFieldCount, 1);
  assert.equal(grouped[3]?.status, "running");
});

test("uses structured fusion and authoritative verification counters only", () => {
  const grouped = groupSteps([
    { id: "merge", status: "completed", message: "found 999 candidates", data: { deduplicatedCount: 7 } },
    {
      id: "verification",
      status: "completed",
      message: "read 999 tables and verified 999 fields",
      data: { verifiedTableCount: 4, verifiedFieldCount: 7 },
    },
  ]);

  assert.equal(groupedStage("retrieval", grouped).candidateCount, 7);
  assert.equal(groupedStage("verification", grouped).verifiedTableCount, 4);
  assert.equal(groupedStage("verification", grouped).verifiedFieldCount, 7);
});

test("uses ordered selected IDs as real candidate count when the aggregate count is absent", () => {
  assert.equal(
    stage("retrieval", [{ id: "merge", status: "completed", data: { selectedAssetIds: [7, 8, 9] } }]).candidateCount,
    3,
  );
  assert.equal(
    stage("retrieval", [{ id: "merge", status: "completed", data: { selectedAssetIds: [7, "8"] } }]).candidateCount,
    null,
  );
});

test("does not invent zero verification counts when no verified detail data exists", () => {
  const grouped = groupSteps([
    { id: "catalog-search-1", status: "completed", data: { verifiedAssetCount: 0, verifiedFieldCount: 0 } },
    { id: "merge", status: "completed", data: { deduplicatedCount: 0 } },
  ]);

  assert.equal(groupedStage("verification", grouped).verifiedTableCount, null);
  assert.equal(groupedStage("verification", grouped).verifiedFieldCount, null);
});

test("uses only completed authoritative asset and field details for streaming counts", () => {
  const grouped = groupSteps([
    { id: "merge", status: "completed", data: { deduplicatedCount: 2 } },
    { id: "asset-10", status: "completed", data: { source: "dap_authoritative_metadata" } },
    { id: "asset-11", status: "running", data: { source: "dap_authoritative_metadata" } },
    { id: "asset-12", status: "completed", data: { source: "index" } },
    { id: "field-10-20", status: "completed", data: { source: "dap_authoritative_metadata" } },
    { id: "field-10-21", status: "failed", data: { source: "dap_authoritative_metadata" } },
  ]);

  assert.equal(groupedStage("verification", grouped).verifiedTableCount, 1);
  assert.equal(groupedStage("verification", grouped).verifiedFieldCount, 1);
  assert.equal(groupedStage("verification", grouped).status, "failed");
});

test("streaming typed details are never counted as table reads", () => {
  const details = ["asset-report-0", "asset-indicator-1", "asset-api-2"].map(id => ({
    id, status: "completed", data: { source: "dap_authoritative_metadata" },
  }));
  assert.equal(stage("verification", details).verifiedTableCount, null);
  const table = { id: "asset-20", status: "completed", data: { source: "dap_authoritative_metadata" } };
  assert.equal(stage("verification", [...details, table, table]).verifiedTableCount, 1);
});

test("only a completed authoritative verification can report assets beyond table and field counts", () => {
  const data = {
    source: "dap_authoritative_metadata", candidateCount: 3, verifiedTableCount: 0, verifiedFieldCount: 0,
  };
  const complete = { id: "verification", status: "completed", data };
  const steps = groupSteps([{ id: "merge", status: "completed", data: { deduplicatedCount: 9 } }, complete]);
  assert.equal(formatCompletedSummary(steps, 1), "已核实 3 项资产 · 来源可追溯");
  assert.equal(formatCompletedSummary(steps, 0), "已核实 3 项资产");
  for (const step of [
    { ...complete, id: "catalog-1" }, { ...complete, status: "running" }, { ...complete, status: "failed" },
    { ...complete, data: { ...data, source: "index" } }, { ...complete, data: { ...data, indexEvidenceOnly: true } },
    { ...complete, data: { ...data, verifiedFieldCount: undefined } },
    ...[null, undefined, -1, 0, "3", 0.5, Number.MAX_SAFE_INTEGER + 1].map(candidateCount => ({
      ...complete, data: { ...data, candidateCount },
    })),
  ]) {
    assert.doesNotMatch(formatCompletedSummary(groupSteps([step]), 1), /项资产/);
  }
  const mixed = { ...complete, data: { ...data, verifiedTableCount: 1, verifiedFieldCount: 2 } };
  assert.equal(formatCompletedSummary(groupSteps([mixed]), 1), "已核实 1 张表 · 2 个字段 · 来源可追溯");
});

test("special, unknown, malformed, or empty steps never throw or affect the four stages", () => {
  for (const raw of [undefined, null, [], "not-an-array", [null, {}, { id: 1, status: "completed" }]]) {
    const grouped = groupSteps(raw as readonly unknown[] | null | undefined);
    assert.equal(grouped.length, 4);
    assert.ok(grouped.every((item) => item.status === "pending"));
  }

  const grouped = groupSteps([
    { id: "metadata-count", status: "completed", data: { tableCount: 42 } },
    { id: "execution", status: "failed", data: { errorCode: "timeout" } },
    { id: "organizing", status: "completed" },
    { id: "unrecognized-type", status: "completed" },
  ]);
  assert.deepEqual(grouped.map(({status}) => status), ["pending", "pending", "completed", "pending"]);
});

test("completion line uses verified counts and only claims traceable sources when citations exist", () => {
  const grouped = groupSteps([
    {
      id: "verification",
      status: "completed",
      data: { verifiedTableCount: 4, verifiedFieldCount: 7 },
    },
  ]);

  assert.equal(formatCompletedSummary(grouped, 2), "已核实 4 张表 · 7 个字段 · 来源可追溯");
  assert.equal(formatCompletedSummary(groupSteps([]), 0), "问答已完成");
});

test("recognizes mock progress and propagates failures only to their mapped stage", () => {
  const grouped = groupSteps([
    { id: "analyzing", status: "failed" },
    { id: "retrieving", status: "completed" },
    { id: "generating", status: "completed" },
  ]);

  assert.equal(groupedStage("understanding", grouped).status, "failed");
  assert.equal(groupedStage("retrieval", grouped).status, "completed");
  assert.equal(groupedStage("verification", grouped).status, "pending");
  assert.equal(groupedStage("answer", grouped).status, "completed");
});

test("settles real execution steps and never invents a completed step", () => {
  const steps = [
    { id: "planning", status: "completed" },
    { id: "merge", status: "completed" },
    { id: "verification", status: "completed" },
  ] as const;
  const evidenceGap: AiAskResponse = {
    status: "insufficient_evidence", generationStatus: "not_run", retrievalStatus: "available",
    reasonCode: "insufficient_evidence", answer: "", citations: [], candidates: [],
    metadataCount: null, resultsTruncated: false, elapsedMs: 0,
  };
  const skipped = groupSteps(steps, "completed", evidenceGap);
  assert.deepEqual(skipped.map(({ status }) => status), ["completed", "completed", "completed", "skipped"]);
  assert.equal(skipped[3]?.outcome, "evidenceMissing");
  for (const status of ["running", "completed"] as const) {
    const replay = groupSteps([
      { id: "retrieving", status: "completed", data: { resultCount: 2 } },
      { id: "business-evidence", status: "completed" }, { id: "generating", status },
    ], "completed", evidenceGap);
    assert.equal(replay[1]?.candidateCount, 2);
    assert.equal(replay[2]?.status, "completed");
    assert.equal(replay[3]?.status, "skipped");
    assert.equal(replay[3]?.outcome, "evidenceMissing");
  }
  assert.equal(groupSteps([{ id: "business-evidence", status: "failed" }], "failed")[2]?.status, "failed");
  const ran = groupSteps([...steps, { id: "generating", status: "completed" }], "completed",
    { ...evidenceGap, generationStatus: "completed" });
  assert.equal(ran[3]?.outcome, "noAnswer");
  assert.equal(groupSteps([], "completed", { ...evidenceGap, generationStatus: "completed" })[3]?.status, "completed");
  assert.equal(groupSteps([], "completed", evidenceGap)[3]?.status, "skipped");

  const pending = { id: "search-123", status: "running" } as const;
  for (const [status, settled] of [["failed", "failed"], ["completed", "failed"], ["cancelled", "cancelled"]] as const) {
    assert.deepEqual(groupSteps([steps[0], pending], status).map((stage) => stage.status),
      ["completed", settled, "skipped", "skipped"]);
    assert.equal(displayStepStatus(pending.status, status), settled);
    assert.equal(pending.status, "running");
  }
  assert.deepEqual(groupSteps([{ id: "metadata-count", status: "completed" }], "completed").map((stage) => stage.status),
    ["skipped", "skipped", "completed", "skipped"]);
  assert.deepEqual(groupSteps([{ id: "metadata-count", status: "failed" }], "failed").map((stage) => stage.status),
    ["skipped", "skipped", "failed", "skipped"]);
  assert.deepEqual(groupSteps([
    { id: "search-123", status: "completed" }, { id: "catalog-123", status: "completed" },
  ], "cancelled").map((stage) => stage.status), ["skipped", "cancelled", "skipped", "skipped"]);
  assert.equal(groupSteps([
    { id: "catalog-123", status: "completed" }, { id: "merge", status: "completed" },
  ], "completed", evidenceGap)[2]?.status, "skipped");
  assert.deepEqual(groupSteps([
    { id: "catalog-123", status: "completed" }, { id: "merge", status: "running" },
  ], "cancelled").map((stage) => stage.status), ["skipped", "cancelled", "skipped", "skipped"]);
  assert.deepEqual(groupSteps([{ id: "planning", status: "failed" }], "failed").map((stage) => stage.status),
    ["failed", "skipped", "skipped", "skipped"]);
});
