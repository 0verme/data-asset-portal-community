import { API_MODE } from "../config/apiMode.ts";
import { requestRemote } from "./http.ts";

export type AiAskStatus =
  | "answered"
  | "partial_answer"
  | "insufficient_evidence"
  | "retrieval_unavailable"
  | "generation_unavailable"
  | "metadata_count_answered"
  | "ambiguous_scope"
  | "metadata_count_unavailable";
export type AiRetrievalStatus = "available" | "degraded" | "unavailable" | "not_run";
export type AiGenerationStatus = "completed" | "unavailable" | "disabled" | "not_run";

const indicatorStates = [
  "configured", "not_configured", "unauthorized", "unsupported", "unavailable", "partial", "stale",
] as const;
type IndicatorState = typeof indicatorStates[number];

export interface AiAskAvailability {
  indicatorRetrieval?: Partial<Record<"ask" | "development", IndicatorState>>;
  indicatorDevelopment?: true;
  indicatorDevelopmentState?: "disabled" | "denied" | "pending" | "unavailable" | "ready";
  indicatorDevelopmentVisible?: true;
  indicatorDevelopmentScope?: string;
  indicatorAskScope?: string;
  enabled: boolean;
}

export type AiAskAssetType = "table" | "field" | "report" | "indicator" | "api" | "root" | "code_table";
export type AiAskAssetId = number | string;

export interface AiAskCandidate {
  indicatorReference?: string;
  assetId: AiAskAssetId;
  fieldId?: number | null;
  assetType: AiAskAssetType;
  name: string;
  displayName: string;
  description: string;
  tableName?: string | null;
  tableDisplayName?: string;
  tableDescription?: string;
  fieldName?: string | null;
  fieldDisplayName?: string | null;
  fieldDescription?: string | null;
  domain: string;
  layer: string;
  source: "dap_catalog";
  retrievalSource?: "local" | "external";
  matchEvidence?: string[];
  matchReason: string;
  relevance: "direct" | "related";
}

export interface AiAskCitation {
  indicatorReference?: string;
  assetId: AiAskAssetId;
  assetType: AiAskAssetType;
  fieldId?: number | null;
  source: "dap_catalog";
}

export type AiAskProgressStepId =
  | "analyzing"
  | "retrieving"
  | "counting"
  | "organizing"
  | "generating"
  | "completed";
export type AiAskProgressStatus = "pending" | "running" | "completed" | "failed";
export type AiAskProgressIntent = "metadata_count" | "report_count" | "ambiguous_count";

export interface AiAskProgressStep {
  id: AiAskProgressStepId;
  status: AiAskProgressStatus;
  intent?: AiAskProgressIntent | null;
  elapsedMs: number;
  tableCount?: number | null;
  reportCount?: number | null;
  fieldCount?: number | null;
  errorCode?: "timeout" | "unavailable" | "invalid_response" | "invalid_model_output" | "invalid_citation" | "disabled" | "cancelled" | null;
}

export interface AiAskStatisticalFilter {
  dimension: string;
  value: string | number;
  displayName?: string;
}

/** Presentation-only shape derived from the authoritative metadataCount. */
export interface AiAskStatisticalResult {
  metric: "table_count" | "report_count";
  value: number;
  filters: AiAskStatisticalFilter[];
  source: "dap_catalog";
  complete: boolean;
  sourceLink?: string | null;
}
export interface AiMetadataCountFilter {
  code: string;
  displayName: string;
  matchedAs: "catalog_value" | "catalog_alias";
  inferred: boolean;
}

export interface AiMetadataCount {
  metric: "table_count" | "report_count";
  value: number;
  filters: {
    domain: AiMetadataCountFilter | null;
    layer: AiMetadataCountFilter | null;
  };
  source: "dap_catalog";
  complete: true;
  catalogProfile: "internal" | "strict" | "disabled";
  sourceLink: string;
}

export interface AiAskResponse {
  status: AiAskStatus;
  answer: string;
  citations: AiAskCitation[];
  candidates: AiAskCandidate[];
  metadataCount: AiMetadataCount | null;
  retrievalStatus: AiRetrievalStatus;
  generationStatus: AiGenerationStatus;
  resultsTruncated: boolean;
  reasonCode?: string | null;
  elapsedMs: number;
  statisticalResult?: AiAskStatisticalResult;
}

