import type { TFunction } from "i18next";
import type { AiAskResponse } from "../../api/aiAsk.ts";
import { AiAskExecutionContractError } from "../../api/aiAskExecution.ts";

type AskErrorKey = "development.cancelled" | `aiAsk.errors.${"cancelled" | "generic" | "contract" | "questionLength" | "streamMissing" | "streamTooLarge" | "transportTimeout" | "http"}`;
export type AskDisplayError = { key: AskErrorKey; values?: Record<string, string | number> }
  | { message: string }
  | { contract: string }
  | { timeout: number; unit: "seconds" | "milliseconds" };

const contractReasons = new Map<string, string>([
  ["AI 问答进度流的请求标识不一致。", "requestMismatch"],
  ["AI 问答结束后仍收到进度事件。", "eventsAfterDone"],
  ["AI 问答进度流返回了多个答案。", "multipleAnswers"],
  ["AI 问答答案与执行终态原因不一致。", "terminalMismatch"],
  ["AI 问答答案与执行终态不一致。", "terminalMismatch"],
  ["AI 问答返回答案后仍收到执行步骤。", "stepsAfterAnswer"],
  ["AI 问答进度流未正常结束。", "missingDone"],
  ["AI 问答进度流缺少完整答案。", "missingAnswer"],
  ["指标研发结果与请求契约不一致。", "developmentMismatch"],
  ["Invalid AI ask candidate.", "invalidAnswer"],
  ["Invalid AI ask citation.", "invalidAnswer"],
  ["Invalid cited AI answer.", "invalidAnswer"],
  ...[
    "AI 问答进度事件包含不支持的数据。", "AI 问答进度事件包含不支持的阶段标识。", "AI 问答阶段耗时事件格式无效。",
    "AI 问答证据引用事件格式无效。", "AI 问答进度流包含未知事件。", "AI 问答进度事件格式无效。",
    "AI 问答 keep-alive 事件包含不支持的数据。", "AI 问答答案事件包含不支持的数据。", "AI 问答答案事件格式无效。",
    "AI 问答统计进度事件格式无效。", "AI 问答检索命中事件格式无效。", "AI 问答检索模式无效。", "AI 问答检索分支无效。",
    "AI 问答完整性诊断无效。", "AI 问答结束事件包含不支持的数据。", "AI 问答结束事件状态无效。",
  ].map((message): [string, string] => [message, "invalidEvent"]),
]);

export function askErrorText(error: AskDisplayError, t: TFunction<"common">): string {
  if ("message" in error) return error.message;
  if ("contract" in error) {
    const key = contractReasons.get(error.contract);
    const message = key ? t(`askExecution.contract.${key}`, { defaultValue: error.contract }) : error.contract;
    return key === "invalidAnswer" ? message : t("aiAsk.errors.contract", { message });
  }
  if ("timeout" in error) {
    const duration = t(`remoteDiagnostic.${error.unit}`, { value: error.timeout });
    return t("aiAsk.errors.transportTimeout", { duration });
  }
  return t(error.key, error.values ?? {});
}

