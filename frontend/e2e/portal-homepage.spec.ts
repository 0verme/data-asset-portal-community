import starterGroups from "../../config/portal-recommendation-defaults.json" with { type: "json" };
import { expect, test, type Page } from "@playwright/test";

test.skip(process.env["VITE_API_MODE"] !== "remote", "Run with the Remote portal stats contract.");

const statItems = ([
  ["源系统", 8], ["源表", 12], ["源字段", 72], ["指标", 36], ["下游系统", 6], ["下游推送文件", 6],
  ["主题域", 8], ["主题表", 224], ["报表", 8], ["API", 10], ["词根", 40], ["手工码表管理", 0],
] as const).map(([label, value]) => ({ label, value }));

const englishLabels = [
  "Source Systems", "Source Tables", "Source Fields", "Metrics", "Downstream Systems", "Downstream Push Files",
  "Subject Areas", "Subject Tables", "Reports", "APIs", "Term Roots", "Manual Code Tables",
];

async function routePortal(page: Page) {
  await page.route("**/api/**", async (route) => {
    const pathname = new URL(route.request().url()).pathname;
    if (!pathname.startsWith("/api/")) return route.continue();
    const json = (json: unknown, status = 200) => route.fulfill({ status, json });
    switch (pathname) {
      case "/api/auth/me": return json({ message: "Anonymous" }, 401);
      case "/api/public-catalog/config": return json({ profile: "internal", exportEnabled: false });
      case "/api/system/public-config": return json({ data: { site: { show_footer_external_links: true } } });
      case "/api/ai/status": return json({ enabled: true });
      case "/api/portal/stats": return json({ items: statItems });
      case "/api/reports": return json({
        items: [], total: 0, page: 1, pageSize: 20,
        facets: { type: {}, status: {}, ownerDept: {} }, stats: { reportCount: 0 },
      });
      case "/api/search": {
        const params = new URL(route.request().url()).searchParams;
        return json({ query: params.get("q"), scope: params.get("scope"), groups: [], total: 0, partial: false });
      }
      case "/api/system/menus": return json({ items: [
        ["dwm", "数据仓库", "/data-warehouse"], ["report", "报表资产", "/report-assets"],
        ["indicator", "指标维护", "/indicator-maintenance"], ["apiAsset", "API资产", "/api-assets"],
      ].map(([code, name, path], index) => ({
        id: String(index), code, name, path, icon: "database", order: index,
        status: "enabled", adminOnly: false, navPlacement: "primary",
      })) });
      case "/api/search/hot-keywords": {
        const groups = {
          all: ["catalog_events", "资产目录", "数据质量"],
          ai_example: ["每日销售情况", "销售额怎么算", "活动转化率的定义是什么", "可售库存量", "活跃会员数"],
        };
        const items = Object.entries(groups).flatMap(([category, keywords]) =>
          keywords.map((keyword, sortOrder) => ({ category, keyword, sortOrder })));
        return json({ items: items.map((item, index) => ({ ...item, id: index + 1 })) });
      }
      default: return json({ items: [] });
    }
  });
}

test("expanded asset search opens one paged request and editing restores literal matching", async ({ page }) => {
  await routePortal(page);
  const requests: Array<{ keyword: string | null; mode: string | null; page: string | null }> = [];
  await page.route(/\/api\/search\?/, (route) => route.fulfill({ json: {
    query: "客户", scope: "asset", total: 2, expandedFrom: "客户", expandedTerms: ["member"],
    groups: [{
      type: "asset", label: "主题表", module: "dwm", count: 2, hasMore: true,
      items: [{
        id: "member_1", assetId: 1, title: "member_1", subtitle: "会员", meta: "DWM",
        module: "dwm", type: "asset", category: "asset", ref: "member_1", matchedFields: [],
      }],
    }],
  } }));
  await page.route(/\/api\/assets\/tables\?/, (route) => {
    const params = new URL(route.request().url()).searchParams;
    const keyword = params.get("keyword");
    const mode = params.get("keywordMode");
    requests.push({ keyword, mode, page: params.get("page") });
    const names = mode === "expanded" ? ["member_1", "member_2"] : keyword === "member" ? ["member_exact"] : [];
    const items = names.map((name, i) => ({ name, assetId: i + 1, layer: "DWM", fieldCount: 2, fields: [] }));
    return route.fulfill({ json: { items, total: items.length, page: 1, pageSize: Number(params.get("pageSize")) } });
  });

  await page.goto("/?q=客户&scope=asset");
  await page.locator(".sp-group-more").click();
  const list = page.locator(".asset-page");
  await expect(list).toContainText("member_2");
  await expect(page).toHaveURL(/keywordMode=expanded/);
  await page.reload();
  await expect(list).toContainText("member_2");

  const input = page.locator("#global-search input");
  await input.fill("member");
  await expect(list).toContainText("member_exact");
  await input.fill("客户");
  await expect.poll(() => requests.at(-1)?.keyword).toBe("客户");
  await expect(list).not.toContainText("member_exact");
  await expect(page).not.toHaveURL(/keywordMode/);
  expect(requests).toEqual([
    { keyword: "客户", mode: "expanded", page: "1" },
    { keyword: "客户", mode: "expanded", page: "1" },
    { keyword: "member", mode: null, page: "1" },
    { keyword: "客户", mode: null, page: "1" },
  ]);
});

