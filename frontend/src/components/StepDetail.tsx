import type { AiAskExecutionStatus } from "../api/aiAskExecution.ts";
import { useTranslation } from "react-i18next";
import type { TFunction } from "i18next";
import { VITE_API_MODE } from "../config/apiMode.ts";
import { executionStepLabel } from "./portal/aiAskCopy.ts";
import { displayStepStatus, verifiedAssetTotal, type AiAskRawStep } from "./aiAskStepSummary.ts";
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

function errorLabel(value: string, t: TFunction<"common">): string {
  return t(`askExecution.reasons.${value}`, { defaultValue: t("askExecution.detail.stepFailed") });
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
  const searchNote = step.id.startsWith("search-") ? searchRequestNote(data, t) : null;
  const separator = t("askExecution.detail.separator");
  const errorCode = data["errorCode"];
  const error = typeof errorCode === "string" ? <p className="sp-ai-execution-error">{errorLabel(errorCode, t)}</p> : null;
  const deduplicatedCount = numberValue(data["deduplicatedCount"]);
  const selectedIds = Array.isArray(data["selectedAssetIds"])
    ? data["selectedAssetIds"].filter((item): item is number => typeof item === "number")
    : [];

  if (step.id === "metadata-count") {
    const intent = data["intent"];
    const reportCount = numberValue(data["reportCount"]);
    const tableCount = numberValue(data["tableCount"]);
    const count = intent === "report_count" ? reportCount : tableCount;
    return (
      <div className="sp-ai-execution-detail">
        {count !== null
          ? <p>{t(intent === "report_count" ? "askExecution.detail.reportCount" : "askExecution.detail.tableCount", { count })}</p>
          : <p>{t(step.status === "running" ? "askExecution.detail.countRunning" : "askExecution.detail.countMissing")}</p>}
        {error}
      </div>
    );
  }
  if (step.id === "planning") {
    return (
      <div className="sp-ai-execution-detail">
        {concepts.length ? <p>{t("askExecution.detail.concepts", { concepts: concepts.join(separator) })}</p> : null}
        {queries.length ? (
          <div><strong>{t("askExecution.detail.queries")}</strong><ol>{queries.map((query, index) => <li key={`${query}-${index}`}>{query}</li>)}</ol></div>
        ) : null}
        {fallback ? <p className="sp-ai-execution-note">{t("askExecution.detail.planFallback", { reason: errorLabel(fallback, t) })}</p> : null}
        {data["planningMode"] === "exact_identifier" ? <p>{t("askExecution.detail.exactIdentifier")}</p> : null}
      </div>
    );
  }
  if (step.id === "external-gate" && data["errorCode"] === "index_source_unverified") {
    return <p className="sp-ai-execution-note">{t("aiManagement.rag.sourceUnverified")}</p>;
  }
  if (step.id.startsWith("search-")) {
    const query = typeof data["query"] === "string" ? data["query"] : "";
    const limited = step.status === "completed" && data["status"] === "degraded" && errorCode === "results_truncated";
    return (
      <div className="sp-ai-execution-detail">
        {typeof data["dapMode"] === "string" && typeof data["providerBranch"] === "string" ? (
          <p>{t("aiManagement.rag.branchDetail", { mode: data["dapMode"], branch: data["providerBranch"] })}</p>
        ) : null}
        {query ? <p>{t("askExecution.detail.query", { query })}</p> : null}
        {data["providerBranch"] !== "local" ? <p><strong>{t("aiManagement.rag.effectiveStrategy")} </strong>{effectiveMode || requestedMode || t("askExecution.detail.strategyUnknown")}{requestedMode && effectiveMode && requestedMode !== effectiveMode ? t("askExecution.detail.requestedMode", { mode: requestedMode }) : ""}</p> : null}
        {channels.length ? <p>{t("askExecution.detail.channels", { channels: channels.join(separator) })}</p> : null}
        <p>{t("askExecution.detail.results", { retrieved: retrievedCount ?? 0, verified: verifiedCount ?? hits.length })}</p>
        {searchNote ? <p className="sp-ai-execution-note">{searchNote}</p> : null}
        {hits.length ? (
          <details className="sp-ai-execution-nested">
            <summary>{t("askExecution.detail.hits", { count: hits.length })}</summary>
            <ul>
              {hits.map((hit, index) => {
                const type = hit["entityType"];
                const entity = type === "table" || type === "field" || type === "report" || type === "indicator" || type === "api"
                  ? t(`aiAsk.citations.types.${type}`)
                  : t("askExecution.detail.assetFallback");
                const name = typeof hit["name"] === "string" ? hit["name"] : t("askExecution.detail.assetFallback");
                const assetId = hit["assetId"];
                const fieldId = hit["fieldId"];
                const hitTerms = displayList(hit["matchedTerms"]);
                const hitChannels = displayList(hit["retrievalChannels"]);
                return (
                  <li key={`${String(assetId)}-${String(fieldId)}-${index}`}>
                    <span>{t(fieldId ? "askExecution.detail.fieldHit" : "askExecution.detail.assetHit", { entity, name, assetId: String(assetId), fieldId: String(fieldId) })}</span>
                    {hitChannels.length ? <small>{t("askExecution.detail.hitChannels", { channels: hitChannels.join(separator) })}</small> : null}
                    {hitTerms.length ? <small>{t("askExecution.detail.hitTerms", { terms: hitTerms.slice(0, 4).join(separator) })}</small> : null}
                  </li>
                );
              })}
            </ul>
          </details>
        ) : null}
        {limited ? <p className="sp-ai-execution-note">{t("askExecution.detail.limitedSearch")}</p> : error}
      </div>
    );
  }
  if (step.id === "merge") {
    return (
      <div className="sp-ai-execution-detail">
        <p>{t("askExecution.detail.rounds", { requests: httpRequestCountLabel(data, t), rounds: numberValue(data["retrievalRounds"]) ?? 0 })}</p>
        <p>{t("askExecution.detail.deduplicated", { count: deduplicatedCount ?? 0 })}</p>
        {selectedIds.length ? <p>{t("askExecution.detail.candidateIds", { ids: selectedIds.join(separator) })}</p> : null}
        {data["fusionMethod"] === "reciprocal_rank_fusion" ? <p>{t("askExecution.detail.fusion")}</p> : null}
        {data["fusionMethod"] === "stable_deduplication" ? <p>{t("askExecution.detail.stableOrder")}</p> : null}
      </div>
    );
  }
  if (step.id === "verification" || step.id.startsWith("asset-") || step.id.startsWith("field-")) {
    const table = typeof data["tableName"] === "string" ? data["tableName"] : null;
    const field = typeof data["fieldName"] === "string" ? data["fieldName"] : null;
    const source = data["source"] === "dap_authoritative_metadata";
    const assetCount = verifiedAssetTotal(step);
    return (
      <div className="sp-ai-execution-detail">
        {table ? <p>{t("askExecution.detail.asset", { table })}</p> : null}
        {field ? <p>{t("askExecution.detail.field", { field })}</p> : null}
        {assetCount !== null ? (
          <p>{t("aiAsk.progress.verified", { details: t("aiAsk.progress.assetCount", { count: assetCount }) })}</p>
        ) : numberValue(data["verifiedTableCount"]) !== null ? (
          <p>{t("askExecution.detail.verified", { tables: String(data["verifiedTableCount"]), fields: String(data["verifiedFieldCount"] ?? 0) })}</p>
        ) : null}
        {numberValue(data["fieldCount"]) !== null && step.id.startsWith("asset-") ? <p>{t("askExecution.detail.fieldsUsed", { count: data["fieldCount"] })}</p> : null}
        {source ? <p>{t("askExecution.detail.authoritative")}</p> : null}
        {data["indexEvidenceOnly"] === true ? <p className="sp-ai-execution-note">{t("askExecution.detail.indexOnly")}</p> : null}
        {error}
      </div>
    );
  }
  if (step.id.startsWith("rag-round-")) {
    return (
      <div className="sp-ai-execution-detail">
        <p>{t("askExecution.detail.round", { queries: numberValue(data["queryCount"]) ?? 0, requests: httpRequestCountLabel(data, t), results: retrievedCount ?? 0 })}</p>
        {typeof data["supplementalQuery"] === "string" ? <p>{t("askExecution.detail.supplemental", { query: data["supplementalQuery"] })}</p> : null}
      </div>
    );
  }
  if (step.id === "generating") {
    return (
      <div className="sp-ai-execution-detail">
        <p>{t("askExecution.detail.generation", { count: numberValue(data["evidenceCount"]) ?? 0 })}</p>
        {error}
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
                <strong>{executionStepLabel(step.id, step.message || "", t, VITE_API_MODE === "mock")}</strong>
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