export function askUnavailableText(
  status: "retrieval_unavailable" | "generation_unavailable",
  reasonCode: AiAskResponse["reasonCode"],
  t: TFunction<"common">,
  evidenceState?: unknown,
): string {
  if (status === "retrieval_unavailable") {
    switch (evidenceState) {
      case "unauthorized": return t("aiAsk.errors.accessDenied");
      case "not_configured": return t("aiAsk.errors.notConfigured");
      case "unsupported":
      case "unsupported_type": return t("aiAsk.errors.unsupportedType");
      case "unverified":
      case "stale": return t("aiAsk.errors.unverified");
    }
    switch (reasonCode) {
      case "asset_verification_unavailable": return t("askExecution.reasons.asset_verification_unavailable");
      case "retrieval_timeout": return t("aiAsk.errors.retrievalTimeout");
      case "llm_timeout": return t("aiAsk.errors.totalTimeout");
      default: return t("aiAsk.errors.retrievalUnavailable");
    }
  }
  switch (reasonCode) {
    case "invalid_citation": return t("askExecution.reasons.invalid_citation");
    case "invalid_model_output": return t("askExecution.reasons.invalid_model_output");
    case "llm_daily_quota_exceeded": return t("aiAsk.errors.dailyQuotaExceeded");
    case "llm_quota_unavailable": return t("aiAsk.errors.quotaUnavailable");
    case "llm_timeout": return t("aiAsk.errors.generationTimeout");
    case "ai_disabled": return t("aiAsk.errors.disabled");
    case "llm_busy": return t("aiAsk.errors.modelBusy");
    case "llm_not_configured": return t("aiAsk.errors.modelNotConfigured");
    default: return t("aiAsk.errors.generationUnavailable");
  }
}

const fixedErrors = new Map<string, AskErrorKey>([
  ["问题长度必须为 1–500 个字符。", "aiAsk.errors.questionLength"],
  ["服务器未返回 AI 问答进度流。", "aiAsk.errors.streamMissing"],
  ["AI 问答进度响应超出大小限制。", "aiAsk.errors.streamTooLarge"],
]);

export function describeAskError(error: unknown): AskDisplayError {
  if (!(error instanceof Error)) return { key: "aiAsk.errors.generic" };
  const { message } = error;
  if (error instanceof AiAskExecutionContractError) return { contract: message };
  if ("status" in error && typeof error.status === "number") {
    // requestRemoteEventStream gives server-provided messages precedence, even
    // when their wording happens to resemble the transport fallback.
    const payload = "payload" in error ? error.payload : undefined;
    const record = payload as { error?: { message?: unknown }; message?: unknown } | null | undefined;
    const supplied = [record?.error?.message, record?.message].some(value => typeof value === "string" && value.length > 0);
    if (!supplied && message.startsWith(`请求失败: ${error.status} `)) {
      return { key: "aiAsk.errors.http", values: { status: error.status } };
    }
  } else {
    const fixed = fixedErrors.get(message);
    if (fixed) return { key: fixed };
    const timeout = /^AI 问答请求超时（(\d+)(秒|ms)），请重试。$/.exec(message);
    if (timeout) return { timeout: Number(timeout[1]), unit: timeout[2] === "秒" ? "seconds" : "milliseconds" };
  }
  return message ? { message } : { key: "aiAsk.errors.generic" };
}

