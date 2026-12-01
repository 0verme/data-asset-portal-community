import type { SearchResultItem } from "../api/search.ts";
import type { AiAskCandidate, AiAskCitation } from "../api/aiAsk.ts";

function citationIdentity(
  assetType: AiAskCandidate["assetType"],
  assetId: AiAskCandidate["assetId"],
  fieldId: number | null | undefined,
): string {
  return `${assetType}:${typeof assetId}:${assetId}:${fieldId ?? "none"}`;
}

/**
 * The answer source list is a projection of candidates that are both returned
 * from the DAP catalog and explicitly cited by the validated answer response.
 */
export function selectVerifiedCitedCandidates(
  candidates: readonly AiAskCandidate[],
  citations: readonly AiAskCitation[],
): AiAskCandidate[] {
  const cited = new Set(
    citations
      .filter((citation) => citation.source === "dap_catalog")
      .map((citation) => citationIdentity(citation.assetType, citation.assetId, citation.fieldId)),
  );
  return candidates.filter((candidate) =>
    candidate.source === "dap_catalog"
    && cited.has(citationIdentity(candidate.assetType, candidate.assetId, candidate.fieldId)),
  );
}

export function askCandidateTarget(item: AiAskCandidate): SearchResultItem {
  const isField = item.assetType === "field";
  const isTableOrField = item.assetType === "table" || isField;
  const module = item.assetType === "report" ? "report"
    : item.assetType === "indicator" ? "indicator"
      : item.assetType === "api" ? "apiAsset" : "dwm";
  const category = item.assetType === "report" ? "报表"
    : item.assetType === "indicator" ? "指标"
      : item.assetType === "api" ? "API"
        : isField ? "字段" : "数据表";
  return {
    id: citationIdentity(item.assetType, item.assetId, item.fieldId),
    title: isTableOrField
      ? isField ? item.fieldDisplayName || item.fieldName || "" : item.tableDisplayName || item.tableName || ""
      : item.displayName,
    subtitle: isTableOrField
      ? isField ? item.fieldDescription || "" : item.tableDescription || ""
      : item.description,
    meta: [isTableOrField ? item.tableName : item.name, item.domain, item.layer].filter(Boolean).join(" / "),
    module,
    ref: isTableOrField ? item.tableName : item.assetId,
    type: isTableOrField ? "asset" : item.assetType,
    category,
    ...(isTableOrField && typeof item.assetId === "number" ? { assetId: item.assetId } : {}),
    ...(isField && item.fieldId != null ? { fieldId: item.fieldId } : {}),
    matchedFields: [{ label: "匹配依据", value: item.matchReason }],
  };
}
