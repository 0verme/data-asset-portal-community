import { useRef, useState } from "react";
import { Columns } from "@phosphor-icons/react";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";
import { Badge, Button } from "../ui/index.ts";
import type { AiAskExecutionEvent } from "../api/aiAskExecution.ts";
import { developmentCounts, type DevelopmentAnswer, type DevelopmentMatch, type IndicatorRegistration } from "../api/indicatorDevelopment.ts";
import { INDICATOR_AGGREGATION_OPTIONS } from "../data/indicators.ts";
import { coverageIssues, developmentOverview } from "./indicatorDevelopmentOverview.ts";
import { catalogDetailPath } from "../utils/catalogId.ts";
import "../styles/indicatorDevelopment.css";

function aggregationLabel(value: string | null, t: TFunction): string {
  const normalized = value?.trim().toUpperCase();
  const aggregation = INDICATOR_AGGREGATION_OPTIONS.find(option => option === normalized);
  return aggregation ? t(`indicatorAggregation.${aggregation}`) : "—";
}

function indicatorHref(citation: IndicatorRegistration["citation"]) {
  return citation.indicatorReference
    ? `/api/ai/indicator-evidence/development/${citation.indicatorReference}`
    : catalogDetailPath("indicator", citation.assetId);
}

function AssetLink({ fact }: { fact: IndicatorRegistration }) {
  return <a href={indicatorHref(fact.citation)} aria-describedby="sp-dev-leave-notice">
    {fact.name} <code>{fact.citation.assetId}</code>
  </a>;
}

function MatchDetails({ match, repeated }: { match: DevelopmentMatch; repeated: ReadonlySet<number> }) {
  const { t } = useTranslation();
  const search = match.search;
  const primary = coverageIssues(match)[0] ?? "complete";
  const roleIssues = coverageIssues(match, "role");
  return <div className="sp-dev-match">
    <div className="sp-dev-status">
      <Badge tone={match.status === "REGISTERED" ? "info" : "neutral"}>{t(`development.match.${match.status}`)}</Badge>
      <span>{t(`development.explain.${match.status}`)}</span>
    </div>
    {match.candidates.map(({ registration: fact, advice }, index) => {
      const card = <div className="sp-dev-candidate" key={index}>
        <strong><AssetLink fact={fact} /></strong>
        <dl className="sp-dev-facts">
          <dt>{t("development.caliber")}</dt><dd>{fact.caliber || "—"}</dd>
          <dt>{t("development.meaning")}</dt><dd>{fact.meaning || "—"}</dd>
          <dt>{t("development.formula")}</dt><dd><code>{fact.caliberFormula || "—"}</code></dd>
          <dt>{t("development.aggregation")}</dt><dd>{aggregationLabel(fact.aggregation, t)}</dd>
        </dl>
        <div className="sp-dev-advice" data-advice={advice.evidence ? advice.kind : "manual"}>
          <strong>{advice.evidence
            ? <>{t("development.adviceTitle")} · {t(`development.advice.${advice.kind}`)}</>
            : t("development.manualReview")}</strong>
          {advice.requirement && <p>{t("development.requirement")} · {advice.requirement}</p>}
          {advice.evidence && <p>{t("development.evidence")} · {advice.evidence.quote}</p>}
        </div>
      </div>;
      if (!repeated.has(index)) return card;
      return <details key={index} className="sp-dev-repeated">
        <summary>
          {fact.name} <code>{fact.citation.assetId}</code> · {t(`development.advice.${advice.kind}`)}
          <span>{t("development.showEvidence")}</span>
        </summary>
        {card}
      </details>;
    })}
    <details className="sp-dev-search">
      <summary>{t("development.coverageTitle")} · {t(`development.coverage.${primary}`)}</summary>
      {search && <p>{t("development.visibleCatalog")} · {t(`development.coverage.${search.directory}`)}
        <br />{t("development.role")} · {roleIssues.length
          ? roleIssues.map(issue => t(`development.coverage.${issue}`)).join(" · ")
          : t("development.coverage.complete")}
      </p>}
    </details>
  </div>;
}

