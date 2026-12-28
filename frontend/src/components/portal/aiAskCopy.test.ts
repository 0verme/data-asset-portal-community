import assert from "node:assert/strict";
import test from "node:test";
import { AiAskExecutionContractError } from "../../api/aiAskExecution.ts";
import { i18n, i18nReady } from "../../i18n/index.ts";
import { askErrorText, askUnavailableText, describeAskError, executionStepLabel } from "./aiAskCopy.ts";

await i18nReady;
const en = i18n.getFixedT("en-US", "common");
const zh = i18n.getFixedT("zh-CN", "common");

test("terminal failures distinguish stage-specific errors and keep unknown reasons private", () => {
  for (const t of [zh, en]) {
    const retrieval = (reason?: string) => askUnavailableText("retrieval_unavailable", reason, t);
    const generation = (reason: string | null) => askUnavailableText("generation_unavailable", reason, t);
    assert.equal(retrieval("asset_verification_unavailable"), t("askExecution.reasons.asset_verification_unavailable"));
    assert.equal(retrieval("retrieval_timeout"), t("aiAsk.errors.retrievalTimeout"));
    assert.equal(retrieval("llm_timeout"), t("aiAsk.errors.totalTimeout"));
    assert.equal(retrieval("invalid_citation"), t("aiAsk.errors.retrievalUnavailable"));
    assert.equal(retrieval(), t("aiAsk.errors.retrievalUnavailable"));
    const byState = (state: string) => askUnavailableText("retrieval_unavailable", "retrieval_unavailable", t, state);
    assert.equal(byState("unauthorized"), t("aiAsk.errors.accessDenied"));
    assert.equal(byState("not_configured"), t("aiAsk.errors.notConfigured"));
    assert.equal(byState("stale"), t("aiAsk.errors.unverified"));
    assert.equal(byState("unsupported"), t("aiAsk.errors.unsupportedType"));
    assert.equal(byState("internal detail"), retrieval());
    assert.equal(generation("invalid_citation"), t("askExecution.reasons.invalid_citation"));
    assert.equal(generation("invalid_model_output"), t("askExecution.reasons.invalid_model_output"));
    assert.equal(generation("llm_timeout"), t("aiAsk.errors.generationTimeout"));
    assert.equal(generation("llm_daily_quota_exceeded"), t("aiAsk.errors.dailyQuotaExceeded"));
    assert.equal(generation("llm_quota_unavailable"), t("aiAsk.errors.quotaUnavailable"));
    assert.equal(generation("llm_busy"), t("aiAsk.errors.modelBusy"));
    assert.equal(generation("llm_not_configured"), t("aiAsk.errors.modelNotConfigured"));
    assert.equal(generation("ai_disabled"), t("aiAsk.errors.disabled"));
    for (const reason of ["llm_unavailable", "private_diagnostic", null]) {
      assert.equal(generation(reason), t("aiAsk.errors.generationUnavailable"));
    }
  }
});

test("execution labels translate product messages while retaining original query and unknown diagnostics", () => {
  assert.equal(executionStepLabel("catalog-1", "DAP 目录候选核验完成。", en), "DAP catalog candidate verification complete.");
  assert.equal(executionStepLabel("retrieving", "检索本地演示表和字段", en, true), "Search local demo tables and fields");
  assert.equal(executionStepLabel("retrieving", "自定义检索状态", en), "自定义检索状态");
  assert.equal(executionStepLabel("search-1", "检索完成：订单额 <literal>", en), "Search complete: 订单额 <literal>");
  assert.equal(executionStepLabel("search-1", "自定义诊断", en), "自定义诊断");
  assert.equal(executionStepLabel("asset-report-R1", "已核实报表：销售汇总", en), "Verified Report: 销售汇总");
  assert.match(executionStepLabel("asset-api-A1", "无法核实API目录详情。", en), /Could not verify catalog details \(API\)/);
  assert.match(executionStepLabel("asset-indicator-I1", "读取并核实指标目录详情：会员复购率", en), /Reading and verifying catalog details.*会员复购率$/);
});

test("AI stream faults and duration format follow the display language, without rewriting provider text", () => {
  const interrupted = describeAskError(new AiAskExecutionContractError("AI 问答进度流未正常结束。"));
  assert.match(askErrorText(interrupted, en), /closed without a completion event/);
  assert.match(askErrorText(interrupted, zh), /AI 问答进度流未正常结束/);
  const timeout = describeAskError(new Error("AI 问答请求超时（125秒），请重试。"));
  assert.equal(askErrorText(timeout, en), "The AI request timed out (125 s). Try again.");
  assert.equal(askErrorText(timeout, zh), "AI 问答请求超时（125秒），请重试。");
  const message = "请求失败: 503 自定义服务消息";
  const providerError = Object.assign(new Error(message), { status: 503, payload: { error: { message } } });
  assert.equal(askErrorText(describeAskError(providerError), en), message);
});
