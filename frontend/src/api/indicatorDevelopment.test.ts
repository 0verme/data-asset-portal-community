import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { parseAiAskAvailability, parseAiAskResponse } from "./aiAsk.ts";
import { createAiAskExecutionReader, parseExecutionEvent, parseAiAskExecutionEvent } from "./aiAskExecution.ts";
import { coverageIssues, developmentOverview } from "../components/indicatorDevelopmentOverview.ts";
import { developmentCounts, parseDevelopmentAnswer, type DevelopmentAnswer } from "./indicatorDevelopment.ts";

const frozen = JSON.parse(readFileSync(new URL("../../e2e/fixtures/indicator-development/V03.json", import.meta.url), "utf8")) as DevelopmentAnswer;
const query = frozen.development.query;
function frame(response: unknown) {
  return { event: "answer", data: JSON.stringify({ request_id: "abcdef012345", step_id: "answer",
    timestamp: "2026-12-02T08:00:00Z", message: "", data: { response } }) };
}

test("PR2 V03 retains distinct denominators, candidate identity, evidence and branch policies", () => {
  const result = parseDevelopmentAnswer(frozen, query).development;
  assert.deepEqual(result.branches.map(b => b.expression), ["a/b", "a/c"]);
  assert.deepEqual(developmentCounts(result), { variables: 3, assets: 2, missing: 0, unknown: 0 });
  assert.deepEqual(result.branches.map(b => b.zeroDenominator.status), ["registered", "pending"]);
  assert.deepEqual(parseExecutionEvent(frame(frozen), query).data?.["response"], frozen);
  assert.throws(() => parseAiAskExecutionEvent(frame(frozen)));
  assert.throws(() => parseAiAskResponse(frozen));
  assert.throws(() => parseDevelopmentAnswer(frozen, "different request"));
});

test("a registered zero-denominator rule uses its target's verified reference", () => {
  const sample = structuredClone(frozen);
  const branch = sample.development.branches[0]!;
  const parent = branch.zeroDenominator.parent!;
  const fact = branch.target.candidates.find(item => item.registration.citation.assetId === parent.assetId)!;
  parent.indicatorReference = "e".repeat(64);
  assert.throws(() => parseDevelopmentAnswer(sample, query));
  fact.registration.citation.indicatorReference = parent.indicatorReference;
  assert.doesNotThrow(() => parseDevelopmentAnswer(sample, query));
  parent.indicatorReference = "../";
  assert.throws(() => parseDevelopmentAnswer(sample, query));
});

test("request conditions keep the full context of an unambiguous excerpt", () => {
  const sample = structuredClone(frozen);
  sample.development.query += "按日统计，分母不含作废订单。";
  sample.development.conditions = ["按日统计", "作废订单", "含作废订单", "分母不含作废订单", "按日统计"];
  const result = parseDevelopmentAnswer(sample, sample.development.query).development;
  const before = structuredClone(result);
  assert.deepEqual(developmentOverview(result).conditions, ["按日统计", "分母不含作废订单"]);
  assert.deepEqual(result, before);
  sample.development.conditions.push("仅限线上");
  assert.throws(() => parseDevelopmentAnswer(sample, sample.development.query));
});

test("conditions with distinct occurrences or only partial overlap remain separate", () => {
  const sample = structuredClone(frozen);
  sample.development.query += "分子含作废订单。分母不含作废订单。按🏬门店统计。";
  sample.development.conditions = ["含作废订单", "分母不含作废订单", "按🏬门店", "门店统计"];
  const result = parseDevelopmentAnswer(sample, sample.development.query).development;
  assert.deepEqual(developmentOverview(result).conditions, result.conditions);
});