for (const entry of ["legacy ID", "normalized group", "direct detail"] as const) {
  test("expanded asset search keeps the server query for a " + entry, async ({ page }) => {
    const group = entry === "normalized group";
    const detail = entry === "direct detail";
    const pages: URL[] = [];
    page.on("request", (request) => {
      const url = new URL(request.url());
      if (url.pathname === "/api/assets/tables") pages.push(url);
    });
    await routePortal(page);
    await page.route(/\/api\/search\?/, (route) => route.fulfill({ json: {
      query: "客户", scope: "asset", total: group ? 2 : 1, expandedFrom: "客户", expandedTerms: ["member"],
      groups: [{
        type: "asset", label: "主题表", module: "dwm", count: group ? 2 : 1, hasMore: group,
        items: [{
          id: "member", assetId: detail || group ? 1 : 0, title: "member", subtitle: "会员", meta: "DWM",
          module: "dwm", type: "asset", category: "asset", ref: "member", matchedFields: [],
        }],
      }],
    } }));
    await page.route(/\/api\/assets\/tables\?/, (route) => {
      const size = Number(new URL(route.request().url()).searchParams.get("pageSize"));
      const names = group ? ["member", "member_2"] : ["member"];
      const items = names.map((name, i) => ({ assetId: i + 1, name, layer: "DWM", fieldCount: 0, fields: [] }));
      return route.fulfill({ json: { items, total: items.length, page: 1, pageSize: size } });
    });
    if (detail) {
      await page.route("**/api/assets/1", (route) => route.fulfill({ json: {
        data: { assetId: 1, name: "member", layer: "DWM", fields: [] },
      } }));
    }
    await page.goto(group ? "/?q=%C2%85客户&scope=asset" : "/?q=客户&scope=asset");
    const request = page.waitForRequest(/\/api\/assets\/tables\?/);
    await page.locator(group ? ".sp-group-more" : ".sp-hit").click();
    if (detail) {
      await expect(page.locator(".asset-detail-page .dh-en")).toHaveText("member");
      await expect(page).toHaveURL(/\/data-warehouse\/member\?.*assetId=1/);
      expect(pages).toHaveLength(0);
      await page.getByRole("button", { name: "返回数据仓库列表" }).first().click();
    }
    const params = new URL((await request).url()).searchParams;
    expect(params.get("keyword")).toBe("客户");
    expect(params.get("keywordMode")).toBe("expanded");
    await expect(page).toHaveURL(/\/data-warehouse\?.*keywordMode=expanded/);
    await expect(page.locator(".asset-list-detail-trigger").filter({ hasText: /^member$/ })).toBeVisible();
    expect(pages).toHaveLength(1);
  });
}

const appearances = [
  { name: "light", theme: "light", accent: { kind: "preset", preset: "purple" }, density: "comfortable", language: "zh-CN" },
  { name: "dark", theme: "dark", accent: { kind: "preset", preset: "purple" }, density: "comfortable", language: "zh-CN" },
  { name: "compact", theme: "dark", accent: { kind: "preset", preset: "blue" }, density: "compact", language: "zh-CN" },
  { name: "system", theme: "system", accent: { kind: "preset", preset: "green" }, density: "comfortable", language: "en-US" },
  { name: "orange", theme: "light", accent: { kind: "preset", preset: "orange" }, density: "comfortable", language: "en-US" },
  { name: "custom", theme: "dark", accent: { kind: "custom", hex: "#b54c78" }, density: "compact", language: "en-US" },
] as const;

