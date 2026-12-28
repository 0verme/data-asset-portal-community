import { API_MODE } from "../config/apiMode.ts";
import { AI_ASK_REQUEST_TIMEOUT } from "../config/request.ts";
import { requestRemoteEventStream, type RemoteServerSentEvent } from "./http.ts";
import { businessEvidenceLink, containsControlCharacters, isAskTextWithinLimit, parseAiAskResponse, type AiAskResponse } from "./aiAsk.ts";

import { parseDevelopmentAnswer, type DevelopmentAnswer } from "./indicatorDevelopment.ts";

export type AskAnswer = AiAskResponse | DevelopmentAnswer;
export type AiAskExecutionEventName = "step_start" | "step_complete" | "step_error" | "answer" | "done" | "keep_alive";
export type AiAskExecutionStatus = "running" | "completed" | "failed" | "cancelled";
export type AskTarget = { kind: "report" | "api" | "indicator"; locator?: string };
interface RegistrationChoice {
  kind: "report" | "api";
  locator: string;
  name: string;
  code: string;
}

export interface AiAskExecutionEvent {
  event: AiAskExecutionEventName;
  requestId: string;
  stepId: string;
  timestamp: string;
  message: string;
  data?: Record<string, unknown> & { resultsTruncated?: boolean; choices?: RegistrationChoice[] };
}

export type AiAskExecutionResult =
  | { status: "completed" | "failed"; response: AskAnswer }
  | { status: "cancelled"; response: null };

export function answerExecutionStatus(response: AskAnswer): "completed" | "failed" {
  const { status } = response;
  return status === "answered" || status === "partial_answer" || status === "insufficient_evidence"
    || status === "metadata_count_answered" ? "completed" : "failed";
}

/** A stream commits its result only after the complete answer/done sequence is valid. */
export function createAiAskExecutionReader() {
  let response: AskAnswer | null = null;
  let requestId: string | null = null;
  let result: AiAskExecutionResult | null = null;
  return {
    accept(event: AiAskExecutionEvent): void {
      if (requestId !== null && event.requestId !== requestId) {
        contractError("AI 问答进度流的请求标识不一致。");
      }
      requestId = event.requestId;
      if (result) contractError("AI 问答结束后仍收到进度事件。");
      if (event.event === "keep_alive") return;
      if (event.event === "answer") {
        if (response !== null) contractError("AI 问答进度流返回了多个答案。");
        response = event.data?.["response"] as AskAnswer;
      } else if (event.event === "done") {
        const status = event.data?.["status"];
        if (status === "cancelled" && response === null) {
          result = { response: null, status };
        } else if (response && (status === "completed" || status === "failed")
          && status === answerExecutionStatus(response)) {
          const reason = event.data?.["reasonCode"];
          if (reason !== undefined && reason !== response.reasonCode) {
            contractError("AI 问答答案与执行终态原因不一致。");
          }
          result = { response, status };
        } else {
          contractError("AI 问答答案与执行终态不一致。");
        }
      } else if (response !== null) {
        contractError("AI 问答返回答案后仍收到执行步骤。");
      }
    },
    finish(): AiAskExecutionResult {
      if (!result) contractError("AI 问答进度流未正常结束。");
      return result;
    },
  };
}

export const COVERAGE_REASONS = new Set(["target_verified", "target_evidence_gap", "coverage_unproven",
  "bounded_list", "retrieval_failure", "verification_failure"]);

const EXECUTION_DATA_KEYS = new Set([
  "choices",
  "response", "status", "stepCount", "errorCode", "query", "originalQuery",
  "queryType", "keyConcepts", "queries", "planningMode", "fallbackReason",
  "round", "queryCount", "maxRequests", "requestCount", "resultCount",
  "supplementalQuery", "searchId", "startedAt", "finishedAt", "durationMs",
  "physicalSearchCount", "dapMode", "providerBranch", "retrievalMode", "requestedMode", "effectiveMode", "channelsUsed", "verifiedCount",
  "resultsTruncated", "hits", "retrievalRounds", "deduplicatedCount", "selectedAssetIds", "fusionMethod",
  "maxTables", "candidateCount", "verifiedTableCount", "verifiedFieldCount",
  "errorCount", "truncated", "source", "indexEvidenceOnly", "assetId", "nameHint",
  "tableName", "fieldCount", "fieldId", "fieldName", "evidenceCount", "assetIds",
  "answerComplete", "coverageReason", "selectedEvidenceCount", "citationIds", "intent", "tableCount", "reportCount", "elapsedMs",
  // 阶段与目录核验统计。来源为后端实际发出的字段：
  // backend/app/services/rag_search_service.py（catalog_*、search complete）与
  // backend/app/services/ai_ask_execution_service.py（verification、asset-*、metadata-count）。
  "phase", "candidateAssetCount", "candidateFieldCount", "databaseCallCount",
  "verifiedAssetCount", "stageTimings",
  // `done` 回传普通问答或指标研发回答的非空 reasonCode。
  "reasonCode",
]);
const HIT_DATA_KEYS = new Set([
  "rank", "assetId", "fieldId", "entityType", "name", "retrievalChannels", "matchedTerms",
]);

