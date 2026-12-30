// Copyright 2025 Jearhe
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

import { flushSync } from "react-dom";
import { VITE_API_MODE } from "../config/apiMode.ts";
import { Trans, useTranslation } from "react-i18next";
import type { TFunction } from "i18next";
import { positiveCatalogId, type CatalogId } from "../utils/catalogId.ts";
import type { ApiHttpError } from "../api/http.ts";
import { searchTypeLabel, keywordMatchLabel, keywordDataSourceFailure, type KeywordSearchFailure } from "./keywordSearchCopy.ts";
import { Fragment, type KeyboardEvent as ReactKeyboardEvent, type ReactNode, useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Icon } from "./ui.tsx";
import { useAuth } from "./AuthControls.tsx";
import { Button, EmptyState, ErrorState, IconButton, Input, LoadingState, SkeletonLine, Surface } from "../ui/index.ts";
import { ActionErrorBanner } from "./common/ActionErrorBanner.tsx";
import { getPortalStats, type PortalStatItem } from "../api/portal.ts";
import { getPortalRecommendations } from "../api/hotKeywords.ts";
import {
  askTextLength,
  getAiAskAvailability,
  type AiAskAvailability,
  type AiAskResponse,
  type AiAskStatisticalResult,
} from "../api/aiAsk.ts";
import {
  AiAskExecutionContractError,
  askAiWithExecution,
  type AiAskExecutionEvent,
  type AiAskExecutionStatus,
  type AskTarget,
} from "../api/aiAskExecution.ts";
import { executionWasInterrupted } from "../api/aiAskExecutionSummary.ts";
import type { DevelopmentAnswer } from "../api/indicatorDevelopment.ts";
import { IndicatorDevelopmentResult } from "./IndicatorDevelopmentResult.tsx";
import { AiAskAnswer } from "./AiAskAnswer.tsx";
import { AiAskCitationList } from "./AiAskCitationList.tsx";
import { AiAskExecutionPanel } from "./AiAskExecutionPanel.tsx";
import { useAppearance } from "../appearance/AppearanceProvider.tsx";
import type { ModuleId } from "../routing/types.ts";
import { MetricGoalGuide, MetricStages, MetricStudioHeader } from "./portal/MetricStudio.tsx";
import { SessionDashboard } from "./app/SessionLibrary.tsx";
import { PortalShortcuts, PortalStatIcon, PortalWaves } from "./portal/PortalLanding.tsx";
import { PortalResultGroups, ResultSymbol } from "./portal/PortalResultGroups.tsx";
import "./portal/portal.css";
import { DataOrb } from "./portal/orb/DataOrb.tsx";
import { resolveDataOrbStatus } from "./portal/resolveDataOrbStatus.ts";
import { clearCompletedAsk, hasBusinessAnswer, hasCompletedAskFor, readCompletedAsk, saveCompletedAsk } from "./portal/aiAskHistory.ts";
import { selectVerifiedCitedCandidates } from "./aiAskSources.ts";
import { portalRecommendationLabel, portalStatLabel } from "./portal/portalCopy.ts";
import { askErrorText, askUnavailableText, countFailureCopy, describeAskError, type AskDisplayError } from "./portal/aiAskCopy.ts";
import {
  getRagRecommendations,
  unifiedSearch,
  type RagRecommendation,
  type RagRecommendationsResponse,
  type SearchResult,
  type SearchResultGroup,
  type SearchResultItem,
} from "../api/search.ts";
import {
  DEFAULT_PORTAL_SCOPE,
  PORTAL_SCOPE_CONFIGS,
  filterPortalExamples,
  filterPortalHotKeywordsByModules,
  filterPortalScopesByModules,
  isMonospaceHotKeyword,
  readPortalSearchParams,
  type PortalHotKeyword,
  type RecommendationGroupSettings,
  type RecommendationType,
} from "../config/portalSearch.ts";

type SearchNavigationTarget = SearchResultItem | SearchResultGroup;
type PortalResultTab = "search" | "ai";
const STUDIO_HASH = "#indicator-development";

function isStudioLocation() {
  return typeof window !== "undefined" && window.location.hash === STUDIO_HASH
    && !new URLSearchParams(window.location.search).has("q");
}

export interface SearchPortalPageProps {
  onNavigate?:
    | ((target: SearchNavigationTarget, term: string, keywordMode?: "expanded") => void)
    | undefined;
  onOpenModule?: (module: ModuleId) => void;
  onViewChange?: (view: "home" | "search" | "development") => void;
  onDevelopmentAvailabilityChange?: (visible: boolean) => void;
  availableModules?: readonly string[] | undefined;
  publicAccessReady?: boolean | undefined;
  resetRequest?: number | undefined;
  askHistoryOwner: string;
  heroTitle: string;
  heroSubtitle: string;
  searchPlaceholder: string;
}

function isPortalPathname(pathname: string): boolean {
  return pathname === "/" || pathname === "/portal";
}

function readInitialPortalLocationSearch(): string {
  if (typeof window === "undefined" || !isPortalPathname(window.location.pathname)) {
    return "";
  }
  return window.location.search || "";
}

// Pass user text as a React prop, not as input to Trans's markup parser.
function SearchQueryText({ query }: { query: string }) {
  return <>{query}</>;
}

const MAX_MATCHED_FIELD_LABELS = 2;

function formatMatchedField(item: SearchResultItem, t: TFunction<"common">): string {
  const parts = (item.matchedFields || [])
    .filter((match) => match?.label && match?.value)
    .slice(0, MAX_MATCHED_FIELD_LABELS)
    .map((match) => `${keywordMatchLabel(match.label, t)} ${match.value}`);
  return parts.length ? t("portalSearch.results.match", { evidence: parts.join(" / ") }) : "";
}

function recommendationKey(item: RagRecommendation): string {
  return item.assetType === "field" && item.fieldId
    ? `field:${item.assetId}:${item.fieldId}`
    : `table:${item.assetId}`;
}

function recommendationTarget(item: RagRecommendation): SearchResultItem {
  const tableName = item.relatedTable?.name || item.name;
  return {
    id: recommendationKey(item),
    title: item.displayName || item.name,
    subtitle: item.description,
    meta: [item.relatedTable?.name, item.domain, item.layer].filter(Boolean).join(" / "),
    module: "dwm",
    ref: tableName,
    type: "asset",
    category: "资产",
    assetId: item.assetId,
    matchedFields: item.evidence.map((value) => ({ label: "匹配依据", value })),
  };
}

interface RagRecommendationsSectionProps {
  browseOnly: boolean;
  loading: boolean;
  failed: boolean;
  response: RagRecommendationsResponse | null;
  searchedAssetIds: ReadonlySet<CatalogId>;
  term: string;
  onNavigate: ((target: SearchNavigationTarget, term: string) => void) | undefined;
}

function RagRecommendationsSection({
  browseOnly,
  loading,
  failed,
  response,
  searchedAssetIds,
  term,
  onNavigate,
}: RagRecommendationsSectionProps) {
  const { t } = useTranslation();
  if (response?.status === "disabled") return null;

  if (
    failed ||
    response?.status === "unavailable" ||
    (response?.status === "degraded" && response.recommendations.length === 0)
  ) {
    return (
      <div className="sp-rag-unavailable" role="status">
        {t(browseOnly ? "portalSearch.related.browseUnavailable" : "portalSearch.related.unavailable")}
      </div>
    );
  }

  if (loading && !response) {
    return (
      <div className="sp-rag-loading" role="status" aria-label={t(browseOnly ? "portalSearch.related.browseLoading" : "portalSearch.related.loading")}>
        <span className="sp-rag-skeleton sp-rag-skeleton-title" />
        <span className="sp-rag-skeleton" />
        <span className="sp-rag-skeleton" />
      </div>
    );
  }

  if (!response) return null;
  const seen = new Set<string>();
  const recommendations = response.recommendations.filter((item) => {
    const key = recommendationKey(item);
    if (seen.has(key) || searchedAssetIds.has(item.assetId)) return false;
    seen.add(key);
    return true;
  });
  if (!recommendations.length) return null;
  // Catalog verification alone cannot establish a match for a zero-result query.
  const heading = browseOnly ? t("portalSearch.related.browse") : t("portalSearch.related.title");

  return (
    <section className="sp-rag-group" aria-label={heading}>
      <div className="sp-group-head">
        <span className="sp-group-title">{heading}</span>
        <span className="sp-group-count">{t("portalSearch.related.count", { count: recommendations.length })}</span>
      </div>
      {response.status === "degraded" ? (
        <div className="sp-rag-unavailable" role="status">
          {t("portalSearch.related.degraded")}
        </div>
      ) : null}
      <div className="sp-rag-list">
        {recommendations.map((item) => {
          const target = recommendationTarget(item);
          return (
            <Button
              key={recommendationKey(item)}
              variant="tertiary"
              type="button"
              className="sp-rag-hit"
              onClick={() => onNavigate?.(target, term)}
            >
              <span className="sp-rag-hit-main">
                <span className="sp-rag-hit-heading">
                  <span className="sp-rag-hit-title">{item.displayName || item.name}</span>
                  <span className="sp-rag-hit-type">{t(item.assetType === "field" ? "aiAsk.citations.types.field" : "aiAsk.citations.types.table")}</span>
                </span>
                {item.displayName && item.displayName !== item.name ? (
                  <span className="sp-rag-hit-name">{item.name}</span>
                ) : null}
                {item.description ? <span className="sp-rag-hit-desc">{item.description}</span> : null}
                {item.relatedTable ? (
                  <span className="sp-rag-hit-table">{t("portalSearch.related.parent", { name: item.relatedTable.displayName || item.relatedTable.name })}</span>
                ) : null}
                {browseOnly ? (
                  item.evidence.includes("已通过当前共享目录校验")
                    ? <span className="sp-rag-hit-evidence">{t("portalSearch.related.catalogVerified")}</span> : null
                ) : item.evidence.length ? (
                  <span className="sp-rag-hit-evidence">{t("portalSearch.related.evidence", {
                    evidence: item.evidence.map(value => value === "已通过当前共享目录校验"
                      ? t("portalSearch.related.catalogVerified") : value).join(t("askExecution.detail.separator")),
                  })}</span>
                ) : null}
              </span>
              <span className="sp-hit-go" aria-hidden="true">
                <Icon name="arrow" size={14} />
              </span>
            </Button>
          );
        })}
      </div>
    </section>
  );
}