for (const { name, theme, accent, density, language } of appearances) {
  test(`homepage keeps the full statistics grid usable with ${name} appearance`, async ({ page }, testInfo) => {
    await routePortal(page);
    await page.addInitScript((settings) => {
      localStorage.setItem("dap-appearance:v1:%2F", JSON.stringify(settings.preference));
      localStorage.setItem("dap-language", settings.language);
    }, { preference: { version: 1, themeMode: theme, accent, density, effects: "subtle" }, language });
    await page.emulateMedia({ colorScheme: "dark", reducedMotion: "no-preference" });
    await page.setViewportSize({ width: 1440, height: 960 });
    await page.goto("/");
    const root = page.locator("html");
    await expect(root).toHaveAttribute("data-theme", theme === "system" ? "dark" : theme);
    await expect(root).toHaveAttribute("data-accent", accent.kind === "preset" ? accent.preset : "custom");
    await expect(root).toHaveAttribute("data-density", density);
    await expect(root).toHaveAttribute("lang", language);

    const grid = page.locator(".sp-stats-grid");
    await expect(grid.locator(".sp-stat-num")).toHaveText(statItems.map(({ value }) => String(value)));
    await expect(grid.locator(".sp-stat-label")).toHaveText(language === "en-US" ? englishLabels : statItems.map(({ label }) => label));
    await expect(grid.locator("a, button, [tabindex], [role=button]")).toHaveCount(0);
    await expect(grid.locator('.sp-stat-label svg[aria-hidden="true"]')).toHaveCount(statItems.length);
    await expect(grid.locator(".sp-stat-card").first().locator(":scope > :first-child")).toHaveClass("sp-stat-label");
    await expect(page.locator(".sp-hot-item").first()).toHaveText("catalog_events");
    const askButton = page.locator(".sp-ask-btn");
    await expect(askButton).toBeEnabled();
    await expect(askButton).toHaveAttribute("data-ask-state", "idle");
    await expect(page.locator(".sp-ask-pill")).toHaveCount(5);
    await askButton.click();
    await expect(page.locator("#sp-ask-empty-hint")).toBeVisible();
    await expect(page.locator(".sp-searchbox input")).toBeFocused();
    await page.locator(".sp-searchbox input").fill("sales_amount");
    await expect(askButton).toHaveAttribute("data-ask-state", "active");
    await expect(page.locator("#sp-ask-empty-hint")).toHaveCount(0);
    await page.locator(".sp-searchbox input").fill("");
    await expect(askButton).toHaveAttribute("data-ask-state", "idle");
    await page.getByRole("heading", { level: 1 }).click();

    for (const [width, columns] of [[1440, 6], [861, 6], [860, 3], [768, 3], [601, 3], [600, 2], [390, 2], [320, 2]] as const) {
      await page.setViewportSize({ width, height: width === 1440 ? 960 : 844 });
      const rendered = await grid.evaluate((element) => {
        const boxes = [...document.querySelectorAll(".sp-searchbox, .sp-searchbox input, .sp-searchbox button, .sp-scope-chip, .sp-ask-pill, .sp-hot-item, .sp-stat-card")]
          .map((control) => control.getBoundingClientRect());
        const firstRowY = element.firstElementChild!.getBoundingClientRect().top;
        return {
          columns: [...element.children].filter((card) => card.getBoundingClientRect().top === firstRowY).length,
          maxRight: Math.max(document.documentElement.scrollWidth, ...boxes.map(({ right }) => right)),
          minLeft: Math.min(...boxes.map(({ left }) => left)),
          minActionHeight: Math.min(...[...document.querySelectorAll(".sp-search-actions button")]
            .map((action) => action.getBoundingClientRect().height)),
        };
      });
      expect(rendered.columns).toBe(columns);
      expect(rendered.maxRight).toBeLessThanOrEqual(width);
      expect(rendered.minLeft).toBeGreaterThanOrEqual(0);
      expect(rendered.minActionHeight).toBeGreaterThanOrEqual(44);
      if (process.env["DAP_PORTAL_CAPTURE"] === "1"
        && ((name === "light" && width !== 768) || (width === 1440 && ["dark", "compact"].includes(name)))) {
        await page.screenshot({ path: testInfo.outputPath(`homepage-${name}-${width}.png`), animations: "disabled" });
      }
    }
  });
}