const stepMessages = new Map([
  ["已通过权限核对，正在检索所选业务分区。", "businessLookup"],
  ["业务检索完成。", "businessRetrieved"],
  ["正在核对模型选证和登记依据。", "selectionStarted"],
  ["模型选证结束。", "selectionFinished"],
  ["未能完成模型选证。", "selectionFailed"],
  ["当前步骤未通过核验，未发布引用。", "releaseFailed"],
  ["正在核对业务资产分区和当前权限。", "businessCheck"],
  ["已核对授权范围、候选身份、来源版本和匹配证据。", "businessVerified"],
  ["本次检索成功，但无返回候选，无法判断资产是否存在。", "businessEmpty"],
  ["按指定的业务资产类型查询，保留原问题。", "businessScope"],
  ["按指定的业务资产类型核对登记。", "registrationScope"],
  ["请选择要核对的登记。候选按检索顺序显示，尚未作为回答依据。", "chooseRegistration"],
  ["已核对全部返回项的目录名称，均与标识符不符。未读取额外详情。", "identifierMismatch"],
  ["正在按资产与字段 ID 批量核验当前 DAP 目录。", "batchVerify"],
  ["DAP 目录候选核验完成。", "batchVerified"],
  ["DAP 目录候选核验失败。", "batchFailed"],
  ["DAP 报表资产目录精确 COUNT 已完成。", "reportCountDone"],
  ["DAP 数据表目录精确 COUNT 已完成。", "tableCountDone"],
  ["无法唯一确认 DAP 目录统计范围，未执行 COUNT。", "countAmbiguous"],
  ["DAP 目录精确 COUNT 未返回可核实数值。", "countMissing"],
  ["正在解析统计对象与范围，并核对 DAP 权威目录计数。", "countStart"],
  ["DAP 目录精确 COUNT 超过单次问答总时限。", "countTimeout"],
  ["DAP 目录精确 COUNT 未能完成。", "countFailed"],
  ["正在分析问题并规划检索查询。", "planningStart"],
  ["问题为空，无法规划检索。", "planningEmpty"],
  ["问答服务未启用，未调用检索或模型。", "disabled"],
  ["External v1 支持表与字段候选，指标登记检索不受支持。", "externalScope"],
  ["已完成问题分析与查询规划。", "planningDone"],
  ["外部检索未发出。", "externalBlocked"],
  ["首轮检索未核实指定的父表字段，按字段名补查一次。", "retryField"],
  ["首轮检索未找到已授权资产，依据查询计划执行一次补充检索。", "retryAsset"],
  ["开始第 2 轮有条件补充检索。", "retryStart"],
  ["补充检索结束。", "retryEnd"],
  ["检索结束。", "searchEnd"],
  ["首轮检索结束。", "firstRoundEnd"],
  ["目录精确指标检索未得到可核实目标。", "metricMissing"],
  ["检索未获得可核实候选，且至少一个实际检索请求失败或未发出。", "mergeFailed"],
  ["已合并检索结果；没有找到可核实资产。", "mergeEmpty"],
  ["已按目录身份去重，保留候选原序。", "dedupDone"],
  ["已按跨查询排名融合合并并去重候选。", "mergeDone"],
  ["按检索返回的稳定资产 ID 读取有限数量的 DAP 权威详情。", "verifyStart"],
  ["未能读取并核实可供回答的权威资产证据。", "verifyFailed"],
  ["权威资产明细核实完成。", "verifyDone"],
  ["无法完成当前目录的精确指标检索。", "metricUnavailable"],
  ["指标目标、登记事实或绑定未能全部核实。", "metricPartial"],
  ["已核实明确指标和所问登记证据。", "metricVerified"],
  ["正在基于已核实的 DAP 资产证据生成完整回答。", "generateStart"],
  ["模型返回无法验证的结构化证据选择。", "generateInvalid"],
  ["回答生成超过单次问答总时限。", "generateTimeout"],
  ["模型生成回答失败。", "generateFailed"],
  ["模型未选择可直接支持回答的资产证据。", "generateEmpty"],
  ["模型已基于已核实证据完成回答。", "generateDone"],
  ["问答超过单次总时限。", "executionTimeout"],
  ["问答执行失败，未能生成可信回答。", "executionFailed"],
  ["拆解指标与公式分支。", "devPlanning"],
  ["指标拆解未完成。", "devPlanningFailed"],
  ["已完成指标拆解。", "devPlanningDone"],
  ["检索目标及各操作数。", "devRetrieve"],
  ["已完成可见目录检索与详情回查。", "devRetrieveDone"],
  ["对照权威登记生成研发建议。", "devGenerate"],
  ["已完成登记口径比较。", "devGenerateDone"],
  ["建议生成未完成，继续核验已有证据。", "devGeneratePartial"],
  ["复核目录、权限及公式证据。", "devVerify"],
  ["结果核验完成。", "devVerifyDone"],
]);

const stepTemplates: readonly [idPrefix: string, prefix: string, key: string][] = [
  ["search-", "检索：", "searchStart"],
  ["search-", "检索完成：", "searchDone"],
  ["search-", "检索失败：", "searchFailed"],
  ["asset-", "读取资产明细：", "assetStart"],
  ["asset-", "已读取资产明细：", "assetDone"],
  ["asset-", "无法读取资产明细：", "assetFailed"],
  ["field-", "已核实字段：", "fieldDone"],
  ["field-", "无法核实字段：", "fieldFailed"],
];