function safeCatalogLink(value: string | null | undefined): string | null {
  return value && value.startsWith("/") && !value.startsWith("//") && !value.includes("\\")
    ? value
    : null;
}

function AiAskStatisticalCard({ result }: { result: AiAskStatisticalResult }) {
  const { t } = useTranslation(["common", "warehouse"]);
  const link = safeCatalogLink(result.sourceLink);
  const isReportCount = result.metric === "report_count";
  const assetType = t(isReportCount ? "aiAsk.statistic.reportAsset" : "aiAsk.citations.types.table");
  const sourceLabel = t(isReportCount ? "aiAsk.statistic.reportCatalog" : "aiAsk.statistic.tableCatalog");
  const filterSummary = result.filters.map(({ dimension, displayName, value }) => {
    const label = dimension === "domain" ? t("warehouse:filterDomains")
      : dimension === "layer" ? t("warehouse:filterLayers")
      : displayName || dimension;
    return `${label}=${value}`;
  }).join(t("aiAsk.statistic.filterSeparator"));
  return (
    <section className="sp-ai-statistic" aria-label={t("aiAsk.statistic.title")}>
      <div className="sp-ai-statistic-head">
        <strong>{t(isReportCount ? "aiAsk.statistic.reports" : "aiAsk.statistic.tables", { count: result.value })}</strong>
        <span>{t(result.complete ? "aiAsk.statistic.complete" : "aiAsk.statistic.partial")}</span>
      </div>
      <p>{t("aiAsk.statistic.assetType", { assetType })}</p>
      <p>{t("aiAsk.statistic.dataSource", { source: sourceLabel })}</p>
      <p>{t("aiAsk.statistic.scope", { scope: filterSummary || t("aiAsk.statistic.fullCatalog") })}</p>
      {link && (
        <a className="sp-ai-statistic-link" href={link}>
          {t(isReportCount ? "aiAsk.statistic.viewReports" : "aiAsk.statistic.viewAssets")}
        </a>
      )}
    </section>
  );
}

interface AiAskSectionProps {
  query: string;
  inputValue: string;
  stateLabel: string;
  loading: boolean;
  error: AskDisplayError | "";
  response: AiAskResponse | null;
  developmentAnswer: DevelopmentAnswer | null;
  developmentRun: boolean;
  executionEvents: AiAskExecutionEvent[];
  executionStatus: AiAskExecutionStatus | null;
  protocolError: boolean;
  executionRunId: number;
  onRetry: () => void;
  onChoose: (choice: AskTarget) => void;
  onCancel: () => void;
  onNavigate: ((target: SearchNavigationTarget, term: string) => void) | undefined;
}

function AiAskSection({
  query,
  inputValue,
  stateLabel,
  loading,
  error,
  response, developmentAnswer, developmentRun,
  executionEvents,
  executionStatus,
  protocolError,
  executionRunId,
  onRetry,
  onChoose,
  onCancel,
  onNavigate,
}: AiAskSectionProps) {
  const { t } = useTranslation();
  if (!query) return null;
  const evidenceState = executionEvents.find(event =>
    (event.stepId === "business-evidence" || event.stepId === "indicator-evidence")
    && (event.event === "step_complete" || event.event === "step_error"))?.data?.["status"];
  const verificationLimited = executionEvents.some(event => event.stepId === "verification"
    && event.event === "step_complete" && event.data?.["truncated"] === true);
  const empty = evidenceState === "empty" || (evidenceState === undefined && executionEvents.some(event =>
    event.stepId === "merge" && event.event === "step_complete" && event.data?.["resultCount"] === 0));
  const noMatches = empty && response?.status === "insufficient_evidence"
    && response.retrievalStatus === "available" && response.generationStatus === "not_run";
  const responseFailure = !response?.metadataCount
    && (response?.status === "retrieval_unavailable" || response?.status === "generation_unavailable")
    ? askUnavailableText(response.status, response.reasonCode, t, evidenceState)
    : !response?.metadataCount && (response?.status === "ambiguous_scope" || response?.status === "metadata_count_unavailable")
      ? countFailureCopy(response, t)
      : "";
  let developmentFailure = "";
  if (developmentRun && response?.status === "generation_unavailable") {
    if (response.reasonCode === "llm_timeout") developmentFailure = t("development.timeout");
    else if (response.reasonCode === "llm_unavailable") developmentFailure = t("development.unavailable");
    else if (response.reasonCode === "invalid_model_output" && response.retrievalStatus === "not_run"
      && executionEvents.some(e => e.event === "step_start" && e.stepId === "planning"
        && e.data?.["intent"] === "indicator_development")) {
      developmentFailure = t("development.invalidPlan");
    }
  }
  const errorText = error ? askErrorText(error, t) : "";
  const failureMessage = errorText || developmentFailure || responseFailure;
  const showAskResponse = !loading && !failureMessage && response !== null;
  const mayClarify = showAskResponse && !developmentRun && executionStatus === "completed"
    && response.status === "insufficient_evidence" && response.generationStatus === "not_run";
  const choices = mayClarify ? executionEvents.find(event => event.data?.choices)?.data?.choices : undefined;
  const chooseType = mayClarify && !choices && /^[A-Za-z_][A-Za-z0-9_$-]{0,127}$/.test(query)
    && executionEvents.some(event => event.stepId.startsWith("search-") && event.data?.["dapMode"] === "external")
    && !executionEvents.some(event => event.stepId === "indicator-evidence");
  const sourceCandidates = response
    ? selectVerifiedCitedCandidates(response.candidates, response.citations)
    : [];
  const title = developmentRun ? t("development.mode") : t("aiAsk.title");
  const answerLabel = response?.status === "partial_answer" ? t("aiAsk.partialAnswer") : t("aiAsk.answerLabel");
  let answerNote = noMatches ? t("aiAsk.notes.empty") : "";
  if (response?.status === "partial_answer" && sourceCandidates.length > 0) {
    if (response.resultsTruncated) answerNote = t("aiAsk.notes.partialTruncated");
    else if (sourceCandidates.some(item => item.relevance === "direct")) answerNote = t("aiAsk.notes.partialDirect");
    else answerNote = t("aiAsk.notes.partialRelated");
  }
  const retrievalNote = verificationLimited ? t("aiAsk.notes.verificationLimited")
    : response?.status === "answered" && response.resultsTruncated ? t("aiAsk.notes.truncated")
      : response?.retrievalStatus === "degraded" ? t("aiAsk.notes.degraded") : "";
  return (
    <Surface render={<section />} className="sp-ai-group" aria-label={t("aiAsk.region")}>
      <header className="sp-ai-answer-head">
        <h2>{title}</h2>
        {!developmentRun && VITE_API_MODE === "mock" && (
          <span className="sp-ai-mode">{t("aiAsk.mock")}</span>
        )}
        <span className="sp-ai-answer-status" aria-live="polite" aria-atomic="true">{stateLabel}</span>
      </header>
      {(!developmentRun || showAskResponse) && inputValue.trim() !== query && <p className="sp-ai-question">{t("aiAsk.question", { query })}</p>}
      <div className="sp-ai-answer-content">
        {!loading && failureMessage ? (
          <div className="sp-ai-state sp-ai-error" role={executionStatus === "cancelled" ? "status" : "alert"}>
            <span title={error && "contract" in error ? error.contract : undefined}>
              {error && !protocolError && executionStatus !== "cancelled" ? t("aiAsk.errors.request", { error: errorText }) : failureMessage}
            </span>
            {executionStatus !== "cancelled" && inputValue === query && (
              <Button variant="tertiary" type="button" className="sp-ai-retry" onClick={onRetry}>
                {t("aiAsk.retry")}
              </Button>
            )}
          </div>
        ) : null}
        {!loading && !failureMessage && developmentAnswer && (
          <IndicatorDevelopmentResult answer={developmentAnswer} events={executionEvents} />
        )}
        {showAskResponse && (
          <>
            {response.statisticalResult && <AiAskStatisticalCard result={response.statisticalResult} />}
            {(!choices || inputValue.trim() !== query) && !response.metadataCount && response.answer.trim() && (
              <AiAskAnswer answer={response.answer} label={answerLabel} />
            )}
            {(choices || chooseType) && inputValue.trim() === query && (
              <div className="sp-ai-choices" role="group" aria-label={t("aiAsk.clarify.title")}>
                <p>{t(choices ? "aiAsk.clarify.asset" : "aiAsk.clarify.type")}</p>
                {choices?.map(({ kind, locator, name, code }) => (
                  <Button key={locator} variant="secondary" type="button" onClick={() => onChoose({ kind, locator })}>
                    <span>{name} <code>{code}</code></span>
                  </Button>
                ))}
                {chooseType && (["indicator", "report", "api"] as const).map(kind => (
                  <Button key={kind} variant="secondary" type="button" onClick={() => onChoose({ kind })}>
                    {t(`aiAsk.citations.types.${kind}`)}
                  </Button>
                ))}
              </div>
            )}
            {(answerNote || retrievalNote) && (
              <p className="sp-ai-answer-note">{[answerNote, retrievalNote].filter(Boolean).join(" ")}</p>
            )}
            {sourceCandidates.length > 0 && (
              <AiAskCitationList items={sourceCandidates} onNavigate={(target) => onNavigate?.(target, "")} />
            )}
          </>
        )}
      </div>
      <AiAskExecutionPanel
        key={executionRunId}
        developmentRun={developmentRun}
        events={executionEvents}
        status={executionStatus}
        loading={loading}
        response={response}
        protocolError={protocolError}
        query={query}
        onCancel={onCancel}
      />
    </Surface>
  );
}