test("homepage distributes tall desktop space while preserving short viewport scrolling", async ({ page }, testInfo) => {
  await routePortal(page);
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.goto("/");
  await expect(page.locator(".sp-stat-num")).toHaveCount(12);
  await expect(page.locator(".sp-hot-item")).toHaveCount(3);
  await page.evaluate(() => document.fonts.ready);

  const panel = page.locator(".sp-stats");
  const orb = page.locator(".sp-data-orb");
  const footer = page.locator(".portal-home-main > .app-footer-shell");
  const baseline = (await panel.boundingBox())!;
  const baselineOrb = (await orb.boundingBox())!;

  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(panel.locator(".sp-stat-card").last()).toBeInViewport({ ratio: 1 });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(panel.locator(".sp-stat-card").nth(1)).toBeInViewport({ ratio: 1 });
  await expect(page.locator(".sp-ask-pill")).toHaveCount(5);
  await expect(orb).toBeVisible();

  for (const [width, height] of [[1920, 1440], [2560, 1440], [2560, 900], [1920, 1080]] as const) {
    await page.setViewportSize({ width, height });
    // Wait for the desktop navigation to mount after the previous mobile size
    // so the two cards are measured using the same available width.
    await expect(page.locator("#workspace-rail")).toBeVisible();
    const stats = (await panel.boundingBox())!;
    const sphere = (await orb.boundingBox())!;
    expect(stats.width).toBeCloseTo(baseline.width, 0);
    expect(stats.height).toBeCloseTo(baseline.height, 0);
    const shortcuts = (await page.locator(".sp-shortcuts").boundingBox())!;
    const lastShortcut = (await page.locator(".sp-shortcut:visible").last().boundingBox())!;
    expect(lastShortcut.x + lastShortcut.width).toBeCloseTo(stats.x + stats.width, 0);
    expect(shortcuts.y).toBeGreaterThan(stats.y + stats.height);
    expect(sphere.width).toBeCloseTo(baselineOrb.width, 0);
    expect(sphere.height).toBeCloseTo(baselineOrb.height, 0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    expect((await footer.boundingBox())!.y).toBeGreaterThan(stats.y + stats.height);
    if (height === 1440) {
      expect(stats.y - baseline.y).toBeGreaterThan(180);
      expect(sphere.y).toBeGreaterThan(baselineOrb.y);
      const footerBox = (await footer.boundingBox())!;
      expect(footerBox.y + footerBox.height).toBeCloseTo(height, 0);
    } else {
      expect(stats.y).toBeCloseTo(baseline.y, 0);
      expect(sphere.y).toBeCloseTo(baselineOrb.y, 0);
    }
    if (height >= 1080) {
      await page.screenshot({ path: testInfo.outputPath(`portal-orb-homepage-${width}x${height}.png`) });
    }
  }

  // At 900px the compact landing hero now leaves room for the footer.
  await page.setViewportSize({ width: 2560, height: 900 });
  await expect(footer).toBeInViewport();
  for (const [width, height] of [[2560, 720], [390, 667]] as const) {
    await page.setViewportSize({ width, height });
    const main = page.locator(".portal-home-main");
    await main.evaluate((element) => { element.scrollTop = 0; });
    await expect(footer).not.toBeInViewport();
    const releaseLink = footer.getByRole("link", { name: /^v\d+\.\d+\.\d+$/ });
    await releaseLink.scrollIntoViewIfNeeded();
    await expect(releaseLink).toBeInViewport({ ratio: 1 });
    const footerBox = (await footer.boundingBox())!;
    expect(footerBox.y + footerBox.height).toBeCloseTo(height, 0);
    expect(await main.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  }
});

test("homepage renders only the statistics visible to the current catalog", async ({ page }) => {
  await routePortal(page);
  const visible = statItems.slice(6, 8);
  let releaseResponse!: () => void;
  const responseGate = new Promise<void>((resolve) => { releaseResponse = resolve; });
  await page.route("**/api/portal/stats", async (route) => {
    await responseGate;
    return route.fulfill({ json: { items: visible } });
  });
  try {
    await page.goto("/");
    const loading = page.getByRole("status", { name: "正在加载资产统计…" });
    await expect(loading.locator(".sp-stat-placeholder")).toHaveCount(12);
  } finally {
    releaseResponse();
  }
  await expect(page.locator(".sp-stat-label")).toHaveText(visible.map(({ label }) => label));
  await expect(page.locator(".sp-stat-num")).toHaveText(visible.map(({ value }) => String(value)));
  expect(await statDividers(page)).toEqual([{ below: false, next: true }, { below: false, next: false }]);
});

async function statDividers(page: Page) {
  return page.locator(".sp-stat-card").evaluateAll((cells) => cells.map((cell) => ({
    below: getComputedStyle(cell, "::before").content === '""',
    next: getComputedStyle(cell, "::after").content === '""',
  })));
}

test("partial rows draw only adjacent dividers and wrap long labels and values", async ({ page }) => {
  await routePortal(page);
  const longItem = {
    label: "long-catalog-label-without-spaces".repeat(4),
    value: "123456789012345678901234567890",
  };
  await page.route("**/api/portal/stats", (route) =>
    route.fulfill({ json: { items: [...statItems.slice(0, 10), longItem] } }));

  await page.goto("/");
  const cells = page.locator(".sp-stat-card");
  await expect(cells.last().locator(".sp-stat-label")).toHaveText(longItem.label);
  await expect(cells.last().locator(".sp-stat-num")).toHaveText(longItem.value);
  await expect(cells).toHaveCount(11);
  for (const [width, columns] of [[1440, 6], [768, 3], [320, 2]] as const) {
    await page.setViewportSize({ width, height: 1024 });
    expect(await statDividers(page)).toEqual(Array.from({ length: 11 }, (_, index) => ({
      below: index + columns < 11,
      next: index < 10 && (index + 1) % columns !== 0,
    })));
    const content = await cells.last().locator(".sp-stat-label, .sp-stat-num").evaluateAll((elements) =>
      elements.map((element) => ({ width: element.clientWidth, contentWidth: element.scrollWidth })));
    expect(content).toHaveLength(2);
    for (const { width, contentWidth } of content) expect(contentWidth).toBeLessThanOrEqual(width);
  }
});

test("homepage distinguishes zero and unknown values from an empty catalog and request errors", async ({ page }) => {
  await routePortal(page);
  let status = 200;
  let body: object = { items: [{ label: "主题表", value: 0 }, { label: "词根", value: null }, { label: "API" }] };
  await page.route("**/api/portal/stats", (route) => route.fulfill({ status, json: body }));

  await page.goto("/");
  await expect(page.locator(".sp-stat-num")).toHaveText(["0", "-", "-"]);

  body = { items: [] };
  await page.reload();
  await expect(page.getByText("暂无资产统计", { exact: true })).toBeVisible();
  await expect(page.locator(".sp-stat-card")).toHaveCount(0);

  for (const [httpStatus, code, message] of [
    [500, "INTERNAL_ERROR", "合成统计请求失败"],
    [503, "PORTAL_STATS_UNAVAILABLE", "统计暂时不可用，请稍后重试。"],
  ] as const) {
    status = httpStatus;
    body = { error: { code, message } };
    await page.reload();
    await expect(page.getByText("资产统计加载失败", { exact: true })).toBeVisible();
    await expect(page.getByText(message, { exact: true })).toBeVisible();
    await expect(page.locator(".sp-stat-card")).toHaveCount(0);
  }
});

test("Ask AI example pills trigger the standard authenticated/quota-checked streaming ask workflow on desktop and mobile", async ({ page }) => {
  await routePortal(page);
  const askedQuestions: string[] = [];
  await page.route("**/api/ai/ask/stream**", async (route) => {
    const body = route.request().postDataJSON() as { query?: string } | null;
    const question = body?.query ?? "";
    askedQuestions.push(question);
    const frame = (event: string, data: Record<string, unknown>) =>
      `event: ${event}\ndata: ${JSON.stringify({
        request_id: "0123456789abcdef0123456789abcdef",
        step_id: event,
        timestamp: "2026-11-24T12:00:00Z",
        message: "",
        data,
      })}\n\n`;
    const sse = frame("answer", { response: {
      status: "insufficient_evidence",
      answer: "当前元数据不足以确认。",
      citations: [],
      candidates: [],
      retrievalStatus: "available",
      generationStatus: "not_run",
      resultsTruncated: false,
      elapsedMs: 2,
    } }) + frame("done", { status: "completed" });
    await route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: sse,
    });
  });

  for (const [width, height] of [[1440, 960], [390, 844]] as const) {
    await page.setViewportSize({ width, height });
    await page.goto("/");
    const pills = page.locator(".sp-ask-pill");
    await expect(pills).toHaveCount(5);
    const thirdPillText = await pills.nth(2).innerText();
    expect(thirdPillText).toContain("活动转化率的定义是什么");
    await pills.nth(2).click();
    await expect(page.locator("#sp-ai-tab")).toHaveAttribute("aria-selected", "true");
    await expect(page.locator(".sp-searchbox input")).toHaveValue(thirdPillText);
    await expect(page.getByLabel("AI 回答摘要")).toHaveText("当前元数据不足以确认。");
    expect(askedQuestions.at(-1)).toBe(thirdPillText);
  }
});

