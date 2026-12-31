import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const searchPagePath = fileURLToPath(new URL("./SearchPortalPage.tsx", import.meta.url));
const searchStylesPath = fileURLToPath(new URL("../styles/search.css", import.meta.url));
const executionPanelPath = fileURLToPath(new URL("./AiAskExecutionPanel.tsx", import.meta.url));
const stepDetailPath = fileURLToPath(new URL("./StepDetail.tsx", import.meta.url));
const stepSummaryPath = fileURLToPath(new URL("./StepSummary.tsx", import.meta.url));
const stepGroupingPath = fileURLToPath(new URL("./aiAskStepSummary.ts", import.meta.url));
const executionStylesPath = fileURLToPath(new URL("../styles/aiAskExecution.css", import.meta.url));
const executionApiPath = fileURLToPath(new URL("../api/aiAskExecution.ts", import.meta.url));

test("empty search results expose a clear action that preserves scope and focus", async () => {
  const [source, styles] = await Promise.all([
    readFile(searchPagePath, "utf8"),
    readFile(searchStylesPath, "utf8"),
  ]);

  assert.match(source, /const noMatches = result\?\.total === 0;/);
  assert.match(source, /browseOnly=\{noMatches && !result\?\.partial\}/);
  assert.match(source, /<EmptyState[\s\S]*?title=\{t\(result\?\.partial \? "portalSearch\.results\.partialEmptyTitle" : "portalSearch\.results\.emptyTitle"\)\}/);
  assert.match(source, /!result\.partial && aiEnabled && query === searchedTerm/);
  assert.match(source, /aria-label=\{t\("portalSearch\.askAiFindAssetButton"\)\}/);
  assert.match(source, /onClick=\{\(\) => runAiAsk\(searchedTerm\)\}/);
  assert.match(source, /className="sp-empty-action"/);
  assert.match(source, /aria-label=\{t\("portalSearch\.clearSearchButton"\)\}/);
  assert.match(source, /onClick=\{\(\) => clearSearch\(scope\)\}/);
  assert.match(source, /const clearSearch = \(nextScope = scope\) => \{/);
  assert.match(source, /resetSearchState\(nextScope\);/);
  assert.match(source, /setScope\(preservedScope\);/);
  assert.match(source, /searchParams\.delete\("q"\);/);
  assert.match(source, /searchParams\.set\("scope", nextScope\);/);
  assert.match(source, /syncSearchUrl\("", preservedScope\);/);
  assert.match(source, /inputRef\.current\?\.focus\(\);/);
  assert.match(styles, /\.sp-empty-action \{ margin: 16px auto 0; \}/);
});

test("clicking the header brand on the portal home resets search state, scope, and URL params", async () => {
  const [source, appSource, moduleContentSource] = await Promise.all([
    readFile(searchPagePath, "utf8"),
    readFile(fileURLToPath(new URL("../App.tsx", import.meta.url)), "utf8"),
    readFile(fileURLToPath(new URL("./app/ModuleContent.tsx", import.meta.url)), "utf8"),
  ]);

  assert.match(appSource, /const \[portalResetRequest, setPortalResetRequest\] = useState\(0\);/);
  assert.match(appSource, /if \(nextModule === "portal"\) \{\s*setPortalResetRequest\(\(current\) => current \+ 1\);\s*\}/);
  assert.match(appSource, /onGoHome=\{\(\) => switchModule\("portal"\)\}/);
  assert.match(moduleContentSource, /resetRequest=\{context\.portalResetRequest\}/);
  assert.match(source, /if \(resetRequest === undefined \|\| resetRequest === lastResetRequestRef\.current\) return;/);
  assert.match(source, /lastResetRequestRef\.current = resetRequest;/);
  assert.match(source, /clearSearch\(DEFAULT_PORTAL_SCOPE\);/);
});

test("asset search results use stable asset IDs for their rendered keys", async () => {
  const source = await readFile(searchPagePath, "utf8");

  assert.match(source, /key=\{item\.assetId \?\? `\$\{item\.id\}:\$\{index\}`\}/);
});

test("Portal Search uses only DAP UI adapters for controls and feedback", async () => {
  const source = await readFile(searchPagePath, "utf8");

  assert.match(source, /from "\.\.\/ui\/index\.ts"/);
  assert.doesNotMatch(source, /@cloudflare\/kumo/);
  assert.match(source, /<Input[\s>]/);
  assert.match(source, /<Button[\s>]/);
  assert.match(source, /<LoadingState[\s>]/);
  assert.match(source, /<ErrorState[\s>]/);
  assert.match(source, /<EmptyState[\s>]/);
});

test("empty recovery remains separate from loading, error, and result branches", async () => {
  const source = await readFile(searchPagePath, "utf8");
  const loadingIndex = source.indexOf("searchLoading ?");
  const errorIndex = source.indexOf("searchError ?");
  const emptyIndex = source.indexOf('className="sp-empty"');
  const resultIndex = source.indexOf("sp-result-summary");

  assert.ok(loadingIndex >= 0, "loading state should remain explicit");
  assert.ok(errorIndex > loadingIndex, "error state should follow loading state");
  assert.ok(emptyIndex > errorIndex, "empty state should follow the error branch");
  assert.ok(resultIndex > emptyIndex, "successful results should remain after the empty branch");
});

test("truncated groups render 查看全部 from the formal hasMore flag", async () => {
  const source = await readFile(searchPagePath, "utf8");

  assert.match(source, /group\.hasMore === true \? \(/);
  assert.doesNotMatch(
    source,
    /group\.count > group\.items\.length \? \(/,
    "hasMore must not be inferred from count vs items",
  );
  assert.match(source, /className="sp-group-more"/);
  assert.match(source, /t\("portalSearch\.results\.viewAll", \{ count: group\.count \}\)/);
  assert.match(source, /t\("portalSearch\.results\.displayed", \{ visible: group\.items\.length, count: group\.count \}\)/);
});

test("查看全部 navigates the group with the searched keyword", async () => {
  const source = await readFile(searchPagePath, "utf8");

  assert.match(source, /onClick=\{\(\) => handleNavigate\(group, searchedTerm\)\}/);
  assert.match(source, /onNavigate\?\.\(itemOrGroup, term\)/);
  assert.match(source, /aria-label=\{t\("portalSearch\.results\.viewAllGroup", \{ group: searchTypeLabel\(group\.label, t\) \}\)\}/);
});

test("portal scope parsing is the shared whitelist parser", async () => {
  const source = await readFile(searchPagePath, "utf8");

  assert.match(source, /readPortalSearchParams/);
  assert.match(source, /readPortalSearchParams\(initialScopeKeys, initialSearchLocationRef\.current\)/);
  assert.match(source, /requestedScope && !validScopeKeys\.has\(requestedScope\) && availableModules\.length === 0/);
});

test("recommendations load independently, hide when empty or failed, and reuse search clicks", async () => {
  const source = await readFile(searchPagePath, "utf8");

  assert.match(source, /getPortalRecommendations\(canDevelop\)/);
  assert.match(source, /\.catch\(\(\) => \{/);
  assert.match(source, /setHotKeywords\(\[\]\)/);
  assert.match(source, /hotTags\.length > 0 \?/);
  assert.match(source, /onClick=\{\(\) => pickHot\(item\.keyword\)\}/);
  assert.match(source, /runSearch\(term, scope\)/);
  assert.doesNotMatch(source, /PORTAL_HOT_TAGS|订单|商品|会员|门店|库存|销售额/);
});

test("long recommendation chips wrap within their available width", async () => {
  const styles = await readFile(searchStylesPath, "utf8");

  assert.match(styles, /\.sp-hot-item[\s\S]*?max-width: 100%/);
  assert.match(styles, /overflow-wrap: anywhere/);
  assert.match(styles, /word-break: break-word/);
});

test("search result rows size from content instead of the Kumo control box", async () => {
  const [source, styles] = await Promise.all([
    readFile(searchPagePath, "utf8"),
    readFile(searchStylesPath, "utf8"),
  ]);

  // Kumo Button ships h-9 (36px) + w-max/shrink-0; list rows must release that box.
  const hitBlock = styles.match(/\.sp-hit \{[\s\S]*?\n\}/)?.[0] ?? "";
  assert.match(hitBlock, /height: auto/);
  assert.match(hitBlock, /width: 100%/);
  assert.match(hitBlock, /border-radius: 0/);
  assert.doesNotMatch(hitBlock, /height: 36px/);
  assert.match(styles, /\.sp-result-loading \{[^}]*max-width: 1200px/);
  assert.match(styles, /\.sp-results \{[^}]*max-width: 1200px/);
  assert.match(styles, /\.sp-hit-facts \{[\s\S]*?flex: 0 1 auto[\s\S]*?max-width: 56%/);
  assert.match(styles, /@media \(max-width: 860px\)[\s\S]*?\.sp-hit \{[\s\S]*?grid-template-columns/);

  // Metadata and matched fields travel together so they cannot crowd the arrow.
  assert.match(
    source,
    /<span className="sp-hit-facts">[\s\S]*?sp-hit-meta[\s\S]*?sp-hit-match[\s\S]*?<\/span>/,
  );
});

test("Ask AI button stays interactive on empty input, focuses the search box with guidance, highlights on input, and exposes verified example pills", async () => {
  const [source, styles, zhLocaleRaw, enLocaleRaw] = await Promise.all([
    readFile(searchPagePath, "utf8"),
    readFile(searchStylesPath, "utf8"),
    readFile(fileURLToPath(new URL("../i18n/locales/zh-CN/common.json", import.meta.url)), "utf8"),
    readFile(fileURLToPath(new URL("../i18n/locales/en-US/common.json", import.meta.url)), "utf8"),
  ]);
  const zhLocale = JSON.parse(zhLocaleRaw) as {
    portalSearch: {
      emptyAskPrompt: string;
      askExamples: Record<string, string>;
    };
  };
  const enLocale = JSON.parse(enLocaleRaw) as {
    portalSearch: {
      emptyAskPrompt: string;
      askExamples: Record<string, string>;
    };
  };

  // 1. Empty input no longer truly disables the Ask AI button; only in-flight duplicate ask is disabled.
  assert.match(source, /const hasQueryText = Boolean\(query\.trim\(\)\)/);
  assert.match(source, /const askBusy = aiLoading && query\.trim\(\) === aiQuery && hasQueryText/);
  assert.match(source, /className=\{`sp-ask-btn\$\{hasQueryText \? " sp-ask-btn-active" : " sp-ask-btn-idle"\}`\}/);
  assert.match(source, /data-ask-state=\{hasQueryText \? "active" : "idle"\}/);
  assert.match(source, /disabled=\{askBusy\}/);
  assert.doesNotMatch(source, /className="sp-ask-btn"[\s\S]{0,160}disabled=\{!query\.trim\(\)/);

  // 2. Clicking Ask AI with empty input focuses the search input and reveals an inline guidance hint.
  assert.match(source, /if \(!question\) \{\s*setEmptyAskPromptVisible\(true\);\s*inputRef\.current\?\.focus\(\);\s*return;\s*\}/);
  assert.match(source, /id="sp-ask-empty-hint"/);
  assert.match(source, /t\("portalSearch\.emptyAskPrompt", \{ example: primaryAskExample \}\)/);

  // 3. Typing highlights the button to the primary theme color and clears the empty prompt.
  assert.match(source, /if \(nextValue\.trim\(\)\) setEmptyAskPromptVisible\(false\)/);
  assert.match(styles, /\.sp-ask-btn\.sp-ask-btn-active \{[\s\S]*?background: linear-gradient\(120deg, var\(--accent\), var\(--accent-strong\)\)/);

  // 4 & 5. Placeholder rotates the base search prompt and Ask AI examples separately without concatenating them, and verified example pills trigger normal runAiAsk flow.
  assert.ok(source.includes('filterPortalExamples(hotKeywords, "ai_example")'));
  assert.doesNotMatch(source, /t\("portalSearch\.placeholderAiSuffix"/);
  assert.match(source, /t\("portalSearch\.placeholderAskPrefix"/);
  assert.match(source, /className="sp-ask-pill"/);
  assert.ok(source.includes("onClick={() => runAiAsk(item.question, false)}"));
  assert.ok(source.includes("onClick={() => runAiAsk(item.keyword, true)}"));

  const zhQuestions = Object.values(zhLocale.portalSearch.askExamples);
  const enQuestions = Object.values(enLocale.portalSearch.askExamples);
  assert.deepEqual(zhQuestions, [
    "我想看每天的销售情况，应该用哪张表哪个指标？",
    "销售额怎么算？口径是什么，从哪张表出？",
    "活动转化率的定义是什么？用哪张表哪几个字段？",
    "可售库存量怎么算？用哪张表哪几个字段？",
    "活跃会员数的定义是什么？用哪张表哪几个字段？",
  ]);
  assert.equal(enQuestions.length, 5);
  for (const text of [...zhQuestions, zhLocale.portalSearch.emptyAskPrompt, ...enQuestions, enLocale.portalSearch.emptyAskPrompt]) {
    assert.doesNotMatch(text, /下单用户数|order_user_cnt/i);
  }
});

test("AI is explicitly enabled, Enter remains traditional search, and model requests are isolated", async () => {
  const source = await readFile(searchPagePath, "utf8");

  const availability = await readFile(new URL("../hooks/useAiAvailability.ts", import.meta.url), "utf8");
  assert.match(availability, /getAiAskAvailability\(request.signal\)/);
  assert.match(availability, /if \(request\.signal\.aborted\) return;\s*onCapability\(status\)/);
  assert.match(availability, /if \(request\.signal\.aborted\) return;[\s\S]*?code === 401 \|\| code === 403[\s\S]*?onCapability\(\{ enabled: false \}\);[\s\S]*?onCapability\(\);/);
  assert.match(source, /if \(event\.key === "Enter" && !event\.nativeEvent\.isComposing && event\.keyCode !== 229\) doSearch\(\)/);
  assert.match(source, /onClick=\{\(\) => runAiAsk\(query\)\}/);
  assert.match(source, /askAiWithExecution\(\s*question/);
  assert.match(source, /syncSearchUrl\(question, scope\)/);
  assert.match(source, /setAiQuery\(""\)/);
  assert.match(source, /if \(asDevelopment \|\| searchLoading \|\| searchedTerm !== question\)[\s\S]*?setSearchedTerm\(""\)/);
  assert.match(source, /response\?\.status === "retrieval_unavailable"/);
  assert.match(source, /response\?\.status === "generation_unavailable"/);
  assert.match(source, /aiResponse\?\.status === "insufficient_evidence"/);
  assert.match(source, /response\?\.status === "partial_answer"/);
  assert.match(source, /executionWasInterrupted\(aiExecutionStatus, aiExecutionEvents, aiProtocolError\)/);
  assert.match(source, /response\.statisticalResult && <AiAskStatisticalCard/);
  assert.match(source, /!response\?\.metadataCount && \(response\?\.status === "ambiguous_scope"/);
  assert.match(source, /onRetry=\{\(\) => runAiAsk\(aiQuery, developmentRun.current, submittedTarget.current\)\}/);
  assert.match(source, /onCancel=\{cancelAiAsk\}/);
  assert.match(source, /handleNavigate\(item, searchedTerm\)/);
  assert.match(source, /onNavigate\?\.\(target, ""\)/);
  assert.match(source, /module: "dwm"[\s\S]*?assetId: item\.assetId/);
});

test("submitted search and AI use one mutually exclusive accessible result panel", async () => {
  const [source, styles] = await Promise.all([
    readFile(searchPagePath, "utf8"),
    readFile(searchStylesPath, "utf8"),
  ]);
  assert.match(source, /role="tablist"[\s\S]*?aria-label=\{t\("aiAsk.resultsTabs"\)\}/);
  assert.match(source, /role="tab"[\s\S]*?id="sp-search-tab"/);
  assert.match(source, /role="tab"[\s\S]*?id="sp-ai-tab"/);
  assert.match(source, /setActiveResultTab\("search"\)/);
  assert.match(source, /setActiveResultTab\("ai"\)/);
  assert.match(source, /id="sp-search-panel"[\s\S]*?hidden=\{activeResultTab !== "search"\}/);
  assert.match(source, /id="sp-ai-panel"[\s\S]*?hidden=\{activeResultTab !== "ai"\}/);
  assert.match(source, /event\.key === "ArrowRight"/);
  assert.match(source, /scrollContainer\.scrollTo\(\{ top: Math\.max\(0, top\), behavior: "smooth" \}\)/);
  assert.match(source, /results\?\.scrollIntoView\(\{ behavior: "smooth", block: "start" \}\)/);
  assert.match(styles, /\.sp-results \{[^}]*scroll-margin-top: 14px/);
});

test("statistics cards identify asset type, exact source and the matching catalog entry", async () => {
  const source = await readFile(searchPagePath, "utf8");
  assert.match(source, /result\.metric === "report_count"/);
  assert.match(source, /aiAsk\.statistic\.assetType.*assetType/);
  assert.match(source, /aiAsk\.statistic\.dataSource.*sourceLabel/);
  assert.match(source, /aiAsk\.statistic\.scope.*filterSummary/);
  assert.match(source, /aiAsk\.statistic\.viewReports/);
  assert.match(source, /aiAsk\.statistic\.viewAssets/);
});

test("AI answers use the catalog projection and keep model URLs out of asset navigation", async () => {
  const [source, answer, citations, api, executionApi] = await Promise.all([
    readFile(searchPagePath, "utf8"),
    readFile(new URL("./AiAskAnswer.tsx", import.meta.url), "utf8"),
    readFile(new URL("./AiAskCitationList.tsx", import.meta.url), "utf8"),
    readFile(new URL("../api/aiAsk.ts", import.meta.url), "utf8"),
    readFile(executionApiPath, "utf8"),
  ]);

  assert.match(source, /selectVerifiedCitedCandidates\(response\.candidates, response\.citations\)/);
  assert.match(source, /<AiAskAnswer answer=\{response\.answer\}/);
  assert.match(citations, /askCandidateTarget\(item\)/);
  assert.match(citations, /onNavigate\(target\)/);
  assert.match(answer, /a: \(\{ children \}\) => <>{children}<\/>/);
  assert.doesNotMatch(answer, /rehypeRaw|dangerouslySetInnerHTML/);
  assert.match(executionApi, /suppressTimeoutPayloadLogging: true/);
  for (const client of [api, executionApi]) {
    assert.doesNotMatch(client, /fetch\(.*AI_LLM|AI_LLM_BASE_URL/);
  }
});

test("AI progress displays real SSE execution, search evidence, authoritative verification, and collapsible status", async () => {
  const [source, panel, detail, summary, grouping, styles, api] = await Promise.all([
    readFile(searchPagePath, "utf8"),
    readFile(executionPanelPath, "utf8"),
    readFile(stepDetailPath, "utf8"),
    readFile(stepSummaryPath, "utf8"),
    readFile(stepGroupingPath, "utf8"),
    readFile(executionStylesPath, "utf8"),
    readFile(executionApiPath, "utf8"),
  ]);

  assert.match(source, /askAiWithExecution\(/);
  assert.match(panel, /open=\{running \|\| expanded\}/);
  assert.match(panel, /formatCompletedSummary\(stages, response\?\.citations.length \?\? 0,/);
  assert.match(panel, /formatSafeAiAskDiagnostics\(events, status, query\)/);
  assert.match(panel, /className="sp-ai-execution-details"[\s\S]*?aiAsk\.progress\.copyDebug/);
  assert.match(panel, /groupSteps\(steps, status, response\)/);
  assert.match(panel, /<StepSummary stages=\{stages\}/);
  assert.match(panel, /<StepDetail steps=\{steps\} status=\{status\}/);
  assert.match(detail, /retrievalMode|effectiveMode/);
  assert.match(detail, /channelsUsed/);
  assert.match(detail, /matchedTerms/);
  assert.match(detail, /verifiedTableCount/);
  assert.match(detail, /step\.id === "metadata-count"/);
  assert.match(detail, /tableCount/);
  assert.match(detail, /reportCount/);
  assert.match(detail, /dap_authoritative_metadata/);
  assert.match(detail, /askExecution\.detail\.fusion/);
  assert.match(panel, /aiAsk\.progress\.cancel/);
  assert.match(summary, /askExecution\.outcomes/);
  assert.match(summary, /TECHNICAL_TERMS/);
  assert.match(grouping, /export function groupSteps/);
  assert.match(styles, /\.sp-ai-stage-list/);
  assert.match(styles, /\.sp-ai-execution-details/);
  assert.match(styles, /\.sp-ai-execution-collapsed-summary/);
  assert.match(styles, /\.sp-ai-execution-details-link/);
  assert.match(styles, /\.sp-ai-execution-actions/);
  assert.match(api, /requestRemoteEventStream\("\/ai\/ask\/stream"/);
  assert.match(api, /parseAiAskResponse\(raw\)/);
  assert.match(api, /event\.requestId !== requestId/);
  assert.match(api, /AbortSignal/);
  assert.doesNotMatch(api, /token|apiKey|baseUrl/i);
  assert.doesNotMatch(api, /setInterval\(/);
  assert.match(styles, /\.sp-ai-execution-step-failed[\s\S]*?var\(--danger\)/);
});

test("AI execution panel never reports an unreported request count as zero requests", async () => {
  const [panel, detail, source] = await Promise.all([
    readFile(executionPanelPath, "utf8"),
    readFile(stepDetailPath, "utf8"),
    readFile(searchPagePath, "utf8"),
  ]);

  // 请求次数必须走统一口径，未知不得冒充 0 次。
  assert.match(detail, /from "\.\.\/api\/aiAskExecutionSummary\.ts"/);
  assert.match(detail, /httpRequestCountLabel\(data, t\)/);
  assert.match(detail, /searchRequestNote\(data, t\)/);
  assert.doesNotMatch(detail, /requestCount \?\? 0/);

  // 未收到后端 done 时不得直接断言后端检索失败。
  assert.match(panel, /executionWasInterrupted\(status, events, protocolError\)/);
  assert.match(panel, /askExecution\.interruptedNote/);

  // 前端契约解析失败与后端失败必须可区分。
  assert.match(source, /AiAskExecutionContractError/);
  assert.match(source, /describeAskError\(error\)/);
});

test("RAG recommendations are a separate business group with asynchronous non-blocking state", async () => {
  const source = await readFile(searchPagePath, "utf8");
  const api = await readFile(fileURLToPath(new URL("../api/search.ts", import.meta.url)), "utf8");

  assert.match(source, /getRagRecommendations\(keyword\)/);
  assert.match(source, /unifiedSearch\(keyword, nextScope\)[\s\S]*?getRagRecommendations\(keyword\)/);
  assert.match(source, /if \(seq !== requestSeq\.current\) return;/);
  assert.match(source, /status === "disabled"\) return null/);
  assert.match(source, /searchedAssetIds\.has\(item\.assetId\)/);
  assert.match(source, /title: item\.displayName \|\| item\.name/);
  assert.match(source, /assetId: item\.assetId/);
  assert.match(source, /sp-business-group-title">\{t\("portalSearch\.results\.title"\)\}/);
  assert.match(source, /!searchLoading && !searchError \? \([\s\S]*?<RagRecommendationsSection/);
  assert.match(source, /portalSearch\.related\.title/);
  assert.doesNotMatch(source, /智能解答|关键词检索|向量检索|混合检索|检索模式/);
  assert.match(api, /status: 'disabled'[\s\S]*recommendations: \[\]/);
  assert.match(api, /suppressUnauthorizedEvent: true/);
  assert.doesNotMatch(api, /similarityScore|confidenceScore|retrievalScore/);
});