test("development overview counts branch checks, not just unique variables or registrations", () => {
  const result = parseDevelopmentAnswer(frozen, query).development;
  const [first, second] = result.branches;
  assert.ok(first && second);
  const before = structuredClone(result);
  const overview = developmentOverview(result);
  assert.equal(overview.total, 6);
  assert.equal(overview.incomplete, 6);
  assert.equal(overview.reviewable, 0);
  assert.deepEqual(overview.issues, ["insufficient_evidence"]);
  assert.deepEqual(result, before);
  for (const branch of [first, second]) {
    const match = branch.operands["a"]!.match;
    match.candidates[0]!.advice.kind = "evaluate_reuse";
    Object.assign(match.search!, { detailsComplete: false, truncated: true, queryFailed: true });
    assert.deepEqual(coverageIssues(match), [
      "insufficient_evidence", "candidates_truncated", "retrieval_failed", "details_incomplete",
    ]);
  }
  first.target.candidates[0]!.advice.kind = "evaluate_reuse";
  const shared = developmentOverview(result);
  assert.equal(shared.reviewable, 1);
  assert.equal(shared.incomplete, 6);
  assert.equal(shared.issues.length, 4);
  assert.equal(shared.branches[1]!.operands[0]!.repeated.size, 0);
  const complete = { ...first.target, coverage: "complete" as const,
    search: { ...first.target.search!, role: "complete" as const, directory: "complete" as const } };
  assert.deepEqual(coverageIssues(complete), []);
  assert.deepEqual(coverageIssues({ ...complete, search: null }), ["insufficient_evidence"]);
});

test("repeated negative advice folds by ID and kind without merging different requirements", () => {
  const result = parseDevelopmentAnswer(frozen, query).development;
  for (const b of result.branches) b.operands["a"]!.match.candidates[0]!.advice.kind = "avoid_direct_reuse";
  result.branches[1]!.operands["a"]!.match.candidates[0]!.advice.requirement = "second scope";
  result.branches[0]!.operands["b"]!.match.candidates[0]!.advice.kind = "avoid_direct_reuse";
  const { branches } = developmentOverview(result);
  assert.deepEqual(branches.map(b => b.operands.map(x => [...x.repeated])), [[[], []], [[0], []]]);
  assert.equal(branches[1]!.operands[0]!.op.match.candidates[0]!.advice.requirement, "second scope");
  assert.deepEqual(developmentCounts(result), { variables: 3, assets: 2, missing: 0, unknown: 0 });
});

test("unverified evidence does not imply that registration details are missing", () => {
  const result = parseDevelopmentAnswer(frozen, query).development;
  const match = result.branches[0]!.operands["a"]!.match;
  match.coverage = "verification_incomplete";
  const search = match.search!;
  search.role = "candidates_truncated";
  search.truncated = true;
  assert.equal(search.detailsComplete, true);
  assert.deepEqual(coverageIssues(match), ["verification_incomplete", "candidates_truncated"]);
  assert.deepEqual(coverageIssues(match, "role"), ["candidates_truncated"]);
  assert.deepEqual(coverageIssues({ ...match, search: null }), ["verification_incomplete", "insufficient_evidence"]);
  search.detailsComplete = false;
  assert.deepEqual(coverageIssues(match), ["details_incomplete", "candidates_truncated"]);
  assert.deepEqual(coverageIssues(match, "role"), ["candidates_truncated", "details_incomplete"]);
  const overview = developmentOverview(result);
  assert.equal(overview.total, 6);
  assert.equal(overview.incomplete, 6);
  assert.equal(overview.issues.filter(issue => issue === "details_incomplete").length, 1);
  search.role = "complete";
  search.truncated = false;
  search.queryFailed = true;
  assert.deepEqual(coverageIssues(match, "role"), ["retrieval_failed", "details_incomplete"]);
});

test("only manual confirmation can retain a candidate without advice evidence", () => {
  const sample = structuredClone(frozen);
  const advice = sample.development.branches[0]!.operands["a"]!.match.candidates[0]!.advice;
  advice.evidence = null;
  const { development } = parseDevelopmentAnswer(sample, query);
  assert.equal(development.branches[0]!.operands["a"]!.match.status, "REGISTERED");
  assert.equal(developmentOverview(development).reviewable, 0);
  for (const kind of ["evaluate_reuse", "caliber_differs", "avoid_direct_reuse"] as const) {
    advice.kind = kind;
    assert.throws(() => parseDevelopmentAnswer(sample, query));
  }
});