function RecommendationGroup({ label, icon, children }: {
  label: string;
  icon: "book" | "layers" | "up";
  children: React.ReactNode;
}) {
  return <div className="sp-recommendation-group" role="group" aria-label={label}>
    <span className="sp-recommendation-label"><Icon name={icon} size={14} />{label}</span>
    <div className="sp-recommendation-items">{children}</div>
  </div>;
}

export function SearchPortalPage({
  onNavigate,
  onOpenModule,
  onViewChange,
  onDevelopmentAvailabilityChange,
  availableModules = [],
  publicAccessReady = true,
  resetRequest,
  askHistoryOwner,
  heroTitle,
  heroSubtitle,
  searchPlaceholder,
}: SearchPortalPageProps) {
  const { t } = useTranslation("common");
  const { theme, effectiveEffects } = useAppearance();
  const scopeOptions = useMemo(
    () => filterPortalScopesByModules(availableModules),
    [availableModules],
  );
  const validScopeKeys = useMemo(
    () => new Set<string>(scopeOptions.map((item) => item.key)),
    [scopeOptions],
  );
  const initialSearchLocationRef = useRef(readInitialPortalLocationSearch());
  const initialScopeKeys = useMemo(() => new Set(PORTAL_SCOPE_CONFIGS.map((item) => item.key)), []);
  const initialSearchRef = useRef(readPortalSearchParams(initialScopeKeys, initialSearchLocationRef.current));
  const initialSearchBootstrapPendingRef = useRef(true);
  const [query, setQuery] = useState(initialSearchRef.current.query);
  const [inputFocused, setInputFocused] = useState(false);
  const [inputTyping, setInputTyping] = useState(false);
  const [pulseKey, setPulseKey] = useState(0);
  const [scope, setScope] = useState(initialSearchRef.current.scope);
  const [hotKeywords, setHotKeywords] = useState<PortalHotKeyword[]>([]);
  const [recommendationGroups, setRecommendationGroups] = useState<RecommendationGroupSettings[]>([]);
  const hotKeywordsRequest = useRef(0);
  const [stats, setStats] = useState<PortalStatItem[]>([]);
  const [statsLoading, setStatsLoading] = useState(true);
  const [statsRetry, setStatsRetry] = useState(0);
  const [statsError, setStatsError] = useState<string | null>(null);
  const [result, setResult] = useState<SearchResult | null>(null);
  const [recommendations, setRecommendations] = useState<RagRecommendationsResponse | null>(null);
  const [recommendationsLoading, setRecommendationsLoading] = useState(false);
  const [recommendationsError, setRecommendationsError] = useState(false);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState<{ kind: KeywordSearchFailure; detail: string; status?: number | undefined } | "">("");
  const [searchedTerm, setSearchedTerm] = useState("");
  const [activeResultTab, setActiveResultTab] = useState<PortalResultTab>("search");
  const [resultScrollRequest, setResultScrollRequest] = useState(0);
  const [aiAvailable, setAiEnabled] = useState<boolean | null>(null);
  const [availabilityFailed, setAvailabilityFailed] = useState(false);
  const [availabilityRetry, setAvailabilityRetry] = useState(0);
  const [developmentAllowed, setDevelopmentAllowed] = useState(false);
  const [developmentMode, setDevelopmentMode] = useState(false);
  const [studioLink, setStudioLink] = useState(isStudioLocation);
  const [groupStatus, setGroupStatus] = useState<"loading" | "ready" | "failed">("loading");
  const [groupRetry, setGroupRetry] = useState(0);
  const [draftVersion, setDraftVersion] = useState(0);
  const [developmentDenied, setDevelopmentDenied] = useState(false);
  const developmentRun = useRef(false);
  const [developmentScope, setDevelopmentScope] = useState<AiAskAvailability["indicatorDevelopmentScope"]>();
  const submittedQuestion = useRef("");
  const submittedTarget = useRef<AskTarget | undefined>(undefined);
  const [developmentAnswer, setDevelopmentAnswer] = useState<DevelopmentAnswer | null>(null);
  const aiEnabled = publicAccessReady && aiAvailable === true;
  const groupVisible = recommendationGroups.some(group => group.visible && group.itemType === "indicator_development");
  const canDevelop = aiEnabled && developmentAllowed && groupStatus === "ready" && groupVisible;
  // A disabled example group must also stay out of placeholders and empty-input hints.
  const showAskExamples = recommendationGroups.some(group => group.visible && group.itemType === "ai_example");
  const [aiQuery, setAiQuery] = useState("");
  const [aiResponse, setAiResponse] = useState<AiAskResponse | null>(null);
  const [aiLoading, setAiLoading] = useState(false);
  const [aiError, setAiError] = useState<AskDisplayError | "">("");
  const [aiProtocolError, setAiProtocolError] = useState(false);
  const [aiExecutionEvents, setAiExecutionEvents] = useState<AiAskExecutionEvent[]>([]);
  const [aiExecutionStatus, setAiExecutionStatus] = useState<AiAskExecutionStatus | null>(null);
  const [aiExecutionRunId, setAiExecutionRunId] = useState(0);
  const [emptyAskPromptVisible, setEmptyAskPromptVisible] = useState(false);
  const [typewriterText, setTypewriterText] = useState("");
  const hotTags = useMemo(
    () => filterPortalHotKeywordsByModules(hotKeywords, availableModules),
    [hotKeywords, availableModules],
  );
  const developmentExamples = useMemo(
    () => filterPortalExamples(hotKeywords, "indicator_development"),
    [hotKeywords],
  );
  const askExamples = useMemo(() => {
    if (!showAskExamples) return [];
    return filterPortalExamples(hotKeywords, "ai_example").map((item) => ({
      key: String(item.id), question: item.keyword,
      label: portalRecommendationLabel(item.category, item.keyword, t),
    }));
  }, [hotKeywords, showAskExamples, t]);
  const primaryAskExample = askExamples[0]?.label ?? "";
  const staticSearchPlaceholder = useMemo(
    () => String(searchPlaceholder || "").trim(),
    [searchPlaceholder],
  );

  useEffect(() => {
    if (!aiEnabled || developmentMode || query.trim() || askExamples.length === 0) {
      setTypewriterText("");
      return;
    }
    const candidates = [
      staticSearchPlaceholder,
      ...askExamples.map((item) => t("portalSearch.placeholderAskPrefix", { example: item.label })),
    ].filter(Boolean);
    if (candidates.length <= 1) {
      setTypewriterText("");
      return;
    }
    let candidateIndex = 0;
    let charIndex = candidates[0]?.length ?? 0;
    let phase: "hold" | "typing" = "hold";
    let timerId: number | undefined;

    const step = () => {
      const target = candidates[candidateIndex] ?? staticSearchPlaceholder;
      if (effectiveEffects === "off") {
        candidateIndex = (candidateIndex + 1) % candidates.length;
        setTypewriterText(candidates[candidateIndex] ?? staticSearchPlaceholder);
        timerId = window.setTimeout(step, 2800);
        return;
      }
      if (phase === "hold") {
        candidateIndex = (candidateIndex + 1) % candidates.length;
        charIndex = 1;
        phase = "typing";
        const nextTarget = candidates[candidateIndex] ?? staticSearchPlaceholder;
        setTypewriterText(nextTarget.slice(0, charIndex));
        timerId = window.setTimeout(step, 42);
        return;
      }
      if (charIndex < target.length) {
        charIndex = Math.min(target.length, charIndex + 2);
        setTypewriterText(target.slice(0, charIndex));
        timerId = window.setTimeout(step, 38);
        return;
      }
      phase = "hold";
      timerId = window.setTimeout(step, 2800);
    };

    setTypewriterText(candidates[0] ?? staticSearchPlaceholder);
    timerId = window.setTimeout(step, 2400);
    return () => {
      window.clearTimeout(timerId);
    };
  }, [aiEnabled, developmentMode, askExamples, effectiveEffects, query, staticSearchPlaceholder, t]);

  const inputRef = useRef<HTMLInputElement | null>(null);
  const compositionStartValue = useRef<string | null>(null);
  const typingTimer = useRef<number | undefined>(undefined);
  const resultContainerRef = useRef<HTMLDivElement | null>(null);
  const requestSeq = useRef(0);
  const aiRequestSeq = useRef(0);
  const aiAbortController = useRef<AbortController | null>(null);

  useEffect(() => () => {
    window.clearTimeout(typingTimer.current);
    aiRequestSeq.current += 1;
    aiAbortController.current?.abort();
    aiAbortController.current = null;
  }, []);

  useEffect(() => {
    if (!resultScrollRequest) return;
    const frame = window.requestAnimationFrame(() => {
      const results = resultContainerRef.current;
      const scrollContainer = results?.closest<HTMLElement>(".main");
      if (results && scrollContainer) {
        // Keep the editable query and scope in view on desktop. On a short
        // viewport prefer the first match over several rows of recommendations.
        const panel = results.querySelector(".sp-search-panel:not([hidden])");
        const editor = inputRef.current?.closest(".sp-search-wrap");
        const keepEditor = panel && editor && (panel.querySelector(".sp-empty")
          || results.getBoundingClientRect().top - editor.getBoundingClientRect().top < scrollContainer.clientHeight * .4);
        const anchor = keepEditor ? editor : results;
        const top = anchor.getBoundingClientRect().top - scrollContainer.getBoundingClientRect().top + scrollContainer.scrollTop - 14;
        scrollContainer.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
        return;
      }
      results?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [resultScrollRequest]);

  const requestResultScroll = (): void => {
    setResultScrollRequest((current) => current + 1);
  };

  const syncSearchUrl = (
    nextQuery: string,
    nextScope = DEFAULT_PORTAL_SCOPE,
  ): void => {
    if (typeof window === "undefined" || !isPortalPathname(window.location.pathname)) return;

    const searchParams = new URLSearchParams(window.location.search || "");
    const keyword = String(nextQuery ?? "").trim();

    if (keyword) {
      searchParams.set("q", keyword);
      if (nextScope !== DEFAULT_PORTAL_SCOPE) {
        searchParams.set("scope", nextScope);
      } else {
        searchParams.delete("scope");
      }
    } else {
      searchParams.delete("q");
      if (nextScope !== DEFAULT_PORTAL_SCOPE) {
        searchParams.set("scope", nextScope);
      } else {
        searchParams.delete("scope");
      }
    }

    const nextUrl = `${window.location.pathname}${searchParams.toString() ? `?${searchParams.toString()}` : ""}`;
    const currentUrl = `${window.location.pathname}${window.location.search}`;
    if (nextUrl !== currentUrl) {
      window.history.replaceState(window.history.state, "", nextUrl + (!keyword && window.location.hash === STUDIO_HASH ? STUDIO_HASH : ""));
    }
  };

  const stopTyping = (): void => {
    window.clearTimeout(typingTimer.current);
    setInputTyping(false);
  };

  const showInputFeedback = (): void => {
    if (effectiveEffects === "off") return;
    // Replace the previous timeout. DataOrb blends rapid pulses into one bounded signal.
    window.clearTimeout(typingTimer.current);
    setInputTyping(true);
    setPulseKey((current) => current + 1);
    typingTimer.current = window.setTimeout(() => setInputTyping(false), 400);
  };

  const resetSearchState = (nextScope = scope): void => {
    initialSearchBootstrapPendingRef.current = false;
    initialSearchLocationRef.current = "";
    submittedQuestion.current = "";
    submittedTarget.current = undefined;
    clearCompletedAsk();
    stopTyping();
    const preservedScope = validScopeKeys.has(nextScope)
      ? nextScope
      : DEFAULT_PORTAL_SCOPE;
    requestSeq.current += 1;
    aiRequestSeq.current += 1;
    aiAbortController.current?.abort();
    aiAbortController.current = null;
    developmentRun.current = false;
    setDevelopmentAnswer(null);
    setQuery("");
    setDraftVersion(current => current + 1);
    setScope(preservedScope);
    setResult(null);
    setRecommendations(null);
    setRecommendationsLoading(false);
    setRecommendationsError(false);
    setSearchLoading(false);
    setSearchError("");
    setSearchedTerm("");
    setActiveResultTab("search");
    setAiQuery("");
    setAiResponse(null);
    setAiLoading(false);
    setAiError("");
    setAiExecutionEvents([]);
    setAiExecutionStatus(null);
    setEmptyAskPromptVisible(false);
    syncSearchUrl("", preservedScope);
  };

  const clearSearch = (nextScope = scope) => {
    resetSearchState(nextScope);
    inputRef.current?.focus();
  };

  function clearStudioLink() {
    setStudioLink(false);
    if (window.location.hash === STUDIO_HASH) {
      window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
    }
  }

  function exitStudio() {
    clearStudioLink();
    setDevelopmentMode(false);
    setDevelopmentDenied(false);
    clearSearch(DEFAULT_PORTAL_SCOPE);
    window.requestAnimationFrame(() => inputRef.current?.focus());
  }

  const onHashChange = useEffectEvent(() => {
    // An explicit workspace switch may start from an existing ?q= search.
    // On initial page load, isStudioLocation still gives that query precedence.
    if (window.location.hash === STUDIO_HASH) {
      if (!developmentMode) resetSearchState(DEFAULT_PORTAL_SCOPE);
      setStudioLink(true);
    } else if (studioLink) {
      exitStudio();
    }
  });
  useEffect(() => {
    const changed = () => onHashChange();
    window.addEventListener("hashchange", changed);
    return () => window.removeEventListener("hashchange", changed);
  }, []);

  const lastResetRequestRef = useRef(resetRequest);

  useEffect(() => {
    if (resetRequest === undefined || resetRequest === lastResetRequestRef.current) return;
    lastResetRequestRef.current = resetRequest;
    exitStudio();
  }, [resetRequest]);

  const runSearch = (
    rawQuery: string,
    rawScope = DEFAULT_PORTAL_SCOPE,
  ): void => {
    const keyword = String(rawQuery ?? "").trim();
    const nextScope = validScopeKeys.has(rawScope)
      ? rawScope
      : DEFAULT_PORTAL_SCOPE;

    if (!publicAccessReady) return;
    if (!keyword) {
      clearSearch(nextScope);
      return;
    }
    stopTyping();
    initialSearchBootstrapPendingRef.current = false;
    submittedQuestion.current = "";
    submittedTarget.current = undefined;
    clearCompletedAsk();
    clearStudioLink();
    setDevelopmentMode(false);
    const seq = ++requestSeq.current;
    setActiveResultTab("search");
    requestResultScroll();
    if (aiAbortController.current || developmentRun.current || aiQuery !== keyword) {
      developmentRun.current = false;
      setDevelopmentAnswer(null);
      aiRequestSeq.current += 1;
      aiAbortController.current?.abort();
      aiAbortController.current = null;
      setAiQuery("");
      setAiResponse(null);
      setAiLoading(false);
      setAiError("");
      setAiExecutionEvents([]);
      setAiExecutionStatus(null);
    }
    setQuery(keyword);
    setScope(nextScope);
    setResult(null);
    setRecommendations(null);
    setRecommendationsLoading(true);
    setRecommendationsError(false);
    setSearchLoading(true);
    setSearchError("");
    setSearchedTerm(keyword);
    syncSearchUrl(keyword, nextScope);

    unifiedSearch(keyword, nextScope)
      .then((data) => {
        if (seq !== requestSeq.current) return;
        setResult(data);
        setSearchLoading(false);
        requestResultScroll();
      })
      .catch((error: unknown) => {
        if (seq !== requestSeq.current) return;
        const { status, payload } = (error as ApiHttpError | null) ?? {};
        const response = payload as { error?: { code?: unknown; message?: unknown }; message?: unknown } | null | undefined;
        const message = error instanceof Error ? error.message : "";
        // The shared HTTP client has no typed discriminator for these local failures.
        const serverMessage = response?.error?.message || response?.message;
        const dataSourceFailure = response?.error?.code === "SEARCH_DATA_SOURCE_ERROR" && typeof serverMessage === "string"
          ? keywordDataSourceFailure(serverMessage) : undefined;
        const kind = status === 401 ? "signIn" : status === 403 ? "denied"
          : !status && message.startsWith("接口请求超时（") ? "timeout"
          : !status && message.startsWith("接口返回的是 HTML 页面而不是 JSON") ? "proxy" : dataSourceFailure ?? "failed";
        const knownAccessMessage = (status === 401 && serverMessage === "匿名业务目录访问已关闭，请先登录。")
          || (status === 403 && serverMessage === "当前角色不可访问业务目录。");
        const detail = dataSourceFailure || knownAccessMessage ? "" : serverMessage || (!status && kind === "failed" ? message : "");
        setSearchError({ kind, detail: typeof detail === "string" ? detail : "", status });
        setResult(null);
        setSearchLoading(false);
        requestResultScroll();
      });

    // Recommendations are independent: a slow or failed optional provider never
    // delays or replaces the deterministic keyword result.
    getRagRecommendations(keyword)
      .then((data) => {
        if (seq !== requestSeq.current) return;
        setRecommendations(data);
        setRecommendationsLoading(false);
      })
      .catch(() => {
        if (seq !== requestSeq.current) return;
        setRecommendations(null);
        setRecommendationsError(true);
        setRecommendationsLoading(false);
      });
  };

  const runAiAsk = (rawQuery = query, asDevelopment = developmentMode, target?: AskTarget): void => {
    const question = String(rawQuery ?? "").trim();
    if (!publicAccessReady || !aiEnabled || (asDevelopment && !canDevelop)) return;
    if (aiAbortController.current && submittedQuestion.current === question && developmentRun.current === asDevelopment) return;
    if (!question) {
      setEmptyAskPromptVisible(true);
      inputRef.current?.focus();
      return;
    }
    setEmptyAskPromptVisible(false);
    stopTyping();
    setActiveResultTab("ai");
    requestResultScroll();
    initialSearchBootstrapPendingRef.current = false;
    clearCompletedAsk();
    if (!asDevelopment) clearStudioLink();
    const seq = ++aiRequestSeq.current;
    aiAbortController.current?.abort();
    const controller = new AbortController();
    aiAbortController.current = controller;
    setQuery(question);
    submittedQuestion.current = question;
    submittedTarget.current = target;
    developmentRun.current = asDevelopment;
    setDevelopmentMode(asDevelopment);
    setDevelopmentDenied(false);
    setDevelopmentAnswer(null);
    setAiQuery(question);
    setAiResponse(null);
    setAiLoading(true);
    setAiError("");
    setAiExecutionEvents([]);
    setAiExecutionRunId((current) => current + 1);
    setAiProtocolError(false);
    setAiExecutionStatus("running");
    if (asDevelopment || searchLoading || searchedTerm !== question) {
      requestSeq.current += 1;
      setResult(null);
      setRecommendations(null);
      setRecommendationsLoading(false);
      setRecommendationsError(false);
      setSearchLoading(false);
      setSearchError("");
      setSearchedTerm("");
    }
    if (asDevelopment) syncSearchUrl("");
    else syncSearchUrl(question, scope);

    const events: AiAskExecutionEvent[] = [];
    askAiWithExecution(
      question,
      (event) => {
        if (seq !== aiRequestSeq.current) return;
        events.push(event);
        setAiExecutionEvents([...events]);
      },
      "all",
      10,
      controller.signal,
      asDevelopment ? "indicator_development" : undefined,
      target,
    )
      .then(({ response, status }) => {
        if (seq !== aiRequestSeq.current) return;
        aiAbortController.current = null;
        if (response && "development" in response) setDevelopmentAnswer(response);
        else setAiResponse(response);
        setAiLoading(false);
        setAiExecutionStatus(status);
        if (status === "completed" && !asDevelopment) saveCompletedAsk(askHistoryOwner, question, scope, events);
        if (status === "cancelled") setAiError({ key: asDevelopment ? "development.cancelled" : "aiAsk.errors.cancelled" });
      })
      .catch((error: unknown) => {
        if (seq !== aiRequestSeq.current) return;
        aiAbortController.current = null;
        setAiLoading(false);
        if (asDevelopment && error instanceof Error && "status" in error && (error.status === 403 || error.status === 401)) {
          discardDevelopment();
          setDevelopmentDenied(true);
          setAiExecutionStatus("failed");
          return;
        }
        if (controller.signal.aborted) {
          setAiError({ key: "aiAsk.errors.cancelled" });
          setAiExecutionStatus("cancelled");
          return;
        }
        setAiProtocolError(error instanceof AiAskExecutionContractError);
        setAiError(describeAskError(error));
        setAiExecutionStatus("failed");
      });
  };

  const cancelAiAsk = (): void => {
    if (!aiAbortController.current) return;
    aiRequestSeq.current += 1;
    aiAbortController.current.abort();
    aiAbortController.current = null;
    setAiLoading(false);
    setAiError({ key: developmentRun.current ? "development.cancelled" : "aiAsk.errors.cancelled" });
    setAiExecutionStatus("cancelled");
  };

  const discardDevelopment = () => {
    setDevelopmentAllowed(false);
    if (developmentMode || developmentRun.current) {
      clearStudioLink();
      resetSearchState();
      setDevelopmentMode(false);
    }
  };
  const onCapability = useEffectEvent((status?: AiAskAvailability) => {
    setAvailabilityFailed(publicAccessReady && status === undefined);
    // Keep history restoration pending until availability is known. False would submit the saved question as a search.
    const enabled = status?.enabled ?? null;
    const allowed = status?.indicatorDevelopment === true;
    const scope = status?.indicatorDevelopmentScope;
    setAiEnabled(enabled);
    if (!allowed || scope !== developmentScope) discardDevelopment();
    if (scope !== developmentScope || allowed !== developmentAllowed) {
      // Invalidate in-flight group settings before a new grant can be rendered.
      hotKeywordsRequest.current += 1;
      setGroupStatus("loading");
      if (developmentScope !== undefined) setHotKeywords([]);
      setDevelopmentScope(scope);
    }
    if (allowed) setDevelopmentAllowed(true);
    if (!enabled) {
      setActiveResultTab("search");
      aiRequestSeq.current += 1;
      aiAbortController.current?.abort();
      aiAbortController.current = null;
      setAiQuery("");
      setAiResponse(null);
      setAiLoading(false);
      setAiError("");
      setAiExecutionEvents([]);
      setAiExecutionStatus(null);
    }
  });
  const onLeave = useEffectEvent(discardDevelopment);
  const discardTransientAsk = useEffectEvent(() => {
    // Back/forward cache can restore the entire DOM without reading history.state.
    // A pending stream could still produce a scoped reference after that restore.
    if (!developmentRun.current && (aiLoading || aiAbortController.current || submittedTarget.current || hasBusinessAnswer(aiExecutionEvents))) {
      flushSync(() => resetSearchState());
    }
  });
  const { auth, revalidateSession } = useAuth();
  // A failed availability check can hide the Ask panel while its question is still in the URL.
  // Only submitting a keyword search hands the URL back to search.
  const hasAskEntry = () => Boolean(submittedQuestion.current || hasCompletedAskFor(askHistoryOwner));
  const onAskAccessLost = useEffectEvent(() => {
    if (!auth.user || developmentRun.current) return;
    if (hasAskEntry()) resetSearchState();
  });
  const checkAskOwner = useEffectEvent((signal: AbortSignal) => {
    // Availability can remain true for guests after the signed-in owner loses access.
    if (developmentRun.current || (!aiQuery && !hasAskEntry())) return;
    return revalidateSession(signal, () => resetSearchState());
  });

  useEffect(() => {
    if (!publicAccessReady) {
      onCapability();
      return;
    }
    let controller: AbortController | undefined;
    let timer: number | undefined;
    function refresh() {
      window.clearTimeout(timer);
      controller?.abort();
      const request = new AbortController();
      controller = request;
      void getAiAskAvailability(request.signal).then(async status => {
        if (status.enabled && !request.signal.aborted) await checkAskOwner(request.signal);
        if (request.signal.aborted) return;
        onCapability(status);
      }).catch((error: unknown) => {
        if (request.signal.aborted) return;
        const code = (error as ApiHttpError | null)?.status;
        // Revocation is definitive. A transient check failure can be retried,
        // but never keep a stale grant or silently submit the query again.
        if (code === 401 || code === 403) {
          onAskAccessLost();
          onCapability({ enabled: false });
          return;
        }
        onCapability();
      }).finally(() => {
        if (!request.signal.aborted) timer = window.setTimeout(refresh, 15000);
      });
    }
    function leave() {
      controller?.abort();
      window.clearTimeout(timer);
      onLeave();
    }
    function onPageHide() {
      discardTransientAsk();
      leave();
    }
    function onVisibility() {
      if (document.hidden) leave();
      else refresh();
    }
    refresh();
    window.addEventListener("app:signed-out", onAskAccessLost);
    window.addEventListener("pageshow", refresh);
    window.addEventListener("focus", refresh);
    window.addEventListener("pagehide", onPageHide);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearTimeout(timer);
      controller?.abort();
      window.removeEventListener("app:signed-out", onAskAccessLost);
      window.removeEventListener("pageshow", refresh);
      window.removeEventListener("focus", refresh);
      window.removeEventListener("pagehide", onPageHide);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [publicAccessReady, availabilityRetry]);

  useEffect(() => {
    let cancelled = false;
    if (!publicAccessReady) {
      setStatsLoading(true);
      return () => {
        cancelled = true;
      };
    }
    setStatsLoading(true);
    setStatsError(null);

    getPortalStats()
      .then((rows) => {
        if (cancelled) return;
        setStats(rows);
        setStatsLoading(false);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setStatsError(error instanceof Error && "status" in error ? error.message : "");
        setStatsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [availableModules, publicAccessReady, statsRetry]);

  useEffect(() => {
    let cancelled = false;
    if (!publicAccessReady) {
      setHotKeywords([]);
      setRecommendationGroups([]);
      setGroupStatus("loading");
      return () => {
        cancelled = true;
      };
    }

    const requestId = ++hotKeywordsRequest.current;
    setGroupStatus("loading");
    getPortalRecommendations(developmentAllowed)
      .then(({ items, groups }) => {
        if (cancelled || requestId !== hotKeywordsRequest.current) return;
        setHotKeywords(items);
        setRecommendationGroups(groups);
        setGroupStatus("ready");
      })
      .catch(() => {
        // Recommendations are optional: a failed request must not block search.
        if (cancelled || requestId !== hotKeywordsRequest.current) return;
        setGroupStatus("failed");
        setHotKeywords([]);
        // Keep previously loaded settings so a temporary refresh failure cannot
        // turn a hidden group back on.
      });

    return () => {
      cancelled = true;
    };
  }, [publicAccessReady, developmentAllowed, developmentScope, groupRetry]);

  useEffect(() => {
    if (!publicAccessReady || !initialSearchBootstrapPendingRef.current) return;
    const requestedScope = new URLSearchParams(initialSearchLocationRef.current).get("scope");
    if (requestedScope && !validScopeKeys.has(requestedScope) && availableModules.length === 0) {
      // The app shell may mount before its visible-module list is ready. Keep a
      // scoped deep link intact until that list can validate it instead of
      // silently rewriting it to the default scope.
      return;
    }
    const initialSearch = readPortalSearchParams(validScopeKeys, initialSearchLocationRef.current);
    const saved = readCompletedAsk(askHistoryOwner, initialSearch.query, initialSearch.scope);
    if (saved && aiAvailable === null) return;
    initialSearchBootstrapPendingRef.current = false;
    setScope(initialSearch.scope);
    if (saved && aiEnabled) {
      setAiQuery(initialSearch.query);
      setAiResponse(saved.response);
      setAiExecutionEvents(saved.events);
      setAiExecutionStatus(saved.status);
      setActiveResultTab("ai");
    } else if (initialSearch.query) {
      runSearch(initialSearch.query, initialSearch.scope);
    } else {
      syncSearchUrl("", initialSearch.scope);
    }
    // Only bootstrap the URL once. Later menu/availability changes must not submit
    // a previous search or overwrite a draft that the user has started editing.
  }, [availableModules, publicAccessReady, aiAvailable, askHistoryOwner]);

  const doSearch = (): void => {
    if (compositionStartValue.current === null) runSearch(query, scope);
  };

  const pickHot = (term: string): void => {
    setEmptyAskPromptVisible(false);
    setQuery(term);
    runSearch(term, scope);
  };

  const pickScope = (nextScope: string): void => {
    setScope(nextScope);
    const activeQuery = String(query || searchedTerm || "").trim();
    // Scope applies to the next keyword search. Keep development input off the search URL.
    if (activeQuery && !developmentMode) {
      runSearch(activeQuery, nextScope);
      return;
    }
    syncSearchUrl("", nextScope);
  };

  const handleNavigate = (
    itemOrGroup: SearchNavigationTarget,
    term: string,
  ): void => {
    // Groups and older results without IDs open the asset list. Direct
    // links with a canonical identity keep their own detail destination.
    if (itemOrGroup.type === "asset" && result?.expandedFrom === term
        && ("items" in itemOrGroup || itemOrGroup.assetId == null)) {
      onNavigate?.(itemOrGroup, term, "expanded");
      return;
    }
    onNavigate?.(itemOrGroup, term);
  };

  const hasResult = result !== null && !searchLoading && !searchError;
  const groups = hasResult && result ? result.groups : [];
  // A scoped search keeps its group even when nothing matched.
  const noMatches = result?.total === 0;
  const canAskFromEmpty = noMatches && !result.partial && aiEnabled && query === searchedTerm;
  const hasSubmittedQuery = Boolean(searchedTerm || aiQuery);
  const studio = studioLink || developmentMode;
  const checkingStudio = !availabilityFailed && (!publicAccessReady || aiAvailable === null
    || (developmentAllowed && groupStatus === "loading"));
  const groupFailure = developmentAllowed && groupStatus === "failed";
  useLayoutEffect(() => {
    onDevelopmentAvailabilityChange?.(canDevelop);
  }, [onDevelopmentAvailabilityChange, canDevelop]);
  useEffect(() => {
    if (!studioLink || !canDevelop || developmentMode) return;
    setDevelopmentMode(true);
    window.requestAnimationFrame(() => inputRef.current?.focus());
  }, [studioLink, canDevelop, developmentMode]);
  const portalView = studio ? "development" : hasSubmittedQuery ? "search" : "home";
  useEffect(() => {
    onViewChange?.(portalView);
  }, [onViewChange, portalView]);
  const orbStatus = resolveDataOrbStatus({
    aiActive: activeResultTab === "ai" && Boolean(publicAccessReady && aiEnabled && aiQuery),
    aiLoading,
    aiExecutionStatus,
    aiExecutionEvents,
    typing: inputTyping && effectiveEffects !== "off",
    focused: inputFocused,
  });
  const searchTabStatus = t(searchLoading ? "portalSearch.results.status.running"
    : searchError ? "portalSearch.results.status.failed"
    : searchedTerm ? "portalSearch.results.status.completed" : "portalSearch.results.status.idle");
  const aiProgressInterrupted = executionWasInterrupted(aiExecutionStatus, aiExecutionEvents, aiProtocolError);
  const aiTabStatus = aiExecutionStatus === "running"
    ? t(developmentRun.current ? "portalSearch.developmentRunning" : "askExecution.overall.running")
    : aiExecutionStatus === "cancelled" ? t("askExecution.statuses.cancelled")
      : aiProgressInterrupted ? t("askExecution.overall.interrupted")
        : aiExecutionStatus === "failed" ? t("askExecution.overall.failed")
          : aiExecutionStatus === "completed" && aiExecutionEvents.some(event => event.data?.choices)
            ? t("aiAsk.clarify.title")
            : aiExecutionStatus === "completed" ? t("askExecution.statuses.completed") : t("askExecution.overall.idle");
  const aiAnswerStatus = aiExecutionStatus === "completed" && aiResponse?.status === "partial_answer" ? t("aiAsk.partialStatus")
    : aiExecutionStatus === "completed" && aiResponse?.status === "insufficient_evidence"
      && !aiExecutionEvents.some(event => event.data?.choices) ? t("aiAsk.insufficientStatus") : aiTabStatus;
  const searchedAssetIds = new Set(
    groups
      .flatMap((group) => group.items.map((item) => positiveCatalogId(item.assetId)))
      .filter((assetId) => assetId !== null),
  );

  const hasQueryText = Boolean(query.trim());
  const askBusy = aiLoading && query.trim() === aiQuery && hasQueryText;
  const effectiveSearchPlaceholder = aiEnabled && showAskExamples && !hasQueryText && typewriterText ? typewriterText : staticSearchPlaceholder;

  // Arrow keys only move focus. Navigation follows the same explicit action
  // as a pointer click, with no extra lookup or automatic AI submission.
  const moveResultFocus = (event: ReactKeyboardEvent) => {
    if (event.defaultPrevented || event.nativeEvent.isComposing || event.keyCode === 229
      || event.metaKey || event.altKey || event.ctrlKey || event.shiftKey
      || activeResultTab !== "search" || !searchedTerm || searchLoading) return;
    const fromQuery = event.target === inputRef.current;
    if (fromQuery && query.trim() !== searchedTerm) return;
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown" && event.key !== "Escape") return;
    const hits = Array.from(resultContainerRef.current?.querySelectorAll<HTMLButtonElement>(
      ".sp-search-panel:not([hidden]) :is(.sp-hit,.sp-rag-hit):not(:disabled)",
    ) ?? []);
    const current = hits.findIndex(hit => hit === event.target);
    if (!hits.length || (!fromQuery && current < 0)) return;
    if (event.key === "Escape") {
      if (!fromQuery) {
        event.preventDefault();
        inputRef.current?.focus();
      }
      return;
    }
    event.preventDefault();
    const next = event.key === "ArrowDown" ? current + 1 : (fromQuery ? hits.length - 1 : current - 1);
    const target = hits[(next + hits.length) % hits.length];
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: "nearest" });
  };

  const toggleDevelopment = () => {
    // Switching the original mode toggle preserves an unsent draft
    // and its search scope. The separate Home action clears both.
    if (developmentMode) clearStudioLink();
    if (aiQuery || searchedTerm) resetSearchState();
    setDevelopmentDenied(false);
    setDevelopmentMode(!developmentMode);
    inputRef.current?.focus();
  };

  const recommendationContent: Record<RecommendationType, ReactNode> = {
    ai_example: aiEnabled && askExamples.length > 0 ? (
      <RecommendationGroup label={t("recommendations.ai_example")} icon="book">
        {askExamples.map((item) => (
          <Button type="button" key={item.key} variant="tertiary" className="sp-ask-pill"
            disabled={aiLoading && !developmentRun.current && aiQuery === item.question}
            onClick={() => runAiAsk(item.question, false)}>
            <span>{item.label}</span>
          </Button>
        ))}
      </RecommendationGroup>
    ) : null,
    indicator_development: canDevelop ? (
      <RecommendationGroup label={t("recommendations.indicator_development")} icon="layers">
        <Button type="button" variant="tertiary" id="portal-development-toggle" className="sp-ask-pill sp-mode-toggle"
          aria-pressed={developmentMode} onClick={toggleDevelopment}>{t("recommendations.customGoal")}</Button>
        {developmentExamples.map((item) => (
          <Button type="button" key={item.id} variant="tertiary" className="sp-ask-pill"
            disabled={aiLoading && developmentRun.current && aiQuery === item.keyword}
            onClick={() => runAiAsk(item.keyword, true)}>{portalRecommendationLabel(item.category, item.keyword, t)}</Button>
        ))}
      </RecommendationGroup>
    ) : null,
    hot_keyword: hotTags.length > 0 ? (
      <RecommendationGroup label={t("recommendations.hot_keyword")} icon="up">
        {hotTags.map((item) => (
          <Button type="button" key={item.id} variant="tertiary" className="sp-hot-item"
            onClick={() => pickHot(item.keyword)}>
            <span className={isMonospaceHotKeyword(item.keyword) ? "mono" : ""}>{portalRecommendationLabel(item.category, item.keyword, t)}</span>
          </Button>
        ))}
      </RecommendationGroup>
    ) : null,
  };

  const studioHeader = studio && <MetricStudioHeader onExit={exitStudio}
    onCatalog={publicAccessReady && availableModules.includes("indicator") && onOpenModule
      ? () => onOpenModule("indicator") : undefined} />;
  if (studio && (!canDevelop || !developmentMode)) {
    return <div className="search-portal sp-portal ms-workspace">
      {studioHeader}
      <section className="ms-unavailable" role="status">
        {checkingStudio || (canDevelop && !developmentMode) ? t("metricStudio.waiting") : <>
          <h2>{t("metricStudio.unavailable")}</h2>
          <p>{t(VITE_API_MODE === "mock" ? "metricStudio.mock" : availabilityFailed
            ? "portalSearch.aiStatusFailed" : groupFailure ? "metricStudio.groupError"
              : developmentAllowed && !groupVisible ? "metricStudio.hidden" : "metricStudio.denied")}</p>
          {groupFailure && <Button variant="secondary" type="button" onClick={() => {
            setGroupStatus("loading");
            setGroupRetry(current => current + 1);
          }}>{t("metricStudio.retryGroups")}</Button>}
          {availabilityFailed && <Button variant="secondary" type="button" onClick={() => {
            setAvailabilityFailed(false);
            setAvailabilityRetry(value => value + 1);
          }}>{t("portalSearch.retryAiStatus")}</Button>}
        </>}
      </section>
      <MetricStages />
    </div>;
  }

  return (
    <div className={`search-portal sp-portal${studio ? " ms-workspace" : ""}${hasSubmittedQuery ? " has-search-results" : ""}`}>
      {!studio && !hasSubmittedQuery && <PortalWaves />}
      {studio ? studioHeader : <div className="sp-hero">
        <div className="sp-orb-stage">
          <DataOrb className="sp-data-orb" status={orbStatus} effects={effectiveEffects} theme={theme} pulseKey={pulseKey} />
        </div>
        <div className="sp-hero-copy">
          <h1>{heroTitle}</h1>
          {heroSubtitle ? <p>{heroSubtitle}</p> : null}
        </div>
      </div>}

      <div className="sp-search-wrap">
        {studio && <div className="ms-goal-header">
          <label htmlFor="portal-search-query">{t("metricStudio.goal")}</label>
          <span data-overflow={askTextLength(query.trim()) > 500}>{askTextLength(query.trim())} / 500</span>
        </div>}
        <div className="sp-searchbox">
          <div className="sp-search-field">
            <span className="sp-ico" aria-hidden="true">
              <Icon name="search" size={20} />
            </span>
            <Input
              id="portal-search-query"
              ref={inputRef}
              type="text"
              value={query}
              onChange={(event) => {
                initialSearchBootstrapPendingRef.current = false;
                const nextValue = event.target.value;
                setQuery(nextValue);
                if (nextValue.trim()) setEmptyAskPromptVisible(false);
                if (compositionStartValue.current === null) showInputFeedback();
              }}
              onFocus={() => setInputFocused(true)}
              onBlur={() => {
                setInputFocused(false);
                compositionStartValue.current = null;
                stopTyping();
              }}
              onCompositionStart={(event) => {
                compositionStartValue.current = event.currentTarget.value;
                stopTyping();
              }}
              onCompositionEnd={(event) => {
                const startValue = compositionStartValue.current;
                compositionStartValue.current = null;
                if (startValue !== null && startValue !== event.currentTarget.value) showInputFeedback();
              }}
              onKeyDown={(event) => {
                moveResultFocus(event);
                if (developmentMode && (event.metaKey || event.ctrlKey) && event.key === "Enter"
                  && !event.nativeEvent.isComposing && event.keyCode !== 229) {
                  event.preventDefault();
                  runAiAsk(query, true);
                  return;
                }
                // Safari can report isComposing=false for the Enter that commits the candidate.
                if (event.key === "Enter" && !event.nativeEvent.isComposing && event.keyCode !== 229) doSearch();
              }}
              placeholder={developmentMode ? t("recommendations.goalHint") : effectiveSearchPlaceholder}
              aria-label={t(studio ? "metricStudio.goal" : "portalSearch.inputAriaLabel")}
              aria-describedby={emptyAskPromptVisible && aiEnabled ? "sp-ask-empty-hint" : undefined}
              autoFocus
            />
            {(hasQueryText || hasSubmittedQuery) && (!noMatches || activeResultTab !== "search") && (
              <IconButton type="button" variant="tertiary" size="sm" className="sp-clear-query"
                icon={<Icon name="close" size={15} />} aria-label={t("portalSearch.clearSearchButton")}
                onClick={() => clearSearch(scope)} />
            )}
          </div>
          <div className="sp-search-actions">
            {aiEnabled ? (
              <Button
                variant={hasQueryText ? "primary" : "tertiary"}
                type="button"
                className={`sp-ask-btn${hasQueryText ? " sp-ask-btn-active" : " sp-ask-btn-idle"}`}
                data-ask-state={hasQueryText ? "active" : "idle"}
                aria-label={t(studio ? "metricStudio.parse" : "portalSearch.askAiButton")}
                aria-busy={askBusy}
                disabled={askBusy}
                onClick={() => runAiAsk(query)}
              >
                <span className="sp-action-mark" aria-hidden="true">
                  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinejoin="round">
                    <path d="M10 4 12.5 11 19 13.5 12.5 16 10 23 7.5 16 1 13.5 7.5 11Z M19 1v7M15.5 4.5h7" />
                  </svg>
                </span>
                <span>{t(studio ? "metricStudio.parse" : "portalSearch.askAiButton")}</span>
              </Button>
            ) : null}
            <Button
              variant={studio ? "secondary" : "primary"}
              type="button"
              className="sp-search-btn"
              aria-label={t(studio ? "metricStudio.lookup" : "portalSearch.searchButton")}
              aria-busy={searchLoading}
              onClick={doSearch}
            >
              <span>{t(studio ? "metricStudio.lookup" : "portalSearch.searchButton")}</span>
              <span className="sp-action-mark" aria-hidden="true"><Icon name="arrow" size={15} /></span>
            </Button>
          </div>
        </div>
        {studio && <p className="ms-keyboard">{t("metricStudio.keyboard")}</p>}
        {studio && aiQuery && query.trim() !== aiQuery && <p role="status" className="ms-changed">{t("metricStudio.changed")}</p>}
        {publicAccessReady && availabilityFailed ? (
          <div className="sp-ask-empty-hint" role="status">
            <span>{t("portalSearch.aiStatusFailed")}</span>
            <Button type="button" variant="tertiary" onClick={() => {
              setAvailabilityFailed(false);
              setAvailabilityRetry(value => value + 1);
            }}>{t("portalSearch.retryAiStatus")}</Button>
          </div>
        ) : null}
        {aiEnabled && emptyAskPromptVisible && !hasQueryText ? (
          <div
            id="sp-ask-empty-hint"
            className="sp-ask-empty-hint"
            role="status"
            aria-live="polite"
          >
            <span className="sp-ask-empty-hint-mark" aria-hidden="true">✦</span>
            <span>{developmentMode ? t("recommendations.goalHint") : primaryAskExample
              ? t("portalSearch.emptyAskPrompt", { example: primaryAskExample }) : t("recommendations.questionHint")}</span>
          </div>
        ) : null}
      </div>

      <div className="sp-scopes" role="group" aria-label={t("recommendations.searchScope")}>
        {scopeOptions.map((item) => (
          <Button
            key={item.key}
            variant="tertiary"
            type="button"
            className={`sp-scope-chip${scope === item.key ? " active" : ""}`}
            aria-pressed={scope === item.key}
            onClick={() => pickScope(item.key)}
          >
            {t(`portalSearch.scopes.${item.key}`)}
          </Button>
        ))}
      </div>

      {developmentDenied && <div className="sp-ai-state sp-ai-error" role="alert">{t("development.denied")}</div>}
      <div className="sp-recommendations">
        {publicAccessReady && recommendationGroups.map(({ itemType, visible }) => visible && recommendationContent[itemType]
          ? <Fragment key={itemType}>{recommendationContent[itemType]}</Fragment>
          : null)}
      </div>

      {hasSubmittedQuery ? (
        <div className="sp-results" ref={resultContainerRef} aria-live={activeResultTab === "search" ? "polite" : undefined}>
          <div
            className="sp-result-tabs"
            role="tablist"
            aria-label={t("aiAsk.resultsTabs")}
            onKeyDown={(event) => {
              const tabs = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]:not(:disabled)'));
              const currentTab = event.target instanceof HTMLElement
                ? event.target.closest<HTMLButtonElement>('[role="tab"]')
                : null;
              const currentIndex = currentTab ? tabs.indexOf(currentTab) : -1;
              if (currentIndex < 0) return;
              let nextIndex = -1;
              if (event.key === "ArrowRight") nextIndex = (currentIndex + 1) % tabs.length;
              else if (event.key === "ArrowLeft") nextIndex = (currentIndex - 1 + tabs.length) % tabs.length;
              else if (event.key === "Home") nextIndex = 0;
              else if (event.key === "End") nextIndex = tabs.length - 1;
              if (nextIndex < 0) return;
              const nextTab = tabs[nextIndex];
              if (!nextTab) return;
              event.preventDefault();
              nextTab.focus();
              setActiveResultTab(nextTab.dataset["resultTab"] === "ai" ? "ai" : "search");
            }}
          >
            <Button
              variant="tertiary"
              type="button"
              role="tab"
              id="sp-search-tab"
              aria-controls="sp-search-panel"
              aria-selected={activeResultTab === "search"}
              data-result-tab="search"
              tabIndex={activeResultTab === "search" ? 0 : -1}
              className={`sp-result-tab${activeResultTab === "search" ? " active" : ""}`}
              onClick={() => setActiveResultTab("search")}
            >
              <span>{t("portalSearch.results.tab")}</span><span className="sp-result-tab-status">{searchTabStatus}</span>
            </Button>
            <Button
              variant="tertiary"
              type="button"
              role="tab"
              id="sp-ai-tab"
              aria-controls="sp-ai-panel"
              aria-selected={activeResultTab === "ai"}
              data-result-tab="ai"
              tabIndex={activeResultTab === "ai" ? 0 : -1}
              className={`sp-result-tab${activeResultTab === "ai" ? " active" : ""}`}
              onClick={() => setActiveResultTab("ai")}
            >
              <span>{t(developmentRun.current ? "recommendations.indicator_development" : "aiAsk.tab")}</span><span className="sp-result-tab-status">{aiEnabled || aiQuery ? aiTabStatus : t("aiAsk.status.unavailable")}</span>
            </Button>
          </div>
          <div className="sp-result-panel sp-search-panel" role="tabpanel" id="sp-search-panel" onKeyDown={moveResultFocus} aria-labelledby="sp-search-tab" hidden={activeResultTab !== "search"}>
            {searchedTerm ? (
              <>
                <div className="sp-panel-query" hidden={hasResult && !noMatches && query === searchedTerm}>{t("portalSearch.results.query", { query: searchedTerm })}</div>
          {!searchLoading && !searchError && result?.partial ? (
            <ActionErrorBanner title={t("portalSearch.results.partialTitle")} message={t("portalSearch.results.partialDescription")} />
          ) : null}
          {searchLoading ? (
            <LoadingState
              title={t("portalSearch.results.loading", { query: searchedTerm })}
              desc=""
              label={t("portalSearch.results.loadingLabel")}
              className="sp-result-loading"
            />
          ) : searchError ? (
            <ErrorState
              title={t(searchError.kind === "signIn" ? "portalSearch.results.signIn" : searchError.kind === "denied" ? "portalSearch.results.denied" : "portalSearch.results.status.failed")}
              desc={searchError.detail || (searchError.kind === "failed" && searchError.status
                ? t("portalSearch.results.errorDescriptions.http", { status: searchError.status })
                : t(`portalSearch.results.errorDescriptions.${searchError.kind}`))}
              className="sp-result-error"
              onRetry={searchError.kind !== "signIn" && searchError.kind !== "denied" && query.trim() === searchedTerm
                ? () => runSearch(searchedTerm, scope) : undefined}
            />
          ) : noMatches ? (
            <div className="sp-empty">
              <div className="sp-empty-ic">
                <Icon name="inbox" size={26} />
              </div>
              <EmptyState
                title={t(result?.partial ? "portalSearch.results.partialEmptyTitle" : "portalSearch.results.emptyTitle")}
                desc={result.partial ? t("portalSearch.results.partialEmptyDescription")
                  : result.scope === DEFAULT_PORTAL_SCOPE ? t("portalSearch.results.emptyDescription", { query: searchedTerm })
                    : canAskFromEmpty ? t("portalSearch.results.scopedAskHint") : undefined}
                className="sp-empty-adapter"
              />
              {groups.map((group) => (
                <div key={group.type}>
                  <span className="sp-group-title">{searchTypeLabel(group.label, t)}</span>{" "}
                  <span className="sp-group-count">{t("portalSearch.results.count", { count: group.count })}</span>
                </div>
              ))}
              {canAskFromEmpty ? (
                <Button
                  variant="primary"
                  className="sp-empty-ai-action"
                  type="button"
                  aria-label={t("portalSearch.askAiFindAssetButton")}
                  disabled={aiLoading}
                  onClick={() => runAiAsk(searchedTerm)}
                >
                  {t("portalSearch.askAiFindAssetButton")}
                </Button>
              ) : null}
              <Button
                variant={canAskFromEmpty ? "secondary" : "primary"}
                className="sp-empty-action"
                type="button"
                aria-label={t("portalSearch.clearSearchButton")}
                onClick={() => clearSearch(scope)}
              >
                {t("portalSearch.clearSearchButton")}
              </Button>
            </div>
          ) : (
            <>
              <div className="sp-business-group-title">{t("portalSearch.results.title")}</div>
              <div className="sp-result-summary">
                <Trans
                  ns="common"
                  t={t}
                  i18nKey={result?.partial ? "portalSearch.results.partialSummary" : "portalSearch.results.summary"}
                  count={result?.total ?? 0}
                  components={{ total: <b />, term: <SearchQueryText query={searchedTerm} /> }}
                />
                {result?.expandedTerms?.length ? (
                  <span className="sp-result-expansion">
                    {t("portalSearch.results.expanded", { terms: result.expandedTerms.join(t("portalSearch.results.termSeparator")) })}
                  </span>
                ) : null}
              </div>
              <PortalResultGroups groups={groups} total={result?.total ?? 0}>
                {group => (
                  <div key={group.type} className="sp-group">
                    <div className="sp-group-head">
                      <span className="sp-group-title">{searchTypeLabel(group.label, t)}</span>
                      <span className="sp-group-count">
                        {group.hasMore
                          ? t("portalSearch.results.displayed", { visible: group.items.length, count: group.count })
                          : t("portalSearch.results.count", { count: group.count })}
                      </span>
                    </div>
                    <div className="sp-group-list">
                      {group.items.map((item, index) => {
                        const match = formatMatchedField(item, t);
                        return <Button
                          variant="tertiary"
                          type="button"
                          key={item.assetId ?? `${item.id}:${index}`}
                          className="sp-hit"
                          onClick={() => handleNavigate(item, searchedTerm)}
                        >
                          <ResultSymbol type={group.type} />
                          <span className="sp-hit-main">
                            <span className="sp-hit-title mono">
                              {item.title}
                            </span>
                            <span className="sp-hit-sub">
                              {item.subtitle}
                              {item.category ? ` · ${searchTypeLabel(item.category, t)}` : ""}
                            </span>
                          </span>
                          {item.meta || match ? (
                            <span className="sp-hit-facts">
                              {item.meta ? (
                                <span className="sp-hit-meta">{item.meta}</span>
                              ) : null}
                              {match ? (
                                <span className="sp-hit-match">
                                  {match}
                                </span>
                              ) : null}
                            </span>
                          ) : null}
                          <span className="sp-hit-go">
                            <Icon name="arrow" size={14} />
                          </span>
                        </Button>;
                      })}
                    </div>
                    {group.hasMore === true ? (
                      <Button
                        variant="tertiary"
                        type="button"
                        className="sp-group-more"
                        aria-label={t("portalSearch.results.viewAllGroup", { group: searchTypeLabel(group.label, t) })}
                        onClick={() => handleNavigate(group, searchedTerm)}
                      >
                        {t("portalSearch.results.viewAll", { count: group.count })}
                        <Icon name="arrow" size={13} />
                      </Button>
                    ) : null}
                  </div>
                )}
              </PortalResultGroups>
            </>
          )}
          {!searchLoading && !searchError ? (
            <RagRecommendationsSection
              browseOnly={noMatches && !result?.partial}
              loading={recommendationsLoading}
              failed={recommendationsError}
              response={recommendations}
              searchedAssetIds={searchedAssetIds}
              term={searchedTerm}
              onNavigate={handleNavigate}
            />
          ) : null}
              </>
            ) : (
              <div className="sp-tab-empty">
                <p>{query.trim() ? t("portalSearch.results.notSearched", { query: query.trim() }) : t("portalSearch.results.noQuery")}</p>
                <Button variant="tertiary" type="button" className="sp-panel-action" disabled={!query.trim()} onClick={doSearch}>
                  {t("portalSearch.results.searchCurrentQuery")}
                </Button>
              </div>
            )}
          </div>
          <div className="sp-result-panel sp-ai-panel" role="tabpanel" id="sp-ai-panel" aria-labelledby="sp-ai-tab" hidden={activeResultTab !== "ai"}>
            {aiQuery ? (
              <AiAskSection
                query={aiQuery}
                inputValue={query}
                stateLabel={aiAnswerStatus}
                loading={aiLoading}
                error={aiError}
                developmentAnswer={developmentAnswer}
                developmentRun={developmentRun.current}
                response={aiResponse}
                executionEvents={aiExecutionEvents}
                executionStatus={aiExecutionStatus}
                protocolError={aiProtocolError}
                executionRunId={aiExecutionRunId}
                onRetry={() => runAiAsk(aiQuery, developmentRun.current, submittedTarget.current)}
                onChoose={target => runAiAsk(aiQuery, false, target)}
                onCancel={cancelAiAsk}
                onNavigate={handleNavigate}
              />
            ) : (
              <div className="sp-tab-empty">
                {aiEnabled ? (
                  <>
                    <p>{query.trim() ? t("aiAsk.unsubmitted", { query: query.trim() }) : t("aiAsk.emptyQuestion")}</p>
                    <Button variant={hasQueryText ? "primary" : "tertiary"} type="button" className="sp-panel-action" disabled={askBusy} onClick={() => runAiAsk(query)}>
                      {t("portalSearch.startAskAiButton")}
                    </Button>
                  </>
                ) : <p>{t("aiAsk.emptyUnavailable")}</p>}
              </div>
            )}
          </div>
        </div>
      ) : studio ? (
        <>
          <MetricGoalGuide key={draftVersion} query={query} apply={(next) => {
            setQuery(next);
            setEmptyAskPromptVisible(false);
            inputRef.current?.focus();
          }} />
          <MetricStages />
        </>
      ) : (
        <>
          <section className="sp-stats" aria-labelledby="portal-stat-heading">
            <h2 id="portal-stat-heading">{t("portalStats.title")}</h2>
            {!publicAccessReady || statsLoading ? (
              <div className="sp-stats-grid" role="status" aria-label={t("portalStats.loading")}>
                {Array.from({ length: 12 }, (_, index) => (
                  <div className="sp-stat-card sp-stat-placeholder" key={index} aria-hidden="true">
                    <SkeletonLine className="sp-stat-placeholder-label" />
                    <SkeletonLine className="sp-stat-placeholder-value" />
                  </div>
                ))}
              </div>
            ) : statsError !== null ? (
              <ErrorState title={t("portalStats.error")} desc={statsError} className="sp-stats-hint sp-stats-error"
                onRetry={() => setStatsRetry(current => current + 1)} />
            ) : stats.length === 0 ? (
              <EmptyState title={t("portalStats.empty")} desc="" className="sp-stats-hint" />
            ) : (
              <div className="sp-stats-grid">
                {stats.map((item) => (
                  <div key={item.label} className="sp-stat-card">
                    <div className="sp-stat-label">
                      <PortalStatIcon label={item.label} />
                      {portalStatLabel(item.label, t)}
                    </div>
                    <div className="sp-stat-num">{item.value}</div>
                  </div>
                ))}
              </div>
            )}
          </section>
          {publicAccessReady && onOpenModule && (
            <>
              <SessionDashboard />
              <PortalShortcuts modules={availableModules} onOpen={onOpenModule}
                onDevelop={canDevelop ? toggleDevelopment : undefined} />
            </>
          )}
        </>
      )}
    </div>
  );
}
