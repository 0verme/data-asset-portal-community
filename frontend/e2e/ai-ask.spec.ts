import { readFileSync } from "node:fs";
import { createServer, type ServerResponse } from "node:http";
import { expect, test, type Page } from "@playwright/test";

const ASSET_ID = 42;
const FIELD_ID = 99;
const longName = `SYNTHETIC_${"VERY_LONG_ASSET_IDENTIFIER_".repeat(7)}`.slice(0, 220);
const longField = `BALANCE_${"LONG_FIELD_IDENTIFIER_".repeat(8)}`.slice(0, 240);

function candidate() {
  return {
    assetId: ASSET_ID,
    fieldId: FIELD_ID,
    assetType: "field" as const,
    tableName: longName,
    tableDisplayName: "合成账户余额表（响应式长名称）",
    tableDescription: "使用完全合成的元数据验证长描述不会造成横向溢出。".repeat(5),
    fieldName: longField,
    fieldDisplayName: "账户余额金额字段",
    fieldDescription: "合成字段含义；用于浏览器布局和来源展示验证。".repeat(5),
    domain: "合成账户主题域",
    layer: "DWS",
    source: "dap_catalog",
    matchReason: "字段、所属表和稳定 ID 均来自本测试的 DAP 目录 fixture。",
    relevance: "direct",
  };
}

function answer(query: string) {
  const isList = /有哪些|列出|清单/.test(query);
  return {
    status: isList ? "partial_answer" : "answered",
    answer: isList
      ? `本次检索确认部分资产：${longName}，字段 ${longField}。以上仅为本次检索确认的部分资产，不代表完整清单。`
      : `已根据合成目录为“${query}”找到相关候选，请核对下方 DAP 资产卡片。`,
    citations: [{ assetId: ASSET_ID, fieldId: FIELD_ID, source: "dap_catalog" }],
    candidates: [candidate()],
    retrievalStatus: "available",
    generationStatus: "completed",
    resultsTruncated: isList,
    reasonCode: isList ? "partial_results" : null,
    elapsedMs: 12,
  };
}

function typedAnswer(assetType: "report" | "indicator" | "api") {
  const assetId = `SYNTH_${assetType.toUpperCase()}_001`;
  const label = assetType === "report" ? "报表" : assetType === "indicator" ? "指标" : "API";
  return {
    status: "answered",
    answer: `已核实合成${label}引用。`,
    citations: [{ assetId, assetType, fieldId: null, source: "dap_catalog" }],
    candidates: [{
      assetId, assetType, fieldId: null, name: assetId, displayName: `合成${label}资产`,
      description: "仅用于验证类型化引用导航。", domain: "合成主题域", layer: "",
      source: "dap_catalog", matchReason: "合成权威目录 fixture。", relevance: "direct",
    }],
    retrievalStatus: "available",
    generationStatus: "completed",
    resultsTruncated: false,
    reasonCode: null,
    elapsedMs: 12,
  };
}

function executionEvent(event: string, stepId: string, message: string, data: Record<string, unknown>) {
  return `event: ${event}\ndata: ${JSON.stringify({
    request_id: "0123456789abcdef0123456789abcdef",
    step_id: stepId,
    timestamp: "2026-01-01T00:00:00.000Z",
    message,
    data,
  })}\n\n`;
}

type FixtureCandidate = ReturnType<typeof candidate> | ReturnType<typeof typedAnswer>["candidates"][number];

function sseResponse<T extends {
  status: string;
  generationStatus: string;
  reasonCode?: string | null;
  candidates: FixtureCandidate[];
  metadataCount?: { metric: "table_count" | "report_count"; value: number };
}>(response: T, query: string) {
  const events: string[] = [];
  const emit = (event: string, stepId: string, message: string, data: Record<string, unknown> = {}) => {
    events.push(executionEvent(event, stepId, message, data));
  };
  const stage = (stepId: string, message: string, data: Record<string, unknown> = {}) => {
    emit("step_start", stepId, message, data);
    emit("step_complete", stepId, message, data);
  };
  // These fixtures use one search with exactly the supplied candidates. Real searches can verify more than they cite.
  const { candidates } = response;
  const count = candidates.length;
  const isMetadataCountStatus = [
    "metadata_count_answered", "ambiguous_scope", "metadata_count_unavailable",
  ].includes(response.status);
  if (isMetadataCountStatus) {
    const evidence = response.metadataCount;
    if (response.status === "metadata_count_answered" && evidence && Number.isSafeInteger(evidence.value)) {
      if (evidence.metric === "report_count") {
        stage("metadata-count", "DAP 报表资产目录精确 COUNT 已完成。", { intent: "report_count", reportCount: evidence.value });
      } else {
        stage("metadata-count", "DAP 数据表目录精确 COUNT 已完成。", { intent: "metadata_count", tableCount: evidence.value });
      }
    } else {
      emit("step_start", "metadata-count", "正在按当前 DAP 目录确认统计口径。", { intent: "metadata_count" });
      emit("step_error", "metadata-count", "未能确认可核实的统计数值。", {
        intent: "metadata_count",
        errorCode: typeof response.reasonCode === "string" ? response.reasonCode : "unavailable",
      });
    }
  } else {
    const first = candidates[0];
    stage("planning", "已完成问题分析与查询规划。", {
      originalQuery: query,
      queryType: "natural_language",
      keyConcepts: first ? [first.assetType === "field" ? "合成账户余额" : first.displayName] : [],
      queries: [query],
      planningMode: "structured_llm",
      fallbackReason: null,
    });
    if (response.status === "retrieval_unavailable") {
      emit("step_start", "rag-round-1", "开始第 1 轮检索。", { round: 1, queryCount: 1, maxRequests: 3 });
      emit("step_error", "rag-round-1", "资产检索暂不可用。", {
        round: 1,
        queryCount: 1,
        requestCount: 0,
        errorCode: response.reasonCode === "retrieval_timeout" ? "timeout" : "unavailable",
      });
    } else {
      emit("step_start", "rag-round-1", "开始第 1 轮检索。", { round: 1, queryCount: 1 });
      const searchId = "0123456789abcdef";
      const typed = candidates.filter(item => item.assetType !== "field");
      // Local returns typed hits. Do not invent them for External's restricted indicator branch.
      const local = typed.length > 0;
      const requestCount = local ? 0 : 1;
      const channels = local ? ["local_keyword"] : ["vector", "bm25"];
      const hits = candidates.map((item, index) => ({
        rank: index + 1,
        assetId: item.assetId,
        fieldId: item.fieldId,
        entityType: item.assetType,
        name: item.assetType === "field" ? item.fieldName : item.name,
        retrievalChannels: channels,
        matchedTerms: item.assetType === "field" ? [item.fieldDisplayName] : [],
      }));
      emit("step_start", `search-${searchId}`, `检索：${query}`, {
        searchId, query, round: 1, status: "running", requestCount,
        retrievalMode: local ? "local" : "auto", startedAt: "2026-01-01T00:00:00.000Z",
      });
      emit("step_complete", `search-${searchId}`, `检索完成：${query}`, {
        searchId, query, round: 1, requestCount, resultCount: count, verifiedCount: count,
        effectiveMode: local ? "local" : "hybrid", requestedMode: local ? "local" : "auto",
        channelsUsed: count ? channels : [], hits, status: "available",
      });
      emit("step_complete", "rag-round-1", "首轮检索结束。", { round: 1, queryCount: 1, requestCount, resultCount: count });
      const fields = candidates.filter(item => item.assetType === "field");
      const selectedAssetIds = [...new Set(fields.map(field => field.assetId))];
      if (!count) {
        stage("merge", "已合并检索结果；没有找到可核实资产。", {
          requestCount, retrievalRounds: 1, resultCount: 0, deduplicatedCount: 0,
        });
      } else {
        // Retain the legacy answer fixture for the RRF history assertion.
        stage("merge", "已按跨查询排名融合合并并去重候选。", {
          requestCount, retrievalRounds: 1, resultCount: count,
          deduplicatedCount: count, selectedAssetIds,
          fusionMethod: "reciprocal_rank_fusion",
        });
        const source = "dap_authoritative_metadata";
        emit("step_start", "verification", "正在核实资产明细。", { candidateCount: count, phase: "database" });
        for (const assetId of selectedAssetIds) {
          const siblings = fields.filter(field => field.assetId === assetId);
          const { tableName } = siblings[0]!;
          stage(`asset-${assetId}`, `已读取资产明细：${tableName}`, { assetId, tableName, fieldCount: siblings.length, source });
        }
        for (const { assetId, fieldId, fieldName, tableName } of fields) {
          stage(`field-${assetId}-${fieldId}`, `已核实字段：${fieldName}`, { assetId, fieldId, fieldName, tableName, source });
        }
        const labels = { report: "报表", indicator: "指标", api: "API" };
        for (const [index, item] of typed.entries()) {
          stage(`asset-${item.assetType}-${index}`, `已核实${labels[item.assetType]}：${item.displayName}`, { source });
        }
        emit("step_complete", "verification", "权威资产明细核实完成。", {
          verifiedTableCount: selectedAssetIds.length, verifiedFieldCount: fields.length, candidateCount: count,
          selectedAssetIds, source,
        });
      }
      if (response.generationStatus !== "not_run") {
        if (response.status === "generation_unavailable") {
          emit("step_start", "generating", "正在生成回答。", { evidenceCount: count });
          emit("step_error", "generating", "模型生成回答失败。", {
            errorCode: response.reasonCode || "unavailable",
          });
        } else {
          stage("generating", "模型已基于已核实证据完成回答。", { evidenceCount: count });
        }
      }
    }
  }
  emit("answer", "answer", "已完成问答并返回可信证据。", { response });
  emit("done", "done", "问答执行完成。", {
    status: response.status === "answered" || response.status === "partial_answer" || response.status === "insufficient_evidence" || response.status === "metadata_count_answered"
      ? "completed"
      : "failed",
  });
  return { status: 200, contentType: "text/event-stream", body: `: keep-alive\n\n${events.join("")}` };
}

async function mockPortalApis(page: Page, options: {
  aiEnabled?: boolean;
  askFailureCount?: number;
  delayFirstAsk?: boolean;
  holdFirstAsk?: boolean;
  recommendationCount?: number;
  holdMenus?: boolean;
  typedAssetModules?: boolean;
} = {}) {
  const asked: Array<{ query: string; scope: string; topK: number }> = [];
  const searches: Array<{ query: string; scope: string }> = [];
  let notifyMenuRequest: () => void = () => {};
  let releaseMenuResponse: () => void = () => {};
  const menuRequestStarted = new Promise<void>((resolve) => { notifyMenuRequest = resolve; });
  const menuResponseGate = new Promise<void>((resolve) => { releaseMenuResponse = resolve; });
  let releaseAskResponse: () => void = () => {};
  const askResponseGate = new Promise<void>((resolve) => { releaseAskResponse = resolve; });
  let aiEnabled = options.aiEnabled ?? true;
  let askFailuresRemaining = options.askFailureCount ?? 0;

  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    if (!path.startsWith("/api/")) return route.continue();
    const json = (body: unknown, status = 200) => route.fulfill({
      status,
      contentType: "application/json",
      body: JSON.stringify(body),
    });

    if (path === "/api/auth/me") return json({ message: "anonymous" }, 401);
    if (path === "/api/public-catalog/config") return json({ profile: "internal", exportEnabled: false });
    if (path === "/api/system/public-config") return json({ data: { site: { show_footer_external_links: true } } });
    if (path === "/api/system/menus") {
      notifyMenuRequest();
      if (options.holdMenus) await menuResponseGate;
      const menuItems = [{
        id: "1", code: "dwm", name: "数据仓库", path: "/data-warehouse",
        icon: "database", order: 1, status: "enabled", adminOnly: false,
        desc: "合成浏览器测试菜单", navPlacement: "primary",
      }];
      if (options.typedAssetModules) {
        menuItems.push(
          { id: "2", code: "report", name: "报表资产", path: "/report-assets", icon: "chart", order: 2, status: "enabled", adminOnly: false, desc: "合成浏览器测试菜单", navPlacement: "primary" },
          { id: "3", code: "indicator", name: "指标维护", path: "/indicator-maintenance", icon: "chart", order: 3, status: "enabled", adminOnly: false, desc: "合成浏览器测试菜单", navPlacement: "primary" },
          { id: "4", code: "apiAsset", name: "API资产", path: "/api-assets", icon: "api", order: 4, status: "enabled", adminOnly: false, desc: "合成浏览器测试菜单", navPlacement: "primary" },
        );
      }
      return json({ items: menuItems });
    }
    if (path === "/api/portal/stats") return json({ items: [] });
    if (path === "/api/search/hot-keywords") return json({ items: [] });
    if (path === "/api/search/recommendations") {
      const query = url.searchParams.get("q") || "";
      const recommendations = Array.from({ length: options.recommendationCount ?? 0 }, (_, index) => ({
        assetId: 100 + index,
        assetType: "table",
        name: `SYNTHETIC_RECOMMENDATION_${index + 1}`,
        displayName: `合成推荐资产 ${index + 1}`,
        description: "仅用于验证搜索与问答 Tab 互斥显示。",
        domain: "合成主题域",
        layer: "DWS",
        evidence: index === 0 ? ["已通过当前共享目录校验"] : index === 1 ? [] : ["合成测试依据"],
      }));
      return json({
        query,
        status: recommendations.length ? "available" : "disabled",
        recommendations,
        count: recommendations.length,
        elapsedMs: 0,
        reasonCode: recommendations.length ? null : "disabled",
      });
    }
    if (path === "/api/ai/status") return json({ enabled: aiEnabled });
    if (path === "/api/ai/ask/stream") {
      const payload = route.request().postDataJSON() as { query: string; scope: string; topK: number };
      asked.push(payload);
      if (payload.query.includes("报表资产总数是多少")) {
        return route.fulfill(sseResponse({
          status: "metadata_count_answered",
          answer: "当前 DAP 报表资产目录共有 13 个报表资产。",
          citations: [], candidates: [],
          retrievalStatus: "not_run", generationStatus: "not_run", resultsTruncated: false,
          elapsedMs: 3,
          metadataCount: {
            metric: "report_count", value: 13,
            filters: { domain: null, layer: null },
            source: "dap_catalog", complete: true, catalogProfile: "strict",
            sourceLink: "/report-assets",
          },
        }, payload.query));
      }
      if (payload.query.includes("deterministic-count")) {
        return route.fulfill(sseResponse({
          status: "metadata_count_answered",
          answer: "当前 DAP 目录中，合成主题域、数据集市层共有 118 张数据表。",
          citations: [], candidates: [],
          retrievalStatus: "not_run", generationStatus: "not_run", resultsTruncated: false,
          elapsedMs: 3,
          metadataCount: {
            metric: "table_count", value: 118,
            filters: {
              domain: { code: "SYN521", displayName: "合成主题域", matchedAs: "catalog_value", inferred: false },
              layer: { code: "DM", displayName: "数据集市层", matchedAs: "catalog_alias", inferred: true },
            },
            source: "dap_catalog", complete: true, catalogProfile: "strict",
            sourceLink: "/data-warehouse?domain=%E5%90%88%E6%88%90%E4%B8%BB%E9%A2%98%E5%9F%9F&layer=DM",
          },
        }, payload.query));
      }
      const typedAssetType = payload.query.match(/^typed-citation:(report|indicator|api)$/)?.[1];
      if (typedAssetType === "report" || typedAssetType === "indicator" || typedAssetType === "api") {
        return route.fulfill(sseResponse(typedAnswer(typedAssetType), payload.query));
      }
      if (payload.query.includes("ambiguous-metadata-count")) {
        return route.fulfill(sseResponse({
          status: "ambiguous_scope",
          answer: "无法从当前 DAP 目录唯一确认统计范围，请明确主题域或数据分层后重试。",
          citations: [], candidates: [], retrievalStatus: "not_run", generationStatus: "not_run",
          resultsTruncated: false, reasonCode: "ambiguous_scope", elapsedMs: 3,
        }, payload.query));
      }
      if (options.holdFirstAsk) {
        await askResponseGate;
        try {
          return await route.fulfill(sseResponse(answer(payload.query), payload.query));
        } catch {
          return;
        }
      }
      if (options.delayFirstAsk && (payload.query.includes("cancel-first") || payload.query.includes("slow-old"))) {
        // Wide enough that the "still running" window survives tab switching,
        // summary toggling and assertions on slower engines (WebKit), where the
        // same steps take noticeably longer than in Chromium.
        await new Promise((resolve) => setTimeout(resolve, 2500));
        try {
          return await route.fulfill(sseResponse(answer(payload.query), payload.query));
        } catch {
          return;
        }
      }
      if (askFailuresRemaining > 0 && payload.query.includes("retry")) {
        askFailuresRemaining -= 1;
        return json({ error: { code: "MOCK_PROVIDER_UNAVAILABLE", message: "Mock provider unavailable" } }, 503);
      }
      if (payload.query.includes("未登记")) {
        return route.fulfill(sseResponse({
          status: "insufficient_evidence",
          answer: "当前元数据不足以确认。",
          citations: [], candidates: [],
          retrievalStatus: "available", generationStatus: "not_run", resultsTruncated: false,
          reasonCode: "insufficient_evidence", elapsedMs: 3,
        }, payload.query));
      }
      if (payload.query.includes("timeout")) {
        return route.fulfill(sseResponse({
          status: "generation_unavailable",
          answer: "AI 问答暂不可用，请稍后重试。",
          citations: [], candidates: [],
          retrievalStatus: "available", generationStatus: "unavailable", resultsTruncated: false,
          reasonCode: "llm_timeout", elapsedMs: 12000,
        }, payload.query));
      }
      return route.fulfill(sseResponse(answer(payload.query), payload.query));
    }
    if (path === "/api/search") {
      const query = url.searchParams.get("q") || "";
      const scope = url.searchParams.get("scope") || "all";
      searches.push({ query, scope });
      if (query.includes("search-error")) {
        return json({ error: { code: "SEARCH_UNAVAILABLE", message: "传统搜索暂不可用" } }, 503);
      }
      if (query.includes("未登记") || query.includes("no-match") || query === "zzz_nonexistent_asset_99999") {
        if (scope === "asset") {
          return json({
            query, scope, total: 0, estimatedTotal: 0, hasMore: false,
            groups: [{ type: "asset", label: "资产", module: "dwm", count: 0, hasMore: false, items: [] }],
          });
        }
        return json({ query, scope, groups: [], total: 0, partial: false, failedGroups: [] });
      }
      return json({
        query,
        scope: url.searchParams.get("scope") || "all",
        groups: [{
          type: "asset", label: "资产", module: "dwm", count: 1, hasMore: false,
          items: [{
            id: `asset:${ASSET_ID}`, title: longName,
            subtitle: "合成 DAP 目录表", meta: "合成账户主题域 / DWS",
            module: "dwm", ref: longName, type: "asset", category: "资产",
            assetId: ASSET_ID, matchedFields: [],
          }],
        }],
        total: 1,
        partial: false,
        failedGroups: [],
      });
    }
    if (path === "/api/assets/tables") return json({ items: [], total: 0 });
    if (/^\/api\/assets\/\d+\/ddl$/.test(path)) return json({ ddl: "CREATE TABLE example (id BIGINT);" });
    if (path === "/api/assets/42") {
      return json({ data: { assetId: ASSET_ID, name: longName, cn: "合成账户余额表", fields: [{ fieldId: FIELD_ID, name: longField, cn: "账户余额金额字段", type: "NUMERIC" }] } });
    }
    return json({ items: [] });
  });
  return {
    asked,
    searches,
    waitForMenuRequest: () => menuRequestStarted,
    releaseMenus: () => releaseMenuResponse(),
    releaseFirstAsk: () => releaseAskResponse(),
    setAiEnabled(value: boolean) { aiEnabled = value; },
  };
}

async function openAiPortal(page: Page, options?: { aiEnabled?: boolean; askFailureCount?: number; delayFirstAsk?: boolean; holdFirstAsk?: boolean; recommendationCount?: number; holdMenus?: boolean; typedAssetModules?: boolean }, path = "/") {
  const fixtures = await mockPortalApis(page, options);
  await page.addInitScript(() => {
    localStorage.removeItem("dap_auth");
    sessionStorage.removeItem("dap_auth");
  });
  await page.goto(path);
  await expect(page.getByRole("heading", { name: "数据资产门户" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "搜索数据资产" })).toBeVisible();
  return fixtures;
}

async function expectNoHorizontalOverflow(page: Page) {
  const dimensions = await page.evaluate(() => ({
    viewport: window.innerWidth,
    document: document.documentElement.scrollWidth,
    candidate: document.querySelector(".sp-ai-candidate")?.getBoundingClientRect().right ?? 0,
  }));
  expect(dimensions.document).toBeLessThanOrEqual(dimensions.viewport);
  expect(dimensions.candidate).toBeLessThanOrEqual(dimensions.viewport);
}

