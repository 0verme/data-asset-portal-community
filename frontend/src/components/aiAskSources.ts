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

function sourceTitle(item: AiAskCandidate): string {
  if (item.assetType === "field") return item.fieldDisplayName || item.fieldName || "";
  if (item.assetType === "table") return item.tableDisplayName || item.tableName || "";
  return item.displayName;
}

export function askCandidateTarget(item: AiAskCandidate): SearchResultItem {
  const isField = item.assetType === "field";
  const isTableOrField = item.assetType === "table" || isField;
  const module = item.assetType === "report" ? "report"
    : item.assetType === "indicator" ? "indicator"
      : item.assetType === "api" ? "apiAsset"
        : item.assetType === "root" ? "root"
          : item.assetType === "code_table" ? "codeTable" : "dwm";
  const category = item.assetType === "report" ? "报表"
    : item.assetType === "indicator" ? "指标"
      : item.assetType === "api" ? "API"
        : item.assetType === "root" ? "词根"
          : item.assetType === "code_table" ? "码值表"
            : isField ? "字段" : "数据表";
  return {
    id: citationIdentity(item.assetType, item.assetId, item.fieldId),
    title: sourceTitle(item),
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

/** Disambiguate only the citations shown together. Never change the navigation target. */
export function askCitationLabels(items: readonly AiAskCandidate[]) {
  const rows = items.map((item) => {
    const name = (item.assetType === "field" ? item.fieldName : item.tableName) || item.name;
    const title = sourceTitle(item).trim() || name;
    const code = item.assetType === "field" ? `${item.tableName}.${name}`
      : item.assetType === "table" ? name : String(item.assetId);
    return { item, name, title, code };
  });

  return rows.map(({ item, name, title, code }) => {
    const peers = rows.filter(row => row.item !== item && row.title === title);
    const sameType = peers.filter(row => row.item.assetType === item.assetType);
    let qualifier = sameType.length ? code : "";
    if (sameType.some(row => row.code === code)) {
      const id = item.fieldId == null ? item.assetId : `${item.assetId}/${item.fieldId}`;
      qualifier = `${code} · #${id}`;
    }
    return { item, name, title, repeatedTitle: peers.length > 0, qualifier };
  });
}
