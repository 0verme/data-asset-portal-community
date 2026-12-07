import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { parseAiAskAvailability, parseAiAskResponse } from "./aiAsk.ts";
import { createAiAskExecutionReader, parseExecutionEvent, parseAiAskExecutionEvent } from "./aiAskExecution.ts";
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
