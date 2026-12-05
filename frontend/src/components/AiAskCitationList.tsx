import { useId, useState } from "react";
import { useTranslation } from "react-i18next";
import type { AiAskCandidate } from "../api/aiAsk.ts";
import { Button } from "../ui/index.ts";
import { Icon } from "./ui.tsx";
import { askCandidateTarget } from "./aiAskSources.ts";

interface CitationRowProps {
  item: AiAskCandidate;
  target: ReturnType<typeof askCandidateTarget>;
  onNavigate: (target: ReturnType<typeof askCandidateTarget>) => void;
}

function CitationRow({ item, target, onNavigate }: CitationRowProps) {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const detailsId = useId();
  const isField = item.assetType === "field";
  const name = isField ? item.fieldName || item.name : item.tableName || item.name;
  const title = target.title || name;
  const type = t(`aiAsk.citations.types.${item.assetType}`);
  const viewLabel = t("aiAsk.citations.viewAsset", { type, name });
  return (
    <li className="sp-ai-citation">
      <Button
        variant="tertiary"
        type="button"
        className="sp-ai-candidate"
        aria-label={title === name ? viewLabel : `${viewLabel} · ${title}`}
        onClick={() => onNavigate(target)}
      >
        <span className="sp-ai-candidate-heading">
          <span className="sp-ai-candidate-title">{title}</span>
          <span className="sp-ai-candidate-type">{type}</span>
          <span className={`sp-ai-candidate-relevance ${item.relevance}`}>
            {t(`aiAsk.citations.${item.relevance}`)}
          </span>
        </span>
        <Icon name="arrow" size={14} />
      </Button>
      <Button
        variant="tertiary"
        type="button"
        className="sp-ai-citation-toggle"
        aria-label={t("aiAsk.citations.detailsFor", { title })}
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
        {items.map((item) => {
          const target = askCandidateTarget(item);
          return <CitationRow key={target.id} item={item} target={target} onNavigate={onNavigate} />;
        })}
      </ul>
    </section>
  );
}