test("development terminal accepts matching reasons and rejects mismatched status or reasons", () => {
  const done = (status: string, reasonCode?: string) => parseExecutionEvent({
    event: "done",
    data: JSON.stringify({ request_id: "abcdef012345", step_id: "done", timestamp: "2026-12-02T08:00:01Z",
      message: "", data: { status, reasonCode } }),
  }, query);
  const complete = { ...frozen, status: "answered", reasonCode: null };
  const degraded = { ...frozen, reasonCode: "llm_timeout" };
  for (const [answer, terminal] of [
    [frozen, done("completed", "partial_results")],
    [frozen, done("completed")],
    [degraded, done("completed", "llm_timeout")],
    [complete, done("completed")],
  ] as const) {
    const reader = createAiAskExecutionReader();
    reader.accept(parseExecutionEvent(frame(answer), query));
    assert.throws(reader.finish, /未正常结束/);
    reader.accept(terminal);
    assert.deepEqual(reader.finish(), { response: answer, status: "completed" });
  }

  for (const [answer, terminal, error] of [
    [frozen, done("completed", "llm_timeout"), /终态原因不一致/],
    [complete, done("completed", "partial_results"), /终态原因不一致/],
    [frozen, done("failed", "partial_results"), /执行终态不一致/],
    [frozen, done("cancelled"), /执行终态不一致/],
  ] as const) {
    const reader = createAiAskExecutionReader();
    reader.accept(parseExecutionEvent(frame(answer), query));
    assert.throws(() => reader.accept(terminal), error);
  }
});

test("development parser fails closed on contradictory states, incomplete branches and unknown fields", () => {
  for (const mutate of [
    (b: DevelopmentAnswer["development"]["branches"][number]) => { b.target.status = "NOT_FOUND"; },
    (b: DevelopmentAnswer["development"]["branches"][number]) => { b.expression = "b"; },
    (b: DevelopmentAnswer["development"]["branches"][number]) => { b.expression = "a//b"; },
    (b: DevelopmentAnswer["development"]["branches"][number]) => { b.operands["a"]!.sourceOffset++; },
    (b: DevelopmentAnswer["development"]["branches"][number]) => { b.zeroDenominator.parent!.assetId = "fake"; },
    (b: DevelopmentAnswer["development"]["branches"][number]) => { b.target.candidates[0]!.advice.evidence!.quote = "fake"; },
    (b: DevelopmentAnswer["development"]["branches"][number]) => { Object.assign(b.target, { url: "/fake" }); },
  ]) {
    const sample = structuredClone(frozen);
    mutate(sample.development.branches[0]!);
    assert.throws(() => parseExecutionEvent(frame(sample), query));
  }
});

test("only an enabled service with an affirmative server grant exposes development", () => {
  for (const value of [false, "true", null, undefined]) {
    assert.equal(parseAiAskAvailability({ enabled: true, indicatorDevelopment: value }).indicatorDevelopment, undefined);
  }
  assert.deepEqual(parseAiAskAvailability({ enabled: false, indicatorDevelopment: true }), { enabled: false });
  assert.equal(parseAiAskAvailability({ enabled: true, indicatorDevelopment: true }).indicatorDevelopment, true);
  for (const scope of [`signed_in:${"a".repeat(64)}`, "strict", "internal"]) {
    assert.equal(parseAiAskAvailability({
      enabled: true, indicatorDevelopment: true, indicatorDevelopmentScope: scope,
    }).indicatorDevelopmentScope, scope);
  }
  assert.equal(parseAiAskAvailability({
    enabled: true, indicatorDevelopment: true, indicatorDevelopmentScope: "unknown",
  }).indicatorDevelopmentScope, undefined);
});