export function IndicatorDevelopmentResult({ answer, events }: { answer: DevelopmentAnswer; events: AiAskExecutionEvent[] }) {
  const { t } = useTranslation();
  const [compare, setCompare] = useState(false);
  const article = useRef<HTMLElement>(null);
  const result = answer.development;
  const comparison = events.filter(e => e.stepId === "generating" && e.event.startsWith("step_")).at(-1);
  const comparisonNotice = answer.reasonCode === "llm_timeout" ? t("development.comparisonTimeout")
    : answer.status === "partial_answer" && comparison?.event === "step_error" ? t("development.comparisonIncomplete") : "";
  const counts = developmentCounts(result);
  const branches = result.branches;
  const overview = developmentOverview(result);
  return <article ref={article} data-compare={compare} className="sp-development" aria-label={t("development.mode")}>
    <header>
      <Badge tone={answer.status === "partial_answer" ? "warning" : "info"}>{t(`development.${answer.status}`)}</Badge>
      <h2>{result.target}</h2><p>{result.query}</p>
      {comparisonNotice && <p role="status">{comparisonNotice}</p>}
      {branches.length > 1 && <details className="sp-dev-comparison">
        <summary>{t("development.compareFormulas")}</summary>
        <dl>
          {overview.branches.map(({ b, i, operands }) => <div key={b.expression}>
            <dt><strong>{t("development.branch", { n: i + 1 })}</strong> · <code>{b.expression}</code></dt>
            {operands.map(({ key, op }) => <dd key={key}>
              <code>{key}</code> = <bdi>{op.label}</bdi>
              {op.requirement !== op.label && <span> · {t("development.requirement")} · <bdi>{op.requirement}</bdi></span>}
            </dd>)}
          </div>)}
        </dl>
      </details>}
    </header>
    <div role="group" aria-label={t("metricStudio.jump")} className="ms-result-nav">
      {(["overview", "targets", "branches", "confirm"] as const).map(key =>
        <Button type="button" variant="tertiary" size="sm" key={key} onClick={() => {
          const target = article.current?.querySelector<HTMLElement>(`[data-section="${key}"]`);
          target?.focus({ preventScroll: true });
          target?.scrollIntoView({ block: "start" });
        }}>{t(`development.${key}`)}</Button>)}
      {branches.length > 1 && <Button type="button" variant="secondary" size="sm" aria-pressed={compare}
        onClick={() => setCompare(!compare)} className="ms-compare">
        <Columns size={16} aria-hidden="true" />{t("metricStudio.compare")}
      </Button>}
    </div>
    <section data-section="overview" tabIndex={-1} className="sp-dev-overview"><h3>{t("development.overview")}</h3>
      <div className="sp-dev-coverage">
        <strong>{overview.incomplete
          ? t("development.reviewCoverage", { total: overview.total, incomplete: overview.incomplete })
          : t("development.coveredRoles", { total: overview.total })}</strong>
        {overview.issues.map(issue => <span key={issue}>{t(`development.coverage.${issue}`)}</span>)}
      </div>
      <dl className="sp-dev-counts">{(["variables", "assets", "missing", "unknown"] as const).map(k =>
        <div key={k}><dt>{t(`development.count.${k}`)}</dt><dd>{counts[k]}</dd></div>)}</dl>
      <p>{t("development.reuseReview", { assets: counts.assets, reviewable: overview.reviewable })}</p>
      <p className="sp-dev-note">{t("development.countDefinition")}</p>
    </section>
    <section data-section="targets" tabIndex={-1}><h3>{t("development.targets")}</h3>
      <p className="sp-dev-note" id="sp-dev-leave-notice">{t("development.leaveNotice")}</p>
      <div className="ms-alternatives">{overview.targets.map(({ b, i, repeated }) => <div key={b.expression}>
        {branches.length > 1 && <h4>{t("development.branch", { n: i + 1 })} · <code>{b.expression}</code></h4>}
        <MatchDetails match={b.target} repeated={repeated} />
      </div>)}</div>
    </section>
    <section data-section="branches" tabIndex={-1}><h3>{t("development.branches")}</h3>
      {overview.conditions.length > 0 && <p>{t("development.conditions")} · {overview.conditions.join(" · ")}</p>}
      <div className="ms-alternatives">{overview.branches.map(({ b, i, operands }) => <section className="sp-dev-branch" key={b.expression}>
        <h4>{t("development.branch", { n: i + 1 })} <code>{b.expression}</code></h4>
        {operands.map(({ key, op, repeated }) => <div className="sp-dev-operand" key={key}>
          <h5><code>{key}</code> {op.label}</h5>
          <p>{t("development.requirement")} · {op.requirement}</p>
          <MatchDetails match={op.match} repeated={repeated} />
          {op.formula_reference.length > 0 && <aside className="sp-dev-references">
            <strong>{t("development.references")}</strong>
            {op.formula_reference.map((ref, n) => <div key={n}>
              <AssetLink fact={ref.parent} />
              <p>{t(`development.part.${ref.part}`)} · <code>{ref.fragment}</code></p>
              <p>{t("development.evidence")} · {ref.evidence.quote}</p>
            </div>)}
          </aside>}
        </div>)}
      </section>)}</div>
    </section>
    <section data-section="confirm" tabIndex={-1}><h3>{t("development.confirm")}</h3>
      {result.pending.map((k, i) => <p key={i}>{t(`development.pending.${k}`)}</p>)}
      {branches.map((b, i) => {
        const zero = b.zeroDenominator;
        if (zero.status === "not_applicable") return null;
        const policy = zero.status === "conflict" && !zero.userRequirement
          ? t("development.zero.registrationConflict") : t(`development.zero.${zero.status}`);
        return <div key={b.expression}>
          <strong>{t("development.branch", { n: i + 1 })} · {t("development.zeroTitle")}</strong>
          <p>{policy}</p>
          {zero.userRequirement && <p>{t("development.requirement")} · {zero.userRequirement}</p>}
          {zero.registeredEvidence && zero.parent && <p>{t("development.evidence")} · <a
            href={indicatorHref(zero.parent)} aria-describedby="sp-dev-leave-notice">{zero.parent.assetId}</a> · {zero.registeredEvidence.quote}</p>}
        </div>;
      })}
      {!result.pending.length && branches.every(b => b.zeroDenominator.status === "not_applicable")
        && <p>{t("development.nonePending")}</p>}
    </section>
  </article>;
}
