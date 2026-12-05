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

import { VITE_API_MODE } from "../config/apiMode.ts";
import { useTranslation } from "react-i18next";
import { Fragment, type ReactNode, useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import { Icon } from "./ui.tsx";
import { Button, EmptyState, ErrorState, Input, LoadingState, SkeletonLine } from "../ui/index.ts";
import { ActionErrorBanner } from "./common/ActionErrorBanner.tsx";
import { getPortalStats, type PortalStatItem } from "../api/portal.ts";
import { getPortalRecommendations } from "../api/hotKeywords.ts";
import {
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
} from "../api/aiAskExecution.ts";
import { executionWasInterrupted } from "../api/aiAskExecutionSummary.ts";
import type { DevelopmentAnswer } from "../api/indicatorDevelopment.ts";
import { IndicatorDevelopmentResult } from "./IndicatorDevelopmentResult.tsx";
import { AiAskExecutionPanel } from "./AiAskExecutionPanel.tsx";
import { useAppearance } from "../appearance/AppearanceProvider.tsx";
import { DataOrb } from "./portal/orb/DataOrb.tsx";
import { resolveDataOrbStatus } from "./portal/resolveDataOrbStatus.ts";
import { clearCompletedAsk, readCompletedAsk, saveCompletedAsk } from "./portal/aiAskHistory.ts";
import { askCandidateTarget, selectVerifiedCitedCandidates } from "./aiAskSources.ts";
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

export interface SearchPortalPageProps {
  onNavigate?:
    | ((target: SearchNavigationTarget, term: string) => void)
    | undefined;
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

const MAX_MATCHED_FIELD_LABELS = 2;

function formatMatchedField(item: SearchResultItem): string {
  const parts = (item.matchedFields || [])
    .filter((match) => match?.label && match?.value)
    .slice(0, MAX_MATCHED_FIELD_LABELS)
    .map((match) => `${match.label} ${match.value}`);
  return parts.length ? `命中：${parts.join(" / ")}` : "";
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
  loading: boolean;
  failed: boolean;
  response: RagRecommendationsResponse | null;
  searchedAssetIds: ReadonlySet<number>;
  term: string;
  onNavigate: ((target: SearchNavigationTarget, term: string) => void) | undefined;
}

function RagRecommendationsSection({
  loading,
  failed,
  response,
  searchedAssetIds,
  term,
  onNavigate,
}: RagRecommendationsSectionProps) {
  if (response?.status === "disabled") return null;

  if (
    failed ||
    response?.status === "unavailable" ||
    (response?.status === "degraded" && response.recommendations.length === 0)
  ) {
    return (
      <div className="sp-rag-unavailable" role="status">
        相关资产推荐暂不可用，关键词搜索不受影响。
      </div>
    );
  }

  if (loading && !response) {
    return (
      <div className="sp-rag-loading" role="status" aria-label="正在加载相关资产推荐">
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

  return (
    <section className="sp-rag-group" aria-label="相关资产推荐">
      <div className="sp-group-head">
        <span className="sp-group-title">相关资产推荐</span>
        <span className="sp-group-count">{recommendations.length} 条</span>
      </div>
      {response.status === "degraded" ? (
        <div className="sp-rag-unavailable" role="status">
          部分推荐暂不可用，以下结果已通过目录校验。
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
                  <span className="sp-rag-hit-type">{item.assetType === "field" ? "字段" : "数据表"}</span>
                </span>
                {item.displayName && item.displayName !== item.name ? (
                  <span className="sp-rag-hit-name">{item.name}</span>
                ) : null}
                {item.description ? <span className="sp-rag-hit-desc">{item.description}</span> : null}
                {item.relatedTable ? (
                  <span className="sp-rag-hit-table">所属表：{item.relatedTable.displayName || item.relatedTable.name}</span>
                ) : null}
                {item.evidence.length ? (
                  <span className="sp-rag-hit-evidence">匹配依据：{item.evidence.join("、")}</span>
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
  const link = safeCatalogLink(result.sourceLink);
  const isReportCount = result.metric === "report_count";
  const assetType = isReportCount ? "报表资产" : "数据表";
  const metricLabel = isReportCount ? "个报表资产" : "张表";
  const sourceLabel = isReportCount ? "DAP 报表资产目录" : "DAP 数据资产目录";
  const linkLabel = isReportCount ? "查看全部报表资产" : "查看筛选后的全部资产";
  const filterSummary = result.filters.map((filter) =>
    `${filter.displayName || filter.dimension}=${filter.value}`,
  ).join("；");
  return (
    <section className="sp-ai-statistic" aria-label="确定性统计结果">
      <div className="sp-ai-statistic-head">
        <strong>{result.value} {metricLabel}</strong>
        <span>{result.complete ? "完整统计" : "部分统计"}</span>
      </div>
      <p>资产类型：{assetType}</p>
      <p>数据来源：{sourceLabel}</p>
      <p>统计范围：{filterSummary || "全量目录"}</p>
      {link ? <a className="sp-ai-statistic-link" href={link}>{linkLabel}</a> : null}
    </section>
  );
}
interface AiAskSectionProps {
  query: string;
  loading: boolean;
  error: string;
  response: AiAskResponse | null;
  developmentAnswer: DevelopmentAnswer | null;
  developmentRun: boolean;
  executionEvents: AiAskExecutionEvent[];
  executionStatus: AiAskExecutionStatus | null;
  protocolError: boolean;
  executionRunId: number;
  onRetry: () => void;
  onCancel: () => void;
  onNavigate: ((target: SearchNavigationTarget, term: string) => void) | undefined;
}

function AiAskSection({
  query,
  loading,
  error,
  response, developmentAnswer, developmentRun,
  executionEvents,
  executionStatus,
  protocolError,
  executionRunId,
  onRetry,
  onCancel,
  onNavigate,
}: AiAskSectionProps) {
  const { t } = useTranslation();
  if (!query) return null;
  const responseFailure = !response?.metadataCount && response?.status === "retrieval_unavailable"
    ? response.reasonCode === "retrieval_timeout"
      ? "资产检索超时，无法基于目录回答；传统搜索不受影响。"
      : response.reasonCode === "llm_timeout" ? "问答超过单次总时限。" : "资产检索暂不可用，无法确认候选资产；传统搜索不受影响。"
    : !response?.metadataCount && response?.status === "generation_unavailable"
      ? response.reasonCode === "llm_daily_quota_exceeded"
        ? "今日 AI 问答次数已用完，请明日再试。"
        : response.reasonCode === "llm_quota_unavailable"
          ? "每日 AI 问答额度服务暂不可用，请稍后重试。"
          : response.reasonCode === "llm_timeout"
            ? "模型生成超时，未生成回答；不会把未筛选候选当作答案。"
            : "模型暂不可用，未生成回答；不会把未筛选候选当作答案。"
      : !response?.metadataCount && response?.status === "ambiguous_scope"
        ? response.answer || "无法从当前目录唯一确认统计范围，请明确主题域或数据分层后重试。"
        : !response?.metadataCount && response?.status === "metadata_count_unavailable"
          ? response.answer || "当前 DAP 目录统计暂不可用，未返回统计值；请稍后重试。"
          : "";
  const developmentFailure = developmentRun && response?.status === "generation_unavailable"
    ? response.reasonCode === "llm_timeout" ? t("development.timeout")
      : response.reasonCode === "llm_unavailable" ? t("development.unavailable") : ""
    : "";
  const failureMessage = error || developmentFailure || responseFailure;
  const sourceCandidates = response
    ? selectVerifiedCitedCandidates(response.candidates, response.citations)
    : [];
  return (
    <section className="sp-ai-group" aria-label="AI 问答结果">
      <div className="sp-group-head">
        <span className="sp-group-title">{developmentRun ? t("development.mode") : "AI 回答"}</span>
        <span className="sp-group-count">{developmentRun ? t("development.singleTurn") : VITE_API_MODE === "mock"
          ? "模拟演示 · 非真实 AI 回答" : "单轮问答 · 基于已校验资产元数据"}</span>
      </div>
      {loading ? null : failureMessage ? (
        <div className="sp-ai-state sp-ai-error" role={executionStatus === "cancelled" ? "status" : "alert"}>
          <span>{error
            ? executionStatus === "cancelled" ? error : `AI 问答请求失败：${error}`
            : failureMessage}</span>
          {executionStatus !== "cancelled" ? (
            <Button variant="tertiary" type="button" className="sp-ai-retry" onClick={onRetry}>
              重试
            </Button>
          ) : null}
        </div>
      ) : null}
      <AiAskExecutionPanel
        developmentRun={developmentRun}
        events={executionEvents}
        status={executionStatus}
        runId={executionRunId}
        loading={loading}
        response={response}
        protocolError={protocolError}
        query={query}
        onCancel={onCancel}
      />
      {!developmentAnswer && <div className="sp-ai-question">问题：{query}</div>}
      {!loading && !failureMessage && developmentAnswer && <IndicatorDevelopmentResult answer={developmentAnswer} />}
      {loading || failureMessage ? null : response ? (
        <>
          {response.status === "answered" && response.resultsTruncated ? (
            <div className="sp-ai-state" role="status">候选范围受限，已核实本题所需的目录证据。</div>
          ) : response.retrievalStatus === "degraded" ? (
            <div className="sp-ai-state" role="status">检索部分降级；下方仅展示通过当前 DAP 目录校验的候选资产。</div>
          ) : null}
          {response.statisticalResult ? <AiAskStatisticalCard result={response.statisticalResult} /> : null}
          {response.status === "insufficient_evidence" ? (
            <div className="sp-ai-state" role="status">{response.answer}</div>
          ) : response.status === "partial_answer" ? (
            <>
              <div className="sp-ai-state" role="status">
                {response.resultsTruncated
                  ? "部分回答：本次有界检索结果可能不完整；请核对下方已验证候选。"
                  : "部分回答：仅找到相关线索，尚不足以直接确认问题结论。"}
              </div>
              <div className="sp-ai-summary" aria-label="AI 部分回答">{response.answer}</div>
            </>
          ) : !response.metadataCount && response.answer.trim() ? (
            <div className="sp-ai-summary" aria-label="AI 回答摘要">{response.answer}</div>
          ) : null}
          {sourceCandidates.length ? (
            <section className="sp-ai-candidates" aria-label="已核实引用来源">
              <div className="sp-group-head">
                <span className="sp-group-title">已核实引用来源</span>
                <span className="sp-group-count">{sourceCandidates.length} 条</span>
              </div>
              <div className="sp-ai-list">
                {sourceCandidates.map((item) => {
                  const isField = item.assetType === "field";
                  const isTableOrField = item.assetType === "table" || isField;
                  const typeLabel = item.assetType === "report" ? "报表"
                    : item.assetType === "indicator" ? "指标"
                      : item.assetType === "api" ? "API"
                        : isField ? "字段" : "数据表";
                  const title = isTableOrField
                    ? isField ? item.fieldDisplayName || item.fieldName || "" : item.tableDisplayName || item.tableName || ""
                    : item.displayName;
                  const stableName = isTableOrField
                    ? isField ? item.fieldName || item.name : item.tableName || item.name
                    : item.name;
                  const description = isTableOrField
                    ? isField ? item.fieldDescription || "" : item.tableDescription || ""
                    : item.description;
                  const target = askCandidateTarget(item);
                  return (
                    <Button
                      key={target.id}
                      variant="tertiary"
                      type="button"
                      className="sp-ai-candidate"
                      aria-label={`查看${typeLabel}详情：${stableName}`}
                      onClick={() => onNavigate?.(target, query)}
                    >
                      <span className="sp-ai-candidate-main">
                        <span className="sp-ai-candidate-heading">
                          <span className="sp-ai-candidate-title">{title}</span>
                          <span className="sp-ai-candidate-type">{typeLabel}</span>
                          <span className={`sp-ai-candidate-relevance ${item.relevance === "direct" ? "direct" : "related"}`}>
                            {item.relevance === "direct" ? "直接相关" : "相关线索 · 非直接结论"}
                          </span>
                          <span className="sp-ai-candidate-verified">已核实引用</span>
                        </span>
                        <span className="sp-ai-candidate-name mono">{stableName}</span>
                        {isField ? <span className="sp-ai-candidate-meta">所属表：{item.tableDisplayName || item.tableName}（{item.tableName}）</span> : null}
                        {description ? <span className="sp-ai-candidate-desc">目录信息：{description}</span> : null}
                        <span className="sp-ai-candidate-meta">目录范围：{[item.domain, item.layer].filter(Boolean).join(" / ") || "未登记"}</span>
                        <span className="sp-ai-candidate-evidence">证据来源：DAP 资产目录 · {item.matchReason}</span>
                      </span>
                      <span className="sp-hit-go" aria-hidden="true"><Icon name="arrow" size={14} /></span>
                    </Button>
                  );
                })}
              </div>
            </section>
          ) : null}
        </>
      ) : null}
    </section>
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
  const [statsError, setStatsError] = useState<string | null>(null);
  const [result, setResult] = useState<SearchResult | null>(null);
  const [recommendations, setRecommendations] = useState<RagRecommendationsResponse | null>(null);
  const [recommendationsLoading, setRecommendationsLoading] = useState(false);
  const [recommendationsError, setRecommendationsError] = useState(false);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [searchedTerm, setSearchedTerm] = useState("");
  const [activeResultTab, setActiveResultTab] = useState<PortalResultTab>("search");
  const [resultScrollRequest, setResultScrollRequest] = useState(0);
  const [aiAvailable, setAiEnabled] = useState<boolean | null>(null);
  const [developmentAllowed, setDevelopmentAllowed] = useState(false);
  const [developmentMode, setDevelopmentMode] = useState(false);
  const [developmentDenied, setDevelopmentDenied] = useState(false);
  const developmentRun = useRef(false);
  const [developmentScope, setDevelopmentScope] = useState<AiAskAvailability["indicatorDevelopmentScope"]>();
  const submittedQuestion = useRef("");
  const [developmentAnswer, setDevelopmentAnswer] = useState<DevelopmentAnswer | null>(null);
  const aiEnabled = aiAvailable === true;
  const [aiQuery, setAiQuery] = useState("");
  const [aiResponse, setAiResponse] = useState<AiAskResponse | null>(null);
  const [aiLoading, setAiLoading] = useState(false);
  const [aiError, setAiError] = useState("");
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
    return filterPortalExamples(hotKeywords, "ai_example").map((item) => ({
      key: String(item.id), question: item.keyword,
    }));
  }, [hotKeywords]);
  const primaryAskExample = askExamples[0]?.question ?? "";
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
      ...askExamples.map((item) => t("portalSearch.placeholderAskPrefix", { example: item.question })),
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
        const top = results.getBoundingClientRect().top - scrollContainer.getBoundingClientRect().top + scrollContainer.scrollTop - 14;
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
      window.history.replaceState(window.history.state, "", nextUrl);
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

  const lastResetRequestRef = useRef(resetRequest);

  useEffect(() => {
    if (resetRequest === undefined || resetRequest === lastResetRequestRef.current) return;
    lastResetRequestRef.current = resetRequest;
    clearSearch(DEFAULT_PORTAL_SCOPE);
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
    clearCompletedAsk();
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
        setSearchError(
          error instanceof Error ? error.message : "搜索失败，请稍后再试。",
        );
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

  const runAiAsk = (rawQuery = query, asDevelopment = developmentMode): void => {
    const question = String(rawQuery ?? "").trim();
    if (!publicAccessReady || !aiEnabled || (asDevelopment && !developmentAllowed)) return;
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
    const seq = ++aiRequestSeq.current;
    aiAbortController.current?.abort();
    const controller = new AbortController();
    aiAbortController.current = controller;
    setQuery(question);
    submittedQuestion.current = question;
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
    )
      .then(({ response, status }) => {
        if (seq !== aiRequestSeq.current) return;
        aiAbortController.current = null;
        if (response && "development" in response) setDevelopmentAnswer(response);
        else setAiResponse(response);
        setAiLoading(false);
        setAiExecutionStatus(status);
        if (status === "completed" && !asDevelopment) saveCompletedAsk(askHistoryOwner, question, scope, events);
        if (status === "cancelled") setAiError(asDevelopment ? t("development.cancelled") : "问答已取消。");
        requestResultScroll();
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
          setAiError("问答已取消。");
          setAiExecutionStatus("cancelled");
          return;
        }
        setAiProtocolError(error instanceof AiAskExecutionContractError);
        const message = error instanceof Error ? error.message : "AI 问答暂不可用，请重试。";
        setAiError(
          error instanceof AiAskExecutionContractError
            ? `问答进度事件解析失败（前端事件契约，不代表后端检索失败）：${message}`
            : message,
        );
        setAiExecutionStatus("failed");
        requestResultScroll();
      });
  };

  const cancelAiAsk = (): void => {
    if (!aiAbortController.current) return;
    aiRequestSeq.current += 1;
    aiAbortController.current.abort();
    aiAbortController.current = null;
    setAiLoading(false);
    setAiError(developmentRun.current ? t("development.cancelled") : "问答已取消。");
    setAiExecutionStatus("cancelled");
    requestResultScroll();
  };

  const discardDevelopment = () => {
    setDevelopmentAllowed(false);
    if (developmentMode || developmentRun.current) {
      resetSearchState();
      setDevelopmentMode(false);
    }
  };
  const onCapability = useEffectEvent((status?: AiAskAvailability) => {
    const enabled = status?.enabled === true;
    const allowed = status?.indicatorDevelopment === true;
    const scope = status?.indicatorDevelopmentScope;
    setAiEnabled(enabled);
    if (!allowed || scope !== developmentScope) discardDevelopment();
    if (scope !== developmentScope) {
      hotKeywordsRequest.current += 1;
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

  useEffect(() => {
    if (!publicAccessReady) {
      onCapability();
      setAiEnabled(null);
      return;
    }
    let controller: AbortController | undefined;
    let timer: number | undefined;
    function refresh() {
      window.clearTimeout(timer);
      controller?.abort();
      const request = new AbortController();
      controller = request;
      void getAiAskAvailability(request.signal).then(status => {
        if (request.signal.aborted) return;
        onCapability(status);
      }).catch(() => {
        if (!request.signal.aborted) onCapability();
      }).finally(() => {
        if (!request.signal.aborted) timer = window.setTimeout(refresh, 15000);
      });
    }
    function leave() {
      controller?.abort();
      window.clearTimeout(timer);
      onLeave();
    }
    function onVisibility() {
      if (document.hidden) leave();
      else refresh();
    }
    refresh();
    window.addEventListener("pageshow", refresh);
    window.addEventListener("focus", refresh);
    window.addEventListener("pagehide", leave);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearTimeout(timer);
      controller?.abort();
      window.removeEventListener("pageshow", refresh);
      window.removeEventListener("focus", refresh);
      window.removeEventListener("pagehide", leave);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [publicAccessReady]);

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
  }, [availableModules, publicAccessReady]);

  useEffect(() => {
    let cancelled = false;
    if (!publicAccessReady) {
      setHotKeywords([]);
      setRecommendationGroups([]);
      return () => {
        cancelled = true;
      };
    }

    const requestId = ++hotKeywordsRequest.current;
    getPortalRecommendations(developmentAllowed)
      .then(({ items, groups }) => {
        if (cancelled || requestId !== hotKeywordsRequest.current) return;
        setHotKeywords(items);
        setRecommendationGroups(groups);
      })
      .catch(() => {
        // Recommendations are optional: a failed request must not block search.
        if (cancelled || requestId !== hotKeywordsRequest.current) return;
        setHotKeywords([]);
        // Keep previously loaded settings so a temporary refresh failure cannot
        // turn a hidden group back on.
      });

    return () => {
      cancelled = true;
    };
  }, [publicAccessReady, developmentAllowed, developmentScope]);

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
    if (activeQuery) {
      runSearch(activeQuery, nextScope);
      return;
    }
    syncSearchUrl("", nextScope);
  };

  const handleNavigate = (
    itemOrGroup: SearchNavigationTarget,
    term: string,
  ): void => {
    onNavigate?.(itemOrGroup, term);
  };

  const hasResult = result !== null && !searchLoading && !searchError;
  const groups = hasResult && result ? result.groups : [];
  const hasSubmittedQuery = Boolean(searchedTerm || aiQuery);
  const orbStatus = resolveDataOrbStatus({
    aiActive: activeResultTab === "ai" && Boolean(publicAccessReady && aiEnabled && aiQuery),
    aiLoading,
    aiExecutionStatus,
    aiExecutionEvents,
    typing: inputTyping && effectiveEffects !== "off",
    focused: inputFocused,
  });
  const searchTabStatus = searchLoading ? "搜索中" : searchError ? "搜索失败" : searchedTerm ? "已搜索" : "未搜索";
  const aiProgressInterrupted = executionWasInterrupted(aiExecutionStatus, aiExecutionEvents, aiProtocolError);
  const aiTabStatus = aiExecutionStatus === "running" ? t("askExecution.overall.running")
    : aiExecutionStatus === "cancelled" ? t("askExecution.statuses.cancelled")
      : aiProgressInterrupted ? t("askExecution.overall.interrupted")
        : aiExecutionStatus === "failed" ? t("askExecution.overall.failed")
          : aiExecutionStatus === "completed" ? t("askExecution.statuses.completed") : t("askExecution.overall.idle");
  const searchedAssetIds = new Set(
    groups
      .flatMap((group) => group.items.map((item) => item.assetId))
      .filter((assetId): assetId is number => Number.isInteger(assetId) && Number(assetId) > 0),
  );

  const hasQueryText = Boolean(query.trim());
  const askBusy = aiLoading && query.trim() === aiQuery && hasQueryText;
  const effectiveSearchPlaceholder = !hasQueryText && typewriterText ? typewriterText : staticSearchPlaceholder;

  const recommendationContent: Record<RecommendationType, ReactNode> = {
    ai_example: aiEnabled && askExamples.length > 0 ? (
      <RecommendationGroup label={t("recommendations.ai_example")} icon="book">
        {askExamples.map((item) => (
          <Button type="button" key={item.key} variant="tertiary" className="sp-ask-pill"
            disabled={aiLoading && !developmentRun.current && aiQuery === item.question}
            onClick={() => runAiAsk(item.question, false)}>
            <span>{item.question}</span>
          </Button>
        ))}
      </RecommendationGroup>
    ) : null,
    indicator_development: aiEnabled && developmentAllowed ? (
      <RecommendationGroup label={t("recommendations.indicator_development")} icon="layers">
        <Button type="button" variant="tertiary" className="sp-ask-pill sp-mode-toggle"
          aria-pressed={developmentMode} onClick={() => {
            if (aiQuery || searchedTerm) resetSearchState();
            setDevelopmentDenied(false);
            setDevelopmentMode(!developmentMode);
            inputRef.current?.focus();
          }}>{t("recommendations.customGoal")}</Button>
        {developmentExamples.map((item) => (
          <Button type="button" key={item.id} variant="tertiary" className="sp-ask-pill"
            disabled={aiLoading && developmentRun.current && aiQuery === item.keyword}
            onClick={() => runAiAsk(item.keyword, true)}>{item.keyword}</Button>
        ))}
      </RecommendationGroup>
    ) : null,
    hot_keyword: hotTags.length > 0 ? (
      <RecommendationGroup label={t("recommendations.hot_keyword")} icon="up">
        {hotTags.map((item) => (
          <Button type="button" key={item.id} variant="tertiary" className="sp-hot-item"
            onClick={() => pickHot(item.keyword)}>
            <span className={isMonospaceHotKeyword(item.keyword) ? "mono" : ""}>{item.keyword}</span>
          </Button>
        ))}
      </RecommendationGroup>
    ) : null,
  };

  return (
    <div className={`search-portal${searchedTerm || aiQuery ? " has-search-results" : ""}`}>
      <div className="sp-hero">
        <div className="sp-orb-stage">
          <DataOrb className="sp-data-orb" status={orbStatus} effects={effectiveEffects} theme={theme} pulseKey={pulseKey} />
        </div>
        <div className="sp-hero-copy">
          <h1>{heroTitle}</h1>
          {heroSubtitle ? <p>{heroSubtitle}</p> : null}
        </div>
      </div>

      <div className="sp-search-wrap">
        <div className="sp-searchbox">
          <div className="sp-search-field">
            <span className="sp-ico" aria-hidden="true">
              <Icon name="search" size={20} />
            </span>
            <Input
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
                // Safari can report isComposing=false for the Enter that commits the candidate.
                if (event.key === "Enter" && !event.nativeEvent.isComposing && event.keyCode !== 229) doSearch();
              }}
              placeholder={developmentMode ? t("recommendations.goalHint") : effectiveSearchPlaceholder}
              aria-label={t("portalSearch.inputAriaLabel")}
              aria-describedby={emptyAskPromptVisible && aiEnabled ? "sp-ask-empty-hint" : undefined}
              autoFocus
            />
          </div>
          <div className="sp-search-actions">
            <Button
              variant="primary"
              type="button"
              className="sp-search-btn"
              aria-label={t("portalSearch.searchButton")}
              aria-busy={searchLoading}
              onClick={doSearch}
            >
              <span>{t("portalSearch.searchButton")}</span>
              <span className="sp-action-mark" aria-hidden="true"><Icon name="arrow" size={15} /></span>
            </Button>
            {aiEnabled ? (
              <Button
                variant={hasQueryText ? "primary" : "tertiary"}
                type="button"
                className={`sp-ask-btn${hasQueryText ? " sp-ask-btn-active" : " sp-ask-btn-idle"}`}
                data-ask-state={hasQueryText ? "active" : "idle"}
                aria-label={t("portalSearch.askAiButton")}
                aria-busy={askBusy}
                disabled={askBusy}
                onClick={() => runAiAsk(query)}
              >
                <span className="sp-action-mark" aria-hidden="true">✦</span>
                <span>{t("portalSearch.askAiButton")}</span>
              </Button>
            ) : null}
          </div>
        </div>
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
        {recommendationGroups.map(({ itemType, visible }) => visible && recommendationContent[itemType]
          ? <Fragment key={itemType}>{recommendationContent[itemType]}</Fragment>
          : null)}
      </div>

      {hasSubmittedQuery ? (
        <div className="sp-results" ref={resultContainerRef} aria-live="polite">
          <div
            className="sp-result-tabs"
            role="tablist"
            aria-label="搜索与问答结果"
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
              <span>搜索结果</span><span className="sp-result-tab-status">{searchTabStatus}</span>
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
              <span>AI 问答</span><span className="sp-result-tab-status">{aiEnabled || aiQuery ? aiTabStatus : "暂不可用"}</span>
            </Button>
          </div>
          <div className="sp-result-panel sp-search-panel" role="tabpanel" id="sp-search-panel" aria-labelledby="sp-search-tab" hidden={activeResultTab !== "search"}>
            {searchedTerm ? (
              <>
                <div className="sp-panel-query">搜索问题：{searchedTerm}</div>
          {!searchLoading && !searchError && result?.partial ? (
            <ActionErrorBanner title="搜索结果不完整" message="部分模块暂时不可用，以下仅展示已成功查询的结果，请重新搜索。" />
          ) : null}
          {searchLoading ? (
            <LoadingState
              title={`正在搜索 “${searchedTerm}”...`}
              desc=""
              label="正在搜索"
              className="sp-result-loading"
            />
          ) : searchError ? (
            <ErrorState title={searchError} desc="" className="sp-result-error" />
          ) : groups.length === 0 ? (
            <div className="sp-empty">
              <div className="sp-empty-ic">
                <Icon name="inbox" size={26} />
              </div>
              <EmptyState
                title={result?.partial ? "已查询模块暂无匹配" : "没有找到精确匹配的资产"}
                desc={result?.partial ? "部分模块加载失败，当前无法确认完整搜索结果。" : `没有与 “${searchedTerm}” 相关的资产、系统、字段、词根、指标、报表、API、码值表或下游推送。`}
                className="sp-empty-adapter"
              />
              {!result?.partial && aiEnabled ? (
                <Button
                  variant="primary"
                  className="sp-empty-ai-action"
                  type="button"
                  aria-label="问 AI 找资产"
                  disabled={aiLoading}
                  onClick={() => runAiAsk(searchedTerm)}
                >
                  问 AI 找资产
                </Button>
              ) : null}
              <Button
                variant="primary"
                className="sp-empty-action"
                type="button"
                aria-label="清空搜索"
                onClick={() => clearSearch(scope)}
              >
                清空搜索
              </Button>
            </div>
          ) : (
            <>
              <div className="sp-business-group-title">资产搜索结果</div>
              <div className="sp-result-summary">
                {result?.partial ? "已加载" : "共"} <b>{result?.total}</b> 条结果，匹配 “{searchedTerm}”
                {result?.expandedTerms?.length ? (
                  <span className="sp-result-expansion">
                    （已按同义词/别名扩展：{result.expandedTerms.join("、")}）
                  </span>
                ) : null}
              </div>
              {groups.map((group) => (
                <div key={group.type} className="sp-group">
                  <div className="sp-group-head">
                    <span className="sp-group-title">{group.label}</span>
                    <span className="sp-group-count">
                      {group.hasMore
                        ? `已显示 ${group.items.length} / ${group.count} 条`
                        : `${group.count} 条`}
                    </span>
                  </div>
                  <div className="sp-group-list">
                    {group.items.map((item) => (
                      <Button
                        variant="tertiary"
                        type="button"
                        key={item.assetId ?? item.id}
                        className="sp-hit"
                        onClick={() => handleNavigate(item, searchedTerm)}
                      >
                        <span className="sp-hit-main">
                          <span className="sp-hit-title mono">
                            {item.title}
                          </span>
                          <span className="sp-hit-sub">
                            {item.subtitle}
                            {item.category ? ` · ${item.category}` : ""}
                          </span>
                        </span>
                        {item.meta || formatMatchedField(item) ? (
                          <span className="sp-hit-facts">
                            {item.meta ? (
                              <span className="sp-hit-meta">{item.meta}</span>
                            ) : null}
                            {formatMatchedField(item) ? (
                              <span className="sp-hit-match">
                                {formatMatchedField(item)}
                              </span>
                            ) : null}
                          </span>
                        ) : null}
                        <span className="sp-hit-go">
                          <Icon name="arrow" size={14} />
                        </span>
                      </Button>
                    ))}
                  </div>
                  {group.hasMore === true ? (
                    <Button
                      variant="tertiary"
                      type="button"
                      className="sp-group-more"
                      aria-label={`查看全部${group.label}结果`}
                      onClick={() => handleNavigate(group, searchedTerm)}
                    >
                      查看全部 {group.count} 条
                      <Icon name="arrow" size={13} />
                    </Button>
                  ) : null}
                </div>
              ))}
            </>
          )}
          {!searchLoading && !searchError ? (
            <RagRecommendationsSection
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
                <p>{query.trim() ? `尚未对“${query.trim()}”执行传统搜索。` : "尚未输入要搜索的问题。"}</p>
                <Button variant="tertiary" type="button" className="sp-panel-action" disabled={!query.trim()} onClick={doSearch}>
                  搜索当前问题
                </Button>
              </div>
            )}
          </div>
          <div className="sp-result-panel sp-ai-panel" role="tabpanel" id="sp-ai-panel" aria-labelledby="sp-ai-tab" hidden={activeResultTab !== "ai"}>
            {aiQuery ? (
              <>
                {!developmentRun.current && <div className="sp-panel-query">问答问题：{aiQuery}</div>}
                <AiAskSection
                  query={aiQuery}
                  loading={aiLoading}
                  error={aiError}
                  developmentAnswer={developmentAnswer}
                  developmentRun={developmentRun.current}
                  response={aiResponse}
                  executionEvents={aiExecutionEvents}
                  executionStatus={aiExecutionStatus}
                  protocolError={aiProtocolError}
                  executionRunId={aiExecutionRunId}
                  onRetry={() => runAiAsk(aiQuery)}
                  onCancel={cancelAiAsk}
                  onNavigate={handleNavigate}
                />
              </>
            ) : (
              <div className="sp-tab-empty">
                {aiEnabled ? (
                  <>
                    <p>{query.trim() ? `尚未对“${query.trim()}”发起 AI 问答。` : "尚未输入要问的问题。"}</p>
                    <Button variant={hasQueryText ? "primary" : "tertiary"} type="button" className="sp-panel-action" disabled={askBusy} onClick={() => runAiAsk(query)}>
                      {t("portalSearch.startAskAiButton")}
                    </Button>
                  </>
                ) : <p>AI 问答暂不可用，传统搜索仍可使用。</p>}
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="sp-stats">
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
            <ErrorState title={t("portalStats.error")} desc={statsError} className="sp-stats-hint sp-stats-error" />
          ) : stats.length === 0 ? (
            <EmptyState title={t("portalStats.empty")} desc="" className="sp-stats-hint" />
          ) : (
            <div className="sp-stats-grid">
              {stats.map((item) => (
                <div key={item.label} className="sp-stat-card">
                  <div className="sp-stat-label">{item.label}</div>
                  <div className="sp-stat-num">{item.value}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