const typedAssetNames = { report: "报表", indicator: "指标", api: "API" } as const;

const fallbackStep = new Map<string, "metadataCount" | "planning" | "merge" | "verification" | "generating">([
  ["metadata-count", "metadataCount"], ["planning", "planning"], ["merge", "merge"],
  ["verification", "verification"], ["generating", "generating"],
]);

// Translate only known progress envelopes. The suffix is query/asset data,
// and unknown server diagnostics and the stored SSE events remain verbatim.
export function executionStepLabel(id: string, message: string, t: TFunction<"common">, mock = false): string {
  // Mock stages are emitted locally. Resolve by ID only in Mock mode so the
  // Remote bundle need not embed the Mock adapter's message markers.
  if (mock) {
    if (id === "analyzing") return t("askExecution.messages.mockAnalyze");
    if (id === "retrieving") return t("askExecution.messages.mockRetrieve");
    if (id === "organizing") return t("askExecution.messages.mockOrganize");
  }
  if (!message) {
    const key = id.startsWith("rag-round-") ? "retrieval" : fallbackStep.get(id) ?? "generic";
    return t(`askExecution.stepFallback.${key}`);
  }
  const fixed = stepMessages.get(message);
  if (fixed) return t(`askExecution.messages.${fixed}`, { defaultValue: message });
  const typedAsset = Object.entries(typedAssetNames).find(([type]) => id.startsWith(`asset-${type}-`));
  if (typedAsset) {
    const [type, sourceLabel] = typedAsset;
    const assetType = t(`aiAsk.citations.types.${type}`, { defaultValue: sourceLabel });
    const start = `读取并核实${sourceLabel}目录详情：`;
    const done = `已核实${sourceLabel}：`;
    if (message.startsWith(start)) return t("askExecution.messages.typedStart", { assetType, value: message.slice(start.length) });
    if (message.startsWith(done)) return t("askExecution.messages.typedDone", { assetType, value: message.slice(done.length) });
    if (message === `无法核实${sourceLabel}目录详情。`) return t("askExecution.messages.typedFailed", { assetType });
  }
  const template = stepTemplates.find(([stepId, prefix]) => id.startsWith(stepId) && message.startsWith(prefix));
  if (template) return t(`askExecution.messages.${template[2]}`, { value: message.slice(template[1].length), defaultValue: message });
  const firstRound = id === "rag-round-1" && /^开始第 1 轮检索，执行 (\d+) 个候选查询。$/.exec(message);
  if (firstRound) return t("askExecution.messages.firstRoundStart", { count: Number(firstRound[1]) });
  return message;
}

// These are fixed backend diagnostics, not model answers. Preserve any other
// answer (including evidence-bearing disambiguation text) verbatim.
export function countFailureCopy(response: AiAskResponse, t: TFunction<"common">): string {
  const { answer, status } = response;
  if (status === "ambiguous_scope") {
    if (answer === "当前报表资产统计仅支持全量范围；检测到未支持的筛选条件，未执行 COUNT。") return t("aiAsk.errors.reportCountScope");
    if (answer === "问题同时涉及数据表和报表资产，无法确定统计对象；请分开询问其中一种资产。") return t("aiAsk.errors.countObjectAmbiguous");
    return !answer || answer === "无法从当前 DAP 目录唯一确认统计范围，请明确主题域或数据分层后重试。"
      ? t("aiAsk.errors.ambiguousScope") : answer;
  }
  if (answer === "DAP 目录统计超过本次问答时限；未返回未核实的统计结果，请稍后重试。") return t("aiAsk.errors.countTimeout");
  return !answer || answer === "当前 DAP 目录统计暂不可用，未将检索候选数当作总数；请稍后重试。"
    ? t("aiAsk.errors.countUnavailable") : answer;
}
