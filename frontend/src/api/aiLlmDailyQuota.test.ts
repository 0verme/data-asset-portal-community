import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_AI_LLM_DAILY_QUOTA,
  getAiLlmDailyQuota,
  supportsAiLlmDailyQuota,
  updateAiLlmDailyQuota,
} from "./aiLlmDailyQuota.ts";

test("Mock mode exposes only the safe default and cannot persist real quota state", async () => {
  assert.equal(supportsAiLlmDailyQuota(), false);
  const config = await getAiLlmDailyQuota();
  assert.deepEqual(config, DEFAULT_AI_LLM_DAILY_QUOTA);
  assert.equal(config.indicatorDevelopmentEnabled, false);
  await assert.rejects(updateAiLlmDailyQuota(99), /模拟模式不支持持久化每日 AI 问答额度/);
});