test("all three default groups keep the desktop statistics panel in view", async ({ page }) => {
  await routePortal(page);
  await page.route("**/api/ai/status", route => route.fulfill({ json: { enabled: true, indicatorDevelopment: true } }));
  const items = Object.entries(starterGroups).flatMap(([type, keywords]) => keywords.map((keyword, sortOrder) => ({
    keyword, sortOrder, category: type === "hot_keyword" ? "all" : type,
  }))).map((item, id) => ({ ...item, id: id + 1 }));
  const custom = { id: 999, category: "ai_example", keyword: "业务自定义：我想看每天的销售情况，应该用哪张表哪个指标？", sortOrder: 90 };
  await page.route("**/api/search/hot-keywords*", route => route.fulfill({ json: { items: [...items, custom] } }));
  const businessRequests: string[] = [];
  page.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith("/api/") && path !== "/api/system/public-config") businessRequests.push(path);
  });
  await page.setViewportSize({ width: 1440, height: 1024 });
  await page.goto("/");
  await expect(page.locator(".sp-recommendation-group")).toHaveCount(3);
  await expect(page.locator(".sp-stat-num")).toHaveCount(12);
  for (const [width, height] of [[1440, 1024], [1920, 1080], [2560, 1440]] as const) {
    await page.setViewportSize({ width, height });
    await expect(page.locator(".sp-stats")).toBeInViewport({ ratio: 1 });
  }
  await expect(page.getByRole("button", { name: starterGroups.ai_example[0], exact: true })).toBeVisible();
  const before = [...businessRequests];
  await page.locator('button[data-locale-target="en-US"]:visible').click();
  await expect(page.locator(".sp-stat-label")).toHaveText(englishLabels);
  await expect(page.locator(".sp-stat-num")).toHaveText(statItems.map(({ value }) => String(value)));
  await expect(page.getByRole("button", { name: "Which table and metric should I use to track daily sales?" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Design a member repeat purchase rate" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Orders", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: custom.keyword, exact: true })).toBeVisible();
  expect(businessRequests).toEqual(before);
  expect(new URL(page.url()).pathname).toBe("/");

  const ask = page.waitForRequest(request => new URL(request.url()).pathname === "/api/ai/ask/stream");
  await page.getByRole("button", { name: "Which table and metric should I use to track daily sales?" }).click();
  expect((await ask).postDataJSON()).toMatchObject({ query: starterGroups.ai_example[0] });
  const develop = page.waitForRequest(request => new URL(request.url()).pathname === "/api/ai/ask/stream");
  await page.getByRole("button", { name: "Design a member repeat purchase rate" }).click();
  expect((await develop).postDataJSON()).toEqual({ query: starterGroups.indicator_development[1], intent: "indicator_development" });
  const search = page.waitForRequest(request => new URL(request.url()).pathname === "/api/search");
  await page.getByRole("button", { name: "Orders", exact: true }).click();
  expect(new URL((await search).url()).searchParams.get("q")).toBe(starterGroups.hot_keyword[0]);
});