/**
 * 阶段标签的唯一合法取值。后端目前只在读取 DAP 目录/数据库的阶段标记
 * `database`（catalog-*、asset-*、verification、metadata-count）。
 * 后端新增阶段时必须同步更新这里；backend/tests/fixtures/ai_ask_stream_contract.json
 * 与 frontend/src/api/aiAskExecutionContract.test.ts 会在 CI 中强制这次配套修改。
 */
const EXECUTION_PHASES = new Set(["database"]);

/** `stageTimings` 只允许后端真实统计的阶段耗时键。 */
const STAGE_TIMING_KEYS = new Set(["httpSearchMs", "catalogValidationMs"]);

/**
 * 计数类字段：后端一律由 len()/int() 产生，因此必须是非负安全整数。
 * 允许 `undefined`（字段未上报），但一旦出现就必须是整数，不能是字符串、浮点或负数。
 */
const EXECUTION_COUNT_KEYS = [
  "physicalSearchCount",
  "stepCount", "round", "queryCount", "maxRequests", "requestCount", "resultCount",
  "verifiedCount", "retrievalRounds", "deduplicatedCount", "maxTables", "candidateCount",
  "verifiedTableCount", "verifiedFieldCount", "errorCount", "fieldCount", "evidenceCount",
  "selectedEvidenceCount", "tableCount", "reportCount", "candidateAssetCount", "candidateFieldCount",
  "databaseCallCount", "verifiedAssetCount",
];

/** 耗时字段：后端由秒差 × 1000 产生，允许小数但必须是有限非负数。 */
const EXECUTION_DURATION_KEYS = ["durationMs", "elapsedMs"];

const DONE_DATA_KEYS = new Set(["status", "stepCount", "reasonCode"]);
const REASON_CODE_PATTERN = /^[a-z][a-z0-9_]{0,63}$/;

/**
 * 前端侧 SSE 事件契约违规（未知事件、未知字段、字段类型/取值越界）。
 * 与后端检索失败、网络故障严格区分：抛出本错误时后端可能已经正常完成检索。
 */
export class AiAskExecutionContractError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "AiAskExecutionContractError";
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function contractError(message: string): never {
  throw new AiAskExecutionContractError(message);
}

function validChoices(items: unknown): items is RegistrationChoice[] {
  return Array.isArray(items) && items.length > 0 && items.length <= 10
    && items.every((item) => isRecord(item) && Object.keys(item).length === 4
      && (item["kind"] === "api" || item["kind"] === "report") && item["kind"] === items[0].kind
      && typeof item["locator"] === "string" && businessEvidenceLink({ assetType: item["kind"], assetId: item["locator"] })
      && isAskTextWithinLimit(item["name"], 96) && item["name"].trim() && !containsControlCharacters(item["name"])
      && isAskTextWithinLimit(item["code"], 64) && item["code"].trim() && !containsControlCharacters(item["code"]))
    && new Set(items.map(item => item.locator)).size === items.length;
}

