import { useId, useState } from "react";
import { useTranslation } from "react-i18next";
import { businessEvidenceLink, type AiAskCandidate } from "../api/aiAsk.ts";
import type { SearchResultItem } from "../api/search.ts";
import { Button } from "../ui/index.ts";
import { Icon } from "./ui.tsx";
import { askCandidateTarget, askCitationLabels } from "./aiAskSources.ts";

interface CitationRowProps {
  row: ReturnType<typeof askCitationLabels>[number];
  target: SearchResultItem;
  onNavigate: (target: SearchResultItem) => void;
}

function CitationRow({ row, target, onNavigate }: CitationRowProps) {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const detailsId = useId();
  const relevanceId = useId();
  const { item, title, name, repeatedTitle, qualifier } = row;
  const isField = item.assetType === "field";
  const fieldStart = isField && item.tableName ? item.tableName.length + 1 : 0;
  const type = t(`aiAsk.citations.types.${item.assetType}`);
  const viewName = qualifier || name;
  const viewLabel = t("aiAsk.citations.viewAsset", { type, name: viewName });
  const detailsTitle = repeatedTitle ? [title, type, qualifier].filter(Boolean).join(" · ") : title;
  return (
    <li className="sp-ai-citation">
      <Button
        variant="tertiary"
        type="button"
        className="sp-ai-candidate"
        aria-label={title === viewName ? viewLabel : `${viewLabel} · ${title}`}
        aria-describedby={relevanceId}
        onClick={() => {
          const link = item.indicatorReference
            ? `/api/ai/indicator-evidence/ask/${item.indicatorReference}`
            : businessEvidenceLink(item);
          if (link) window.location.assign(link);
          else onNavigate(target);
        }}
      >
        <span className="sp-ai-candidate-heading">
          <span className="sp-ai-candidate-title">{title}</span>
          <span className="sp-ai-candidate-type">{type}</span>
          <span id={relevanceId} className={`sp-ai-candidate-relevance ${item.relevance}`}>
            {t(`aiAsk.citations.${item.relevance}`)}
          </span>
          {qualifier && (
            <code className="sp-ai-candidate-qualifier">
              {qualifier.slice(0, fieldStart)}<wbr />{qualifier.slice(fieldStart)}
            </code>
          )}
        </span>
        <Icon name="arrow" size={14} />
      </Button>
      <Button
        variant="tertiary"
        type="button"
        className="sp-ai-citation-toggle"
        aria-label={t("aiAsk.citations.detailsFor", { title: detailsTitle })}
        aria-describedby={relevanceId}
        aria-expanded={expanded}
        aria-controls={detailsId}
        onClick={() => setExpanded((open) => !open)}
      >
        <span>{t("aiAsk.citations.details")}</span>
        <span aria-hidden="true">{expanded ? "⌃" : "⌄"}</span>
      </Button>
      <div className="sp-ai-citation-details" id={detailsId} hidden={!expanded}>
        <code className="sp-ai-candidate-name">{name}</code>
        {isField && <p>{t("aiAsk.citations.parentTable", { title: item.tableDisplayName || item.tableName, name: item.tableName })}</p>}
        {target.subtitle && <p>{t("aiAsk.citations.description", { description: target.subtitle })}</p>}
        <p>{t("aiAsk.citations.scope", { scope: [item.domain, item.layer].filter(Boolean).join(" / ") || t("aiAsk.citations.noScope") })}</p>
        <p>{t("aiAsk.citations.evidence", { reason: item.matchReason })}</p>
      </div>
    </li>
  );
}

export function AiAskCitationList({ items, onNavigate }: {
  items: readonly AiAskCandidate[];
  onNavigate: CitationRowProps["onNavigate"];
}) {
  const { t } = useTranslation();
  const headingId = useId();
  return (
    <section className="sp-ai-candidates" aria-labelledby={headingId}>
      <div className="sp-ai-citations-head">
        <h3 id={headingId}>{t("aiAsk.citations.title")}</h3>
        <span>{t("aiAsk.citations.count", { count: items.length })}</span>
      </div>
      <ul className="sp-ai-list" role="list">
        {askCitationLabels(items).map((row) => {
          const { item } = row;
          const target = askCandidateTarget(item);
          return <CitationRow key={target.id} row={row} target={target} onNavigate={onNavigate} />;
        })}
      </ul>
    </section>
  );
}