test("Enter and Search stay deterministic; explicit AI preserves query and opens the verified asset", async ({ page }, testInfo) => {
  const fixtures = await openAiPortal(page);
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  const footer = page.locator(".main").getByRole("contentinfo");
  const expectFooterBelowResults = async () => {
    const results = (await page.locator(".sp-results").boundingBox())!;
    expect((await footer.boundingBox())!.y).toBeGreaterThanOrEqual(results.y + results.height);
  };
  const query = "candidate account balance";
  await input.fill(query);
  await input.press("Enter");
  await expect(page.locator(".sp-hit").first()).toBeVisible();
  expect(fixtures.asked, "Enter must not call the AI endpoint").toEqual([]);
  await expectFooterBelowResults();
  if (process.env["DAP_PORTAL_CAPTURE"] === "1") {
    await page.setViewportSize({ width: 1440, height: 960 });
    await page.locator(".main").evaluate((element) => element.scrollTo({ top: 0, behavior: "instant" }));
    await page.screenshot({ path: testInfo.outputPath("homepage-search-1440.png"), animations: "disabled" });
  }

  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  const aiTab = page.getByRole("tab", { name: /AI 问答/ });
  await expect(aiTab).toHaveAttribute("aria-selected", "true");
  await expect(page.locator("#sp-search-panel .sp-hit").first()).toBeHidden({ timeout: 3000 });
  await expect(page.getByLabel("AI 回答摘要")).toContainText(query);
  await expect(page.getByRole("region", { name: "已核实引用来源" })).toBeVisible();
  const progress = page.locator(".sp-ai-execution");
  await expect(progress).not.toHaveAttribute("open", "");
  await expect(progress.locator(":scope > summary")).toContainText("已核实 1 张表 · 1 个字段 · 来源可追溯");
  await expect(progress.locator(":scope > summary")).toContainText("查看详细过程");
  await page.setViewportSize({ width: 1440, height: 960 });
  await page.screenshot({ path: testInfo.outputPath("ai-ask-summary-light-desktop.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expectNoHorizontalOverflow(page);
  await page.screenshot({ path: testInfo.outputPath("ai-ask-summary-light-mobile.png"), fullPage: true });
  await expectFooterBelowResults();
  await footer.getByRole("link", { name: "GitHub ↗" }).scrollIntoViewIfNeeded();
  await expect(footer.getByRole("link", { name: "GitHub ↗" })).toBeInViewport({ ratio: 1 });
  await page.setViewportSize({ width: 1440, height: 960 });
  await progress.locator(":scope > summary").click();
  await expect(progress).toContainText("已完成");
  await progress.locator(".sp-ai-execution-details > summary").click();
  await expect(progress).toContainText("已读取 1 张表，核实 1 个字段。");
  await expect(progress.locator(".sp-ai-execution-details")).toHaveAttribute("open", "");
  await page.screenshot({ path: testInfo.outputPath("ai-ask-full-steps-light-desktop.png"), fullPage: true });
  await page.getByRole("button", { name: "切换到深色主题" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.screenshot({ path: testInfo.outputPath("ai-ask-full-steps-dark-desktop.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expectNoHorizontalOverflow(page);
  await page.screenshot({ path: testInfo.outputPath("ai-ask-full-steps-dark-mobile.png"), fullPage: true });
  await page.setViewportSize({ width: 1440, height: 960 });
  await page.getByRole("button", { name: "切换到浅色主题" }).click();
  await page.getByRole("tab", { name: /搜索结果/ }).click();
  await expect(page.locator(".sp-hit").first()).toBeVisible();
  await page.getByRole("tab", { name: /AI 问答/ }).click();
  await expect(page.getByLabel("AI 回答摘要")).toContainText(query);
  expect(fixtures.asked, "Tab switching must not repeat the model request").toHaveLength(1);
  expect(fixtures.searches, "Tab switching must not repeat traditional search").toHaveLength(1);
  expect(fixtures.asked[0]).toEqual({ query, scope: "all", topK: 10 });
  await expect(input).toHaveValue(query);
  await page.setViewportSize({ width: 1440, height: 960 });
  await page.screenshot({ path: testInfo.outputPath("search-ai-tabs-answer-1440.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: testInfo.outputPath("search-ai-tabs-answer-390.png"), fullPage: true });

  for (const width of [1920, 1440, 1280, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await expectNoHorizontalOverflow(page);
  }

  await page.getByRole("button", { name: `查看字段详情：${longField}` }).click();
  await expect(page).toHaveURL(/\/data-warehouse(?:\/|\?)/);
  await expect(page).toHaveURL(new RegExp(`assetId=${ASSET_ID}&fieldId=${FIELD_ID}`));
  await expect(page.locator(`#asset-field-${FIELD_ID}`)).toBeFocused();
});

test("only an explicit search carries the portal text into the warehouse filter", async ({ page }) => {
  const fixtures = await openAiPortal(page);
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  const keyword = "账户余额";
  const table = { assetId: ASSET_ID, name: longName, cn: "合成账户余额表", fieldCount: 1 };
  const filters: (string | null)[] = [];
  await page.route("**/api/assets/tables?*", (route) => {
    filters.push(new URL(route.request().url()).searchParams.get("keyword"));
    return route.fulfill({ json: { items: [table], total: 1 } });
  });

  await input.fill(keyword);
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await page.getByRole("button", { name: `查看字段详情：${longField}` }).click();
  await expect(page.locator(`#asset-field-${FIELD_ID}`)).toBeFocused();
  await page.getByRole("button", { name: "返回数据仓库列表" }).click();
  await expect(page.locator(".asset-page")).toContainText(table.cn);
  expect(new URL(page.url()).searchParams.has("q")).toBe(false);
  expect(new Set(filters)).toEqual(new Set([null]));

  await page.goBack();
  await expect(page.locator(`#asset-field-${FIELD_ID}`)).toBeFocused();
  await page.goBack();
  await expect(page.getByLabel("AI 回答摘要")).toContainText(keyword);
  await expect(input).toHaveValue(keyword);
  expect(new URL(page.url()).searchParams.get("q")).toBe(keyword);
  expect(fixtures.asked).toHaveLength(1);

  await input.press("Enter");
  await page.locator(".sp-hit").click();
  await expect(page.locator(".dh-en")).toHaveText(table.name);
  expect(new URL(page.url()).searchParams.get("q")).toBe(keyword);
  await page.reload();
  await page.getByRole("button", { name: "返回数据仓库列表" }).click();
  await expect(page.locator(".asset-page")).toContainText(table.cn);
  expect(new URL(page.url()).searchParams.get("q")).toBe(keyword);
  expect(filters.at(-1)).toBe(keyword);
  expect(fixtures.asked).toHaveLength(1);
});

test("late navigation menus preserve the new draft and the exact submitted payload", async ({ page }) => {
  const fixtures = await openAiPortal(page, { holdMenus: true }, "/?q=previous");
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await expect(page.locator(".sp-panel-query").first()).toContainText("previous");
  await input.fill("next question");
  fixtures.releaseMenus();
  await expect(page.getByRole("button", { name: "资产", exact: true })).toBeVisible();
  await expect(input).toHaveValue("next question");
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect(page.getByLabel("AI 回答摘要")).toContainText("next question");
  expect(fixtures.asked.map(({ query }) => query)).toEqual(["next question"]);
});

test("a restored signed-in session cannot replace an editable draft during hydration", async ({ page }) => {
  const fixtures = await mockPortalApis(page);
  let releaseIdentity!: () => void;
  const identityReady = new Promise<void>((resolve) => { releaseIdentity = resolve; });
  await page.route("**/api/auth/me", async (route) => {
    await identityReady;
    return route.fulfill({ json: { user: "fixture-reader", role: "maintainer", permissions: [] } });
  });
  await page.goto("/?q=previous");
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await expect(page.getByRole("heading", { name: "准备公开目录" })).toBeVisible();
  await expect(input).toHaveCount(0);
  releaseIdentity();
  await input.fill("new signed-in question");
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect(page.getByLabel("AI 回答摘要")).toContainText("new signed-in question");
  expect(fixtures.asked.map((item) => item.query)).toEqual(["new signed-in question"]);
  await page.unroute("**/api/auth/me");
  await page.reload();
  await expect(page.getByRole("button", { name: "问 AI", exact: true })).toBeVisible();
  await expect(page.getByRole("tab", { name: /搜索结果/ })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByLabel("AI 回答摘要")).toHaveCount(0);
  expect(fixtures.asked).toHaveLength(1);
});

test("Ask accepts 500 Unicode code points and rejects 501 before sending", async ({ page }) => {
  const fixtures = await openAiPortal(page);
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  const ask = page.getByRole("button", { name: "问 AI", exact: true });
  const question = "deterministic-count ".padEnd(499, "表") + "𠮷";

  await input.fill(question + "店");
  await ask.click();
  await expect(page.getByRole("alert")).toContainText("1–500");
  expect(fixtures.asked).toHaveLength(0);

  await input.fill(`  ${question}  `);
  await ask.click();
  const card = page.getByRole("region", { name: "确定性统计结果" });
  await expect(card).toContainText("118 张表");
  await page.reload();
  await expect(card).toContainText("118 张表");
  expect(fixtures.asked).toEqual([{ query: question, scope: "all", topK: 10 }]);
});

test("a long Unicode answer keeps its citation after refresh without another ask", async ({ page }) => {
  await openAiPortal(page);
  const query = "请解释门店字段";
  const text = "𠮷安门店。".repeat(400);
  const field = { ...candidate(), matchEvidence: ["𠮷安门店".repeat(64)] };
  let requests = 0;
  await page.route("**/api/ai/ask/stream", (route) => {
    requests++;
    return route.fulfill(sseResponse({ ...answer(query), answer: text, candidates: [field] }, query));
  });
  await page.getByRole("textbox", { name: "搜索数据资产" }).fill(query);
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  const summary = page.getByLabel("AI 回答摘要");
  const citation = page.locator(".sp-ai-citation-toggle");
  await expect(summary).toHaveText(text);
  await expect(citation).toBeVisible();
  await page.reload();
  await expect(summary).toHaveText(text);
  await expect(citation).toBeVisible();
  expect(requests).toBe(1);
});

test("count directory back and refresh restore the completed card without another ask", async ({ page }, testInfo) => {
  const fixtures = await openAiPortal(page);
  const query = "deterministic-count question";
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  const ask = page.getByRole("button", { name: "问 AI", exact: true });
  const card = page.getByRole("region", { name: "确定性统计结果" });
  await input.fill(query);
  await ask.click();
  await card.getByRole("link").click();
  await expect(page).toHaveURL(/data-warehouse.*layer=DM/);
  await expect(page.getByRole("heading", { name: "数据资产", exact: true })).toBeVisible();
  await page.goBack();
  await expect(card).toContainText("118 张表");
  await page.reload();
  await expect(card).toContainText("118 张表");
  await expect(input).toHaveValue(query);
  expect(fixtures.asked.map((item) => item.query)).toEqual([query]);
  await page.screenshot({ path: testInfo.outputPath("restored-count.png"), fullPage: true });
  await ask.click();
  await expect(card).toContainText("118 张表");
  await input.fill("next question");
  await ask.click();
  await expect(page.getByLabel("AI 回答摘要")).toContainText("next question");
  expect(fixtures.asked.map((item) => item.query)).toEqual([query, query, "next question"]);
});

for (const [sample, answer] of [["contract", "local_answered"], ["legacy", "hybrid_answered"]] as const) {
  test(`production SSE replay renders the Phase 2 answer and server cancellation (${sample})`, async ({ page }, testInfo) => {
    const path = new URL(`../../backend/tests/fixtures/ai_ask_stream_${sample}.json`, import.meta.url);
    const { scenarios } = JSON.parse(readFileSync(path, "utf8")) as {
      scenarios: { name: string; query: string; events: { event: string; data: string }[] }[];
    };
    await openAiPortal(page);
    let posts = 0;
    await page.route("**/api/ai/ask/stream", async (route) => {
      const { query } = route.request().postDataJSON();
      const record = scenarios.find((s) => s.query === query && [answer, "cancelled"].includes(s.name))!;
      posts++;
      return route.fulfill({
        contentType: "text/event-stream",
        body: ": keep-alive\n\n" + record.events.map((f) => `event: ${f.event}\ndata: ${f.data}\n\n`).join(""),
      });
    });
    const input = page.getByRole("textbox", { name: "搜索数据资产" });
    const ask = page.getByRole("button", { name: "问 AI", exact: true });
    const label = "DAP683_REDEMPTION_DAILY";
    await input.fill(label);
    await ask.click();
    await expect(page.getByLabel(sample === "legacy" ? "AI 部分回答" : "AI 回答摘要")).toContainText("验收门店兑换核销日表");
    const source = page.getByRole("button", { name: `查看数据表详情：${label} · 验收门店兑换核销日表` });
    await expect(source).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath("phase2-replayed-answer.png"), fullPage: true });
    await source.click();
    await expect(page).toHaveURL(/assetId=31/);
    await page.goBack();
    await expect(source).toBeVisible();
    await page.reload();
    await expect(source).toBeVisible();
    expect(posts).toBe(1);
    if (sample === "legacy") {
      await expect(page.getByLabel("AI 部分回答")).toContainText("Hybrid 仅执行 Local");
      expect(await page.evaluate(() => JSON.stringify(history.state?.dapCompletedAskV1))).toContain("external-gate");
    }
    await input.fill("取消问答");
    await ask.click();
    await expect(page.locator(".sp-ai-state[role=status]")).toHaveText("问答已取消。");
    await page.reload();
    await expect(ask).toBeVisible();
    await expect(source).toHaveCount(0);
    expect(posts).toBe(2);
  });
}

test("existing q/scope URL filters restore the traditional search result mode", async ({ page }) => {
  const query = "candidate account balance";
  const fixtures = await openAiPortal(page, undefined, `/?q=${encodeURIComponent(query)}&scope=asset`);
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await expect(input).toHaveValue(query);
  await expect(page.getByRole("group", { name: "搜索范围" }).getByRole("button", { name: "资产", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("tab", { name: /搜索结果/ })).toHaveAttribute("aria-selected", "true");
  await expect(page.locator("#sp-search-panel .sp-hit").first()).toBeVisible();
  await expect.poll(() => new URL(page.url()).searchParams.get("q")).toBe(query);
  await expect.poll(() => new URL(page.url()).searchParams.get("scope")).toBe("asset");
  expect(fixtures.searches.some((item) => item.query === query && item.scope === "asset")).toBe(true);
});

test("clearing a scoped deep-link before menus load does not restore its initial query", async ({ page }) => {
  const query = "candidate account balance";
  const fixtures = await openAiPortal(
    page,
    { holdMenus: true },
    `/?q=${encodeURIComponent(query)}&scope=asset`,
  );
  await fixtures.waitForMenuRequest();

  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await expect(input).toHaveValue(query);
  await input.fill("");
  await input.press("Enter");
  await expect(input).toHaveValue("");
  await expect.poll(() => new URL(page.url()).searchParams.get("q")).toBeNull();

  fixtures.releaseMenus();
  await expect(page.getByRole("button", { name: "资产", exact: true })).toBeVisible();
  await expect(input).toHaveValue("");
  await expect.poll(() => new URL(page.url()).searchParams.get("q")).toBeNull();
  expect(fixtures.searches).toHaveLength(0);
});

test("list answer is explicitly partial and keeps verified table/field references clickable", async ({ page }) => {
  await openAiPortal(page);
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await input.fill("我们行有哪些存款字段和表？");
  await page.getByRole("button", { name: "问 AI", exact: true }).click();

  await expect(page.getByLabel("AI 部分回答")).toContainText("不代表完整清单");
  await expect(page.locator(".sp-ai-answer-note")).toContainText("有界检索结果可能不完整");
  const sources = page.getByRole("region", { name: "已核实引用来源" });
  await expect(sources).toBeVisible();
  await expect(sources).toContainText("已核实引用来源");
  await expect(page.getByRole("button", { name: `查看字段详情：${longField}` })).toBeVisible();
});

for (const evidence of ["direct", "mixed", "related"] as const) {
  test(`partial answer describes ${evidence} citations across locales and reload`, async ({ page }) => {
    await openAiPortal(page, { typedAssetModules: true });
    const query = "能否确认计算口径和来源？";
    const related = { ...typedAnswer("indicator").candidates[0]!, relevance: "related" };
    const candidates = evidence === "mixed" ? [related, candidate()] : [evidence === "direct" ? candidate() : related];
    const response = {
      ...answer(query), status: "partial_answer", reasonCode: "partial_results", answer: "尚未核实计算口径。",
      candidates,
      citations: candidates.map(({ assetId, assetType, fieldId, source }) => ({ assetId, assetType, fieldId, source })),
    };
    let posts = 0;
    await page.route("**/api/ai/ask/stream", route => {
      posts += 1;
      return route.fulfill(sseResponse(response, query));
    });
    await page.getByRole("textbox", { name: "搜索数据资产" }).fill(query);
    await page.getByRole("button", { name: "问 AI", exact: true }).click();
    const note = page.locator(".sp-ai-answer-note");
    await expect(page.getByLabel("AI 部分回答")).toContainText(response.answer);
    await expect(page.locator(".sp-ai-candidate")).toHaveCount(response.citations.length);
    const checkDescriptions = async (directLabel: string, relatedLabel: string) => {
      for (const [index, item] of candidates.entries()) {
        const row = page.locator(".sp-ai-citation").nth(index);
        const label = item.relevance === "direct" ? directLabel : relatedLabel;
        await expect(row.locator(".sp-ai-candidate")).toHaveAccessibleDescription(label);
        await expect(row.locator(".sp-ai-citation-toggle")).toHaveAccessibleDescription(label);
      }
    };
    await checkDescriptions("直接相关", "相关线索 · 非直接结论");
    await expect(note).toContainText(evidence === "related" ? "仅找到相关线索" : "下方引用只支持部分内容");
    await page.getByRole("button", { name: "切换到英文" }).click();
    const english = evidence === "related" ? "The available leads" : "The citations below support part of the answer";
    await expect(note).toContainText(english);
    await checkDescriptions("Direct evidence", "Related lead · Indirect");
    await page.reload();
    await expect(note).toContainText(english);
    await checkDescriptions("Direct evidence", "Related lead · Indirect");
    expect(posts).toBe(1);
  });
}

// Identities verified against demo/seed_loader.py on the retail seed. HTTP/SSE fixtures only.
const salesTable = {
  assetId: 22, name: "DWS_TRADE_SALES_STAT_1D", cn: "全渠道销售汇总日表",
  fields: [
    { fieldId: 179, name: "sales_amount", cn: "净销售额", type: "NUMERIC" },
    { fieldId: 180, name: "gross_sales_amount", cn: "销售总额（GMV）", type: "NUMERIC" },
  ],
};

for (const field of [...salesTable.fields, null]) {
  const name = field?.name ?? salesTable.name;
  test(`intercepted retail citation opens ${name} by stable identity`, async ({ page }) => {
    const query = "净销售额和销售总额分别对应哪个字段？";
    await openAiPortal(page);
    const parent = {
      assetType: "table", assetId: salesTable.assetId, tableName: salesTable.name,
      tableDisplayName: salesTable.cn, tableDescription: "", domain: "交易", layer: "DWS",
      source: "dap_catalog", matchReason: "零售目录夹具", relevance: "direct",
    };
    const candidates = [parent, ...salesTable.fields.map((f) => ({
      ...parent, assetType: "field", fieldId: f.fieldId, fieldName: f.name,
      fieldDisplayName: f.cn, fieldDescription: "",
    }))];
    const response = {
      ...answer(query), candidates,
      citations: candidates.map((c) => ({
        assetType: c.assetType, assetId: c.assetId, source: c.source, fieldId: "fieldId" in c ? c.fieldId : null,
      })),
    };
    let askCount = 0;
    await page.route("**/api/ai/ask/stream", (route) => {
      askCount++;
      return route.fulfill({
        contentType: "text/event-stream",
        body: executionEvent("answer", "answer", "已返回引用", { response })
          + executionEvent("done", "done", "完成", { status: "completed" }),
      });
    });
    await page.route("**/api/assets/22", (route) => route.fulfill({ json: { data: salesTable } }));
    await page.getByRole("textbox", { name: "搜索数据资产" }).fill(query);
    await page.getByRole("button", { name: "问 AI", exact: true }).click();
    await page.getByRole("button", { name: `查看${field ? "字段" : "数据表"}详情：${name} · ${field?.cn ?? salesTable.cn}`, exact: true }).click();
    await expect(page.locator(".dh-en")).toHaveText(salesTable.name);
    const link = new URL(page.url());
    expect(link.searchParams.has("q")).toBe(false);
    expect(link.searchParams.get("assetId")).toBe("22");
    expect(link.searchParams.get("fieldId")).toBe(field ? String(field.fieldId) : null);
    const current = page.locator('table.fields tr[aria-current="true"]');
    if (!field) {
      await expect(current).toHaveCount(0);
      await page.goBack();
      await expect(page.getByRole("region", { name: "已核实引用来源" })).toBeVisible();
      expect(askCount).toBe(1);
      return;
    }
    await expect(current).toHaveId(`asset-field-${field.fieldId}`);
    await expect(current.locator(".c-name")).toHaveText(name);
    await expect(current).toBeFocused();
    await expect(current).toBeInViewport();
    await page.screenshot({ path: test.info().outputPath(`field-${field.fieldId}.png`) });
    await page.reload();
    await expect(current).toBeFocused();
    await page.getByRole("textbox", { name: "在当前表内筛选字段" }).fill("unrelated");
    await expect(current).toHaveCount(0);
    await page.goBack();
    await expect(page.getByRole("textbox", { name: "搜索数据资产" })).toHaveValue(query);
    await expect(page.getByRole("region", { name: "已核实引用来源" })).toBeVisible();
    await page.goForward();
    await expect(current).toHaveId(`asset-field-${field.fieldId}`);
    await expect(current).toBeFocused();
    expect(askCount).toBe(1);
  });
}

test("intercepted field link waits for detail and takes precedence over a stale DDL tab", async ({ page }) => {
  await mockPortalApis(page);
  let releaseDetail!: () => void;
  const gate = new Promise<void>((resolve) => { releaseDetail = resolve; });
  await page.route("**/api/assets/22", async (route) => {
    await gate;
    return route.fulfill({ json: { data: salesTable } });
  });

  await page.goto(`/data-warehouse/${salesTable.name}?assetId=22&fieldId=180&tab=ddl`);
  await expect(page.getByText("加载表详情", { exact: true })).toBeVisible();
  await expect(page.locator(".dap-ui-error-state")).toHaveCount(0);
  releaseDetail();
  await expect(page.locator("#asset-field-180")).toBeFocused();
  await expect(page.getByRole("tab", { name: /字段信息/ })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("tab", { name: "建表语句" }).click();
  await expect(page).toHaveURL(/assetId=22&tab=ddl$/);
  await page.reload();
  await expect(page.getByRole("tab", { name: "建表语句" })).toHaveAttribute("aria-selected", "true");
});

test("intercepted field link rejects missing, mismatched and forbidden records and can retry", async ({ page }) => {
  await mockPortalApis(page);
  await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
  const field = salesTable.fields[0]!;
  const responses = [
    { data: { ...salesTable, fields: [salesTable.fields[1]] } },
    { data: { ...salesTable, fields: [{ ...field, assetId: 21 }] } },
    { data: { ...salesTable, assetId: 21 } },
  ];
  let forbidden = true;
  await page.route("**/api/assets/22", (route) => {
    const json = responses.shift();
    if (json) return route.fulfill({ json });
    if (forbidden) return route.fulfill({ status: 403, json: { message: "Access denied" } });
    return route.fulfill({ json: { data: salesTable } });
  });
  await page.goto(`/data-warehouse/${salesTable.name}?assetId=22&fieldId=${field.fieldId}`);
  const error = page.locator(".dap-ui-error-state");
  for (let attempt = 0; attempt < 3; attempt++) {
    await expect(error).toContainText("Referenced field unavailable");
    await expect(page.locator("table.fields")).toHaveCount(0);
    const loaded = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/assets/22");
    await error.getByRole("button").click();
    await loaded;
  }
  await expect(error).toContainText("Could not load table details");
  await expect(page.locator("table.fields")).toHaveCount(0);
  forbidden = false;
  await error.getByRole("button").click();
  await expect(page.locator("#asset-field-179")).toBeFocused();
});

for (const { assetType, label, path } of [
  { assetType: "report", label: "报表", path: "report-assets" },
  { assetType: "indicator", label: "指标", path: "indicator-maintenance" },
  { assetType: "api", label: "API", path: "api-assets" },
] as const) {
  test(`typed ${assetType} citation opens its existing detail route`, async ({ page }) => {
    const fixtures = await openAiPortal(page, { typedAssetModules: true });
    const code = `SYNTH_${assetType.toUpperCase()}_001`;
    await page.getByRole("textbox", { name: "搜索数据资产" }).fill(`typed-citation:${assetType}`);
    await page.getByRole("button", { name: "问 AI", exact: true }).click();

    const sources = page.getByRole("region", { name: "已核实引用来源" });
    await expect(sources).toContainText(`合成${label}资产`);
    const source = page.getByRole("button", { name: `查看${label}详情：${code}` });
    await expect(source).toBeVisible();
    const progress = page.locator(".sp-ai-execution");
    const summary = progress.locator(":scope > summary");
    await expect(summary).toContainText("已核实 1 项资产 · 来源可追溯");
    await source.click();
    await expect.poll(() => new URL(page.url()).pathname).toBe(`/${path}/${code}`);
    expect(new URL(page.url()).searchParams.has("q")).toBe(false);
    await page.goBack();
    await expect(source).toBeVisible();
    await expect(summary).toContainText("已核实 1 项资产 · 来源可追溯");
    await summary.click();
    const verification = progress.locator(".sp-ai-stage-description").nth(2);
    await expect(verification).toHaveText("已核实 1 项资产");
    const details = progress.locator(".sp-ai-execution-details");
    await details.locator(":scope > summary").click();
    await expect(details).toContainText("已核实 1 项资产");
    await expect(details).not.toContainText(longField);
    await details.locator(".sp-ai-execution-nested > summary").click();
    const hit = details.locator(".sp-ai-execution-nested li > span");
    await expect(hit).toHaveText(`${label}：${code}（资产 ID ${code}）`);
    await page.getByRole("button", { name: "切换到英文" }).click();
    const type = { report: "Report", indicator: "Metric", api: "API" }[assetType];
    await expect(hit).toHaveText(`${type}: ${code} (asset ID ${code})`);
    await expect(verification).toHaveText("Verified 1 asset");
    await summary.click();
    await expect(summary).toContainText("Verified 1 asset · Traceable sources");
    expect(fixtures.asked).toHaveLength(1);
  });
}

test("unknown hit types stay generic and a planned count cannot become a verified total", async ({ page }) => {
  await openAiPortal(page, { typedAssetModules: true });
  const response = typedAnswer("report");
  const body = [
    executionEvent("step_complete", "search-0123456789abcdef", "", {
      hits: [{ entityType: "unknown", name: "Other", assetId: "OTHER" }],
    }),
    executionEvent("step_start", "verification", "", { candidateCount: 9 }),
    executionEvent("step_complete", "verification", "", {
      source: "dap_authoritative_metadata", verifiedTableCount: 0, verifiedFieldCount: 0,
    }),
    executionEvent("answer", "answer", "", { response }),
    executionEvent("done", "done", "", { status: "completed", stepCount: 2 }),
  ].join("");
  await page.route("**/api/ai/ask/stream", route => route.fulfill({ contentType: "text/event-stream", body }));
  await page.getByRole("textbox", { name: "搜索数据资产" }).fill("查询报表");
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect(page.getByLabel("AI 回答摘要")).toContainText(response.answer);
  const progress = page.locator(".sp-ai-execution");
  await expect(progress.locator(":scope > summary")).not.toContainText("项资产");
  await progress.locator(":scope > summary").click();
  await progress.locator(".sp-ai-execution-details > summary").click();
  await progress.locator(".sp-ai-execution-nested > summary").click();
  await expect(progress.locator(".sp-ai-execution-nested li > span")).toHaveText("资产：Other（资产 ID OTHER）");
  await expect(progress).not.toContainText("项资产");
});

test("answer Markdown and compact evidence keep their reading order on desktop, tablet and mobile", async ({ page }, testInfo) => {
  await openAiPortal(page);
  const markdown = [
    "# Daily sales",
    "Use **Sales amount** and `gross_sales_amount`.\nCheck the effective-order scope.",
    "## Steps\n1. Open the daily report.\n2. Verify the metric.",
    "- Daily coverage\n- Catalog reference",
    `| Metric | Period | Scope | Technical identifier |\n| --- | --- | --- | --- |\n| GMV | Day | All channels | \`${longField}\` |`,
    `\`\`\`sql\nSELECT ${longField} FROM retail_sales\n\`\`\``,
    "See [model link](https://example.invalid/docs) and ![illustration](https://example.invalid/diagram.png).",
    "<span data-model-html>Literal model text</span>",
  ].join("\n\n");
  const direct = candidate();
  const related = { ...typedAnswer("indicator").candidates[0]!, relevance: "related" };
  const response = {
    ...answer("daily sales"),
    answer: markdown,
    candidates: [direct, related],
    citations: [
      { assetId: direct.assetId, assetType: "field", fieldId: direct.fieldId, source: direct.source },
      ...typedAnswer("indicator").citations,
    ],
  };
  await page.route("**/api/ai/ask/stream", (route) => route.fulfill(sseResponse(response, "daily sales")));
  await page.getByRole("button", { name: "切换到英文" }).click();
  await page.getByRole("textbox", { name: "Search data assets or ask AI a question" }).fill("daily sales");
  await page.getByRole("button", { name: "Ask AI", exact: true }).click();

  const result = page.getByRole("region", { name: "AI answer result" });
  const answerBody = result.getByLabel("AI answer text");
  const citations = result.getByRole("region", { name: "Verified citations" });
  const progress = result.locator(".sp-ai-execution");
  await expect(result).toHaveClass(/\bdap-ui-surface\b/);
  const cardBounds = await result.boundingBox();
  const tabBounds = await page.locator(".sp-result-tabs").boundingBox();
  expect(cardBounds?.x).toBe(tabBounds?.x);
  expect(cardBounds?.width).toBe(tabBounds?.width);
  await expect(result.getByRole("heading", { name: "AI answer", level: 2 })).toBeVisible();
  await expect(answerBody.getByRole("heading", { name: "Daily sales", level: 3 })).toBeVisible();
  await expect(answerBody.getByRole("heading", { name: "Steps", level: 4 })).toBeVisible();
  await expect(answerBody.locator("strong")).toHaveText("Sales amount");
  await expect(answerBody.locator("p > code")).toHaveText("gross_sales_amount");
  await expect(answerBody.locator("p br")).toHaveCount(1);
  await expect(answerBody.locator("ol > li")).toHaveCount(2);
  await expect(answerBody.locator("ul > li")).toHaveCount(2);
  await expect(answerBody.getByRole("table")).toBeVisible();
  await expect(answerBody.locator("pre")).toContainText(`SELECT ${longField}`);
  await expect(answerBody).toContainText("model link");
  await expect(answerBody).toContainText("illustration");
  await expect(answerBody).toContainText("<span data-model-html>Literal model text</span>");
  await expect(answerBody.locator("a, img, [data-model-html]")).toHaveCount(0);
  await expect(result.locator(".sp-ai-question")).toHaveCount(0);

  await expect(citations).toContainText("2 sources");
  await expect(citations.getByText("Direct evidence", { exact: true })).toBeVisible();
  await expect(citations.getByText("Related lead · Indirect", { exact: true })).toBeVisible();
  const citationDetails = citations.getByRole("button", { name: "Citation details for 账户余额金额字段" });
  await expect(citationDetails).toHaveAttribute("aria-expanded", "false");
  await expect(citations.getByText(/Catalog scope:/).first()).toBeHidden();
  await citationDetails.click();
  await expect(citationDetails).toHaveAttribute("aria-expanded", "true");
  await expect(citations.getByText("Catalog scope: 合成账户主题域 / DWS")).toBeVisible();
  await expect(citations.getByText(`Evidence source: DAP asset catalog · ${direct.matchReason}`)).toBeVisible();
  await expect(citations.getByText(longField, { exact: true })).toBeVisible();
  await citationDetails.click();
  await expect(citationDetails).toHaveAttribute("aria-expanded", "false");
  await expect(progress).not.toHaveAttribute("open", "");
  await expect(progress.locator(":scope > summary")).toContainText("Verified 1 table · 1 field · Traceable sources");
  const ordered = await result.evaluate((element) => {
    const nodes = [".sp-ai-summary", ".sp-ai-candidates", ".sp-ai-execution"].map((selector) =>
      element.querySelector(selector)!,
    );
    return nodes.slice(1).every((node, index) =>
      Boolean(nodes[index]!.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING),
    );
  });
  expect(ordered).toBe(true);

  await page.getByRole("button", { name: "Switch to dark theme" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  for (const viewport of [{ width: 768, height: 1024 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(viewport);
    await expectNoHorizontalOverflow(page);
    await expect(answerBody).toHaveCSS("font-size", "16px");
    const code = answerBody.getByRole("region", { name: "Code block" });
    expect(await code.evaluate((element) => element.scrollWidth > element.clientWidth)).toBe(true);
    if (viewport.width === 390) {
      const table = answerBody.getByRole("region", { name: "Answer table" });
      expect(await table.evaluate((element) => element.scrollWidth > element.clientWidth)).toBe(true);
      await table.focus();
      await expect(table).toBeFocused();
    }
    await result.getByRole("heading", { name: "AI answer", exact: true }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: testInfo.outputPath(`ai-answer-dark-en-${viewport.width}.png`) });
  }
});

test("safe diagnostics copy excludes user text, asset names, and arbitrary event data", async ({ page }) => {
  await page.addInitScript(() => {
    const pageWindow = window as Window & { __copiedDiagnostics?: string };
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: async (text: string) => { pageWindow.__copiedDiagnostics = text; } },
    });
  });
  await openAiPortal(page);
  const privateQuery = "PRIVATE_PROMPT_DO_NOT_COPY";
  await page.getByRole("textbox", { name: "搜索数据资产" }).fill(privateQuery);
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect(page.getByLabel("AI 回答摘要")).toBeVisible();
  const execution = page.locator(".sp-ai-execution-shell");
  const copy = execution.getByRole("button", { name: "复制排查信息" });
  await expect(copy).toBeHidden();
  await execution.locator(".sp-ai-execution > summary").click();
  await expect(copy).toBeHidden();
  await execution.locator(".sp-ai-execution-details > summary").click();
  await copy.click();
  await expect(execution.getByText("已复制排查信息")).toBeVisible();

  const copied = await page.evaluate(() => (window as Window & { __copiedDiagnostics?: string }).__copiedDiagnostics || "");
  expect(copied).toContain("dap-ai-ask-diagnostics-v1");
  expect(copied).toContain("requestCount");
  expect(copied).not.toContain(privateQuery);
  expect(copied).not.toContain(longName);
  expect(copied).not.toContain(longField);
  expect(copied).not.toContain("matchedTerms");
});

test("true zero-match offers AI with the existing query; no-evidence refusal is explicit", async ({ page }) => {
  const fixtures = await openAiPortal(page);
  const query = "未登记业务字段在哪里？";
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await input.fill(query);
  await page.getByRole("button", { name: "搜索", exact: true }).click();
  await expect(page.getByRole("heading", { name: "没有找到精确匹配的资产" })).toBeVisible();
  const ask = page.getByRole("button", { name: "问 AI 找资产" });
  await expect(ask).toBeVisible();
  await input.fill("下一条问题");
  await expect(ask).toHaveCount(0);
  await input.fill(query);
  await ask.click();
  await expect(page.getByText("当前元数据不足以确认。", { exact: true })).toBeVisible();
  await expect(page.locator(".sp-ai-answer-note")).toContainText("本次检索未返回匹配项");
  const progress = page.locator(".sp-ai-execution");
  await progress.locator(":scope > summary").click();
  await expect(progress).toContainText("已合并检索结果；没有找到可核实资产。");
  await expect(progress).toContainText("去重后保留 0 个候选资产身份。");
  await expect(progress).not.toContainText("RRF");
  await expect(progress).not.toContainText("同一身份只保留第一次命中");
  await expect(progress).not.toContainText("模型已基于");
  expect(fixtures.asked[0]?.query).toBe(query);
  await expect(input).toHaveValue(query);
});

test("scoped zero matches keep the category and only ask on explicit activation", async ({ page }) => {
  const fixtures = await openAiPortal(page, { recommendationCount: 5 });
  const query = "未登记的字段 & 口径在哪里？";
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  const asset = page.getByRole("group", { name: "搜索范围" }).getByRole("button", { name: "资产", exact: true });
  await asset.click();
  await input.fill(query);
  await input.press("Enter");
  const panel = page.locator("#sp-search-panel");
  await expect(panel.getByRole("heading", { name: "没有找到精确匹配的资产" })).toBeVisible();
  await expect(panel.locator(".sp-empty")).toContainText("资产 0 条");
  await expect(panel.locator(".sp-empty")).toContainText("检索范围不限于当前分类");
  const browse = panel.getByRole("region", { name: "浏览其他目录资产" });
  await expect(browse.locator(".sp-rag-hit")).toHaveCount(5);
  await expect(browse).not.toContainText("匹配依据");
  await expect(browse.locator(".sp-rag-hit-evidence")).toHaveText(["已通过当前共享目录校验"]);
  expect(fixtures.searches).toEqual([{ query, scope: "asset" }]);
  expect(fixtures.asked).toEqual([]);

  const ask = panel.getByRole("button", { name: "问 AI 找资产" });
  await expect(ask).toBeVisible();
  await input.fill("");
  await expect(ask).toHaveCount(0);
  await expect(panel).not.toContainText("检索范围不限于当前分类");
  await input.fill(query);
  await ask.press("Enter");
  await expect(page.getByText("当前元数据不足以确认。", { exact: true })).toBeVisible();
  expect(fixtures.asked).toEqual([{ query, scope: "all", topK: 10 }]);
  expect(new URL(page.url()).searchParams.get("q")).toBe(query);
  expect(new URL(page.url()).searchParams.get("scope")).toBe("asset");
  await page.getByRole("tab", { name: /搜索结果/ }).click();
  await panel.getByRole("button", { name: "清空搜索" }).click();
  await expect(input).toHaveValue("");
  await expect(input).toBeFocused();
  await expect(asset).toHaveAttribute("aria-pressed", "true");
  expect(new URL(page.url()).searchParams.has("q")).toBe(false);
  expect(new URL(page.url()).searchParams.get("scope")).toBe("asset");
  expect(fixtures.searches).toHaveLength(1);
  expect(fixtures.asked).toHaveLength(1);
});

test("zero matches with five recommendations switches to AI without stacking or late scrolling", async ({ page }, testInfo) => {
  const fixtures = await openAiPortal(page, { recommendationCount: 5, holdFirstAsk: true });
  const query = "zzz_nonexistent_asset_99999";
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await input.fill(query);
  await page.getByRole("button", { name: "搜索", exact: true }).click();
  await expect(page.getByRole("heading", { name: "没有找到精确匹配的资产" })).toBeVisible();
  const browse = page.getByRole("region", { name: "浏览其他目录资产" });
  await expect(browse.locator(".sp-rag-hit")).toHaveCount(5);
  await expect(browse).not.toContainText("匹配依据");
  await expect(page.getByRole("region", { name: "相关资产推荐" })).toHaveCount(0);
  await expect(browse.getByText("已通过当前共享目录校验", { exact: true })).toHaveCount(1);
  await expect(browse.locator(".sp-rag-hit-evidence")).toHaveCount(1);
  await expect.poll(() => input.evaluate(el => {
    const main = el.closest(".main")!;
    const delta = el.closest(".sp-search-wrap")!.getBoundingClientRect().top - main.getBoundingClientRect().top;
    return Math.abs(delta - 14);
  })).toBeLessThan(3);

  try {
    await page.getByRole("button", { name: "问 AI 找资产" }).click();
    await expect(page.getByRole("tab", { name: /AI 问答/ })).toHaveAttribute("aria-selected", "true");
    await expect(page.locator("#sp-search-panel .sp-rag-hit").first()).toBeHidden();
    await expect(page.getByRole("button", { name: "取消问答" })).toBeVisible();
    // The shorter answer layout can clamp to the end of the scroll container.
    // Check the reachable start position before exercising a manual scroll.
    await expect.poll(() => page.locator(".main").evaluate((main) => {
      const result = main.querySelector(".sp-results")!;
      const requested = result.getBoundingClientRect().top - main.getBoundingClientRect().top + main.scrollTop - 14;
      const reachable = Math.min(Math.max(0, requested), main.scrollHeight - main.clientHeight);
      return Math.abs(reachable - main.scrollTop);
    })).toBeLessThan(3);
    await page.locator(".main").evaluate((main) => main.scrollTo({ top: 0, behavior: "instant" }));
  } finally {
    fixtures.releaseFirstAsk();
  }
  await expect(page.getByLabel("AI 回答摘要")).toContainText(query);
  expect(await page.locator(".main").evaluate((main) => main.scrollTop)).toBe(0);
  await page.setViewportSize({ width: 1440, height: 960 });
  await page.screenshot({ path: testInfo.outputPath("search-ai-tabs-no-stack-1440.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expectNoHorizontalOverflow(page);
  await page.screenshot({ path: testInfo.outputPath("search-ai-tabs-no-stack-390.png"), fullPage: true });
  expect(fixtures.asked.map((item) => item.query)).toEqual([query]);
  expect(fixtures.searches).toHaveLength(1);
});

test("switching tabs during an AI request preserves running state and sends one request", async ({ page }) => {
  const fixtures = await openAiPortal(page, { delayFirstAsk: true });
  const query = "cancel-first running query";
  await page.getByRole("textbox", { name: "搜索数据资产" }).fill(query);
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect(page.getByRole("button", { name: "取消问答" })).toBeVisible();
  await expect(page.locator(".sp-ai-execution")).toHaveAttribute("open", "");
  await page.getByRole("tab", { name: /搜索结果/ }).click();
  await expect(page.getByText("尚未对“cancel-first running query”执行传统搜索。")).toBeVisible();
  await page.getByRole("tab", { name: /AI 问答/ }).click();
  await expect(page.getByRole("button", { name: "取消问答" })).toBeVisible();
  expect(fixtures.asked).toHaveLength(1);
  await expect(page.getByLabel("AI 回答摘要")).toContainText(query);
  expect(fixtures.asked).toHaveLength(1);
});

test("execution stays expanded while running and auto-collapses with a detailed-process entry", async ({ page }) => {
  const fixtures = await openAiPortal(page, { holdFirstAsk: true });
  const query = "slow-old auto-collapse question";
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await input.fill(query);
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  const progress = page.locator(".sp-ai-execution");
  try {
    await expect(progress).toHaveAttribute("open", "");
    await expect(page.getByRole("button", { name: "取消问答" })).toBeVisible();
    await progress.locator(":scope > summary").click();
    await expect(progress).toHaveAttribute("open", "");
    await expect(page.getByRole("button", { name: "取消问答" })).toBeVisible();
  } finally {
    fixtures.releaseFirstAsk();
  }
  await expect(page.getByLabel("AI 回答摘要")).toContainText(query);
  await expect(progress).not.toHaveAttribute("open", "");
  await expect(progress.locator(":scope > summary")).toContainText("查看详细过程");
  await progress.locator(":scope > summary").click();
  await expect(progress).toHaveAttribute("open", "");
  await expect(progress.locator(".sp-ai-stage-list > li")).toHaveCount(4);
  const fullSteps = progress.locator(".sp-ai-execution-details");
  await expect(fullSteps).not.toHaveAttribute("open", "");
  await fullSteps.locator(":scope > summary").click();
  await expect(fullSteps).toHaveAttribute("open", "");
  await expect(progress).toContainText("RRF");
  const summaries = progress.locator(".sp-ai-stage-description");
  await expect(summaries).toContainText(["找到 1 个候选", "已核实 1 张表 · 1 个字段"]);
  await expect(progress.locator(".sp-ai-stage-list")).not.toContainText("多路检索");
  await page.getByRole("button", { name: "切换到英文" }).click();
  await expect(summaries).toHaveText([
    "Identified “合成账户余额”", "Found 1 candidate", "Verified 1 table · 1 field", "Answer generated",
  ]);
});

test("a running progress expansion never prevents automatic collapse after completion", async ({ page }) => {
  await openAiPortal(page, { delayFirstAsk: true });
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await input.fill("slow-old expanded auto-collapse question");
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  const progress = page.locator(".sp-ai-execution");
  await expect(progress).toHaveAttribute("open", "");
  await expect(progress.locator(".sp-ai-stage-list > li")).toHaveCount(4);
  await expect(page.getByLabel("AI 回答摘要")).toContainText("slow-old expanded auto-collapse question");
  await expect(progress).not.toHaveAttribute("open", "");
  await expect(progress.locator(":scope > summary")).toContainText("查看详细过程");
});

test("a new AI question supersedes a slow old response without relabeling", async ({ page }) => {
  const fixtures = await openAiPortal(page, { delayFirstAsk: true });
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await input.fill("slow-old question");
  const askButton = page.getByRole("button", { name: "问 AI", exact: true });
  await askButton.click();
  await expect(page.getByRole("button", { name: "取消问答" })).toBeVisible();
  await expect(askButton).toBeDisabled();

  await input.fill("new question after old request");
  await expect(askButton).toBeEnabled();
  await askButton.click();
  await expect.poll(() => fixtures.asked.length).toBe(2);
  await expect(page.getByLabel("AI 回答摘要")).toContainText("new question after old request");
  await page.waitForTimeout(1100);
  const questionContext = page.locator(".sp-ai-question");
  await expect(questionContext).toHaveCount(0);
  await input.fill("unsubmitted edit");
  await expect(questionContext).toHaveText("问答问题：new question after old request");
  await expect(page.getByLabel("AI 回答摘要")).toContainText("new question after old request");
  await expect(page.getByLabel("AI 回答摘要")).not.toContainText("slow-old question");
  expect(fixtures.asked.map((item) => item.query)).toEqual([
    "slow-old question", "new question after old request",
  ]);
});

test("future deterministic catalog counts render as structured evidence without RAG citations", async ({ page }) => {
  const fixtures = await openAiPortal(page);
  await page.getByRole("textbox", { name: "搜索数据资产" }).fill("deterministic-count question");
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  const statistic = page.getByRole("region", { name: "确定性统计结果" });
  await expect(statistic).toContainText("118 张表");
  await expect(statistic).toContainText("主题域=合成主题域");
  await expect(statistic).toContainText("数据分层=数据集市层");
  await expect(statistic.getByRole("link", { name: "查看筛选后的全部资产" })).toHaveAttribute("href", /\/data-warehouse\?/);
  await expect(page.locator(".sp-ai-candidate")).toHaveCount(0);
  const progress = page.locator(".sp-ai-execution");
  await progress.locator(":scope > summary").click();
  await expect(progress).toContainText("DAP 权威目录精确 COUNT：118 张数据表");
  await expect(page.getByRole("tab", { name: /AI 问答/ })).toContainText("已完成");

  const source = await statistic.getByRole("link").getAttribute("href");
  await page.getByRole("button", { name: "切换到英文" }).click();
  const english = page.getByRole("region", { name: "Exact catalog count" });
  const scope = "Count scope: Subject area=合成主题域; Data layer=数据集市层";
  await expect(english).toContainText(scope);
  await page.reload();
  await expect(english).toContainText(scope);
  await expect(english).toContainText("118 tables");
  expect(await english.getByRole("link", { name: "View filtered assets" }).getAttribute("href")).toBe(source);
  expect(fixtures.asked.map((item) => item.query)).toEqual(["deterministic-count question"]);
});

test("report count displays its asset type, exact total, source, report-list link, and SSE progress", async ({ page }) => {
  await openAiPortal(page);
  await page.getByRole("textbox", { name: "搜索数据资产" }).fill("报表资产总数是多少？");
  await page.getByRole("button", { name: "问 AI", exact: true }).click();

  const statistic = page.getByRole("region", { name: "确定性统计结果" });
  await expect(statistic).toContainText("13 个报表资产");
  await expect(statistic).toContainText("资产类型：报表资产");
  await expect(statistic).toContainText("数据来源：DAP 报表资产目录");
  await expect(statistic).toContainText("统计范围：全量目录");
  await expect(statistic.getByRole("link", { name: "查看全部报表资产" })).toHaveAttribute("href", "/report-assets");
  await expect(page.locator(".sp-ai-candidate")).toHaveCount(0);

  const progress = page.locator(".sp-ai-execution");
  await progress.locator(":scope > summary").click();
  await expect(progress).toContainText("DAP 权威目录精确 COUNT：13 个报表资产");
});

test("ambiguous authoritative count stays an explicit failure without a numeric result", async ({ page }) => {
  await openAiPortal(page);
  await page.getByRole("textbox", { name: "搜索数据资产" }).fill("ambiguous-metadata-count question");
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("无法从当前 DAP 目录唯一确认统计范围");
  await expect(page.getByRole("region", { name: "确定性统计结果" })).toHaveCount(0);
  await expect(page.locator(".sp-ai-candidate")).toHaveCount(0);
  await expect(page.getByRole("tab", { name: /AI 问答/ })).toContainText("执行失败");
});

test("failed AI status closes access, retries without replay and ignores stale results", async ({ page }) => {
  const fixture = await mockPortalApis(page);
  let mode: "ready" | "failed" | "delayed" | "revoked" = "ready";
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  let delayed = 0;
  await page.route("**/api/ai/status", async route => {
    if (mode === "failed") return route.fulfill({ status: 503, json: {} });
    if (mode === "revoked") return route.fulfill({ status: 403, json: {} });
    if (mode === "delayed") {
      delayed++;
      await pending;
    }
    return route.fulfill({ json: { enabled: true } });
  });
  await page.goto("/");
  const ask = page.getByRole("button", { name: "问 AI", exact: true });
  const retry = page.getByRole("button", { name: "重新检查 AI 状态" });
  const input = page.locator(".sp-search-field input");
  const refresh = () => page.evaluate(() => { window.dispatchEvent(new Event("focus")); });
  await expect(ask).toBeVisible();
  await input.fill("销售额怎么算？口径是什么，从哪张表出？");
  mode = "failed";
  await refresh();
  await expect(retry).toBeVisible();
  await expect(ask).toHaveCount(0);
  await expect(input).toHaveValue("销售额怎么算？口径是什么，从哪张表出？");
  mode = "ready";
  await retry.click();
  await expect(ask).toBeVisible();
  await expect(retry).toHaveCount(0);
  mode = "delayed";
  await refresh();
  try {
    await expect.poll(() => delayed).toBeGreaterThan(0);
    mode = "revoked";
    await refresh();
    await expect(ask).toHaveCount(0);
  } finally {
    release();
  }
  await input.press("Enter");
  await expect(page.locator(".sp-result-summary")).toBeVisible();
  await expect(ask).toHaveCount(0);
  await expect(retry).toHaveCount(0);
  expect(fixture.asked).toHaveLength(0);
});

test("AI disabled or failed status hides the action; ordinary search failure is not an empty state", async ({ page }) => {
  await openAiPortal(page, { aiEnabled: false });
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await input.fill("search-error");
  await page.getByRole("button", { name: "搜索", exact: true }).click();
  await expect(page.getByText("传统搜索暂不可用")).toBeVisible();
  await expect(page.getByRole("button", { name: "问 AI", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "问 AI 找资产" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "没有找到精确匹配的资产" })).toHaveCount(0);
});

for (const [reasonCode, zh, en] of [
  ["invalid_model_output", "模型返回内容无效，无法解析结构化回答", "The model returned an invalid structured answer"],
  ["invalid_citation", "模型选取的证据未通过引用校验", "The evidence selected by the model failed citation checks"],
  ["asset_verification_unavailable", "未能核实 DAP 权威资产明细", "DAP could not verify the asset details"],
] as const) {
  test(`Ask result and failed step agree on ${reasonCode} across languages`, async ({ page }) => {
    await openAiPortal(page);
    const verification = reasonCode === "asset_verification_unavailable";
    const step = verification ? "verification" : "generating";
    let calls = 0;
    await page.route("**/api/ai/ask/stream", route => {
      calls++;
      return route.fulfill({
        contentType: "text/event-stream",
        body: executionEvent("step_start", step, "", {})
          + executionEvent("step_error", step, "", { errorCode: reasonCode })
          + executionEvent("answer", "answer", "", { response: {
            status: verification ? "retrieval_unavailable" : "generation_unavailable",
            answer: "AI 问答暂不可用，请稍后重试。", citations: [], candidates: [],
            retrievalStatus: verification ? "unavailable" : "available",
            generationStatus: verification ? "not_run" : "unavailable",
            resultsTruncated: false, reasonCode, elapsedMs: 400,
          } })
          + executionEvent("done", "done", "", { status: "failed", stepCount: 1, reasonCode }),
      });
    });
    await page.getByRole("textbox", { name: "搜索数据资产" }).fill("查询字段的含义");
    await page.getByRole("button", { name: "问 AI", exact: true }).click();
    const alert = page.locator(".sp-ai-error[role=alert]");
    await expect(alert).toContainText(zh);
    await expect(alert).not.toContainText(/暂不可用|指标拆解/);
    await expect(page.locator(".sp-ai-summary, .sp-ai-candidates")).toHaveCount(0);
    await expect(page.locator(".sp-ai-answer-status")).toHaveText("执行失败");
    await page.locator(".sp-ai-execution > summary").click();
    await expect(page.locator(".sp-ai-stage-status").last()).toHaveText(verification ? "已跳过" : "未完成");
    await page.locator(".sp-ai-execution-details > summary").click();
    const detail = page.locator(".sp-ai-execution-error");
    await expect(detail).toBeVisible();
    await expect(detail).toHaveText(zh);
    await page.getByRole("button", { name: "切换到英文" }).click();
    await expect(alert).toContainText(en);
    await expect(detail).toHaveText(en);
    expect(calls).toBe(1);
  });
}

for (const failed of [false, true]) {
  test(`typed search details distinguish ${failed ? "visibility failure" : "limited results"} across languages`, async ({ page }) => {
    await openAiPortal(page, { typedAssetModules: true });
    const response = failed ? {
      status: "retrieval_unavailable", answer: "资产检索暂不可用。", citations: [], candidates: [],
      retrievalStatus: "unavailable", generationStatus: "not_run", reasonCode: "visibility_unavailable",
      resultsTruncated: false, elapsedMs: 10,
    } : { ...typedAnswer("indicator"), retrievalStatus: "degraded", resultsTruncated: true };
    const body = [
      executionEvent(failed ? "step_error" : "step_complete", "search-0123456789abcdef", "", {
        providerBranch: "external", requestCount: 1, hits: [],
        status: failed ? "unavailable" : "degraded", errorCode: failed ? "visibility_unavailable" : "results_truncated",
        resultCount: failed ? 0 : 1, verifiedCount: failed ? 0 : 1,
      }),
      ...(failed ? [] : [
        executionEvent("step_complete", "merge", "", { deduplicatedCount: 1, selectedAssetIds: [] }),
        executionEvent("step_complete", "verification", "", {
          source: "dap_authoritative_metadata", candidateCount: 1, verifiedTableCount: 0, verifiedFieldCount: 0,
        }),
        executionEvent("step_complete", "generating", "", { selectedEvidenceCount: 1, citationIds: [] }),
      ]),
      executionEvent("answer", "answer", "", { response }),
      executionEvent("done", "done", "", { status: failed ? "failed" : "completed", stepCount: failed ? 1 : 4 }),
    ].join("");
    await page.route("**/api/ai/ask/stream", route => route.fulfill({ contentType: "text/event-stream", body }));
    await page.getByRole("textbox", { name: "搜索数据资产" }).fill("这个指标的定义是什么？");
    await page.getByRole("button", { name: "问 AI", exact: true }).click();
    await expect(page.locator(failed ? ".sp-ai-error" : ".sp-ai-summary")).toBeVisible();
    await page.locator(".sp-ai-execution > summary").click();
    await page.locator(".sp-ai-execution-details > summary").click();
    const details = page.locator(".sp-ai-execution-details");
    await expect(details.locator(".sp-ai-execution-nested")).toHaveCount(0);
    await expect(details.locator(".sp-ai-execution-error")).toHaveCount(failed ? 1 : 0);
    await expect(details).toContainText(failed ? "目录权限或可见性校验失败" : "本次检索只返回了部分候选。");
    await page.getByRole("button", { name: "切换到英文" }).click();
    await expect(details).toContainText(failed ? "Catalog permission or visibility verification failed" : "The search returned only some of the candidates.");
  });
}

test("failed retrieval without a reported candidate count does not claim active or multi-route search", async ({ page }) => {
  await openAiPortal(page);
  await page.route("**/api/ai/ask/stream", route => route.fulfill(sseResponse({
    status: "retrieval_unavailable", answer: "检索未完成。", citations: [], candidates: [],
    retrievalStatus: "unavailable", generationStatus: "not_run", resultsTruncated: false,
    reasonCode: "retrieval_unavailable", elapsedMs: 3,
  }, "查询字段的含义")));
  await page.getByRole("textbox", { name: "搜索数据资产" }).fill("查询字段的含义");
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect(page.locator(".sp-ai-error")).toContainText("资产检索暂不可用");
  await page.locator(".sp-ai-execution > summary").click();
  const stage = page.locator(".sp-ai-stage").filter({ hasText: "检索资产" });
  await expect(stage).toContainText("未完成");
  await expect(stage.locator(".sp-ai-stage-description")).toHaveCount(0);
  await page.getByRole("button", { name: "切换到英文" }).click();
  const stages = page.locator(".sp-ai-stage-list");
  await expect(stages.locator(".sp-ai-stage-status")).toHaveText(["Completed", "Incomplete", "Skipped", "Skipped"]);
  await expect(stages).not.toContainText(/Searching for assets|Found 0 candidates/);
});

for (const fault of ["unsafe field ID", "skipped retrieval", "empty answer"]) {
  test(`invalid cited result stays out of the page and history: ${fault}`, async ({ page }) => {
    await openAiPortal(page);
    const query = "列出销售资产";
    const response = answer(query);
    if (fault === "unsafe field ID") {
      response.candidates[0]!.fieldId = Number.MAX_SAFE_INTEGER + 1;
      response.citations[0]!.fieldId = Number.MAX_SAFE_INTEGER + 1;
    } else if (fault === "skipped retrieval") response.retrievalStatus = "not_run";
    else response.answer = "  ";
    let requests = 0;
    await page.route("**/api/ai/ask/stream", (route) => {
      requests++;
      return route.fulfill({
        contentType: "text/event-stream",
        body: executionEvent("answer", "answer", "", { response })
          + executionEvent("done", "done", "", { status: "completed" }),
      });
    });
    await page.getByRole("textbox", { name: "搜索数据资产" }).fill(query);
    await page.getByRole("button", { name: "问 AI", exact: true }).click();
    await expect(page.getByRole("tab", { name: "AI 问答 进度中断" })).toBeVisible();
    const message = page.locator(".sp-ai-error[role=alert] span[title]");
    await expect(message).toHaveText("无法核对本次回答和引用，未展示结果。");
    await expect(message).toHaveAttribute("title", /Invalid AI ask candidate|Invalid cited AI answer/);
    await expect(page.locator(".sp-ai-summary, .sp-ai-candidate")).toHaveCount(0);
    expect(await page.evaluate(() => history.state?.dapCompletedAskV1)).toBeFalsy();
    await page.getByRole("button", { name: "切换到英文" }).click();
    await expect(message).toHaveText("Could not verify the answer and its citations. No result was shown.");
    expect(requests).toBe(1);
  });
}

test("a partial answer frame without stream completion keeps the interruption in the header", async ({ page }) => {
  await openAiPortal(page);
  const query = "列出销售资产";
  await page.route("**/api/ai/ask/stream", (route) => route.fulfill({
    contentType: "text/event-stream",
    body: executionEvent("answer", "answer", "", { response: answer(query) }),
  }));
  await page.getByRole("textbox", { name: "搜索数据资产" }).fill(query);
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  const result = page.getByRole("region", { name: "AI 问答结果" });
  await expect(result.getByRole("alert")).toContainText("问答进度事件解析失败");
  await expect(result.getByRole("alert")).not.toContainText("AI 问答请求失败");
  await expect(result.locator(".sp-ai-answer-status")).toHaveText("进度中断");
  await expect(result.locator(".sp-ai-summary")).toHaveCount(0);
  await result.locator(".sp-ai-execution > summary").click();
  await expect(result.getByText("进度流未能有效结束。请检查执行详情。")).toBeVisible();
});

test("model timeout is distinguished and transient ask errors can be retried", async ({ page }) => {
  const fixtures = await openAiPortal(page, { askFailureCount: 1 });
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await input.fill("timeout question");
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect(page.getByText("模型生成超时，未生成回答", { exact: false })).toBeVisible();
  await expect(page.getByText("llm_timeout", { exact: false })).toHaveCount(0);
  const timeoutAlert = page.locator(".sp-ai-group [role=alert]");
  await expect(timeoutAlert).toBeVisible();
  const progress = page.locator(".sp-ai-execution");
  await expect(progress).not.toHaveAttribute("open", "");
  const failurePrecedesProgress = await page.evaluate(() => {
    const alert = document.querySelector(".sp-ai-group [role=alert]");
    const progress = document.querySelector(".sp-ai-execution");
    return Boolean(alert && progress && (alert.compareDocumentPosition(progress) & Node.DOCUMENT_POSITION_FOLLOWING));
  });
  expect(failurePrecedesProgress, "AI failures should be announced before execution details").toBe(true);
  await expect(timeoutAlert).not.toContainText("llm_timeout");

  await input.fill("retry candidate");
  await expect(timeoutAlert.getByRole("button", { name: "重试" })).toHaveCount(0);
  expect(fixtures.asked).toHaveLength(1);
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect(page.getByRole("button", { name: "重试" })).toBeVisible();
  await input.clear();
  await expect(page.locator(".sp-ai-retry")).toHaveCount(0);
  await input.fill("retry candidate");
  await page.getByRole("button", { name: "重试" }).click();
  await expect(page.getByLabel("AI 回答摘要")).toBeVisible();
  expect(fixtures.asked).toHaveLength(3);
});

test("cancelled requests are explicit and cannot overwrite a subsequent answer", async ({ page }) => {
  const fixtures = await openAiPortal(page, { delayFirstAsk: true });
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await input.fill("cancel-first question");
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect(page.getByRole("button", { name: "取消问答" })).toBeVisible();
  await page.getByRole("button", { name: "取消问答" }).click();
  await expect(page.locator(".sp-ai-state[role=status]")).toHaveText("问答已取消。");
  await expect(page.locator(".sp-ai-execution")).not.toHaveAttribute("open", "");

  await input.fill("replacement question");
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect(page.getByLabel("AI 回答摘要")).toContainText("replacement question");
  expect(fixtures.asked.map((item) => item.query)).toEqual([
    "cancel-first question", "replacement question",
  ]);
});

test("portal orb follows real Remote SSE frames and isolates each request", async ({ page, baseURL }, testInfo) => {
  test.setTimeout(60_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "no-preference" });
  if (!baseURL) throw new Error("Missing Playwright base URL");
  const portalOrigin = new URL(baseURL).origin;
  const streams: ServerResponse[] = [];
  const server = createServer((request, response) => {
    // This fixture lives on a separate local port and sends each SSE frame over HTTP.
    response.setHeader("Access-Control-Allow-Origin", portalOrigin);
    response.setHeader("Access-Control-Allow-Methods", "POST, OPTIONS");
    response.setHeader("Access-Control-Allow-Headers", "Content-Type, Prefer");
    if (request.method === "OPTIONS") {
      response.writeHead(204).end();
      return;
    }
    request.resume();
    response.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
    response.flushHeaders();
    streams.push(response);
  });
  await new Promise<void>((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  try {
    const address = server.address();
    if (!address || typeof address === "string") throw new Error("Missing test stream address");
    await page.addInitScript((streamUrl) => {
      const nativeFetch = window.fetch.bind(window);
      window.fetch = (input, options) => {
        if (typeof input === "string" && new URL(input, location.href).pathname === "/api/ai/ask/stream") {
          return nativeFetch(streamUrl, { ...options, credentials: "omit" });
        }
        return nativeFetch(input, options);
      };
    }, `http://127.0.0.1:${address.port}/stream`);
    const { searches } = await openAiPortal(page);

    const orb = page.locator(".sp-data-orb");
    const input = page.getByRole("textbox", { name: "搜索数据资产" });
    const ask = page.getByRole("button", { name: "问 AI", exact: true });
    const cancel = page.getByRole("button", { name: "取消问答" });
    const status = (value: string) => expect(orb).toHaveAttribute("data-status", value);
    const getStream = async (index: number) => {
      await expect.poll(() => streams.length).toBe(index + 1);
      return streams[index]!;
    };
    const frame = (stream: ServerResponse, event: string, stepId: string, data = {}) => {
      stream.write(`event: ${event}\ndata: ${JSON.stringify({
        request_id: "0123456789abcdef0123456789abcdef", step_id: stepId,
        timestamp: "2026-01-01T00:00:00.000Z", message: stepId, data,
      })}\n\n`);
    };
    const complete = (stream: ServerResponse, query: string) => {
      const body = sseResponse(answer(query), query).body;
      stream.write(body.slice(body.indexOf("event: answer")));
    };
    const capture = async (name: string) => {
      // Keep the hero in the frame while exercising the existing result auto-scroll.
      await page.locator(".main").evaluate((element) => element.scrollTo({ top: 0, behavior: "instant" }));
      await expect(orb).toBeInViewport();
      await page.screenshot({ path: testInfo.outputPath(`portal-orb-${name}.png`), animations: "disabled", scale: "css" });
    };

    await input.focus();
    await status("focused");
    await input.dispatchEvent("compositionstart", { data: "" });
    await input.fill("订单金额");
    await input.dispatchEvent("keydown", { key: "Enter", isComposing: true, keyCode: 229 });
    await expect(page.locator(".sp-results")).toHaveCount(0);
    expect(searches).toHaveLength(0);
    await status("focused");
    await input.dispatchEvent("compositionend", { data: "订单金额" });
    await status("typing");
    await ask.click();
    const first = await getStream(0);
    expect(first.req.headers["prefer"]).toBe("ask-choices");
    await status("processing");
    await expect(ask).toHaveAttribute("aria-busy", "true");
    await expect(ask).toBeDisabled();
    frame(first, "step_start", "rag-round-1", { round: 1 });
    frame(first, "step_start", "search-0123456789abcdef");
    frame(first, "step_error", "search-0123456789abcdef", { errorCode: "unavailable" });
    await status("retrieving");
    await capture("remote-retrieving");
    frame(first, "step_complete", "rag-round-1", { round: 1 });
    frame(first, "step_start", "generating");
    await status("generating");
    await capture("remote-generating");
    complete(first, "订单金额");
    await status("completed");
    const aiTab = page.getByRole("tab", { name: /AI 问答/ });
    await expect(aiTab).toContainText("问答中");
    await capture("remote-completed");
    first.end();
    await expect(aiTab).toContainText("已完成");
    await expect(ask).toHaveAttribute("aria-busy", "false");
    await expect(ask).toBeEnabled();

    await page.getByRole("tab", { name: /搜索结果/ }).click();
    await status("idle");
    await page.getByRole("tab", { name: /AI 问答/ }).click();
    await status("completed");
    await page.getByRole("button", { name: "搜索", exact: true }).click();
    await expect(page.locator(".sp-hit").first()).toBeVisible();
    await status("idle");
    await expectNoHorizontalOverflow(page);
    await capture("remote-search-results");

    await input.fill("统计测试");
    await ask.click();
    const count = await getStream(1);
    frame(count, "step_start", "metadata-count", { intent: "metadata_count", phase: "database" });
    await status("retrieving");
    await cancel.click();
    await status("cancelled");
    frame(count, "done", "done", { status: "completed" });
    count.end();
    await expect.poll(() => count.destroyed).toBe(true);
    await status("cancelled");

    await input.fill("先前请求");
    await ask.click();
    const old = await getStream(2);
    frame(old, "step_start", "generating");
    await status("generating");
    await input.fill("后续请求");
    await ask.click();
    const current = await getStream(3);
    complete(old, "先前请求");
    old.end();
    await expect.poll(() => old.destroyed).toBe(true);
    await status("processing");
    frame(current, "step_start", "verification", { phase: "database" });
    await status("retrieving");
    frame(current, "step_error", "verification", { errorCode: "unavailable" });
    await status("processing");
    const failure = sseResponse({
      status: "retrieval_unavailable", answer: "合成测试检索失败。", citations: [], candidates: [],
      retrievalStatus: "unavailable", generationStatus: "not_run", resultsTruncated: false,
      reasonCode: "retrieval_unavailable", elapsedMs: 3,
    }, "后续请求").body;
    current.end(failure.slice(failure.indexOf("event: answer")));
    await status("failed");
    await expect(cancel).toHaveCount(0);
    await capture("remote-failed");

    await page.getByRole("button", { name: "重试", exact: true }).click();
    const retry = await getStream(4);
    await status("processing");
    await input.fill("");
    await input.press("Enter");
    await expect(page.locator(".sp-results")).toHaveCount(0);
    await status("focused");
    complete(retry, "后续请求");
    retry.end();
    await status("focused");

    await input.fill("离开首页");
    await ask.click();
    const unmounted = await getStream(5);
    await page.getByRole("button", { name: "数据仓库", exact: true }).click();
    await expect(orb).toHaveCount(0);
    await expect.poll(() => unmounted.destroyed).toBe(true);
    await expect(page.getByRole("heading", { name: "数据资产", exact: true })).toBeVisible();
  } finally {
    server.closeAllConnections();
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
});

async function mockSignedInMetricPortal(page: Page) {
  await mockPortalApis(page);
  await page.route("**/api/auth/me", route => route.fulfill({ json: { data: {
    user: "metric-reader", role: "custom", permissions: ["indicator:read"],
  } } }));
}

test("indicator development distinguishes an invalid breakdown from an unavailable service", async ({ page }) => {
  await mockSignedInMetricPortal(page);
  await page.route("**/api/ai/status", route => route.fulfill({
    json: { enabled: true, indicatorDevelopment: true, indicatorDevelopmentScope: `signed_in:${"d".repeat(64)}` },
  }));
  const queries: string[] = [];
  await page.route("**/api/ai/ask/stream", route => {
    const request = route.request().postDataJSON();
    expect(request.intent).toBe("indicator_development");
    queries.push(request.query);
    const reasonCode = queries.length === 1 ? "invalid_model_output" : "llm_unavailable";
    return route.fulfill({
      contentType: "text/event-stream",
      body: executionEvent("step_start", "planning", "拆解指标与公式分支。", { intent: request.intent })
        + executionEvent("step_error", "planning", "指标拆解未完成。", {})
        + executionEvent("answer", "answer", "", { response: {
          status: "generation_unavailable", answer: "本次指标研发请求未能完成。", citations: [], candidates: [],
          retrievalStatus: "not_run", generationStatus: "unavailable", resultsTruncated: false, reasonCode, elapsedMs: 4,
        } })
        + executionEvent("done", "done", "", { status: "failed", stepCount: 1, reasonCode }),
    });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "自定义研发目标", exact: true }).click();
  const input = page.locator(".sp-search-field input");
  const alert = page.locator(".sp-ai-error[role=alert]");
  await input.fill("设计人均订单数");
  await page.locator(".sp-ask-btn").click();
  await expect(alert).toContainText("指标拆解未通过核验");
  await expect(alert).toContainText("先写指标全名，再说明计算方式和适用范围");
  await expect(alert).not.toContainText("模型暂不可用");
  await expect(page.locator(".sp-development")).toHaveCount(0);
  await page.getByRole("button", { name: "切换到英文" }).click();
  await expect(alert).toContainText("Clarify the metric");
  await expect(alert).toContainText("Start with its full name");
  expect(queries).toEqual(["设计人均订单数"]);
  await expect(alert.getByRole("button", { name: "Retry" })).toBeVisible();
  await input.fill("设计人均订单数，用订单数除以人数");
  await expect(alert.getByRole("button", { name: "Retry" })).toHaveCount(0);
  await expect(input).toHaveValue("设计人均订单数，用订单数除以人数");
  expect(queries).toEqual(["设计人均订单数"]);
  await page.locator(".sp-ask-btn").click();
  await expect(alert).toContainText("The model service is unavailable");
  await expect(alert).not.toContainText("Clarify the metric");
  await expect(alert).not.toContainText("Start with its full name");
  expect(queries).toEqual(["设计人均订单数", "设计人均订单数，用订单数除以人数"]);
});

for (const failed of [true, false]) {
  test(`indicator development retains verified registrations when comparison ${failed ? "fails" : "completes"}`, async ({ page }) => {
    const sample = JSON.parse(readFileSync(new URL("./fixtures/indicator-development/V03.json", import.meta.url), "utf8"));
    const reasonCode = failed ? "invalid_model_output" : "partial_results";
    const candidate = sample.development.branches[0].operands.a.match.candidates[0];
    candidate.advice.evidence = null;
    await mockSignedInMetricPortal(page);
    await page.route("**/api/ai/status", route => route.fulfill({
      json: { enabled: true, indicatorDevelopment: true, indicatorDevelopmentScope: `signed_in:${"c".repeat(64)}` },
    }));
    let requests = 0;
    await page.route("**/api/ai/ask/stream", route => {
      requests++;
      return route.fulfill({
        contentType: "text/event-stream",
        body: executionEvent("step_start", "planning", "拆解指标与公式分支。", { intent: "indicator_development" })
          + executionEvent("step_complete", "planning", "已完成指标拆解。", {})
          + executionEvent("step_complete", "retrieving", "已完成可见目录检索与详情回查。", {})
          + executionEvent("step_start", "generating", "对照权威登记生成研发建议。", {})
          + executionEvent(failed ? "step_error" : "step_complete", "generating",
            failed ? "建议生成未完成，继续核验已有证据。" : "已完成登记口径比较。", {})
          + executionEvent("step_complete", "verifying", "结果核验完成。", {})
          + executionEvent("answer", "answer", "", { response: { ...sample, reasonCode } })
          + executionEvent("done", "done", "", { status: "completed", reasonCode }),
      });
    });
    await page.goto("/");
    await page.getByRole("button", { name: "自定义研发目标", exact: true }).click();
    await page.locator(".sp-search-field input").fill(sample.development.query);
    await page.locator(".sp-ask-btn").click();
    const result = page.locator(".sp-development");
    const notice = result.locator("header [role=status]");
    await expect(result).toContainText("部分结果");
    await expect(result.locator(".sp-dev-operand a").first()).toHaveAttribute("href", "/indicator-maintenance/LIB301");
    await expect(result).toContainText("请人工核对适用条件");
    await expect(page.locator(".sp-ai-error")).toHaveCount(0);
    if (failed) await expect(notice).toContainText("模型未能完成口径比较");
    else await expect(notice).toHaveCount(0);
    const summary = page.locator(".sp-ai-execution-summary");
    await expect(summary).toContainText(failed ? "已完成 3 步" : "已完成 4 步");
    await summary.click();
    await expect(page.locator(".sp-ai-stage-list li").nth(2)).toContainText(failed ? "未完成" : "已完成");
    await page.getByRole("button", { name: "切换到英文" }).click();
    await expect(result).toHaveAccessibleName("Metric Development");
    if (failed) await expect(notice).toContainText("could not finish comparing definitions");
    else await expect(notice).toHaveCount(0);
    expect(requests).toBe(1);
  });
}

for (const requested of [false, true]) {
  test(`indicator development attributes a zero-denominator conflict ${requested ? "with a request" : "within the registration"}`, async ({ page }) => {
    const sample = JSON.parse(readFileSync(new URL("./fixtures/indicator-development/V03.json", import.meta.url), "utf8"));
    const { target, zeroDenominator: zero } = sample.development.branches[0];
    const rule = "分母为零时，返回0";
    zero.status = "conflict";
    if (requested) {
      sample.development.query += `a/b ${rule}。`;
      zero.userRequirement = rule;
    } else {
      // The registered definition says zero, but its NULLIF formula returns null.
      target.candidates[0].registration.caliber += `${rule}。`;
      zero.registeredEvidence = { field: "caliber", quote: rule };
    }
    await mockSignedInMetricPortal(page);
    await page.route("**/api/ai/status", route => route.fulfill({
      json: { enabled: true, indicatorDevelopment: true, indicatorDevelopmentScope: `signed_in:${"e".repeat(64)}` },
    }));
    await page.route("**/api/ai/ask/stream", route => route.fulfill({
      contentType: "text/event-stream",
      body: executionEvent("step_start", "planning", "拆解指标与公式分支。", { intent: "indicator_development" })
        + executionEvent("answer", "answer", "", { response: sample })
        + executionEvent("done", "done", "", { status: "completed", reasonCode: sample.reasonCode }),
    }));
    await page.goto("/");
    await page.getByRole("button", { name: "自定义研发目标", exact: true }).click();
    await page.locator(".sp-search-field input").fill(sample.development.query);
    await page.locator(".sp-ask-btn").click();
    const rules = page.locator(".sp-development section").filter({ hasText: "业务规则与待确认事项" });
    await expect(rules).toContainText(requested ? "至少一项登记规则与需求冲突" : "登记规则相互冲突");
    if (requested) await expect(rules).toContainText(`需求原文 · ${rule}`);
    else await expect(rules).not.toContainText("需求原文");
    await expect(rules).toContainText(`登记依据 · LIB303 · ${zero.registeredEvidence.quote}`);
    await expect(rules).toContainText("需求未明确，待确认");
    await page.getByRole("button", { name: "切换到英文" }).click();
    const translated = page.locator(".sp-development section").filter({ hasText: "Business rules and open questions" });
    await expect(translated).toContainText(requested ? "conflicts with the request" : "Registered rules conflict with each other");
    await expect(translated).toContainText(`Registration evidence · LIB303 · ${zero.registeredEvidence.quote}`);
    if (requested) await expect(translated).toContainText(`Requested definition · ${rule}`);
    else await expect(translated).not.toContainText("Requested definition");
    await expect(translated).toContainText("Unspecified. Confirm the desired behavior.");
  });
}

test("indicator development retains role-specific details for repeated negative advice", async ({ page }) => {
  const sample = JSON.parse(readFileSync(new URL("./fixtures/indicator-development/V03.json", import.meta.url), "utf8"));
  const { query, branches } = sample.development;
  for (const branch of branches) {
    const candidate = branch.operands.a.match.candidates[0];
    candidate.advice.kind = "avoid_direct_reuse";
    candidate.advice.evidence = { field: "caliber", quote: candidate.registration.caliber };
  }
  const first = branches[0].operands.a.match;
  first.coverage = "verification_incomplete";
  first.search.role = "candidates_truncated";
  first.search.truncated = true;
  branches[1].operands.a.match.search.detailsComplete = false;
  const quote = branches[1].operands.a.match.candidates[0].registration.caliber;
  await mockSignedInMetricPortal(page);
  await page.route("**/api/ai/status", route => route.fulfill({
    json: { enabled: true, indicatorDevelopment: true, indicatorDevelopmentScope: `signed_in:${"e".repeat(64)}` },
  }));
  await page.route("**/api/ai/ask/stream", route => route.fulfill({
    contentType: "text/event-stream",
    body: executionEvent("step_start", "planning", "拆解指标与公式分支。", { intent: "indicator_development" })
      + executionEvent("step_complete", "planning", "已完成指标拆解。", {})
      + executionEvent("answer", "answer", "", { response: sample })
      + executionEvent("done", "done", "", { status: "completed", reasonCode: "partial_results" }),
  }));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("button", { name: "自定义研发目标", exact: true }).click();
  await page.locator(".sp-search-field input").fill(query);
  await page.locator(".sp-ask-btn").click();
  const overview = page.locator(".sp-dev-overview");
  await expect(overview).toContainText("6 项需补充核验");
  await expect(overview).toContainText("部分证据尚未核实");
  await expect(overview).toContainText("详情核验不完整");
  await expect(overview.locator("dt").last()).toHaveText("登记未知的操作数");
  const firstSearch = page.locator(".sp-dev-operand .sp-dev-search").first();
  await expect(firstSearch.locator("summary")).toContainText("部分证据尚未核实");
  await firstSearch.locator("summary").click();
  await expect(firstSearch).not.toContainText("详情核验不完整");
  await expect(firstSearch.locator("p")).toContainText("候选已截断");
  await expect(firstSearch.locator("p")).not.toContainText("候选已截断 · 候选已截断");
  await expect(overview).toContainText("0 个在至少一个方案中建议评估复用");
  await expect(overview.locator("dd")).toHaveText(["3", "2", "0", "0"]);
  const repeated = page.locator(".sp-dev-repeated");
  await expect(repeated).toHaveCount(1);
  await expect(repeated.locator("summary")).toContainText("避免直接复用");
  await expect(repeated.locator(".sp-dev-facts")).toBeHidden();
  await repeated.locator("summary").press("Enter");
  await expect(repeated.locator(".sp-dev-advice")).toContainText(quote);
  await expect(repeated.locator("a")).toHaveAttribute("href", "/indicator-maintenance/LIB301");
  await expectNoHorizontalOverflow(page);
  await page.getByRole("button", { name: "切换到英文" }).click();
  await expect(overview).toContainText("Further verification needed for 6 of 6");
  await expect(firstSearch.locator("summary")).toContainText("Some evidence remains unverified");
  await expect(overview).toContainText("Registration details not fully verified");
  await expect(overview.locator("dt").last()).toHaveText("Operands with unknown registration");
  await expect(repeated.locator(".sp-dev-facts")).toBeVisible();
  await repeated.locator("summary").press("Space");
  await expect(repeated.locator(".sp-dev-facts")).toBeHidden();
  await expectNoHorizontalOverflow(page);
});

test("indicator development selects one intent, renders each V03 branch and clears revoked evidence", async ({ page }) => {
  const sample = JSON.parse(readFileSync(new URL("./fixtures/indicator-development/V03.json", import.meta.url), "utf8"));
  const { query } = sample.development;
  sample.development.conditions = ["分别说明", "两种口径请分别说明"];
  const fact = sample.development.branches[0].operands.a.match.candidates[0].registration;
  fact.name += "加长的指标名称".repeat(20);
  fact.caliber += "\n计入柜台「A  01」。\n排除柜台「A 01」。";
  fact.meaning += "\n首借  和再次借出分别计数。";
  fact.caliberFormula += " /*" + "aggregate_".repeat(45) + "*/";
  // The same registration can have a verified excerpt in only one branch.
  sample.development.branches[1].operands.a.match.candidates[0].advice.evidence = null;
  sample.development.branches[1].operands.a.match.candidates[0].registration.aggregation = null;
  sample.development.branches[1].operands.c.match.candidates[0].registration.aggregation = "LEGACY_UNKNOWN";
  let grant = true;
  let developmentScope = `signed_in:${"a".repeat(64)}`;
  const requests: unknown[] = [];
  await mockSignedInMetricPortal(page);
  await page.route("**/api/ai/status", route => route.fulfill({
    json: { enabled: true, indicatorDevelopment: grant, indicatorDevelopmentScope: developmentScope },
  }));
  await page.route("**/api/ai/ask/stream", async route => {
    const request = route.request().postDataJSON();
    requests.push(request);
    await route.fulfill(request.intent ? {
      contentType: "text/event-stream",
      body: executionEvent("step_start", "planning", "拆解指标与公式分支。", { intent: "indicator_development" })
        + executionEvent("step_complete", "planning", "已完成指标拆解。", {})
        + executionEvent("answer", "answer", "", { response: sample })
        + executionEvent("done", "done", "", { status: "completed", reasonCode: "partial_results" }),
    } : sseResponse(answer(request.query), request.query));
  });
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/");
  const mode = page.getByRole("button", { name: "自定义研发目标", exact: true });
  await expect(mode).toHaveAttribute("aria-pressed", "false");
  const input = page.locator(".sp-search-field input");
  await input.fill("普通问答"); await page.locator(".sp-ask-btn").click();
  await expect(page.locator(".sp-ai-summary")).toBeVisible();
  await mode.click(); await input.fill(query); await page.locator(".sp-ask-btn").click();
  const result = page.locator(".sp-development");
  await expect(result.locator(".sp-dev-branch")).toHaveCount(2);
  await expect(result.locator(".sp-dev-counts dd")).toHaveText(["3", "2", "0", "0"]);
  const comparison = result.locator("header details");
  const toggle = comparison.locator("summary");
  await expect(toggle).toHaveText("核对 AI 拆解的公式和变量");
  await expect(comparison.locator("dl")).toBeHidden();
  await toggle.press("Enter");
  await expect(comparison.locator("dl")).toBeVisible();
  await expect(comparison.locator("dt")).toHaveText(["方案 1 · a/b", "方案 2 · a/c"]);
  await expect(comparison.locator("dd")).toHaveText([
    "a = 借阅册次 · 需求原文 · 读者人均借阅册次",
    "b = 总馆当天借阅读者数 · 需求原文 · 分母选总馆当天借阅读者数",
    "a = 借阅册次 · 需求原文 · 读者人均借阅册次",
    "c = 总馆当周去重读者数 · 需求原文 · 还是总馆当周去重读者数",
  ]);
  await expectNoHorizontalOverflow(page);
  await expect(result.getByText("需求条件 · 两种口径请分别说明", { exact: true })).toBeVisible();
  const leaveNotice = "在本页打开指标详情或切到后台会清除本次需求和结果，返回后无法恢复。";
  await expect(result.getByText(leaveNotice, { exact: true })).toBeVisible();
  await expect(result.getByRole("link").first()).toHaveAccessibleDescription(leaveNotice);
  await expect(result.locator("a").first()).toHaveAttribute("href", "/indicator-maintenance/LIB303");
  const firstRole = result.locator(".sp-dev-branch").first().locator(".sp-dev-operand").first();
  const secondRole = result.locator(".sp-dev-branch").last().locator(".sp-dev-operand").first();
  // toHaveText normalizes whitespace and would hide two different counter codes.
  const registrationText = async () => (await firstRole.locator(".sp-dev-facts dd").allInnerTexts()).slice(0, 2);
  expect(await registrationText()).toEqual([fact.caliber, fact.meaning]);
  await expect(firstRole.locator(".sp-dev-advice")).toContainText("登记依据");
  await expect(secondRole.locator(".sp-dev-status")).toContainText("有登记候选");
  await expect(secondRole.locator("a").first()).toHaveAttribute("href", "/indicator-maintenance/LIB301");
  await expect(secondRole.getByRole("link").first()).toHaveAccessibleDescription(leaveNotice);
  await expect(secondRole.locator(".sp-dev-advice strong")).toHaveText("建议依据不足，请人工核对适用条件。");
  await expect(secondRole.locator(".sp-dev-advice")).toContainText("需求原文");
  await expect(secondRole.locator(".sp-dev-advice")).not.toContainText("登记依据");
  await expect(result).toContainText("业务口径有差异");
  await expect(result).toContainText("需求未明确，待确认");
  const facts = result.locator(".sp-dev-facts");
  await expect(facts.locator("dt")).toHaveCount(20);
  await expect(result.getByText("认证与启停状态", { exact: true })).toHaveCount(0);
  await expect(facts.locator("dd:last-child")).toHaveText(["不聚合", "求和", "去重计数", "—", "—"]);
  await expect(result.locator("dd code")).toContainText([fact.caliberFormula]);
  await result.getByText("检索完整性 · 比对证据不足", { exact: true }).first().click();
  await expect(result.getByText("可见指标目录 · 完整", { exact: false }).first()).toBeVisible();
  await expectNoHorizontalOverflow(page);

  const progress = page.locator(".sp-ai-execution");
  await progress.locator(":scope > summary").click();
  await progress.getByText("查看完整执行步骤", { exact: true }).click();
  await expect(progress.getByText("已完成指标拆解。", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByRole("button", { name: "切换到英文" }).click();
  await expect(result).toHaveAccessibleName("Metric Development");
  await expect(result.getByRole("link").first()).toHaveAccessibleDescription(
    "Opening metric details in this tab or switching tabs clears your request and results. Returning won’t restore them.",
  );
  await expect(toggle).toHaveText("Check the formulas and variables proposed by AI");
  await expect(comparison.locator("dt")).toHaveText(["Branch 1 · a/b", "Branch 2 · a/c"]);
  await expect(comparison.locator("dd").last()).toContainText("Requested definition · 还是总馆当周去重读者数");
  await expect(result.getByText("Request conditions · 两种口径请分别说明", { exact: true })).toBeVisible();
  expect(await registrationText()).toEqual([fact.caliber, fact.meaning]);
  await expect(secondRole.locator(".sp-dev-status")).toContainText("Registered candidate");
  await expect(secondRole.locator(".sp-dev-advice strong")).toContainText("Check suitability manually");
  await expect(progress.getByText("Metric decomposition complete.", { exact: true })).toBeVisible();
  await expect(facts.locator("dd:last-child")).toHaveText(["No aggregation", "Sum", "Distinct count", "—", "—"]);
  await expect(result.getByText("Certification and status", { exact: true })).toHaveCount(0);
  await expect(result).not.toContainText(/\b(certified|enabled)\b/);
  await expect(result).toContainText("Definitions differ");
  await expect(result).toContainText("Unspecified. Confirm the desired behavior.");
  await expect(result.getByText("Visible indicator catalog · Complete", { exact: false }).first()).toBeVisible();
  await expect(result.locator("dd code")).toContainText([fact.caliberFormula]);
  await expectNoHorizontalOverflow(page);

  await page.setViewportSize({ width: 375, height: 812 });
  await expect(result.locator(".sp-dev-branch")).toHaveCount(2);
  await expectNoHorizontalOverflow(page);
  expect(requests).toEqual([{ query: "普通问答", scope: "all", topK: 10 }, { query, intent: "indicator_development" }]);
  expect(await page.evaluate(() => history.state?.dapCompletedAskV1)).toBeFalsy();
  expect(new URL(page.url()).search).toBe("");
  developmentScope = `signed_in:${"b".repeat(64)}`;
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(result).toHaveCount(0);
  await expect(input).toHaveValue("");
  await expect(page.locator("body")).not.toContainText("LIB303");
  const customGoal = page.getByRole("button", { name: "Custom metric goal", exact: true });
  await expect(customGoal).toHaveAttribute("aria-pressed", "false");
  grant = false;
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(customGoal).toHaveCount(0);
});

test("search scope changes keep development drafts and in-flight requests on the page", async ({ page }) => {
  const fixture = await mockPortalApis(page, { holdFirstAsk: true, typedAssetModules: true });
  await page.route("**/api/ai/status", route => route.fulfill({ json: { enabled: true, indicatorDevelopment: true } }));
  const recommendations: string[] = [];
  page.on("request", request => {
    const url = new URL(request.url());
    if (url.pathname === "/api/search/recommendations") recommendations.push(url.search);
  });
  await page.goto("/");
  const input = page.locator(".sp-search-field input");
  const mode = page.getByRole("button", { name: "自定义研发目标", exact: true });
  const assets = page.locator(".sp-scope-chip").filter({ hasText: /^资产$/ });
  const query = "按月统计在售商品的动销率";
  await mode.click();
  await input.fill(query);
  await assets.click();
  await expect(assets).toHaveAttribute("aria-pressed", "true");
  expect(new URL(page.url()).searchParams.has("q")).toBe(false);
  await expect(input).toHaveValue(query);
  await expect(mode).toHaveAttribute("aria-pressed", "true");
  try {
    await page.locator(".sp-ask-btn").click();
    await expect.poll(() => fixture.asked).toEqual([{ query, intent: "indicator_development" }]);
    await page.locator(".sp-scope-chip").filter({ hasText: /^全部$/ }).click();
    await expect(page.locator(".sp-ai-execution-cancel")).toBeVisible();
  } finally {
    fixture.releaseFirstAsk();
  }
  await expect(page.locator(".sp-ai-summary")).toBeVisible();
  await assets.click();
  await expect(page.locator(".sp-ai-summary")).toBeVisible();
  const original = page.locator(".sp-ai-question");
  await expect(original).toHaveCount(0);
  await input.fill("下一题");
  await expect(original).toHaveText(`问答问题：${query}`);
  await expect(input).toHaveValue("下一题");
  await input.fill(query);
  await expect(original).toHaveCount(0);
  expect(fixture.asked).toEqual([{ query, intent: "indicator_development" }]);
  expect(new URL(page.url()).searchParams.has("q")).toBe(false);
  expect(await page.evaluate(() => history.state?.dapCompletedAskV1)).toBeFalsy();
  expect(fixture.searches).toEqual([]);
  expect(recommendations).toEqual([]);

  await input.press("Enter");
  await expect.poll(() => fixture.searches).toEqual([{ query, scope: "asset" }]);
  await expect(mode).toHaveAttribute("aria-pressed", "false");
  expect(new URL(page.url()).searchParams.get("q")).toBe(query);
});

test("switching recommendation groups isolates same-text requests and late answers", async ({ page }) => {
  const question = "同一推荐内容";
  const fixture = await mockPortalApis(page);
  const requests: Array<{ query: string; intent?: string }> = [];
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/ai/status", route => route.fulfill({ json: { enabled: true, indicatorDevelopment: true } }));
  await page.route("**/api/search/hot-keywords*", route => route.fulfill({ json: {
    items: ["ai_example", "indicator_development", "all"].map((category, id) => ({ id, category, keyword: question, sortOrder: 10 })),
  } }));
  await page.route("**/api/ai/ask/stream", async route => {
    const request = route.request().postDataJSON();
    requests.push(request);
    if (request.intent) await pending;
    await route.fulfill(sseResponse(answer(request.query), request.query));
  });
  await page.goto("/");
  const group = (label: string) => page.getByRole("group", { name: label, exact: true });
  const development = group("指标研发").getByRole("button", { name: question });
  await development.click();
  await expect(development).toBeDisabled();
  await expect(page.getByRole("tab", { name: "指标研发 研发中" })).toBeVisible();
  await expect.poll(() => requests.length).toBe(1);
  try {
    await group("问 AI 示例").getByRole("button", { name: question }).click();
    await expect(page.getByRole("tab", { name: /AI 问答/ })).toBeVisible();
    await expect(page.locator(".sp-ai-summary")).toBeVisible();
    await expect(page.locator(".sp-mode-toggle")).toHaveAttribute("aria-pressed", "false");
  } finally {
    release();
  }
  await group("热门搜索").getByRole("button", { name: question }).click();
  await expect(page.locator("#sp-search-tab")).toHaveAttribute("aria-selected", "true");
  expect(requests.map(item => item.intent)).toEqual(["indicator_development", undefined]);
  expect(fixture.searches.map(item => item.query)).toEqual([question]);
  expect(new URL(page.url()).searchParams.get("q")).toBe(question);
});

for (const loss of ["permissions", "session", "account"] as const) {
  test(`signed-in Ask history follows the current owner after a change to ${loss}`, async ({ page }) => {
    const fixture = await mockPortalApis(page);
    let changed = false;
    const permissions = ["indicator:read", "metadata:read"];
    await page.route("**/api/auth/me", route => {
      if (changed && loss === "session") return route.fulfill({ status: 401, json: {} });
      return route.fulfill({ json: { data: {
        user: changed && loss === "account" ? "next-user" : "catalog-user", role: "maintainer",
        permissions: changed && loss === "permissions" ? ["indicator:read"] : permissions,
      } } });
    });
    await page.goto("/");
    const input = page.getByRole("textbox", { name: "搜索数据资产" });
    const summary = page.locator(".sp-ai-summary");
    const query = "合成登录后问题";
    await input.fill(query);
    await page.getByRole("button", { name: "问 AI", exact: true }).click();
    await expect(summary).toContainText(query);
    // Ordering alone does not invalidate an unchanged owner.
    permissions.reverse();
    await page.reload();
    await expect(summary).toContainText(query);
    expect(await page.evaluate(() => !!history.state?.dapCompletedAskV1)).toBe(true);
    changed = true;
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect(summary).toHaveCount(0);
    await expect(input).toHaveValue("");
    await expect(page.getByRole("region", { name: "已核实引用来源" })).toHaveCount(0);
    expect(await page.evaluate(() => !!history.state?.dapCompletedAskV1)).toBe(false);
    expect(new URL(page.url()).searchParams.get("q")).toBeNull();
    await expect(page.getByRole("button", { name: "问 AI", exact: true })).toBeVisible();
    if (loss === "session") await expect(page.locator(".login-cta")).toBeVisible();
    if (loss === "account") await expect(page.locator(".uc-name")).toHaveText("next-user");
    expect(fixture.asked).toHaveLength(1);
    expect(fixture.searches).toHaveLength(0);
  });
}

test("a stale signed-in Ask owner check cannot clear a more recent confirmation", async ({ page }) => {
  const fixture = await mockPortalApis(page);
  let hold = false;
  let release!: () => void;
  let started!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  const waiting = new Promise<void>(resolve => { started = resolve; });
  await page.route("**/api/auth/me", async route => {
    if (hold) {
      hold = false;
      started();
      await gate;
      return route.fulfill({ status: 401, json: {} }).catch(() => {});
    }
    return route.fulfill({ json: { data: { user: "catalog-user", role: "admin", permissions: ["asset:read"] } } });
  });
  await page.goto("/");
  await page.getByRole("textbox", { name: "搜索数据资产" }).fill("合成登录后问题");
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect(page.locator(".sp-ai-summary")).toBeVisible();
  try {
    hold = true;
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await waiting;
    const current = page.waitForResponse(response => response.url().endsWith("/api/auth/me") && response.ok());
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await current;
  } finally {
    release();
  }
  await expect(page.locator(".uc-name")).toHaveText("catalog-user");
  await expect(page.locator(".sp-ai-summary")).toBeVisible();
  expect(await page.evaluate(() => !!history.state?.dapCompletedAskV1)).toBe(true);
  expect(fixture.asked).toHaveLength(1);
});

test("an expired signed-in Ask session cancels the previous owner's pending answer", async ({ page }) => {
  const fixture = await mockPortalApis(page, { holdFirstAsk: true });
  let expired = false;
  await page.route("**/api/auth/me", route => expired
    ? route.fulfill({ status: 401, json: {} })
    : route.fulfill({ json: { data: { user: "catalog-user", role: "admin", permissions: ["asset:read"] } } }));
  await page.goto("/");
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await input.fill("合成登录后问题");
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect.poll(() => fixture.asked.length).toBe(1);
  try {
    expired = true;
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect(page.locator(".login-cta")).toBeVisible();
  } finally {
    fixture.releaseFirstAsk();
  }
  await expect(input).toHaveValue("");
  await expect(page.getByRole("button", { name: "问 AI", exact: true })).toBeVisible();
  await expect(page.locator(".sp-ai-summary")).toHaveCount(0);
  expect(await page.evaluate(() => !!history.state?.dapCompletedAskV1)).toBe(false);
  expect(fixture.asked).toHaveLength(1);
});

async function startSignedInAsk(page: Page, profile: "disabled" | "strict", pending = false) {
  const fixture = await mockPortalApis(page, { holdFirstAsk: pending });
  let signedIn = true;
  await page.route("**/api/public-catalog/config", route => route.fulfill({ json: { profile, exportEnabled: false } }));
  await page.route("**/api/auth/me", route => signedIn
    ? route.fulfill({ json: { user: "catalog-user", role: "admin", permissions: ["asset:read"] } })
    : route.fulfill({ status: 401, json: {} }));
  await page.route("**/api/auth/logout", route => {
    signedIn = false;
    return route.fulfill({ status: 204 });
  });
  await page.goto("/");
  const query = "登录后的普通问答";
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await input.fill(query);
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  const logout = page.getByRole("button", { name: "退出登录", exact: true });
  const dialog = page.getByRole("alertdialog");
  return { fixture, query, input, logout, dialog };
}

for (const profile of ["disabled", "strict"] as const) {
  test(`signing out clears the current Ask without handing its query to search (${profile})`, async ({ page }) => {
    const pending = profile === "strict";
    const { fixture, query, logout, dialog } = await startSignedInAsk(page, profile, pending);
    try {
      await expect.poll(() => fixture.asked.length).toBe(1);
      if (pending) {
        // Just viewing the other tab did not submit a keyword search.
        await page.locator('[data-result-tab="search"]').click();
      } else {
        await expect(page.locator(".sp-ai-summary")).toBeVisible();
        await logout.click();
        await dialog.getByRole("button", { name: "取消" }).click();
        expect(await page.evaluate(() => !!history.state?.dapCompletedAskV1)).toBe(true);
        await expect(page.locator(".sp-ai-summary")).toBeVisible();
      }
      expect(new URL(page.url()).searchParams.get("q")).toBe(query);
      await logout.click();
      await dialog.getByRole("button", { name: "退出登录" }).click();
      await expect(page.locator(".login-cta")).toBeVisible();
    } finally {
      fixture.releaseFirstAsk();
    }
    expect(await page.evaluate(() => !!history.state?.dapCompletedAskV1)).toBe(false);
    expect(new URL(page.url()).searchParams.has("q")).toBe(false);
    await expect(page.locator(".sp-ai-summary")).toHaveCount(0);
    await page.reload();
    await expect(page.locator(".login-cta")).toBeVisible();
    expect(fixture.asked).toHaveLength(1);
    expect(fixture.searches).toHaveLength(0);
  });
}

test("signing out clears a pending Ask hidden by a temporary status failure", async ({ page }) => {
  const { fixture, query, logout, dialog } = await startSignedInAsk(page, "strict", true);
  try {
    await expect.poll(() => fixture.asked.length).toBe(1);
    await page.route("**/api/ai/status", route => route.fulfill({ status: 503, json: {} }));
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect(page.getByRole("button", { name: "重新检查 AI 状态" })).toBeVisible();
    expect(new URL(page.url()).searchParams.get("q")).toBe(query);
    await logout.click();
    await dialog.getByRole("button", { name: "退出登录" }).click();
    await expect(page.locator(".login-cta")).toBeVisible();
  } finally {
    fixture.releaseFirstAsk();
  }
  expect(new URL(page.url()).searchParams.has("q")).toBe(false);
  await expect(page.getByRole("button", { name: "重新检查 AI 状态" })).toBeVisible();
  expect(fixture.searches).toHaveLength(0);
  expect(fixture.asked).toHaveLength(1);
});

test("signing out keeps a keyword search explicitly submitted after asking the same question", async ({ page }) => {
  const { fixture, query, input, logout, dialog } = await startSignedInAsk(page, "strict");
  await expect(page.locator(".sp-ai-summary")).toBeVisible();
  await input.press("Enter");
  await expect.poll(() => fixture.searches.length).toBe(1);
  await logout.click();
  await dialog.getByRole("button", { name: "退出登录" }).click();
  await expect(page.locator(".login-cta")).toBeVisible();
  await expect.poll(() => fixture.searches.map(item => item.query)).toEqual([query, query]);
  await expect(input).toHaveValue(query);
  expect(new URL(page.url()).searchParams.get("q")).toBe(query);
  expect(fixture.asked).toHaveLength(1);
});

test("a restored Ask entry behind the sign-in prompt drops the answer but keeps the search link", async ({ page }) => {
  const { fixture, query } = await startSignedInAsk(page, "disabled");
  await expect(page.locator(".sp-ai-summary")).toBeVisible();
  await page.route("**/api/auth/me", route => route.fulfill({ status: 401, json: {} }));
  await page.reload();
  await expect(page.locator(".login-cta")).toBeVisible();
  await expect.poll(() => page.evaluate(() => !!history.state?.dapCompletedAskV1)).toBe(false);
  expect(new URL(page.url()).searchParams.get("q")).toBe(query);
  await expect(page.locator(".sp-ai-summary")).toHaveCount(0);
  expect(fixture.asked).toHaveLength(1);
  expect(fixture.searches).toHaveLength(0);
});

for (const owner of ["unchanged", "expired"] as const) {
  test(`Ask history waits through a failed status check on Back with the owner ${owner}`, async ({ page }) => {
    const { fixture, query, input } = await startSignedInAsk(page, "strict");
    const summary = page.locator(".sp-ai-summary");
    const field = page.getByRole("button", { name: `查看字段详情：${longField}` });
    await expect(summary).toContainText(query);
    await field.click();
    await expect(page.locator(`#asset-field-${FIELD_ID}`)).toBeFocused();

    const recommendations: string[] = [];
    page.on("request", request => {
      const url = new URL(request.url());
      if (url.pathname === "/api/search/recommendations") recommendations.push(url.search);
    });
    let unavailable = true;
    await page.route("**/api/ai/status", route => unavailable
      ? route.fulfill({ status: 503, json: {} })
      : route.fulfill({ json: { enabled: true } }));
    await page.goBack();
    const retry = page.getByRole("button", { name: "重新检查 AI 状态" });
    await expect(retry).toBeVisible();
    await expect(summary).toHaveCount(0);
    await expect(field).toHaveCount(0);
    await expect(input).toHaveValue(query);
    expect(await page.evaluate(() => !!history.state?.dapCompletedAskV1)).toBe(true);

    if (owner === "expired") {
      await page.route("**/api/auth/me", route => route.fulfill({ status: 401, json: {} }));
    }
    unavailable = false;
    await retry.click();
    if (owner === "unchanged") {
      await expect(summary).toContainText(query);
      await expect(field).toBeVisible();
      await expect(page.locator("#sp-ai-tab")).toContainText("已完成");
    } else {
      await expect(page.locator(".login-cta")).toBeVisible();
      await expect(summary).toHaveCount(0);
      await expect(input).toHaveValue("");
      expect(await page.evaluate(() => !!history.state?.dapCompletedAskV1)).toBe(false);
      expect(new URL(page.url()).searchParams.has("q")).toBe(false);
    }
    expect(fixture.asked).toHaveLength(1);
    expect(fixture.searches).toHaveLength(0);
    expect(recommendations).toHaveLength(0);
  });
}

for (const status of [401, 403]) {
  test(`signed-in Ask clears history on a definitive ${status} but not a transient status error`, async ({ page }) => {
    const { fixture, query, input } = await startSignedInAsk(page, "disabled");
    await expect(page.locator(".sp-ai-summary")).toBeVisible();
    let code = 503;
    await page.route("**/api/ai/status", route => route.fulfill({ status: code, json: {} }));
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    const retry = page.getByRole("button", { name: "重新检查 AI 状态" });
    await expect(retry).toBeVisible();
    expect(await page.evaluate(() => !!history.state?.dapCompletedAskV1)).toBe(true);
    await expect(input).toHaveValue(query);
    code = status;
    await retry.click();
    await expect.poll(() => page.evaluate(() => !!history.state?.dapCompletedAskV1)).toBe(false);
    expect(new URL(page.url()).searchParams.has("q")).toBe(false);
    await expect(input).toHaveValue("");
    await expect(page.locator(".sp-ai-summary")).toHaveCount(0);
    expect(fixture.asked).toHaveLength(1);
    expect(fixture.searches).toHaveLength(0);
  });
}

test("every default Ask AI example reaches a settled result and restores its history", async ({ page }) => {
  const defaults = JSON.parse(readFileSync(new URL("../../config/portal-recommendation-defaults.json", import.meta.url), "utf8")) as {
    ai_example: string[];
  };
  await mockPortalApis(page);
  await page.route("**/api/search/hot-keywords**", route => route.fulfill({
    json: { items: defaults.ai_example.map((keyword, sortOrder) => ({ id: sortOrder + 1, keyword, sortOrder, category: "ai_example" })) },
  }));
  const posts: string[] = [];
  await page.route("**/api/ai/ask/stream", async (route) => {
    const { query } = route.request().postDataJSON();
    posts.push(query);
    const frames = executionEvent("step_complete", "planning", "已完成规划。", {})
      + executionEvent("step_complete", "merge", "已合并候选。", { deduplicatedCount: 7 })
      + executionEvent("step_complete", "verification", "已核实目录详情。", { verifiedTableCount: 4, verifiedFieldCount: 7 })
      + executionEvent("answer", "answer", "已返回结果。", { response: {
        status: "insufficient_evidence", answer: "当前元数据不足以确认。", citations: [], candidates: [],
        retrievalStatus: "available", generationStatus: "not_run", resultsTruncated: false,
        reasonCode: "insufficient_evidence", elapsedMs: 10,
      } }) + executionEvent("done", "done", "已完成。", { status: "completed", stepCount: 3, reasonCode: "insufficient_evidence" });
    return route.fulfill({ status: 200, contentType: "text/event-stream", body: frames });
  });
  await page.goto("/");
  const examples = page.getByRole("group", { name: "问 AI 示例" });
  const process = page.getByLabel("AI 问答执行过程");
  const stages = process.getByRole("list", { name: "问答阶段摘要" });
  for (const question of defaults.ai_example) {
    await examples.getByRole("button", { name: question, exact: true }).click();
    await expect(page.getByRole("tab", { name: "AI 问答 已完成" })).toBeVisible();
    await process.getByText("查看详细过程", { exact: true }).click();
    await expect(process).toContainText("已完成 3 步");
    await expect(stages.locator(".sp-ai-stage-status")).toHaveText(["已完成", "已完成", "已完成", "已跳过"]);
    await expect(stages).not.toContainText(/等待中|进行中|回答已生成/);
    await process.getByText("查看完整执行步骤", { exact: true }).click();
    await expect(process.locator(".sp-ai-execution-step")).toHaveCount(3);
  }
  await page.reload();
  await expect(page.getByRole("tab", { name: "AI 问答 已完成" })).toBeVisible();
  await process.getByText("查看详细过程", { exact: true }).click();
  await expect(stages.locator(".sp-ai-stage-skipped")).toContainText("生成回答");
  expect(posts).toEqual(defaults.ai_example);
});

test("an answer without done is an interrupted stream and remains unpublished", async ({ page }) => {
  await openAiPortal(page);
  await page.route("**/api/ai/ask/stream", route => route.fulfill({
    contentType: "text/event-stream",
    body: executionEvent("step_start", "generating", "正在生成。", {})
      + executionEvent("answer", "answer", "已返回结果。", { response: answer("missing done") }),
  }));
  await page.getByRole("textbox", { name: "搜索数据资产" }).fill("missing done");
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  await expect(page.getByRole("tab", { name: "AI 问答 进度中断" })).toBeVisible();
  const panel = page.getByLabel("AI 问答执行过程");
  await expect(panel.locator(".sp-ai-stage-status")).toHaveText(["已跳过", "已跳过", "已跳过", "未完成"]);
  await expect(panel).not.toContainText(/等待中|进行中|回答已生成/);
  await expect(page.getByLabel("已核实引用来源")).toHaveCount(0);
});

test("field rules and distinct codes stay readable in the answer and expanded citation", async ({ page }) => {
  const query = "余额金额字段的含义是什么？";
  const name = "余额  A01";
  const rule = "只计[普通账户](含补录)，按数量*单价*系数，区分 A  01 和 A 01。";
  const response = {
    ...answer(query),
    answer: "- 数据表：账户余额表（ACC）\n  字段：` " + name + " `（AMT）；目录描述：` " + rule + " `",
    candidates: [{
      ...candidate(), tableName: "ACC", tableDisplayName: "账户余额表",
      fieldName: "AMT", fieldDisplayName: name, fieldDescription: rule,
    }],
  };
  await openAiPortal(page);
  await page.route("**/api/ai/ask/stream", route => route.fulfill(sseResponse(response, query)));
  await page.getByRole("textbox", { name: "搜索数据资产" }).fill(query);
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  const summary = page.getByLabel("AI 回答摘要");
  await expect(summary.locator("code")).toHaveCount(2);
  expect(await summary.innerText()).toContain(name);
  expect(await summary.innerText()).toContain(rule);
  expect(await page.locator(".sp-ai-candidate-title").innerText()).toBe(name);
  await page.getByRole("button", { name: "引用详情：" + name }).click();
  expect(await page.locator(".sp-ai-citation-details").innerText()).toContain(rule);
});

for (const purpose of ["ask", "development"] as const) {
  test(`session-bound indicator citations use only the verified ${purpose} route`, async ({ page, browserName }) => {
    await mockPortalApis(page, { typedAssetModules: true });
    await page.route("**/api/auth/me", route => route.fulfill({
      json: { data: { user: "qa-owner", role: "admin", permissions: ["indicator:read", "metadata:read", "asset:read"] } },
    }));
    await page.route("**/api/ai/status", route => route.fulfill({
      json: { ...metricStatus("ready"), indicatorAskScope: "signed_in:" + "b".repeat(64) },
    }));
    const refs = new Map<string, string>();
    function ref(code: string) {
      if (!refs.has(code)) refs.set(code, String(refs.size + 1).repeat(64));
      return refs.get(code)!;
    }
    const indicator = typedAnswer("indicator");
    const query = "请核对指标口径";
    const sample = JSON.parse(readFileSync(new URL("./fixtures/indicator-development/V03.json", import.meta.url), "utf8"),
      (_key, value) => value?.assetType === "indicator" ? { ...value, indicatorReference: ref(value.assetId) } : value);
    const response = {
      ...indicator,
      candidates: indicator.candidates.map(item => ({ ...item, indicatorReference: ref(item.assetId) })),
      citations: indicator.citations.map(item => ({ ...item, indicatorReference: ref(item.assetId) })),
    };
    await page.route("**/api/ai/ask/stream", route => route.fulfill(purpose === "ask" ? sseResponse(response, query) : {
      contentType: "text/event-stream",
      body: executionEvent("step_start", "planning", "拆解指标与公式分支。", { intent: "indicator_development" })
        + executionEvent("step_complete", "planning", "已完成指标拆解。", {})
        + executionEvent("answer", "answer", "", { response: sample })
        + executionEvent("done", "done", "", { status: "completed", reasonCode: "partial_results" }),
    }));
    const code = purpose === "ask" ? "SYNTH_INDICATOR_001" : "LIB303";
    const endpoint = `/api/ai/indicator-evidence/${purpose}/${ref(code)}`;
    const paths: string[] = [];
    await page.route("**/api/ai/indicator-evidence/**", route => {
      paths.push(new URL(route.request().url()).pathname);
      // Playwright WebKit cannot fulfill a redirect. Exercise the denied path there:
      // a stale locator must never fall back to a direct catalog lookup.
      if (browserName === "webkit") return route.fulfill({ status: 404, contentType: "text/html", body: "Unavailable" });
      return route.fulfill({ status: 303, headers: { Location: `/indicator-maintenance/${code}` } });
    });
    await page.goto("/");
    if (purpose === "development") await page.getByRole("button", { name: "自定义研发目标", exact: true }).click();
    await page.locator(".sp-search-field input").fill(purpose === "ask" ? query : sample.development.query);
    await page.locator(".sp-ask-btn").click();
    const source = purpose === "ask"
      ? page.getByRole("button", { name: /^查看指标详情：SYNTH_INDICATOR_001/ })
      : page.locator('.sp-development [data-section="confirm"] a').first();
    await expect(source).toBeVisible();
    if (purpose === "development") {
      await expect(source).toHaveAttribute("href", endpoint);
      for (const link of await page.locator(".sp-development a").all()) {
        const label = await link.textContent();
        const target = [...refs.keys()].find(candidate => label?.includes(candidate));
        expect(target).toBeTruthy();
        await expect(link).toHaveAttribute("href", "/api/ai/indicator-evidence/development/" + ref(target!));
      }
    }
    await expect(page.locator("body")).not.toContainText(ref(code));
    expect(await page.evaluate(() => history.state?.dapCompletedAskV1)).toBeFalsy();
    await source.click();
    await expect.poll(() => paths).toEqual([endpoint]);
    if (browserName === "webkit") {
      await expect(page.locator("body")).toHaveText("Unavailable");
      expect(new URL(page.url()).pathname).toBe(endpoint);
      return;
    }
    await expect.poll(() => new URL(page.url()).pathname).toBe(`/indicator-maintenance/${code}`);
  });
}

test("registered indicator facts render literally and restore with their citation", async ({ page }) => {
  const query = "SYNTH_INDICATOR_001 的登记定义、计算公式和统计口径是什么？";
  const name = "合成运行率`估算";
  const identity = name + "（SYNTH_INDICATOR_001）";
  const definition = "状态为 `ACTIVE` 或 ```STANDBY``` 的[设备](含备用设备)的运行率。";
  const formula = "SUM(active_units * rate) / NULLIF(COUNT(*), 0)";
  const caliber = "按台数*时长*权重汇总。";
  const indicator = typedAnswer("indicator");
  const response = {
    ...indicator,
    candidates: indicator.candidates.map(candidate => ({ ...candidate, displayName: name })),
    answer: [
      "指标：`` " + identity + " ``",
      "登记定义：`` " + definition + " ``",
      "登记公式：` " + formula + " `",
      "统计口径：` " + caliber + " `",
    ].join("\n"),
  };
  await openAiPortal(page, { typedAssetModules: true });
  let requests = 0;
  await page.route("**/api/ai/ask/stream", async (route) => {
    requests++;
    expect(route.request().postDataJSON().query).toBe(query);
    await route.fulfill(sseResponse(response, query));
  });
  await page.getByRole("textbox", { name: "搜索数据资产" }).fill(query);
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  const summary = page.getByLabel("AI 回答摘要");
  await expect(summary.locator("code")).toHaveText([identity, definition, formula, caliber]);
  await page.getByRole("button", { name: /^查看指标详情：SYNTH_INDICATOR_001/ }).click();
  await expect(page).toHaveURL(/\/indicator-maintenance\/SYNTH_INDICATOR_001/);
  await page.goBack();
  await expect(summary.locator("code")).toHaveText([identity, definition, formula, caliber]);
  expect(requests).toBe(1);
});

test("same-name field citations distinguish the parent before navigation and on history replay", async ({ page }) => {
  await openAiPortal(page);
  const fields = [candidate(), {
    ...candidate(), assetId: ASSET_ID + 1, fieldId: FIELD_ID + 1, tableName: longName + "_OTHER",
  }];
  const query = "请对比两个目录中的余额字段";
  const response = {
    ...answer(query), candidates: fields,
    citations: fields.map(({ assetId, fieldId, assetType, source }) => ({ assetId, fieldId, assetType, source })),
  };
  let posts = 0;
  await page.route("**/api/ai/ask/stream", (route) => {
    posts++;
    return route.fulfill(sseResponse(response, query));
  });
  await page.getByRole("textbox", { name: "搜索数据资产" }).fill(query);
  await page.getByRole("button", { name: "问 AI", exact: true }).click();

  const sources = page.getByRole("region", { name: "已核实引用来源" });
  await expect(sources).toBeVisible();
  const progress = page.locator(".sp-ai-execution > summary");
  await expect(progress).toContainText("已核实 2 张表 · 2 个字段");
  await page.setViewportSize({ width: 320, height: 844 });
  const entries = sources.getByRole("listitem");
  for (const [index, field] of fields.entries()) {
    const row = entries.nth(index);
    const name = field.tableName + "." + field.fieldName;
    const view = row.getByRole("button", { name: /查看字段详情/ });
    const toggle = row.getByRole("button", { name: /引用详情/ });
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await expect(view).toContainText(name);
    await expect(view.locator("svg")).toHaveCSS("width", "14px");
    await expect(view).toHaveAccessibleName("查看字段详情：" + name + " · " + field.fieldDisplayName);
    await expect(toggle).toHaveAccessibleName("引用详情：" + field.fieldDisplayName + " · 字段 · " + name);
  }
  await expectNoHorizontalOverflow(page);
  const first = entries.first().getByRole("button", { name: /查看字段详情/ });
  await first.press("Enter");
  await expect(page.locator("#asset-field-" + FIELD_ID)).toBeFocused();
  await page.goBack();
  await expect(first).toContainText(longName + "." + longField);
  await expect(progress).toContainText("已核实 2 张表 · 2 个字段");
  expect(posts).toBe(1);
});

test("same-name metric and field citations identify the type on separate disclosure buttons", async ({ page }) => {
  await openAiPortal(page, { typedAssetModules: true });
  const field = candidate();
  const metric = typedAnswer("indicator");
  const query = "Show the metric and its result field";
  const response = {
    ...answer(query),
    candidates: [field, { ...metric.candidates[0]!, displayName: field.fieldDisplayName }],
    citations: [...answer(query).citations, ...metric.citations],
  };
  await page.route("**/api/ai/ask/stream", (route) => route.fulfill(sseResponse(response, query)));
  await page.getByRole("button", { name: "切换到英文" }).click();
  await page.getByRole("textbox", { name: "Search data assets or ask AI a question" }).fill(query);
  await page.getByRole("button", { name: "Ask AI", exact: true }).click();
  const sources = page.getByRole("region", { name: "Verified citations" });
  for (const type of ["Field", "Metric"]) {
    const toggle = sources.getByRole("button", { name: "Citation details for " + field.fieldDisplayName + " · " + type });
    await expect(toggle).toBeVisible();
    await toggle.press("Space");
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    await expect(sources.getByRole("button", { expanded: true })).toHaveCount(1);
    await toggle.press("Enter");
  }
});

test("clarification keeps the original question and only sends the chosen locator on confirmation", async ({ page }) => {
  await openAiPortal(page);
  const query = "观测时长该看哪份日报？";
  const locator = `b1.7a175c93-5800-4589-9932-310baaf4fa1d.${"a".repeat(64)}`;
  const option = { kind: "report", name: "月面观测日报", code: "RPT_MOON", locator };
  const posts: Array<{ query: string; target?: unknown }> = [];
  await page.route("**/api/ai/ask/stream", async route => {
    expect(route.request().headers()["prefer"]).toBe("ask-choices");
    posts.push(route.request().postDataJSON());
    const response = {
      ...answer(query), status: "insufficient_evidence", generationStatus: "not_run",
      citations: [], candidates: [], answer: "请选择登记。", reasonCode: "insufficient_evidence",
    };
    await route.fulfill({
      contentType: "text/event-stream",
      body: [
        executionEvent("step_start", "business-evidence", "核对登记", {}),
        executionEvent("step_complete", "business-evidence", "请选择登记", posts.length === 1
          ? { status: "clarification", choices: [option] } : { status: "empty" }),
        executionEvent("answer", "answer", "核验结束", { response }),
        executionEvent("done", "done", "结束", { status: "completed" }),
      ].join(""),
    });
  });
  const input = page.getByRole("textbox", { name: "搜索数据资产" });
  await input.fill(query);
  await page.getByRole("button", { name: "问 AI", exact: true }).click();
  const choice = page.getByRole("button", { name: /月面观测日报/ });
  await expect(choice).toBeVisible();
  await expect(page.locator(".sp-ai-candidate")).toHaveCount(0);
  expect(await page.evaluate(() => JSON.stringify(history.state))).not.toContain(locator);
  await input.fill("新问题");
  await expect(choice).toHaveCount(0);
  await input.fill(query);
  expect(posts).toHaveLength(1);
  expect(posts[0]?.target).toBeUndefined();
  await choice.press("Enter");
  await expect.poll(() => posts.length).toBe(2);
  expect(posts[1]).toMatchObject({ query, target: { kind: "report", locator } });
  await expect(choice).toHaveCount(0);
  await page.reload();
  await expect(choice).toHaveCount(0);
  expect(posts).toHaveLength(2);
});

test("direct metric studio entry checks capability before submitting and compares verified branches", async ({ page }, info) => {
  await mockPortalApis(page, { typedAssetModules: true });
  const sample = JSON.parse(readFileSync(new URL("./fixtures/indicator-development/V03.json", import.meta.url), "utf8"));
  const query = sample.development.query;
  const requests: unknown[] = [];
  await page.route("**/api/ai/status", route => route.fulfill({ json: { enabled: true, indicatorDevelopment: true } }));
  await page.route("**/api/search/hot-keywords*", route => route.fulfill({ json: {
    items: [{ id: 1, category: "indicator_development", keyword: query, sortOrder: 1 }],
  } }));
  await page.route("**/api/ai/ask/stream", route => {
    requests.push(route.request().postDataJSON());
    return route.fulfill({ contentType: "text/event-stream",
      body: executionEvent("step_start", "planning", "", { intent: "indicator_development" })
        + executionEvent("step_complete", "planning", "", {})
        + executionEvent("answer", "answer", "", { response: sample })
        + executionEvent("done", "done", "", { status: "completed", reasonCode: sample.reasonCode }),
    });
  });
  await page.setViewportSize({ width: 1680, height: 1050 });
  await page.goto("/#indicator-development");
  const goal = page.locator("#portal-search-query");
  await expect(goal).toHaveValue("");
  await page.getByLabel("统计对象", { exact: true }).fill("馆藏图书");
  await page.getByRole("button", { name: "补充到目标" }).click();
  await expect(goal).toHaveValue(/馆藏图书/);
  expect(requests).toEqual([]);
  await goal.fill(query);
  await page.screenshot({ path: info.outputPath("development-studio.png") });
  await goal.press("Control+Enter");
  const result = page.locator(".sp-development");
  await expect(result.locator(".sp-dev-branch")).toHaveCount(2);
  const compare = result.getByRole("button", { name: "并排对比" });
  await compare.click();
  await expect(compare).toHaveAttribute("aria-pressed", "true");
  const columns = await result.locator(".sp-dev-branch").evaluateAll(branches => branches.map(el => el.getBoundingClientRect().x));
  expect(columns[1]).toBeGreaterThan(columns[0]!);
  await result.locator(".sp-dev-comparison summary").click();
  await result.scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath("development-comparison.png") });
  expect(new URL(page.url()).search).toBe("");
  expect(requests).toEqual([{ query, intent: "indicator_development" }]);
  await page.setViewportSize({ width: 390, height: 844 });
  await expectNoHorizontalOverflow(page);
  await page.getByRole("button", { name: "返回门户" }).click();
  await expect(page.locator(".sp-stats")).toBeVisible();
  await expect(goal).toHaveValue("");
  expect(new URL(page.url()).hash).toBe("");
  await page.setViewportSize({ width: 1680, height: 1050 });
  const rail = page.locator("#workspace-rail");
  await goal.fill("馆藏");
  await goal.press("Enter");
  await expect.poll(() => new URL(page.url()).searchParams.get("q")).toBe("馆藏");
  await rail.getByRole("button", { name: "指标研发", exact: true }).click();
  await expect(page.locator(".ms-guide")).toBeVisible();
  expect(new URL(page.url()).search).toBe("");
  expect(new URL(page.url()).hash).toBe("#indicator-development");
  await rail.getByRole("button", { name: "首页", exact: true }).click();
  await expect(page.locator(".sp-stats")).toBeVisible();
  expect(new URL(page.url()).hash).toBe("");
  await goal.fill("尚未提交的研发目标");
  await page.locator('.sp-shortcut[data-module="development"]').click();
  await expect(page.locator(".ms-guide")).toBeVisible();
  await expect(goal).toHaveValue("尚未提交的研发目标");
  expect(new URL(page.url()).search).toBe("");
  expect(requests).toHaveLength(1);
});

test("metric studio does not submit when the server denies development", async ({ page }) => {
  const fixture = await mockPortalApis(page);
  await page.route("**/api/ai/status", route => route.fulfill({ json: { enabled: true } }));
  await page.goto("/#indicator-development");
  await expect(page.getByText("当前无法使用指标研发", { exact: true })).toBeVisible();
  await expect(page.locator(".workspace-development")).toHaveCount(0);
  await expect(page.locator(".sp-ask-btn")).toHaveCount(0);
  await page.getByRole("button", { name: "返回门户" }).click();
  await expect(page.locator(".sp-stats")).toBeVisible();
  expect(fixture.asked).toEqual([]);
});

test("metric studio and the rail stay usable when recommendations fail", async ({ page }) => {
  const { asked, searches } = await mockPortalApis(page, { typedAssetModules: true });
  let devRequests = 0;
  await page.route("**/api/ai/status", route => route.fulfill({ json: { enabled: true, indicatorDevelopment: true } }));
  await page.route("**/api/search/hot-keywords*", route => {
    if (new URL(route.request().url()).searchParams.has("includeDevelopment")) {
      devRequests += 1;
      return route.fulfill({ status: 503, json: {} });
    }
    return route.fulfill({ json: { items: [] } });
  });
  await page.goto("/#indicator-development");
  await expect.poll(() => devRequests).toBe(1);
  await expect(page.locator(".sp-mode-toggle")).toHaveCount(0);
  await expect(page.locator(".ms-guide")).toBeVisible();
  await expect(page.locator(".workspace-development")).toBeVisible();
  expect(devRequests).toBe(1);
  const goal = page.locator("#portal-search-query");
  const object = page.getByLabel("统计对象", { exact: true });
  await goal.fill("本次研发目标");
  await object.fill("尚未补充的条件");
  await page.locator(".sp-clear-query").click();
  await expect(goal).toHaveValue("");
  await expect(object).toHaveValue("");
  expect(asked).toEqual([]);
  expect(searches).toEqual([]);
});

test("metric studio removes the direct-link draft when a confirmed grant is revoked", async ({ page }) => {
  const { asked, searches } = await mockPortalApis(page, { typedAssetModules: true });
  let grant = true;
  await page.route("**/api/ai/status", route => route.fulfill({ json: { enabled: true, indicatorDevelopment: grant } }));
  await page.goto("/#indicator-development");
  const input = page.locator("#portal-search-query");
  await input.fill("私有研发任务");
  await page.getByLabel("统计对象", { exact: true }).fill("私有对象");
  grant = false;
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.locator(".sp-stats")).toBeVisible();
  await expect(input).toHaveValue("");
  await expect(page.locator(".ms-guide, .sp-mode-toggle, .workspace-development")).toHaveCount(0);
  expect(new URL(page.url()).hash).toBe("");
  expect(new URL(page.url()).search).toBe("");
  expect(await page.evaluate(() => history.state?.dapCompletedAskV1)).toBeFalsy();
  expect(asked).toEqual([]);
  expect(searches).toEqual([]);
});

test("metric studio toggle preserves an unsent keyword without publishing it to history", async ({ page }) => {
  const fixture = await mockPortalApis(page, { typedAssetModules: true });
  await page.route("**/api/ai/status", route => route.fulfill({ json: { enabled: true, indicatorDevelopment: true } }));
  await page.goto("/");
  const goal = page.locator("#portal-search-query");
  const toggle = page.locator("#portal-development-toggle");
  const assets = page.locator(".sp-scope-chip").filter({ hasText: /^资产$/ });
  await assets.click();
  await goal.fill("尚未提交的口径");
  await toggle.click();
  await expect(page.locator(".ms-guide")).toBeVisible();
  await toggle.click();
  await expect(page.locator(".ms-guide")).toHaveCount(0);
  await expect(goal).toHaveValue("尚未提交的口径");
  await expect(assets).toHaveAttribute("aria-pressed", "true");
  expect(new URL(page.url()).searchParams.has("q")).toBe(false);
  expect(fixture.asked).toEqual([]);
  expect(fixture.searches).toEqual([]);
});

test("metric studio keeps a stale group's late response out after revocation", async ({ page }) => {
  const fixture = await mockPortalApis(page);
  let grant = true;
  let unblock!: () => void;
  const blocked = new Promise<void>(resolve => { unblock = resolve; });
  let inFlight = false;
  let latestLoaded = false;
  await page.route("**/api/ai/status", route => route.fulfill({ json: { enabled: true, indicatorDevelopment: grant } }));
  await page.route("**/api/search/hot-keywords*", async route => {
    if (new URL(route.request().url()).searchParams.has("includeDevelopment")) {
      inFlight = true;
      await blocked;
      await route.fulfill({ json: { items: [
        { id: 1, category: "indicator_development", keyword: "旧范围中的示例", sortOrder: 1 },
      ] } });
      return;
    }
    if (!grant) latestLoaded = true;
    await route.fulfill({ json: { items: [
      { id: 2, category: "all", keyword: "普通搜索词", sortOrder: 1 },
    ] } });
  });
  try {
    await page.goto("/");
    await expect.poll(() => inFlight).toBe(true);
    await expect(page.locator(".workspace-development")).toBeVisible();
    await expect(page.locator(".sp-mode-toggle, .sp-shortcut[data-module=development]")).toHaveCount(0);
    grant = false;
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect.poll(() => latestLoaded).toBe(true);
  } finally {
    unblock();
  }
  await expect(page.locator(".sp-hot-item")).toHaveText("普通搜索词");
  await expect(page.locator(".workspace-development, .sp-mode-toggle, .sp-shortcut[data-module=development]")).toHaveCount(0);
  await expect(page.locator(".sp-portal")).not.toContainText("旧范围中的示例");
  expect(fixture.asked).toEqual([]);
});

function metricStatus(state: "disabled" | "denied" | "pending" | "unavailable" | "ready") {
  const visible = state !== "disabled" && state !== "denied";
  return {
    enabled: state !== "pending",
    indicatorDevelopmentEnabled: visible,
    indicatorDevelopmentVisible: visible,
    indicatorDevelopmentState: state,
    indicatorDevelopmentScope: visible ? `signed_in:${"a".repeat(64)}` : undefined,
    indicatorDevelopment: state === "ready" ? true : undefined,
  };
}

test("metric studio distinguishes disabled, unconfirmed, pending and interrupted sessions, with safe recovery", async ({ page }, info) => {
  const { asked, searches } = await mockPortalApis(page, { typedAssetModules: true });
  await page.route("**/api/auth/me", route => route.fulfill({ json: { data: {
    user: "metric-reader", role: "custom", permissions: ["indicator:read"],
  } } }));
  let state: Parameters<typeof metricStatus>[0] = "disabled";
  let confirm = true;
  await page.route("**/api/ai/status", route => {
    expect(route.request().headers()["prefer"]).toEqual("indicator-development-state");
    return confirm ? route.fulfill({ json: metricStatus(state) }) : route.fulfill({ status: 503, json: {} });
  });
  const entry = page.locator("#workspace-rail .workspace-development");
  const retry = page.getByRole("button", { name: "重新检查 AI 状态" });
  const refresh = () => page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await page.goto("/#indicator-development");
  await expect(page.locator(".ms-unavailable h2")).toHaveText("指标研发已关闭");
  await expect(entry).toHaveCount(0);
  state = "denied";
  await refresh();
  await expect(page.locator(".ms-unavailable h2")).toHaveText("当前无法使用指标研发");
  await expect(page.locator(".ms-unavailable")).not.toContainText("索引");
  await expect(page.locator(".ms-stages, .ms-unavailable button, .sp-ask-btn, .workspace-development")).toHaveCount(0);
  confirm = false;
  await refresh();
  await expect(retry).toBeVisible();
  await expect(entry).toHaveCount(0);
  confirm = true;
  state = "pending";
  await retry.click();
  await expect(entry).toHaveAttribute("aria-current", "page");
  await expect(page.locator(".ms-unavailable h2")).toHaveText("指标研发待配置");
  await expect(page.locator(".ms-unavailable")).toContainText("联系管理员");
  await expect(page.locator(".ms-unavailable")).not.toContainText("前往 AI 管理");
  await expect(page.locator(".sp-ask-btn")).toHaveCount(0);
  await page.screenshot({ path: info.outputPath("pending-reader.png") });
  state = "unavailable";
  await retry.click();
  await expect(entry).toBeVisible();
  await expect(page.locator(".ms-unavailable h2")).toHaveText("指标研发暂不可用");
  await expect(page.locator(".sp-ask-btn, .ms-guide")).toHaveCount(0);
  await page.screenshot({ path: info.outputPath("unavailable-reader.png") });
  state = "ready";
  await retry.click();
  await expect(page.locator(".ms-guide")).toBeVisible();
  await page.locator("#portal-search-query").fill("临时目标");
  state = "unavailable";
  await refresh();
  await expect(page.locator(".ms-unavailable h2")).toHaveText("指标研发暂不可用");
  state = "ready";
  await retry.click();
  await expect(page.locator("#portal-search-query")).toHaveValue("");
  expect(asked).toEqual([]);
  expect(searches).toEqual([]);
});

test("metric studio can be opened from the mobile menu in English dark mode", async ({ page }, info) => {
  await mockPortalApis(page);
  await page.route("**/api/auth/me", route => route.fulfill({ json: { data: {
    user: "metric-reader", role: "custom", permissions: ["indicator:read"],
  } } }));
  await page.route("**/api/ai/status", route => route.fulfill({ json: metricStatus("pending") }));
  await page.route("**/api/search/hot-keywords*", route => route.fulfill({ json: { items: [], groups: [] } }));
  await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/");
  await page.locator(".hamburger").click();
  await page.getByRole("dialog").getByRole("button", { name: "Indicator studio" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator(".ms-unavailable h2")).toHaveText("Metric development requires setup");
  await expect(page.locator(".ms-unavailable")).toContainText("Contact an administrator");
  await expectNoHorizontalOverflow(page);
  await page.screenshot({ path: info.outputPath("pending-mobile.png") });
});

test("metric workspace drops a draft after an account change on another tab", async ({ page }) => {
  const fixture = await mockPortalApis(page);
  let user = "reader-a";
  await page.route("**/api/auth/me", route => route.fulfill({ json: { data: {
    user, role: "custom", permissions: ["indicator:read"],
  } } }));
  await page.route("**/api/ai/status", route => route.fulfill({ json: metricStatus(user === "reader-b" ? "denied" : "ready") }));
  await page.goto("/#indicator-development");
  const input = page.locator("#portal-search-query");
  await input.fill("旧会话研发口径");
  user = "reader-b";
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.locator(".uc-name")).toHaveText("reader-b");
  await expect(page.locator(".workspace-development, .ms-guide, .sp-mode-toggle")).toHaveCount(0);
  await expect(page.locator("body")).not.toContainText("旧会话研发口径");
  user = "reader-c";
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.locator(".uc-name")).toHaveText("reader-c");
  await expect(page.locator(".workspace-development")).toBeVisible();
  await expect(input).toHaveValue("");
  expect(fixture.asked).toEqual([]);
  expect(fixture.searches).toEqual([]);
});

test("a guest must confirm the new signed-in owner before using another tab's metric grant", async ({ page }) => {
  const { asked, searches } = await mockPortalApis(page);
  let grant = false;
  let signedIn = false;
  let statusReads = 0;
  await page.route("**/api/ai/status", route => {
    statusReads++;
    return route.fulfill({ json: metricStatus(grant ? "ready" : "denied") });
  });
  await page.route("**/api/auth/me", route => signedIn
    ? route.fulfill({ json: { data: { user: "metric-reader", role: "custom", permissions: ["indicator:read"] } } })
    : route.fulfill({ status: 401, json: {} }));
  await page.goto("/#indicator-development");
  await expect(page.locator(".ms-unavailable h2")).toHaveText("当前无法使用指标研发");
  grant = true;
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  const retry = page.getByRole("button", { name: "重新检查 AI 状态" });
  await expect(retry).toBeVisible();
  await expect(page.locator(".login-cta")).toBeVisible();
  await expect(page.locator(".workspace-development, .ms-guide, .sp-ask-btn")).toHaveCount(0);
  const readsBeforeLogin = statusReads;
  signedIn = true;
  await retry.click();
  await expect(page.locator(".uc-name")).toHaveText("metric-reader");
  await expect(page.locator(".workspace-development")).toBeVisible();
  await expect(page.locator(".ms-guide")).toBeVisible();
  expect(statusReads - readsBeforeLogin).toBeGreaterThanOrEqual(2);
  expect(asked).toEqual([]);
  expect(searches).toEqual([]);
});

for (const scenario of ["revoked", "republished", "late indicator", "late field", "studio enabled"] as const) {
  test(`ordinary Ask isolates its scope with development disabled: ${scenario}`, async ({ page }, info) => {
    await mockPortalApis(page, { typedAssetModules: true });
    await page.route("**/api/auth/me", route => route.fulfill({ json: { data: {
      user: "qa-reader", role: "custom", permissions: ["indicator:read", "metadata:read", "asset:read"],
    } } }));
    let askScope: string | undefined = "signed_in:" + "b".repeat(64);
    let studio = false;
    await page.route("**/api/ai/status", route => {
      expect(route.request().headers()["prefer"]).toBe("indicator-development-state");
      return route.fulfill({ json: { ...metricStatus(studio ? "ready" : "disabled"), indicatorAskScope: askScope } });
    });
    const field = scenario === "late field";
    const delayed = field || scenario === "late indicator";
    const query = field ? "请核对账户余额字段" : "请核对合成指标口径";
    const indicator = typedAnswer("indicator");
    const indicatorReference = "d".repeat(64);
    const response = field ? answer(query) : {
      ...indicator,
      candidates: indicator.candidates.map(item => ({ ...item, indicatorReference })),
      citations: indicator.citations.map(item => ({ ...item, indicatorReference })),
    };
    let release = () => {};
    const gate = new Promise<void>(resolve => { release = resolve; });
    let requests = 0;
    await page.route("**/api/ai/ask/stream", async route => {
      requests++;
      if (delayed) await gate;
      await route.fulfill(sseResponse(response, query));
    });
    const refresh = async () => {
      const checked = page.waitForResponse("**/api/auth/me");
      await page.evaluate(() => window.dispatchEvent(new Event("focus")));
      await checked;
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    };
    await page.goto("/");
    const input = page.locator(".sp-search-field input");
    await input.fill(query);
    await page.locator(".sp-ask-btn").click();
    await expect.poll(() => requests).toBe(1);
    const source = page.locator(".sp-ai-candidate");
    await expect(page.locator(".workspace-development")).toHaveCount(0);
    if (!delayed) {
      await expect(source).toBeVisible();
      await refresh();
      await expect(source).toBeVisible();
      if (scenario === "revoked") await page.screenshot({ path: info.outputPath("ask-before-revoke.png") });
    }
    if (scenario === "studio enabled") studio = true;
    else askScope = scenario === "republished" ? "signed_in:" + "c".repeat(64) : undefined;
    await refresh();
    release();
    if (field || studio) {
      await expect(source).toBeVisible();
      await expect(input).toHaveValue(query);
      if (studio) await expect(page.locator(".workspace-development")).toBeVisible();
    } else {
      await expect(input).toHaveValue("");
      await expect(source).toHaveCount(0);
      await expect(page.locator(".sp-ai-summary")).toHaveCount(0);
      await expect(page.locator("body")).not.toContainText("合成指标资产");
      expect(await page.evaluate(() => history.state?.dapCompletedAskV1)).toBeFalsy();
      expect(new URL(page.url()).searchParams.has("q")).toBe(false);
      if (scenario === "revoked") await page.screenshot({ path: info.outputPath("ask-after-revoke.png") });
    }
    expect(requests).toBe(1);
  });
}

test("an Ask-only signed-in scope cannot be installed while the browser still has a guest owner", async ({ page }) => {
  await mockPortalApis(page);
  let signedIn = false;
  let reads = 0;
  await page.route("**/api/auth/me", route => {
    reads++;
    return signedIn
      ? route.fulfill({ json: { data: { user: "qa-reader", role: "custom", permissions: ["indicator:read"] } } })
      : route.fulfill({ status: 401, json: {} });
  });
  await page.route("**/api/ai/status", route => route.fulfill({ json: {
    ...metricStatus("disabled"), indicatorAskScope: "signed_in:" + "c".repeat(64),
  } }));
  await page.goto("/");
  await expect.poll(() => reads).toBeGreaterThanOrEqual(2);
  await expect(page.locator(".login-cta")).toBeVisible();
  await expect(page.locator(".sp-ask-btn, .workspace-development")).toHaveCount(0);
  signedIn = true;
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.locator(".uc-name")).toHaveText("qa-reader");
  await expect(page.locator(".sp-ask-btn")).toBeVisible();
  await expect(page.locator(".workspace-development")).toHaveCount(0);
});

for (const granted of [false, true]) {
  test("an indicator answer without a scope at submission is discarded and rechecked " +
    (granted ? "before a manual retry" : "even if the grant already disappeared"), async ({ page }) => {
    await mockPortalApis(page, { typedAssetModules: true });
    await page.route("**/api/auth/me", route => route.fulfill({ json: { data: {
      user: "qa-reader", role: "custom", permissions: ["indicator:read", "metadata:read", "asset:read"],
    } } }));
    let requests = 0;
    let rechecks = 0;
    await page.route("**/api/ai/status", route => {
      if (requests) rechecks++;
      return route.fulfill({ json: {
        ...metricStatus("disabled"), indicatorAskScope: requests && granted ? "signed_in:" + "a".repeat(64) : undefined,
      } });
    });
    const indicator = typedAnswer("indicator");
    const query = "请核对新授权的指标";
    const indicatorReference = "a".repeat(64);
    await page.route("**/api/ai/ask/stream", route => {
      requests++;
      return route.fulfill(sseResponse({
        ...indicator,
        candidates: indicator.candidates.map(item => ({ ...item, indicatorReference })),
        citations: indicator.citations.map(item => ({ ...item, indicatorReference })),
      }, query));
    });
    await page.goto("/");
    const input = page.locator(".sp-search-field input");
    const ask = page.locator(".sp-ask-btn");
    const source = page.locator(".sp-ai-candidate");
    await input.fill(query);
    await ask.click();
    await expect.poll(() => rechecks).toBeGreaterThan(0);
    await expect(ask).toBeVisible();
    await expect(input).toHaveValue("");
    await expect(source).toHaveCount(0);
    await expect(page.locator(".sp-ai-summary")).toHaveCount(0);
    await expect(page.locator("body")).not.toContainText("合成指标资产");
    expect(await page.evaluate(() => history.state?.dapCompletedAskV1)).toBeFalsy();
    expect(new URL(page.url()).searchParams.has("q")).toBe(false);
    expect(requests).toBe(1);
    if (granted) {
      await input.fill(query);
      await ask.click();
      await expect(source).toContainText("合成指标资产");
      expect(requests).toBe(2);
    }
  });
}
