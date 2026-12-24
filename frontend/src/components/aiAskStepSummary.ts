import type { AiAskResponse } from "../api/aiAsk.ts";
import type { AiAskExecutionStatus } from "../api/aiAskExecution.ts";

export type AiAskStageId = "understanding" | "retrieval" | "verification" | "answer";
export type AiAskStageStatus = "pending" | "skipped" | AiAskExecutionStatus;
export type AiAskRawStepStatus = "running" | "completed" | "failed";

export interface AiAskRawStep {
  id: string;
  status: AiAskRawStepStatus;
  message?: string;
  data?: Record<string, unknown>;
  timestamp?: string;
}

export interface AiAskStageSummary {
  id: AiAskStageId;
  label: string;
  status: AiAskStageStatus;
  outcome?: "evidenceMissing" | "noAnswer" | "metadataCount";
  concepts: string[];
  candidateCount: number | null;
  verifiedAssetCount: number | null;
  verifiedTableCount: number | null;
  verifiedFieldCount: number | null;
}

/** User-facing copy is centralized here; detailed diagnostics retain server text. */
export const AI_ASK_EXECUTION_COPY = {
  stages: {
    understanding: "理解问题",
    retrieval: "检索资产",
    verification: "核实明细",
    answer: "生成回答",
  },
  summary: {
    identifyConcept: (concept: string) => `识别概念「${concept}」`,
    verifiedAssets: (count: number) => `${count} 项资产`,
    verifiedTables: (count: number) => `已核实 ${count} 张表`,
    verifiedFields: (count: number) => `${count} 个字段`,
    answerGenerated: "回答已生成",
    completedVerified: (parts: string[]) => `已核实 ${parts.join(" · ")}`,
    completedWithoutCounts: "问答已完成",
    sourcesTraceable: "来源可追溯",
  },
  details: "查看详细过程",
  fullSteps: "查看完整执行步骤",
  hideFullSteps: "收起完整执行步骤",
  copyDebug: "复制排查信息",
  copied: "已复制排查信息",
  copyFailed: "复制失败，请检查浏览器剪贴板权限",
  noSteps: "正在连接问答服务并等待真实执行事件。",
} as const;

const STAGE_IDS: readonly AiAskStageId[] = [
  "understanding",
  "retrieval",
  "verification",
  "answer",
];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function nonNegativeInteger(value: unknown): number | null {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0
    ? value
    : null;
}

function readCount(data: Record<string, unknown>, key: string): number | null {
  return nonNegativeInteger(data[key]);
}

function readConcepts(steps: readonly AiAskRawStep[]): string[] {
  const concepts = new Set<string>();
  for (const step of steps) {
    if (step.id !== "planning" && step.id !== "analyzing") continue;
    const values = step.data?.["keyConcepts"];
    if (!Array.isArray(values)) continue;
    for (const value of values) {
      if (typeof value === "string" && value.trim()) concepts.add(value.trim());
    }
  }
  return [...concepts];
}

const TABLE_DETAIL = /^asset-\d+$/;
const FIELD_DETAIL = /^field-\d+-\d+$/;

function stageForStep(id: string): AiAskStageId | null {
  if (id === "planning" || id === "analyzing") return "understanding";
  if (id === "external-gate" || id === "merge" || id === "retrieving" || /^rag-round-\d+$/.test(id) || id.startsWith("search-")) {
    return "retrieval";
  }
  if (
    id === "verification" || id === "business-evidence" || id === "indicator-evidence"
    || id === "metadata-count" || id === "counting" || id === "organizing"
    || id.startsWith("catalog-")
    || TABLE_DETAIL.test(id) || FIELD_DETAIL.test(id)
    || /^asset-(?:indicator|report|api)-\d+$/.test(id)
  ) {
    return "verification";
  }
  if (id === "generating") return "answer";
  // Unmapped diagnostic events remain available in the detail list.
  return null;
}

export function displayStepStatus(raw: AiAskRawStepStatus, execution: AiAskExecutionStatus | null) {
  if (raw !== "running" || execution === null || execution === "running") return raw;
  return execution === "cancelled" ? "cancelled" : "failed";
}