test("saved group settings govern recommendation rows independently of capability and item state", async ({ page }) => {
  await routePortal(page);
  await page.route("**/api/ai/status", route => route.fulfill({ json: { enabled: true, indicatorDevelopment: true } }));
  let groups = [
    { itemType: "hot_keyword", sortOrder: 10, visible: true },
    { itemType: "indicator_development", sortOrder: 20, visible: true },
    { itemType: "ai_example", sortOrder: 30, visible: false },
  ];
  await page.route("**/api/search/hot-keywords*", route => {
    expect(new URL(route.request().url()).searchParams.get("includeGroups")).toBe("true");
    return route.fulfill({ json: {
      groups,
      items: [
        { id: 1, keyword: "catalog_events", category: "all", sortOrder: 10 },
        { id: 2, keyword: "每日销售情况", category: "ai_example", sortOrder: 10 },
      ],
    } });
  });
  await page.goto("/");
  await expect(page.locator(".sp-recommendation-label")).toHaveText(["热门搜索", "指标研发"]);
  await expect(page.locator(".sp-mode-toggle")).toBeVisible();
  await expect(page.locator(".sp-ask-btn")).toBeEnabled();

  await page.locator(".sp-ask-btn").click();
  await expect(page.locator("#sp-ask-empty-hint")).toBeVisible();
  await expect(page.locator("#sp-ask-empty-hint")).not.toContainText("每日销售情况");

  groups = groups.map(group => ({ ...group, visible: false }));
  await page.reload();
  await expect(page.locator(".sp-recommendations")).toBeHidden();
  await expect(page.locator(".sp-ask-btn")).toBeEnabled();
  await expect(page.locator(".workspace-development")).toBeVisible();
  await expect(page.locator(".sp-mode-toggle, .sp-shortcut[data-module=development]")).toHaveCount(0);
  await expect(page.locator(".sp-stat-num")).toHaveCount(12);
  await page.locator(".workspace-development").click();
  await expect(page.locator(".ms-guide")).toBeVisible();
  await expect(page.locator(".sp-recommendations")).toBeHidden();
  await page.reload();
  await expect(page.locator(".ms-guide")).toBeVisible();
});