const RETRIEVAL_STATUSES = new Set<string>(["available", "degraded", "unavailable", "not_run"]);
const GENERATION_STATUSES = new Set<string>(["completed", "unavailable", "disabled", "not_run"]);
const ASK_STATUSES = new Set<string>([
  "answered",
  "partial_answer",
  "insufficient_evidence",
  "retrieval_unavailable",
  "generation_unavailable",
  "metadata_count_answered",
  "ambiguous_scope",
  "metadata_count_unavailable",
]);
const PROGRESS_STEP_IDS = new Set<string>([
  "analyzing", "retrieving", "counting", "organizing", "generating", "completed",
]);
const PROGRESS_STATUSES = new Set<string>(["pending", "running", "completed", "failed"]);
const PROGRESS_ERRORS = new Set<string>([
  "timeout", "unavailable", "invalid_response", "invalid_model_output",
  "invalid_citation", "disabled", "cancelled",
]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isStableId(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

export function containsControlCharacters(value: string): boolean {
  for (let index = 0; index < value.length; index += 1) {
    const code = value.charCodeAt(index);
    if (code <= 0x1f || code === 0x7f) return true;
  }
  return false;
}

function isStableTypedId(value: unknown): value is string {
  return typeof value === "string"
    && value.trim().length > 0
    && value.length <= 128
    && !containsControlCharacters(value);
}

function isText(value: unknown): value is string {
  return typeof value === "string";
}

function citationKey(assetType: AiAskAssetType, assetId: AiAskAssetId, fieldId?: number | null): string {
  return `${assetType}:${typeof assetId}:${assetId}:${fieldId ?? "none"}`;
}

function parseStatisticalResult(value: unknown): AiAskStatisticalResult | null {
  if (value === undefined || value === null) return null;
  if (!isRecord(value)) throw new Error("Invalid AI ask statistical result.");
  const metric = value["metric"];
  const resultValue = value["value"];
  const filters = value["filters"];
  const sourceLink = value["sourceLink"];
  if (
    (metric !== "table_count" && metric !== "report_count")
    || !Number.isInteger(resultValue) || Number(resultValue) < 0
    || !Array.isArray(filters) || filters.length > 20
    || value["source"] !== "dap_catalog"
    || typeof value["complete"] !== "boolean"
    || (sourceLink !== undefined && sourceLink !== null && !isText(sourceLink))
  ) {
    throw new Error("Invalid AI ask statistical result.");
  }
  const parsedFilters = filters.map((filter): AiAskStatisticalFilter => {
    if (!isRecord(filter)) throw new Error("Invalid AI ask statistical filter.");
    const dimension = filter["dimension"];
    const filterValue = filter["value"];
    const displayName = filter["displayName"];
    if (
      !isText(dimension) || !dimension.trim()
      || !(isText(filterValue) || (typeof filterValue === "number" && Number.isFinite(filterValue)))
      || (displayName !== undefined && !isText(displayName))
    ) {
      throw new Error("Invalid AI ask statistical filter.");
    }
    return {
      dimension,
      value: filterValue,
      ...(isText(displayName) ? { displayName } : {}),
    };
  });
  return {
    metric,
    value: Number(resultValue),
    filters: parsedFilters,
    source: "dap_catalog",
    complete: value["complete"],
    ...(sourceLink === undefined ? {} : { sourceLink: sourceLink as string | null }),
  };
}

// Python counts Unicode code points. String iteration keeps surrogate pairs together.
export function askTextLength(value: string): number {
  let length = 0;
  for (const _ of value) length++;
  return length;
}

export function isAskTextWithinLimit(value: unknown, limit: number): value is string {
  return isText(value) && value.length <= 2 * limit && askTextLength(value) <= limit;
}

function isCountFilterText(value: unknown, limit: number): value is string {
  return isAskTextWithinLimit(value, limit) && value.trim().length > 0;
}

function parseMetadataCountFilter(value: unknown): AiMetadataCountFilter | null {
  if (value === undefined || value === null) return null;
  if (!isRecord(value)) throw new Error("Invalid AI metadata count filter.");
  const code = value["code"];
  const displayName = value["displayName"];
  const matchedAs = value["matchedAs"];
  const inferred = value["inferred"];
  if (
    !isCountFilterText(code, 64)
    || !isCountFilterText(displayName, 256)
    || (matchedAs !== "catalog_value" && matchedAs !== "catalog_alias")
    || typeof inferred !== "boolean"
  ) {
    throw new Error("Invalid AI metadata count filter.");
  }
  return { code, displayName, matchedAs, inferred };
}

function parseMetadataCount(value: unknown): AiMetadataCount {
  if (!isRecord(value) || !isRecord(value["filters"])) {
    throw new Error("Invalid AI metadata count evidence.");
  }
  const count = value["value"];
  const sourceLink = value["sourceLink"];
  const catalogProfile = value["catalogProfile"];
  const filters = value["filters"];
  const metric = value["metric"];
  if (
    (metric !== "table_count" && metric !== "report_count")
    || !Number.isSafeInteger(count) || Number(count) < 0
    || value["source"] !== "dap_catalog"
    || value["complete"] !== true
    || (catalogProfile !== "internal" && catalogProfile !== "strict" && catalogProfile !== "disabled")
    || !isText(sourceLink)
    || (metric === "table_count" && !/^\/data-warehouse(?:\?.*)?$/.test(sourceLink))
    || (metric === "report_count" && sourceLink !== "/report-assets")
    || Object.keys(filters).some((key) => key !== "domain" && key !== "layer")
  ) {
    throw new Error("Invalid AI metadata count evidence.");
  }
  const domain = parseMetadataCountFilter(filters["domain"]);
  const layer = parseMetadataCountFilter(filters["layer"]);
  if (metric === "report_count" && (domain || layer)) {
    throw new Error("Report count evidence cannot contain unsupported filters.");
  }
  return {
    metric,
    value: Number(count),
    filters: { domain, layer },
    source: "dap_catalog",
    complete: true,
    catalogProfile,
    sourceLink,
  };
}

function metadataCountToStatisticalResult(count: AiMetadataCount): AiAskStatisticalResult {
  const filters: AiAskStatisticalFilter[] = [];
  if (count.filters.domain) {
    filters.push({ dimension: "domain", value: count.filters.domain.displayName });
  }
  if (count.filters.layer) {
    filters.push({ dimension: "layer", value: count.filters.layer.displayName });
  }
  return {
    metric: count.metric,
    value: count.value,
    filters,
    source: "dap_catalog",
    complete: count.complete,
    sourceLink: count.sourceLink,
  };
}

function parseIndicatorReference(assetType: unknown, reference: unknown) {
  if (reference === undefined) return undefined;
  if (assetType !== "indicator" || typeof reference !== "string" || !/^[0-9a-f]{64}$/.test(reference)) {
    throw new Error("Invalid indicator reference.");
  }
  return reference;
}

function parseCandidate(value: unknown): AiAskCandidate {
  if (!isRecord(value)) throw new Error("Invalid AI ask candidate.");
  const assetId = value["assetId"];
  const fieldId = value["fieldId"];
  const assetType = value["assetType"];
  const relevance = value["relevance"];
  const retrievalSource = value["retrievalSource"];
  const rawMatchEvidence = value["matchEvidence"];
  const reference = parseIndicatorReference(assetType, value["indicatorReference"]);
  const optionalFieldId = fieldId === undefined ? null : fieldId;
  const validType = assetType === "table" || assetType === "field"
    || assetType === "report" || assetType === "indicator" || assetType === "api" || assetType === "root" || assetType === "code_table";
  const isTableOrField = assetType === "table" || assetType === "field";
  if (
    !validType
    || (isTableOrField ? !isStableId(assetId) : !isStableTypedId(assetId))
    || ((assetType === "root" || assetType === "code_table")
      && (retrievalSource !== "external" || !BUSINESS_REF.test(`${assetType}.${assetId}`)))
    || (assetType === "code_table" && value["description"] !== "")
    || (optionalFieldId !== null && !isStableId(optionalFieldId))
    || !isText(value["domain"])
    || !isText(value["layer"])
    || value["source"] !== "dap_catalog"
    || (retrievalSource !== undefined && retrievalSource !== "local" && retrievalSource !== "external")
    || (rawMatchEvidence !== undefined && (
      !Array.isArray(rawMatchEvidence)
      || rawMatchEvidence.length > 8
      || rawMatchEvidence.some((item) => !isAskTextWithinLimit(item, 256))
    ))
    || (relevance !== "direct" && relevance !== "related")
    || !isText(value["matchReason"])
    || !value["matchReason"].trim()
  ) {
    throw new Error("Invalid AI ask candidate.");
  }
  let name: string;
  let displayName: string;
  let description: string;
  if (isTableOrField) {
    if (!isText(value["tableName"]) || !value["tableName"].trim()
      || !isText(value["tableDisplayName"]) || !isText(value["tableDescription"])) {
      throw new Error("Invalid AI ask table identity.");
    }
    if (assetType === "field") {
      if (
        !isStableId(optionalFieldId)
        || !isText(value["fieldName"])
        || !value["fieldName"].trim()
        || !isText(value["fieldDisplayName"])
        || !isText(value["fieldDescription"])
      ) {
        throw new Error("Invalid AI ask field candidate.");
      }
      name = isText(value["name"]) ? value["name"] : value["fieldName"];
      displayName = isText(value["displayName"]) ? value["displayName"] : value["fieldDisplayName"];
      description = isText(value["description"]) ? value["description"] : value["fieldDescription"];
    } else {
      if (optionalFieldId !== null || (value["fieldName"] !== undefined && value["fieldName"] !== null)) {
        throw new Error("Invalid AI ask table candidate.");
      }
      name = isText(value["name"]) ? value["name"] : value["tableName"];
      displayName = isText(value["displayName"]) ? value["displayName"] : value["tableDisplayName"];
      description = isText(value["description"]) ? value["description"] : value["tableDescription"];
    }
  } else {
    if (
      optionalFieldId !== null
      || !isText(value["name"]) || !value["name"].trim()
      || !isText(value["displayName"]) || !value["displayName"].trim()
      || !isText(value["description"])
      || (value["tableName"] !== undefined && value["tableName"] !== null)
      || (value["fieldName"] !== undefined && value["fieldName"] !== null)
    ) {
      throw new Error("Invalid typed AI ask candidate.");
    }
    name = value["name"];
    displayName = value["displayName"];
    description = value["description"];
  }
  return {
    assetId: assetId as AiAskAssetId,
    fieldId: optionalFieldId as number | null,
    assetType: assetType as AiAskAssetType,
    name,
    displayName,
    description,
    tableName: isText(value["tableName"]) ? value["tableName"] : null,
    tableDisplayName: isText(value["tableDisplayName"]) ? value["tableDisplayName"] : "",
    tableDescription: isText(value["tableDescription"]) ? value["tableDescription"] : "",
    fieldName: isText(value["fieldName"]) ? value["fieldName"] : null,
    fieldDisplayName: isText(value["fieldDisplayName"]) ? value["fieldDisplayName"] : null,
    fieldDescription: isText(value["fieldDescription"]) ? value["fieldDescription"] : null,
    domain: value["domain"],
    layer: value["layer"],
    source: "dap_catalog",
    ...(retrievalSource === undefined ? {} : { retrievalSource }),
    ...(reference === undefined ? {} : { indicatorReference: reference }),
    ...(rawMatchEvidence === undefined ? {} : { matchEvidence: rawMatchEvidence as string[] }),
    matchReason: value["matchReason"],
    relevance,
  };
}

export function parseAiAskAvailability(value: unknown): AiAskAvailability {
  if (!isRecord(value) || typeof value["enabled"] !== "boolean") {
    throw new Error("Invalid AI ask availability response.");
  }
  const result: AiAskAvailability = { enabled: value["enabled"] };
  const capabilities = value["indicatorRetrieval"];
  if (result.enabled && isRecord(capabilities)) {
    for (const purpose of ["ask", "development"] as const) {
      const state = indicatorStates.find(item => item === capabilities[purpose]);
      if (state) {
        result.indicatorRetrieval ??= {};
        result.indicatorRetrieval[purpose] = state;
      }
    }
  }
  const askScope = value["indicatorAskScope"];
  if (result.enabled && typeof askScope === "string" && /^signed_in:[0-9a-f]{64}$/.test(askScope)) {
    result.indicatorAskScope = askScope;
  }
  const granted = result.enabled && value["indicatorDevelopment"] === true;
  const state = value["indicatorDevelopmentState"];
  const visible = value["indicatorDevelopmentVisible"];
  const enabled = value["indicatorDevelopmentEnabled"];
  const scope = value["indicatorDevelopmentScope"];
  const scoped = scope === "strict" || scope === "internal" || (typeof scope === "string" && /^signed_in:[0-9a-f]{64}$/.test(scope));
  if (!("indicatorDevelopmentState" in value || "indicatorDevelopmentVisible" in value || "indicatorDevelopmentEnabled" in value)) {
    // Older servers expose only an explicit execution grant. Never infer a
    // missing entry permission from a retrieval status, role or local setting.
    if (granted) {
      result.indicatorDevelopmentState = "ready";
      result.indicatorDevelopmentVisible = true;
      result.indicatorDevelopment = true;
      if (scoped) result.indicatorDevelopmentScope = scope;
    }
  } else if (enabled === true && visible === true && scoped && (state === "pending" || state === "unavailable" || state === "ready")) {
    result.indicatorDevelopmentVisible = true;
    result.indicatorDevelopmentScope = scope;
    result.indicatorDevelopmentState = state === "ready" && !granted ? "unavailable" : state;
    if (state === "ready" && granted) result.indicatorDevelopment = true;
  } else {
    result.indicatorDevelopmentState = state === "disabled" && enabled === false && visible === false ? "disabled" : "denied";
  }
  return result;
}

export function parseAiAskResponse(value: unknown): AiAskResponse {
  if (!isRecord(value)) throw new Error("Invalid AI ask response.");
  const allowedKeys = new Set([
    "status", "answer", "citations", "candidates", "metadataCount", "statisticalResult",
    "retrievalStatus", "generationStatus", "resultsTruncated", "reasonCode", "elapsedMs",
  ]);
  if (Object.keys(value).some((key) => !allowedKeys.has(key))) {
    throw new Error("Unexpected data in AI ask response.");
  }
  const status = value["status"];
  const retrievalStatus = value["retrievalStatus"];
  const generationStatus = value["generationStatus"];
  const rawStatisticalResult = parseStatisticalResult(value["statisticalResult"]);
  const rawMetadataCount = value["metadataCount"];
  const metadataCount = rawMetadataCount === undefined || rawMetadataCount === null
    ? null
    : parseMetadataCount(rawMetadataCount);
  if (rawStatisticalResult) {
    throw new Error("statisticalResult is a presentation adapter and must be derived from metadataCount.");
  }
  const statisticalResult = metadataCount ? metadataCountToStatisticalResult(metadataCount) : null;
  const resultsTruncated = value["resultsTruncated"] ?? (metadataCount ? false : undefined);
  const answer = value["answer"] ?? (metadataCount ? "" : undefined);
  const rawCandidates = value["candidates"] ?? (metadataCount ? [] : undefined);
  const rawCitations = value["citations"] ?? (metadataCount ? [] : undefined);
  const elapsedMs = value["elapsedMs"];
  if (
    typeof status !== "string"
    || !status.trim()
    || !ASK_STATUSES.has(status)
    || typeof retrievalStatus !== "string"
    || !RETRIEVAL_STATUSES.has(retrievalStatus)
    || typeof generationStatus !== "string"
    || !GENERATION_STATUSES.has(generationStatus)
    || typeof resultsTruncated !== "boolean"
    || !isAskTextWithinLimit(answer, 2000)
    || !Array.isArray(rawCandidates)
    || rawCandidates.length > 20
    || !Array.isArray(rawCitations)
    || rawCitations.length > 20
    || typeof elapsedMs !== "number"
    || !Number.isFinite(elapsedMs)
    || elapsedMs < 0
  ) {
    throw new Error("Invalid AI ask response.");
  }
  const candidates = rawCandidates.map(parseCandidate);
  const candidateIds = new Set(candidates.map((item) => citationKey(item.assetType, item.assetId, item.fieldId)));
  const citations = rawCitations.map((citation): AiAskCitation => {
    if (!isRecord(citation)) throw new Error("Invalid AI ask citation.");
    const assetId = citation["assetId"];
    const fieldId = citation["fieldId"] === undefined ? null : citation["fieldId"];
    const assetType = citation["assetType"] ?? (
      typeof assetId === "string" ? undefined : fieldId === null ? "table" : "field"
    );
    const validType = assetType === "table" || assetType === "field"
      || assetType === "report" || assetType === "indicator" || assetType === "api" || assetType === "root" || assetType === "code_table";
    const isTableOrField = assetType === "table" || assetType === "field";
    if (
      !validType
      || (isTableOrField ? !isStableId(assetId) : !isStableTypedId(assetId))
      || (fieldId !== null && !isStableId(fieldId))
      || (assetType === "field" ? fieldId === null : fieldId !== null)
      || citation["source"] !== "dap_catalog"
      || !candidateIds.has(citationKey(assetType as AiAskAssetType, assetId as AiAskAssetId, fieldId as number | null))
    ) {
      throw new Error("Invalid AI ask citation.");
    }
    const reference = parseIndicatorReference(assetType, citation["indicatorReference"]);
    if (reference) {
      const candidate = candidates.find(item => item.assetType === "indicator" && item.assetId === assetId);
      if (!candidate || (candidate.indicatorReference && candidate.indicatorReference !== reference)) {
        throw new Error("Inconsistent indicator reference.");
      }
      // Never route a citation with a session-bound locator by its raw catalog code.
      candidate.indicatorReference = reference;
    }
    return {
      ...(reference && { indicatorReference: reference }),
      assetId: assetId as AiAskAssetId,
      assetType: assetType as AiAskAssetType,
      fieldId: fieldId as number | null,
      source: "dap_catalog",
    };
  });
  const citationIds = citations.map((item) => citationKey(item.assetType, item.assetId, item.fieldId));
  if (new Set(citationIds).size !== citationIds.length) {
    throw new Error("Duplicate AI ask citation.");
  }
  if (resultsTruncated && status !== "partial_answer" && status !== "answered") {
    throw new Error("Truncated AI results must carry a cited answer.");
  }
  if (status === "metadata_count_answered") {
    if (
      !metadataCount || !metadataCount.complete
      || retrievalStatus !== "not_run" || generationStatus !== "not_run"
      || candidates.length || citations.length || resultsTruncated
    ) {
      throw new Error("Metadata count answer must contain exact count evidence only.");
    }
  } else if (status === "ambiguous_scope" || status === "metadata_count_unavailable") {
    if (
      metadataCount || statisticalResult
      || retrievalStatus !== "not_run" || generationStatus !== "not_run"
      || candidates.length || citations.length || resultsTruncated
    ) {
      throw new Error("Unresolved metadata count must not contain count values or citations.");
    }
  } else if (metadataCount) {
    throw new Error("Non-count AI responses must not contain metadata count evidence.");
  }
  if (status === "answered" || status === "partial_answer") {
    if (!answer.trim() || (retrievalStatus !== "available" && retrievalStatus !== "degraded")) {
      throw new Error("Invalid cited AI answer.");
    }
    if (!citations.length || generationStatus !== "completed") {
      throw new Error("Answered AI response must contain verified citations.");
    }
  } else if (!statisticalResult && (citations.length || candidates.length)) {
    throw new Error("Unanswered AI response must not contain answer candidates or citations.");
  }
  if (citations.length || candidates.length) {
    const citationIds = new Set(citations.map((item) => citationKey(item.assetType, item.assetId, item.fieldId)));
    if (
      candidateIds.size !== candidates.length
      || candidateIds.size !== citationIds.size
      || [...candidateIds].some((identity) => !citationIds.has(identity))
    ) {
      throw new Error("AI answer candidates must exactly match its verified citations.");
    }
  }
  if (status === "answered" && !statisticalResult && !candidates.some((item) => item.relevance === "direct")) {
    throw new Error("Answered AI response must contain directly relevant evidence.");
  }
  return {
    status: status as AiAskStatus,
    answer,
    citations,
    candidates,
    metadataCount,
    retrievalStatus: retrievalStatus as AiRetrievalStatus,
    generationStatus: generationStatus as AiGenerationStatus,
    resultsTruncated,
    reasonCode: isText(value["reasonCode"]) ? value["reasonCode"] : null,
    elapsedMs,
    ...(statisticalResult ? { statisticalResult } : {}),
  };
}

export function parseAiAskProgressStep(value: unknown): AiAskProgressStep {
  if (!isRecord(value)) throw new Error("Invalid AI ask progress event.");
  const allowedKeys = new Set(["id", "status", "intent", "elapsedMs", "tableCount", "reportCount", "fieldCount", "errorCode"]);
  if (Object.keys(value).some((key) => !allowedKeys.has(key))) {
    throw new Error("Unexpected data in AI ask progress event.");
  }
  const id = value["id"];
  const status = value["status"];
  const intent = value["intent"];
  const elapsedMs = value["elapsedMs"];
  const tableCount = value["tableCount"];
  const reportCount = value["reportCount"];
  const fieldCount = value["fieldCount"];
  const errorCode = value["errorCode"];
  if (
    typeof id !== "string" || !PROGRESS_STEP_IDS.has(id)
    || typeof status !== "string" || !PROGRESS_STATUSES.has(status)
    || (intent !== undefined && intent !== null && !["metadata_count", "report_count", "ambiguous_count"].includes(String(intent)))
    || (elapsedMs !== undefined && (typeof elapsedMs !== "number" || !Number.isFinite(elapsedMs) || elapsedMs < 0))
    || (tableCount !== undefined && tableCount !== null && (!Number.isInteger(tableCount) || Number(tableCount) < 0))
    || (reportCount !== undefined && reportCount !== null && (!Number.isInteger(reportCount) || Number(reportCount) < 0))
    || (intent === "metadata_count" && reportCount !== undefined && reportCount !== null)
    || (intent === "report_count" && tableCount !== undefined && tableCount !== null)
    || (intent === "ambiguous_count" && ((tableCount !== undefined && tableCount !== null) || (reportCount !== undefined && reportCount !== null)))
    || (fieldCount !== undefined && fieldCount !== null && (!Number.isInteger(fieldCount) || Number(fieldCount) < 0))
    || (errorCode !== undefined && errorCode !== null && (typeof errorCode !== "string" || !PROGRESS_ERRORS.has(errorCode)))
  ) {
    throw new Error("Invalid AI ask progress event.");
  }
  return {
    id: id as AiAskProgressStepId,
    status: status as AiAskProgressStatus,
    ...(intent === undefined ? {} : { intent: intent as AiAskProgressIntent | null }),
    elapsedMs: typeof elapsedMs === "number" ? elapsedMs : 0,
    ...(tableCount === undefined ? {} : { tableCount: tableCount as number | null }),
    ...(reportCount === undefined ? {} : { reportCount: reportCount as number | null }),
    ...(fieldCount === undefined ? {} : { fieldCount: fieldCount as number | null }),
    ...(errorCode === undefined ? {} : { errorCode: errorCode as Exclude<AiAskProgressStep["errorCode"], undefined> }),
  };
}

export async function getAiAskAvailability(signal?: AbortSignal): Promise<AiAskAvailability> {
  if (typeof import.meta.env !== "undefined" && import.meta.env.VITE_API_MODE === "mock") return { enabled: true };
  if (API_MODE !== "remote") return { enabled: false };
  const response = await requestRemote<unknown>("/ai/status", {
    signal, cache: "no-store", headers: { Prefer: "indicator-development-state" },
    timeout: 9_000,
    suppressUnauthorizedEvent: true,
  });
  return parseAiAskAvailability(response);
}

const BUSINESS_REF = /^(report|api|root|code_table)\.(b1\.[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}\.[a-f0-9]{64})$/;

export function businessEvidenceLink(item: Pick<AiAskCandidate, "assetType" | "assetId">): string | null {
  const ref = `${item.assetType}.${item.assetId}`;
  return BUSINESS_REF.test(ref) ? `/?evidence=${encodeURIComponent(ref)}` : null;
}

export async function getBusinessEvidence(ref: string, signal?: AbortSignal): Promise<AiAskCandidate> {
  const match = BUSINESS_REF.exec(ref);
  if (!match || API_MODE !== "remote") throw new Error("Unavailable business reference");
  const [, kind, locator] = match;
  const data = await requestRemote<unknown>(`/ai/business-evidence/${kind}/${locator}`, {
    signal, cache: "no-store", timeout: 5_000, suppressUnauthorizedEvent: true,
  });
  const item = parseCandidate(data);
  if (item.assetType !== kind || item.assetId !== locator || item.retrievalSource !== "external") {
    throw new Error("Unverified business reference");
  }
  return item;
}