function statusForStage(
  id: AiAskStageId,
  steps: readonly AiAskRawStep[],
  allSteps: readonly AiAskRawStep[],
  execution: AiAskExecutionStatus | null,
  response: AiAskResponse | null,
): AiAskStageStatus {
  const terminal = execution !== null && execution !== "running";
  if (!steps.length) {
    if (!terminal) return "pending";
    // JSON/legacy results and the static demo can attest an outcome without a step.
    if (id === "answer" && response?.generationStatus === "completed") return "completed";
    if (id === "verification" && response?.status === "metadata_count_answered") return "completed";
    return "skipped";
  }
  if (steps.some((step) => step.status === "failed")) return "failed";
  if (id === "answer" && terminal && execution !== "cancelled" && response?.generationStatus === "not_run") {
    return "skipped";
  }
  if (steps.some((step) => step.status === "running")) return displayStepStatus("running", execution);

  if (
    id === "retrieval"
    && steps.some((step) => step.id.startsWith("search-") || step.id.startsWith("rag-round-"))
    && !steps.some((step) => step.id === "merge")
  ) {
    // Search-round events can finish before the cross-query merge is emitted.
    return displayStepStatus("running", execution);
  }
  if (
    !terminal && id === "verification"
    && allSteps.some((step) => step.id === "merge" && step.status === "running")
  ) {
    // Candidate details may still grow until the retrieval merge finishes.
    return "running";
  }
  if (id === "verification" && steps.every((step) => step.id.startsWith("catalog-"))) {
    // Search-time catalog checks do not attest an authoritative detail read.
    if (terminal) return "skipped";
    return allSteps.some((step) => step.id === "merge" && step.status === "completed") ? "pending" : "running";
  }
  return "completed";
}

// Only the verification completion reports the number of authoritative candidates.
// It need not match the hit count, the parent-table count or the final citations.
export function verifiedAssetTotal(step?: AiAskRawStep): number | null {
  const data = step?.data;
  if (step?.id !== "verification" || step.status !== "completed"
    || data?.["source"] !== "dap_authoritative_metadata" || data["indexEvidenceOnly"] === true
    || data["verifiedTableCount"] !== 0 || data["verifiedFieldCount"] !== 0) return null;
  const count = readCount(data, "candidateCount");
  return count !== null && count > 0 ? count : null;
}

function verifiedCounts(steps: readonly AiAskRawStep[]): {
  assetCount: number | null;
  tableCount: number | null;
  fieldCount: number | null;
} {
  const verification = [...steps].reverse().find((step) => step.id === "verification");
  const assetCount = verifiedAssetTotal(verification);
  if (assetCount !== null) return { assetCount, tableCount: null, fieldCount: null };
  const summaryData = verification?.data;
  const summarizedTableCount = summaryData ? readCount(summaryData, "verifiedTableCount") : null;
  const summarizedFieldCount = summaryData ? readCount(summaryData, "verifiedFieldCount") : null;

  const verifiedTableIds = new Set(
    steps
      .filter((step) => TABLE_DETAIL.test(step.id)
        && step.status === "completed"
        && step.data?.["source"] === "dap_authoritative_metadata")
      .map((step) => step.id),
  );
  const verifiedFieldIds = new Set(
    steps
      .filter((step) => FIELD_DETAIL.test(step.id)
        && step.status === "completed"
        && step.data?.["source"] === "dap_authoritative_metadata")
      .map((step) => step.id),
  );

  return {
    assetCount: null,
    tableCount: summarizedTableCount ?? (verifiedTableIds.size ? verifiedTableIds.size : null),
    fieldCount: summarizedFieldCount ?? (verifiedFieldIds.size ? verifiedFieldIds.size : null),
  };
}