test("portal shortcuts use only visible modules and follow the existing module route", async ({ page }) => {
  await routePortal(page);
  await page.setViewportSize({ width: 2560, height: 1440 });
  await page.goto("/");
  const shortcuts = page.getByRole("navigation", { name: "快速访问" });
  await expect(shortcuts).toBeInViewport({ ratio: 1 });
  await expect(shortcuts.getByRole("button")).toHaveCount(4);
  await page.setViewportSize({ width: 1440, height: 960 });
  await expect(shortcuts.getByRole("button")).toHaveCount(3);
  await expect(shortcuts.getByRole("button", { name: /血缘分析|资产治理/ })).toHaveCount(0);
  await shortcuts.getByRole("button", { name: /报表资产/ }).click();
  await expect.poll(() => new URL(page.url()).pathname).toBe("/report-assets");
  await expect(page.getByText("暂无报表资产", { exact: true })).toBeVisible();
});

test("portal statistics retry keeps the typed query, and retrying search never starts Ask", async ({ page }) => {
  await routePortal(page);
  let retryReady = false;
  let searches = 0;
  const asked: string[] = [];
  page.on("request", request => {
    if (request.url().includes("/api/ai/ask")) asked.push(request.url());
  });
  await page.route("**/api/portal/stats", route => !retryReady
    ? route.fulfill({ status: 503, json: { error: { code: "PORTAL_STATS_UNAVAILABLE", message: "统计暂时不可用" } } })
    : route.fulfill({ json: { items: statItems } }));
  await page.route("**/api/search?*", route => ++searches === 1
    ? route.fulfill({ status: 503, json: { error: { code: "INTERNAL_ERROR", message: "查询暂时不可用" } } })
    : route.fulfill({ json: { query: "发货记录", scope: "all", groups: [], total: 0, partial: false } }));
  await page.goto("/");
  const input = page.locator("#portal-search-query");
  await input.fill("发货记录");
  await expect(page.locator(".sp-stats-error button")).toBeVisible();
  retryReady = true;
  await page.locator(".sp-stats-error button").click();
  await expect(page.locator(".sp-stat-num")).toHaveCount(statItems.length);
  await expect(input).toHaveValue("发货记录");
  await input.press("Enter");
  await page.locator(".sp-result-error button").click();
  await expect(page.locator(".sp-empty")).toBeVisible();
  expect(new URL(page.url()).searchParams.get("q")).toBe("发货记录");
  expect(searches).toBe(2);
  expect(asked).toEqual([]);
});
