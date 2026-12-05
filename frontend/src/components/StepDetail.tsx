import type { AiAskExecutionStatus } from "../api/aiAskExecution.ts";
import { useTranslation } from "react-i18next";
import { displayStepStatus, type AiAskRawStep } from "./aiAskStepSummary.ts";
import {
  httpRequestCountLabel,
  searchRequestNote,
} from "../api/aiAskExecutionSummary.ts";

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null;
}

function displayList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
}

function numberValue(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function errorLabel(value: unknown): string {
  const labels: Record<string, string> = {
    timeout: "请求超时",
    unavailable: "服务不可用",
    invalid_response: "服务返回数据无效",
    invalid_plan: "查询规划无效，已回退到原问题",
    invalid_model_output: "模型返回内容无效，无法解析结构化回答",
    invalid_citation: "模型引用的资产身份未通过 DAP 目录校验",
    visibility_unavailable: "目录权限或可见性校验失败",
    asset_verification_unavailable: "无法读取权威资产明细",
    field_not_found: "字段未能按稳定 ID 核实",
    not_found: "资产不存在",
    service_auth_not_configured: "检索服务未完成服务端配置",
    service_unauthorized: "检索服务鉴权失败",
    busy: "检索服务繁忙",
    disabled: "检索服务未启用",
    llm_timeout: "模型请求超时",
    llm_busy: "模型服务繁忙",
    llm_unavailable: "模型服务不可用",
    llm_not_configured: "模型服务未完成配置",
    llm_daily_quota_exceeded: "今日 AI 问答次数已用完，请明日再试",
    llm_quota_unavailable: "每日 AI 问答额度服务暂不可用，请稍后重试",
    ai_disabled: "问答服务未启用",
    ambiguous_scope: "无法唯一确认统计范围",
    metadata_count_unavailable: "DAP 目录统计暂不可用",
  };
  return typeof value === "string" ? labels[value] || "执行步骤失败" : "执行步骤失败";
}

function stepLabel(id: string, message: string): string {
  if (message) return message;
  if (id === "metadata-count") return "查询 DAP 元数据精确总数";
  if (id === "planning") return "分析问题并规划查询";
  if (id.startsWith("rag-round-")) return "检索数据资产";
  if (id === "merge") return "合并并去重检索结果";
  if (id === "verification") return "读取并核实资产明细";
  if (id === "generating") return "生成回答";
  return "执行问答步骤";
}

function StepDetails({ step }: { step: AiAskRawStep }) {
  const { t } = useTranslation("common");
  const data = step.data || {};
  const queries = displayList(data["queries"]);
  const concepts = displayList(data["keyConcepts"]);
  const hits = Array.isArray(data["hits"])
    ? data["hits"].map(record).filter((item): item is Record<string, unknown> => item !== null)
    : [];
  const channels = displayList(data["channelsUsed"]);
  const fallback = typeof data["fallbackReason"] === "string" ? data["fallbackReason"] : null;
  const effectiveMode = typeof data["effectiveMode"] === "string" ? data["effectiveMode"] : null;
  const requestedMode = typeof data["requestedMode"] === "string" ? data["requestedMode"] : null;
  const retrievedCount = numberValue(data["resultCount"]);
  const verifiedCount = numberValue(data["verifiedCount"]);
  const searchNote = step.id.startsWith("search-") ? searchRequestNote(data) : null;
  const deduplicatedCount = numberValue(data["deduplicatedCount"]);
  const selectedIds = Array.isArray(data["selectedAssetIds"])
    ? data["selectedAssetIds"].filter((item): item is number => typeof item === "number")
    : [];

  if (step.id === "metadata-count") {
    const intent = data["intent"];
    const reportCount = numberValue(data["reportCount"]);
    const tableCount = numberValue(data["tableCount"]);
    const count = intent === "report_count" ? reportCount : tableCount;
    const countLabel = intent === "report_count" ? "个报表资产" : "张数据表";
    return (
      <div className="sp-ai-execution-detail">
        {count !== null
          ? <p>DAP 权威目录精确 COUNT：{count} {countLabel}。</p>
          : step.status === "running"
            ? <p>正在核对资产类型与统计范围；检索候选数不会替代目录 COUNT。</p>
            : <p>未返回可核实的统计数值；检索候选数不会替代目录 COUNT。</p>}
        {typeof data["errorCode"] === "string" ? <p className="sp-ai-execution-error">{errorLabel(data["errorCode"])}</p> : null}
      </div>
    );
  }
  if (step.id === "planning") {
    return (
      <div className="sp-ai-execution-detail">
        {concepts.length ? <p><strong>识别概念：</strong>{concepts.join("、")}</p> : null}
        {queries.length ? (
          <div><strong>实际候选查询：</strong><ol>{queries.map((query, index) => <li key={`${query}-${index}`}>{query}</li>)}</ol></div>
        ) : null}
        {fallback ? <p className="sp-ai-execution-note">规划不可用，已回退到原始问题检索（{errorLabel(fallback)}）。</p> : null}
        {data["planningMode"] === "exact_identifier" ? <p>标识符精确检索：仅执行原始查询。</p> : null}
      </div>
    );
  }
  if (step.id === "external-gate" && data["errorCode"] === "index_source_unverified") {
    return <p className="sp-ai-execution-note">{t("aiManagement.rag.sourceUnverified")}</p>;
  }
  if (step.id.startsWith("search-")) {
    const query = typeof data["query"] === "string" ? data["query"] : "";
    return (
      <div className="sp-ai-execution-detail">
        {typeof data["dapMode"] === "string" && typeof data["providerBranch"] === "string" ? (
          <p>{t("aiManagement.rag.branchDetail", { mode: data["dapMode"], branch: data["providerBranch"] })}</p>
        ) : null}
        {query ? <p><strong>查询：</strong>{query}</p> : null}
        {data["providerBranch"] !== "local" ? <p><strong>{t("aiManagement.rag.effectiveStrategy")} </strong>{effectiveMode || requestedMode || "未返回策略信息"}{requestedMode && effectiveMode && requestedMode !== effectiveMode ? `（请求 ${requestedMode}）` : ""}</p> : null}
        {channels.length ? <p><strong>实际通道：</strong>{channels.join("、")}</p> : null}
        <p><strong>结果：</strong>{retrievedCount ?? 0} 条检索结果；{verifiedCount ?? hits.length} 条通过当前目录身份校验</p>
        {searchNote ? <p className="sp-ai-execution-note">{searchNote}</p> : null}
        {hits.length ? (
          <details className="sp-ai-execution-nested">
            <summary>查看命中资产（{hits.length}）</summary>
            <ul>
              {hits.map((hit, index) => {
                const entity = hit["entityType"] === "field" ? "字段" : "数据表";
                const name = typeof hit["name"] === "string" ? hit["name"] : "资产";
                const assetId = hit["assetId"];
                const fieldId = hit["fieldId"];
                const hitTerms = displayList(hit["matchedTerms"]);
                const hitChannels = displayList(hit["retrievalChannels"]);
                return (
                  <li key={`${String(assetId)}-${String(fieldId)}-${index}`}>
                    <span>{entity}：{name}（资产 ID {String(assetId)}{fieldId ? ` · 字段 ID ${String(fieldId)}` : ""}）</span>
                    {hitChannels.length ? <small>通道：{hitChannels.join("、")}</small> : null}
                    {hitTerms.length ? <small>命中依据：{hitTerms.slice(0, 4).join("、")}</small> : null}
                  </li>
                );
              })}
            </ul>
          </details>
        ) : null}
        {typeof data["errorCode"] === "string" ? <p className="sp-ai-execution-error">{errorLabel(data["errorCode"])}</p> : null}
      </div>
    );
  }
  if (step.id === "merge") {
    return (
      <div className="sp-ai-execution-detail">
        <p>{httpRequestCountLabel(data)} · 检索轮次 {numberValue(data["retrievalRounds"]) ?? 0}</p>
        <p>跨查询去重后保留 {deduplicatedCount ?? 0} 个候选资产身份。</p>
        {selectedIds.length ? <p>候选资产 ID：{selectedIds.join("、")}</p> : null}
        {typeof data["fusionMethod"] === "string" ? <p>排名融合：RRF（只融合各次查询内排名，不比较原始分数）。</p> : null}
      </div>
    );
  }
  if (step.id === "verification" || step.id.startsWith("asset-") || step.id.startsWith("field-")) {
    const table = typeof data["tableName"] === "string" ? data["tableName"] : null;
    const field = typeof data["fieldName"] === "string" ? data["fieldName"] : null;
    const source = data["source"] === "dap_authoritative_metadata";
    return (
      <div className="sp-ai-execution-detail">
        {table ? <p><strong>资产：</strong>{table}</p> : null}
        {field ? <p><strong>已核实字段：</strong>{field}</p> : null}
        {numberValue(data["verifiedTableCount"]) !== null ? <p>已读取 {String(data["verifiedTableCount"])} 张表，核实 {String(data["verifiedFieldCount"] ?? 0)} 个字段。</p> : null}
        {numberValue(data["fieldCount"]) !== null && step.id.startsWith("asset-") ? <p>资产详情包含 {String(data["fieldCount"])} 个字段；本次答案仅使用已关联的命中字段。</p> : null}
        {source ? <p>证据来源：DAP 权威资产明细（按稳定 ID 读取）。</p> : null}
        {data["indexEvidenceOnly"] === true ? <p className="sp-ai-execution-note">仅有索引摘要，未读取到权威资产明细；该摘要不会作为已核实证据生成答案。</p> : null}
        {typeof data["errorCode"] === "string" ? <p className="sp-ai-execution-error">{errorLabel(data["errorCode"])}</p> : null}
      </div>
    );
  }
  if (step.id.startsWith("rag-round-")) {
    return (
      <div className="sp-ai-execution-detail">
        <p>本轮 {numberValue(data["queryCount"]) ?? 0} 个查询 · {httpRequestCountLabel(data)} · 返回 {retrievedCount ?? 0} 条。</p>
        {typeof data["supplementalQuery"] === "string" ? <p>补充查询：{data["supplementalQuery"]}</p> : null}
      </div>
    );
  }
  if (step.id === "generating") {
    return (
      <div className="sp-ai-execution-detail">
        <p>使用已核实 DAP 证据 {numberValue(data["evidenceCount"]) ?? 0} 条；最终答案一次性返回，不传输模型 token。</p>
        {typeof data["errorCode"] === "string" ? <p className="sp-ai-execution-error">{errorLabel(data["errorCode"])}</p> : null}
      </div>
    );
  }
  return null;
}

export function StepDetail({ steps, status, messagesOnly }: {
  steps: readonly AiAskRawStep[];
  status: AiAskExecutionStatus | null;
  messagesOnly?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <ol className="sp-ai-execution-list">
      {steps.map((step) => {
        const displayStatus = displayStepStatus(step.status, status);
        return (
          <li className={`sp-ai-execution-step sp-ai-execution-step-${displayStatus}`} key={step.id}>
            <span className="sp-ai-execution-marker" aria-hidden="true" />
            <div className="sp-ai-execution-step-body">
              <div className="sp-ai-execution-step-head">
                <strong>{stepLabel(step.id, step.message || "")}</strong>
                <span>{t(`askExecution.statuses.${displayStatus}`)}</span>
              </div>
              {!messagesOnly && <StepDetails step={step} />}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