function candidateCount(steps: readonly AiAskRawStep[]): number | null {
  const merge = [...steps].reverse().find((step) => step.id === "merge");
  const data = merge?.data;
  if (!data) {
    const business = steps.find(step => step.id === "retrieving" && step.status === "completed");
    return business?.data ? readCount(business.data, "resultCount") : null;
  }
  const count = readCount(data, "deduplicatedCount");
  if (count !== null) return count;
  const ids = data["selectedAssetIds"];
  return Array.isArray(ids) && ids.every((id) => nonNegativeInteger(id) !== null)
    ? ids.length
    : null;
}

/**
 * Purely groups the current execution-step snapshot into the four business
 * stages. It reads counts only from structured event data; unknown/special
 * steps are intentionally ignored here and remain available to StepDetail.
 */
export function formatCompletedSummary(
  stages: readonly AiAskStageSummary[],
  citationCount: number,
  copy: {
    verifiedAssets: (count: number) => string;
    verifiedTables: (count: number) => string;
    verifiedFields: (count: number) => string;
    completedVerified: (parts: string[]) => string;
    completedWithoutCounts: string;
    sourcesTraceable: string;
  } = {
    ...AI_ASK_EXECUTION_COPY.summary,
    verifiedTables: (count) => `${count} 张表`,
  },
): string {
  const verification = stages.find((stage) => stage.id === "verification");
  const verifiedParts: string[] = [];
  if (verification && verification.verifiedAssetCount !== null) {
    verifiedParts.push(copy.verifiedAssets(verification.verifiedAssetCount));
  }
  if (verification && verification.verifiedTableCount !== null) {
    verifiedParts.push(copy.verifiedTables(verification.verifiedTableCount));
  }
  if (verification && verification.verifiedFieldCount !== null) {
    verifiedParts.push(copy.verifiedFields(verification.verifiedFieldCount));
  }
  const summary = verifiedParts.length
    ? copy.completedVerified(verifiedParts)
    : copy.completedWithoutCounts;
  return citationCount > 0
    ? `${summary} · ${copy.sourcesTraceable}`
    : summary;
}

export function groupSteps(
  rawSteps: readonly unknown[] | null | undefined,
  execution: AiAskExecutionStatus | null = null,
  response: AiAskResponse | null = null,
): AiAskStageSummary[] {
  const validSteps: AiAskRawStep[] = [];
  if (Array.isArray(rawSteps)) {
    for (const value of rawSteps) {
      if (!isRecord(value)) continue;
      const id = value["id"];
      const status = value["status"];
      if (
        typeof id !== "string"
        || (status !== "running" && status !== "completed" && status !== "failed")
      ) continue;
      validSteps.push({
        id,
        status,
        ...(typeof value["message"] === "string" ? { message: value["message"] } : {}),
        ...(isRecord(value["data"]) ? { data: value["data"] } : {}),
        ...(typeof value["timestamp"] === "string" ? { timestamp: value["timestamp"] } : {}),
      });
    }
  }

  const grouped = new Map<AiAskStageId, AiAskRawStep[]>(STAGE_IDS.map((id) => [id, []]));
  for (const step of validSteps) {
    const stage = stageForStep(step.id);
    if (stage) grouped.get(stage)?.push(step);
  }
  const verified = verifiedCounts(validSteps);
  return STAGE_IDS.map((id) => {
    const stageSteps = grouped.get(id) || [];
    const status = statusForStage(id, stageSteps, validSteps, execution, response);
    const outcome = id === "answer" && (status === "completed" || status === "skipped")
      && response?.status === "insufficient_evidence"
      ? status === "completed" ? "noAnswer" : "evidenceMissing"
      : id === "verification" && response?.status === "metadata_count_answered" ? "metadataCount" : undefined;
    return {
      id,
      ...(outcome ? { outcome } : {}),
      label: AI_ASK_EXECUTION_COPY.stages[id],
      status,
      concepts: id === "understanding" ? readConcepts(stageSteps) : [],
      candidateCount: id === "retrieval" ? candidateCount(stageSteps) : null,
      verifiedAssetCount: id === "verification" ? verified.assetCount : null,
      verifiedTableCount: id === "verification" ? verified.tableCount : null,
      verifiedFieldCount: id === "verification" ? verified.fieldCount : null,
    };
  });
}