function isNonNegativeCount(value: unknown): boolean {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

function isNonNegativeDuration(value: unknown): boolean {
  return typeof value === "number" && Number.isFinite(value) && value >= 0;
}

function assertCountFields(data: Record<string, unknown>): void {
  for (const key of EXECUTION_COUNT_KEYS) {
    if (data[key] !== undefined && !isNonNegativeCount(data[key])) {
      contractError("AI 问答进度事件包含不支持的数据。");
    }
  }
  for (const key of EXECUTION_DURATION_KEYS) {
    if (data[key] !== undefined && !isNonNegativeDuration(data[key])) {
      contractError("AI 问答进度事件包含不支持的数据。");
    }
  }
}

function assertPhase(data: Record<string, unknown>): void {
  if (data["phase"] === undefined) return;
  const phase = data["phase"];
  if (typeof phase !== "string" || !EXECUTION_PHASES.has(phase)) {
    contractError("AI 问答进度事件包含不支持的阶段标识。");
  }
}

function assertStageTimings(data: Record<string, unknown>): void {
  if (data["stageTimings"] === undefined) return;
  const timings = data["stageTimings"];
  if (!isRecord(timings)) contractError("AI 问答阶段耗时事件格式无效。");
  const keys = Object.keys(timings);
  if (!keys.length || keys.some((key) => !STAGE_TIMING_KEYS.has(key))) {
    contractError("AI 问答阶段耗时事件格式无效。");
  }
  if (keys.some((key) => !isNonNegativeDuration(timings[key]))) {
    contractError("AI 问答阶段耗时事件格式无效。");
  }
}

function assertCitationIds(data: Record<string, unknown>): void {
  if (data["citationIds"] === undefined) return;
  const citations = data["citationIds"];
  if (
    !Array.isArray(citations)
    || citations.length > 20
    || citations.some((item) => {
      if (!isRecord(item) || Object.keys(item).some((key) => !["assetType", "assetId", "fieldId"].includes(key))) {
        return true;
      }
      const assetId = item["assetId"];
      const fieldId = item["fieldId"];
      const assetType = item["assetType"] ?? (
        typeof assetId === "number" ? fieldId == null ? "table" : "field" : undefined
      );
      const validType = assetType === "table" || assetType === "field"
        || assetType === "report" || assetType === "indicator" || assetType === "api";
      const typedStringId = typeof assetId === "string"
        && assetId.trim().length > 0 && assetId.length <= 128
        && !containsControlCharacters(assetId);
      const validAssetId = assetType === "table" || assetType === "field"
        ? isNonNegativeCount(assetId) && Number(assetId) > 0
        : typedStringId;
      const validFieldId = fieldId == null || (isNonNegativeCount(fieldId) && Number(fieldId) > 0);
      return !validType || !validAssetId || !validFieldId
        || (assetType === "field" ? fieldId == null : fieldId != null);
    })
  ) {
    contractError("AI 问答证据引用事件格式无效。");
  }
}

export function parseAiAskExecutionEvent(event: RemoteServerSentEvent): AiAskExecutionEvent {
  return parseExecutionEvent(event);
}

export function parseExecutionEvent(event: RemoteServerSentEvent, developmentQuery?: string): AiAskExecutionEvent {
  if (!["step_start", "step_complete", "step_error", "answer", "done", "keep_alive"].includes(event.event)) {
    contractError("AI 问答进度流包含未知事件。");
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(event.data) as unknown;
  } catch {
    contractError("AI 问答进度事件格式无效。");
  }
  if (!isRecord(parsed)) contractError("AI 问答进度事件格式无效。");
  const allowedKeys = new Set(["request_id", "step_id", "timestamp", "message", "data"]);
  if (Object.keys(parsed).some((key) => !allowedKeys.has(key))) {
    contractError("AI 问答进度事件包含不支持的数据。");
  }
  const requestId = parsed["request_id"];
  const stepId = parsed["step_id"];
  const timestamp = parsed["timestamp"];
  const message = parsed["message"];
  const rawData = parsed["data"];
  if (
    typeof requestId !== "string" || !/^[a-f0-9-]{8,64}$/i.test(requestId)
    || typeof stepId !== "string" || !/^[a-z0-9-]{1,80}$/i.test(stepId)
    || typeof timestamp !== "string" || !Number.isFinite(Date.parse(timestamp))
    || !isAskTextWithinLimit(message, 300)
    || (rawData !== undefined && !isRecord(rawData))
  ) {
    contractError("AI 问答进度事件格式无效。");
  }
  const data = isRecord(rawData) ? { ...rawData } : undefined;
  if (event.event === "keep_alive" && data !== undefined) {
    contractError("AI 问答 keep-alive 事件包含不支持的数据。");
  }
  if (data && Object.keys(data).some((key) => !EXECUTION_DATA_KEYS.has(key))) {
    contractError("AI 问答进度事件包含不支持的数据。");
  }
  if (data && "choices" in data && (event.event !== "step_complete" || stepId !== "business-evidence"
      || Object.keys(data).length !== 2 || data["status"] !== "clarification" || !validChoices(data["choices"]))) {
    contractError("业务登记选项无效。");
  }
  if (event.event === "answer") {
    if (Object.keys(data || {}).some((key) => key !== "response")) {
      contractError("AI 问答答案事件包含不支持的数据。");
    }
    if (!data || !("response" in data)) contractError("AI 问答进度流缺少完整答案。");
    const raw = data["response"];
    if (developmentQuery !== undefined && isRecord(raw) && "development" in raw) {
      try {
        data["response"] = parseDevelopmentAnswer(raw, developmentQuery);
      } catch {
        contractError("指标研发结果与请求契约不一致。");
      }
    } else {
      try {
        data["response"] = parseAiAskResponse(raw);
      } catch (error) {
        contractError(error instanceof Error ? error.message : "AI 问答答案事件格式无效。");
      }
    }
  }
  if (event.event.startsWith("step_") && stepId === "metadata-count") {
    const intent = data?.["intent"];
    const tableCount = data?.["tableCount"];
    const reportCount = data?.["reportCount"];
    const validCountEvent = intent === "metadata_count"
      ? reportCount === undefined && (tableCount === undefined || isNonNegativeCount(tableCount))
      : intent === "report_count"
        ? tableCount === undefined && (reportCount === undefined || isNonNegativeCount(reportCount))
        : intent === "ambiguous_count" && tableCount === undefined && reportCount === undefined;
    if (!validCountEvent) contractError("AI 问答统计进度事件格式无效。");
  }
  if (event.event.startsWith("step_") && data?.["hits"] !== undefined) {
    const hits = data["hits"];
    if (!Array.isArray(hits) || hits.length > 20 || hits.some((hit) =>
      !isRecord(hit) || Object.keys(hit).some((key) => !HIT_DATA_KEYS.has(key))
    )) {
      contractError("AI 问答检索命中事件格式无效。");
    }
  }
  // 步骤级结构化校验放在专用分支之后，以保留各步骤更精确的错误语义。
  if (data && event.event.startsWith("step_")) {
    if (data["dapMode"] !== undefined && data["dapMode"] !== "local" && data["dapMode"] !== "external" && data["dapMode"] !== "hybrid") {
      contractError("AI 问答检索模式无效。");
    }
    if (data["providerBranch"] !== undefined && data["providerBranch"] !== "local" && data["providerBranch"] !== "external") {
      contractError("AI 问答检索分支无效。");
    }
    if ("resultsTruncated" in data && (
      event.event !== "step_complete" || !stepId.startsWith("search-") || typeof data["resultsTruncated"] !== "boolean"
    )) {
      contractError("AI 问答进度事件包含不支持的数据。");
    }
    if ("coverageReason" in data || "answerComplete" in data) {
      if (event.event !== "step_complete" || stepId !== "generating"
        || typeof data["coverageReason"] !== "string" || !COVERAGE_REASONS.has(data["coverageReason"])
        || data["answerComplete"] !== (data["coverageReason"] === "target_verified")) {
        contractError("AI 问答完整性诊断无效。");
      }
    }
    assertCountFields(data);
    assertPhase(data);
    assertStageTimings(data);
    assertCitationIds(data);
  }
  if (event.event === "done") {
    const status = data?.["status"];
    if (Object.keys(data || {}).some((key) => !DONE_DATA_KEYS.has(key))) {
      contractError("AI 问答结束事件包含不支持的数据。");
    }
    if (status !== "completed" && status !== "failed" && status !== "cancelled") {
      contractError("AI 问答结束事件状态无效。");
    }
    const stepCount = data?.["stepCount"];
    if (stepCount !== undefined && !isNonNegativeCount(stepCount)) {
      contractError("AI 问答结束事件包含不支持的数据。");
    }
    const reasonCode = data?.["reasonCode"];
    if (reasonCode !== undefined && (typeof reasonCode !== "string" || !REASON_CODE_PATTERN.test(reasonCode))) {
      contractError("AI 问答结束事件包含不支持的数据。");
    }
  }
  return {
    event: event.event as AiAskExecutionEventName,
    requestId,
    stepId,
    timestamp,
    message,
    ...(data ? { data } : {}),
  };
}

export async function askAiWithExecution(
  query: string,
  onEvent: (event: AiAskExecutionEvent) => void,
  scope = "all",
  topK = 10,
  signal?: AbortSignal,
  intent?: "indicator_development",
  target?: AskTarget,
): Promise<AiAskExecutionResult> {
  const normalizedQuery = String(query ?? "").trim();
  if (!normalizedQuery || !isAskTextWithinLimit(normalizedQuery, 500)) {
    throw new Error("问题长度必须为 1–500 个字符。");
  }
  if (typeof import.meta.env !== "undefined" && import.meta.env.VITE_API_MODE === "mock") {
    if (intent) throw new Error("Metric Development requires an authorized server session.");
    const { askMockAiWithExecution } = await import("../mock/aiAsk.ts");
    return askMockAiWithExecution(normalizedQuery, onEvent, scope, topK, signal);
  }
  if (API_MODE !== "remote") {
    throw new Error("当前运行模式未启用真实 AI 问答服务。");
  }

  const reader = createAiAskExecutionReader();
  await requestRemoteEventStream("/ai/ask/stream", {
    method: "POST",
    headers: intent ? undefined : { Prefer: "ask-choices" },
    body: intent ? { query: normalizedQuery, intent } : { query: normalizedQuery, scope, topK, target },
    timeout: AI_ASK_REQUEST_TIMEOUT,
    suppressUnauthorizedEvent: true,
    suppressTimeoutPayloadLogging: true,
    signal,
  }, (rawEvent) => {
    const event = parseExecutionEvent(rawEvent, intent ? normalizedQuery : undefined);
    reader.accept(event);
    if (event.event !== "keep_alive") onEvent(event);
  });
  return reader.finish();
}
