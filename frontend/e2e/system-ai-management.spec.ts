import { expect, test, type Page } from "@playwright/test";

type PermissionMode = "admin" | "readonly" | "none";
type FixtureOptions = {
  publishedIndex?: boolean;
  legacyHybrid?: boolean;
  oldServer?: boolean;
  ragReadFailure?: "diagnostics" | "config" | "malformed";
  brandingReadGate?: () => Promise<void>;
  brandingReadStatus?: (attempt: number) => number;
  brandingWriteStatus?: () => number;
  legacyBranding?: boolean;
  publicBrandingFallback?: () => boolean;
};

const quota = {
  parameterCode: "AI_LLM_DAILY_LIMIT",
  dailyLimit: 50,
  used: 4,
  remaining: 46,
  businessDate: "2026-11-18",
  timezone: "Asia/Shanghai",
};

const ragConfig = {
  retrievalMode: "local",
  enabled: false,
  serviceUrl: "",
  strategy: "auto",
  topK: 5,
  timeoutMs: 2000,
  tokenConfigured: false,
};

const brandingConfig = {
  site: {
    title: { "zh-CN": "测试站点", "en-US": "Test site" },
    display_name: { "zh-CN": "测试门户", "en-US": "Test portal" },
    announcement: { "zh-CN": "", "en-US": "" },
    logo_url: "/brand/logo.svg",
    favicon_url: "/brand/favicon.ico",
    show_footer_external_links: true,
  },
  hero: {
    title: { "zh-CN": "测试首页", "en-US": "Test home" },
    subtitle: { "zh-CN": "", "en-US": "" },
    search_placeholder: { "zh-CN": "搜索", "en-US": "Search" },
  },
  login: {
    hint: { "zh-CN": "请联系管理员。", "en-US": "Contact an administrator." },
    quick_demo_login_enabled: false,
  },
};

const defaultBrandingConfig = {
  ...brandingConfig,
  site: {
    ...brandingConfig.site,
    title: { "zh-CN": "数据资产门户", "en-US": "Data Asset Portal" },
    display_name: { "zh-CN": "数据资产门户", "en-US": "Data Asset Portal" },
  },
  hero: {
    ...brandingConfig.hero,
    title: { "zh-CN": "数据资产门户", "en-US": "Data Asset Portal" },
  },
};

async function installFixtures(page: Page, mode: PermissionMode, language = "zh-CN", options: FixtureOptions = {}) {
  const permissions = mode === "admin"
    ? ["system:param:read", "system:param:write"]
    : mode === "readonly" ? ["system:param:read"] : [];
  const requests: Array<{ method: string; path: string; body?: unknown }> = [];
  let brandingReadAttempts = 0;
  let savedBranding = brandingConfig;
  const brandingResponse = (version: string) => ({
    data: {
      config: {
        ...savedBranding,
        site: {
          ...savedBranding.site,
          show_footer_external_links: options.legacyBranding ? undefined : savedBranding.site.show_footer_external_links,
        },
      },
      version,
    },
  });
  let savedRag = options.publishedIndex ? {
    ...ragConfig, enabled: true, retrievalMode: "external", serviceUrl: "http://127.0.0.1:8081", tokenConfigured: true,
    requireIndexProof: true, legacyHybrid: !!options.legacyHybrid,
  } : {
    ...ragConfig, retrievalMode: options.oldServer ? "hybrid" : "local", legacyHybrid: !!options.legacyHybrid,
    requireIndexProof: !!options.legacyHybrid, strategy: options.legacyHybrid ? "hybrid" : "auto",
  };
  let checks = 0;
  let savedQuota = { ...quota };

  await page.addInitScript((selectedLanguage) => {
    localStorage.removeItem("dap_auth");
    localStorage.setItem("dap-language", selectedLanguage);
  }, language);

  await page.route(/^https?:\/\/[^/]+\/api(?:\/|$)/, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.replace(/^\/api/, "");
    const method = request.method();
    const body = request.postDataJSON?.();
    requests.push({ method, path, body });

    if (path === "/auth/me") {
      return route.fulfill({ json: { data: { user: "qa-admin", role: "admin", permissions } } });
    }
    if (path === "/public-catalog/config") {
      return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
    }
    if (path === "/system/public-config") {
      if (options.publicBrandingFallback?.()) {
        return route.fulfill({ json: { fallback: true, data: { site: { show_footer_external_links: true } } } });
      }
      const isEnglish = url.searchParams.get("lang") === "en-US";
      return route.fulfill({ json: { data: {
        site: {
          title: isEnglish ? "Test site" : "测试站点",
          display_name: isEnglish ? "Test portal" : "测试门户",
          announcement: "",
          logo_url: "/brand/logo.svg",
          favicon_url: "/brand/favicon.ico",
          show_footer_external_links: options.legacyBranding ? undefined : savedBranding.site.show_footer_external_links,
        },
        hero: {
          title: isEnglish ? "Test home" : "测试首页",
          subtitle: "",
          search_placeholder: isEnglish ? "Search" : "搜索",
        },
        login: { hint: isEnglish ? "Contact an administrator." : "请联系管理员。", quick_demo_login_enabled: false },
        version: "qa-v1",
      } } });
    }
    if (path === "/system/param-dicts/categories") {
      return route.fulfill({ json: { items: [{ code: "GENERAL", name: "通用参数", desc: "通用系统参数", status: "enabled", count: 0 }] } });
    }
    if (path === "/system/param-dicts/page") {
      return route.fulfill({ json: { items: [], total: 0, page: 1, pageSize: 20 } });
    }
    if (path === "/system/ai-llm-daily-quota" && method === "GET") {
      return route.fulfill({ json: { data: savedQuota } });
    }
    if (path === "/system/ai-llm-daily-quota" && method === "PUT") {
      savedQuota = { ...savedQuota, ...body };
      return route.fulfill({ json: { data: savedQuota } });
    }
    if (path === "/system/indicator-authorization" && method === "GET") {
      return route.fulfill({ json: { data: { status: "unconfigured", users: [], purposes: [], metrics: [], tables: [] } } });
    }
    if (path === "/system/rag-search-config" && method === "GET") {
      if (options.ragReadFailure === "config") return route.fulfill({ status: 503, json: {} });
      if (options.ragReadFailure === "malformed") return route.fulfill({ json: { data: {} } });
      return route.fulfill({ json: { data: savedRag } });
    }
    if (path === "/system/rag-search-config" && method === "PUT") {
      savedRag = { ...savedRag, ...body, legacyHybrid: false };
      return route.fulfill({ json: { data: savedRag } });
    }
    if (path === "/system/rag-search-config/diagnostics") {
      if (options.ragReadFailure === "diagnostics") return route.fulfill({ status: 503, json: {} });
      if (options.publishedIndex && savedRag.retrievalMode === "external") {
        const reason = checks++ === 0 ? null : "index_content_stale";
        return route.fulfill({ json: { data: {
          status: "ready", health: "ok", ready: true, tokenConfigured: true, dapMode: "external",
          eligibleBranches: reason ? [] : ["external"], externalStrategy: "auto",
          modelStatus: "configured", catalogAsk: reason ? "retrieval_unavailable" : "configured",
          externalBlockReason: reason, indexConsistency: {
            reason, indexGeneration: "gen-3319d1c40fa3ca8c1ea84d69", sourceRevision: "a39de28c".repeat(8),
            indexedTables: 1, sourceTables: 1, indexedFields: 2, sourceFields: 2,
            published: true, modelVerified: true, builtAt: "2026-11-30T03:30:00Z",
            modelId: "BAAI/bge-small-zh-v1.5", modelDimension: 512, verifiedAt: reason ? undefined : "2026-12-01T12:00:00Z",
          },
        } } });
      }
      return route.fulfill({ json: { data: {
        status: "disabled", reasonCode: "disabled", health: "unknown", ready: false, tokenConfigured: false,
        dapMode: savedRag.retrievalMode, eligibleBranches: ["local"], externalStrategy: savedRag.strategy,
        externalBlockReason: savedRag.retrievalMode === "hybrid" ? "index_source_unverified" : null,
      } } });
    }
    if (path === "/system/branding-config" && method === "GET") {
      brandingReadAttempts += 1;
      await options.brandingReadGate?.();
      const status = options.brandingReadStatus?.(brandingReadAttempts) ?? 200;
      if (status !== 200) {
        return route.fulfill({ status, contentType: "application/json", body: JSON.stringify({ message: "branding service unavailable" }) });
      }
      return route.fulfill({ json: brandingResponse("qa-v1") });
    }
    if (path === "/system/branding-config" && method === "PUT") {
      const status = options.brandingWriteStatus?.() ?? 200;
      if (status !== 200) {
        return route.fulfill({ status, json: { error: { message: "Branding storage unavailable" } } });
      }
      if (options.legacyBranding && "show_footer_external_links" in body.site) {
        return route.fulfill({ status: 422, json: { error: { message: "Unknown branding field" } } });
      }
      savedBranding = { ...savedBranding, ...body, site: { ...savedBranding.site, ...body.site } };
      return route.fulfill({ json: brandingResponse("qa-saved-v2") });
    }
    if (path === "/system/branding-config/reset" && method === "POST") {
      savedBranding = defaultBrandingConfig;
      return route.fulfill({ json: brandingResponse("qa-default-v1") });
    }
    if (path === "/system/menus") {
      return route.fulfill({ json: { items: [] } });
    }
    return route.fulfill({ json: { items: [] } });
  });

  return requests;
}

test("system parameter dictionary is clean and AI and branding have independent entries", async ({ page }) => {
  const requests = await installFixtures(page, "admin");
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/system-management/param-dicts");

  await expect(page.locator(".page-title")).toContainText("参数字典");
  await expect(page.locator(".llm-quota-panel, .rag-config-panel, .branding-config-panel")).toHaveCount(0);
  await expect(page.getByText("AI 管理", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("站点品牌配置", { exact: true }).first()).toBeVisible();
  expect(requests.some(({ path }) => path === "/system/ai-llm-daily-quota")).toBe(false);
  expect(requests.some(({ path }) => path.startsWith("/system/rag-search-config"))).toBe(false);
  expect(requests.some(({ path }) => path === "/system/branding-config")).toBe(false);

  await page.getByText("AI 管理", { exact: true }).first().click();
  await expect(page).toHaveURL(/\/system-management\/ai$/);
  await expect(page.locator(".page-title")).toContainText("AI 管理");
  const quotaPanel = page.locator(".llm-quota-panel");
  const ragPanel = page.locator(".rag-config-panel").filter({ hasText: "AI 检索与 RAG 配置" });
  await expect(quotaPanel).toContainText("今日剩余 46 次");
  await expect(quotaPanel).toContainText("已用 4 / 剩余 46 次");
  await expect(quotaPanel).toContainText("00:00");
  await expect(ragPanel).toContainText("合法范围：1–20 的整数。");
  await expect(ragPanel).toContainText("合法范围：250–10,000 的整数。");
  await expect(ragPanel).toContainText("Token 不写入参数表");
  await expect(page.locator(".rag-config-panel")).toHaveCount(2);

  await ragPanel.locator('input[type="number"]').first().fill("6");
  await ragPanel.getByRole("button", { name: "保存配置" }).click();
  await expect(ragPanel).toContainText("AI 问答检索与 RAG 配置已保存");
  const ragUpdate = requests.find(({ path, method }) => path === "/system/rag-search-config" && method === "PUT");
  expect(ragUpdate?.body).toMatchObject({ retrievalMode: "local", topK: 6 });

  const aiRequestCount = requests.filter(({ path }) => path === "/system/ai-llm-daily-quota" || path.startsWith("/system/rag-search-config")).length;
  await page.getByText("站点品牌配置", { exact: true }).first().click();
  await expect(page).toHaveURL(/\/system-management\/branding$/);
  await expect(page.locator(".page-title")).toContainText("站点品牌配置");
  await expect(page.locator(".branding-config-panel")).toBeVisible();
  await expect(page.locator(".llm-quota-panel, .rag-config-panel:not(.branding-config-panel)")).toHaveCount(0);
  expect(requests.filter(({ path }) => path === "/system/ai-llm-daily-quota" || path.startsWith("/system/rag-search-config")).length).toBe(aiRequestCount);
  expect(requests.some(({ path }) => path === "/system/branding-config")).toBe(true);
});

test("AI management shows emergency and storage states while preserving the saved switches", async ({ page }) => {
  await installFixtures(page, "admin");
  let unavailable = false;
  await page.route("**/api/system/ai-llm-daily-quota", (route) => {
    if (unavailable) {
      return route.fulfill({ status: 500, json: { error: { code: "SYSTEM_DATA_SOURCE_ERROR", message: "AI 配置存储不可用，模型调用已停用。" } } });
    }
    return route.fulfill({ json: { data: { ...quota, enabled: true, indicatorDevelopmentEnabled: true, availability: "forced_off" } } });
  });
  await page.goto("/system-management/ai");
  const panel = page.locator(".llm-quota-panel");
  const master = panel.getByRole("checkbox", { name: "启用 AI 问答服务" });
  await expect(master).toBeChecked();
  await expect(panel.getByRole("checkbox", { name: "启用指标研发辅助" })).toBeChecked();
  await expect(panel).toContainText("部署已应急停用模型调用");
  unavailable = true;
  await page.reload();
  await expect(panel.getByRole("alert")).toContainText("AI 配置存储不可用");
  await expect(master).toBeDisabled();
  await expect(panel.getByRole("button", { name: "保存 AI 配置" })).toBeDisabled();
  unavailable = false;
  await panel.getByRole("button", { name: "重新读取" }).click();
  await expect(master).toBeEnabled();
  await expect(master).toBeChecked();
});

test("the LLM panel saves the child switch and preserves it when Ask AI is turned off", async ({ page }) => {
  const requests = await installFixtures(page, "admin");
  const entry = page.locator("#workspace-rail .workspace-development");
  await page.route("**/api/ai/status", route => {
    const writes = requests.filter(({ path, method }) => path === "/system/ai-llm-daily-quota" && method === "PUT");
    const enabled = (writes.at(-1)?.body as { enabled?: boolean } | undefined)?.enabled === true;
    return route.fulfill({ json: {
      enabled, indicatorDevelopmentEnabled: enabled, indicatorDevelopmentVisible: enabled,
      indicatorDevelopmentState: enabled ? "pending" : "disabled",
      ...(enabled ? { indicatorDevelopmentScope: `signed_in:${"a".repeat(64)}` } : {}),
    } });
  });
  await page.goto("/system-management/ai");
  const panel = page.locator(".llm-quota-panel");
  const master = panel.getByRole("checkbox", { name: "启用 AI 问答服务" });
  const child = panel.getByRole("checkbox", { name: "启用指标研发辅助" });
  const save = panel.getByRole("button", { name: "保存 AI 配置" });
  // The fixture initially returns a legacy response without either switch.
  await expect(child).toBeDisabled();
  await expect(child).not.toBeChecked();
  await master.check();
  await child.check();
  await save.click();
  await expect(panel).toContainText("已保存");
  const updates = () => requests.filter(({ path, method }) => path === "/system/ai-llm-daily-quota" && method === "PUT");
  expect(updates()[0]?.body).toMatchObject({ enabled: true, indicatorDevelopmentEnabled: true });
  await expect(entry).toBeVisible();
  await master.uncheck();
  await expect(child).toBeChecked();
  await expect(child).toBeDisabled();
  await expect(child).toHaveAccessibleDescription(/关闭 Ask AI 会保留此设置/);
  await save.click();
  await expect.poll(() => updates().length).toBe(2);
  expect(updates()[1]?.body).toMatchObject({ enabled: false });
  expect(updates()[1]?.body).not.toHaveProperty("indicatorDevelopmentEnabled");
  await expect(child).toBeChecked();
  await expect(entry).toHaveCount(0);
  await master.check();
  await save.click();
  await expect(entry).toBeVisible();
});

test("admin migrates a retired Hybrid row while keeping the remote strategy and proof", async ({ page }, testInfo) => {
  const requests = await installFixtures(page, "admin", "zh-CN", { legacyHybrid: true });
  await page.setViewportSize({ width: 1440, height: 1100 });
  await page.goto("/system-management/ai");
  const panel = page.locator(".rag-config-panel").filter({ hasText: "AI 检索与 RAG 配置" });
  await expect(panel).toContainText("检测到旧 Hybrid 配置");
  await expect(panel).toContainText("原配置未启用 RAG，问答使用 Local");
  await expect(panel).toContainText("已保存的 DAP 模式 local · 可执行分支 local · 外部策略配置 hybrid");
  const screenshot = testInfo.outputPath("hybrid-settings.png");
  await panel.screenshot({ path: screenshot });
  await testInfo.attach("hybrid-settings", { path: screenshot, contentType: "image/png" });
  const modes = panel.getByRole("radiogroup", { name: "AI 问答检索模式" });
  await expect(modes.getByRole("radio", { name: "混合检索（Hybrid）" })).toHaveCount(0);
  await expect(modes.getByRole("radio", { name: "外部 RAG Search Service" })).toBeVisible();
  await modes.getByRole("radio", { name: "内置本地检索（DAP 目录）" }).click();
  await panel.getByRole("button", { name: "保存配置" }).click();
  await expect(panel).not.toContainText("检测到旧 Hybrid 配置");
  const body = requests.find(({ path, method }) => path === "/system/rag-search-config" && method === "PUT")?.body;
  expect(body).toMatchObject({ retrievalMode: "local", strategy: "hybrid", enabled: false });
  expect(body).not.toHaveProperty("requireIndexProof");
  expect(body).not.toHaveProperty("legacyHybrid");
  await page.reload();
  await expect(panel).toContainText("需要核验索引来源并锁定运行代次");
  await expect(panel).not.toContainText("检测到旧 Hybrid 配置");
});

test("enabled legacy settings require verified External and leave Local as a deliberate choice", async ({ page }) => {
  const calls = await installFixtures(page, "admin", "zh-CN", { legacyHybrid: true, publishedIndex: true });
  await page.goto("/system-management/ai");
  const panel = page.locator(".rag-config-panel").filter({ hasText: "AI 检索与 RAG 配置" });
  await expect(panel).toContainText("当前账号已通过索引核验");
  await expect(panel).toContainText("可执行分支 external");
  await panel.getByRole("button", { name: "检查 RAG Service" }).click();
  await expect(panel.getByRole("alert")).toContainText("index_content_stale");
  await expect(panel.getByRole("alert")).toContainText("请管理员检查");
  await expect(panel).not.toContainText("当前账号已通过索引核验");
  expect(calls.filter(({ method }) => method === "PUT")).toHaveLength(0);
  const modes = panel.getByRole("radiogroup", { name: "AI 问答检索模式" });
  await modes.getByRole("radio", { name: "内置本地检索（DAP 目录）" }).click();
  await panel.getByRole("button", { name: "保存配置" }).click();
  await expect(panel).not.toContainText("检测到旧 Hybrid 配置");
  const request = calls.find(({ method, path }) => method === "PUT" && path === "/system/rag-search-config");
  expect(request?.body).toMatchObject({ retrievalMode: "local", enabled: true });
  await expect(panel).toContainText("需要核验索引来源并锁定运行代次");
});

test("a new admin client keeps an older Hybrid server read-only", async ({ page }) => {
  const requests = await installFixtures(page, "admin", "en-US", { oldServer: true });
  await page.goto("/system-management/ai");
  const panel = page.locator(".rag-config-panel").filter({ hasText: "AI retrieval and RAG settings" });
  await expect(panel.getByRole("alert")).toContainText("This older server still runs Hybrid");
  await expect(panel.getByRole("button", { name: "Save settings" })).toBeDisabled();
  await expect(panel.getByRole("checkbox")).toBeDisabled();
  expect(requests.some(({ path, method }) => path === "/system/rag-search-config" && method === "PUT")).toBe(false);
});

for (const ragReadFailure of ["diagnostics", "config", "malformed"] as const) {
  test(`a failed ${ragReadFailure} read cannot overwrite an older Hybrid config`, async ({ page }) => {
    const requests = await installFixtures(page, "admin", "en-US", { oldServer: true, ragReadFailure });
    await page.goto("/system-management/ai");
    const panel = page.locator(".rag-config-panel").filter({ hasText: "AI retrieval and RAG settings" });
    await expect(panel.getByRole("alert").first()).toBeVisible();
    await expect(panel.getByRole("button", { name: "Save settings" })).toBeDisabled();
    await expect(panel.getByRole("checkbox")).toBeDisabled();
    if (ragReadFailure === "diagnostics") await expect(panel).toContainText("This older server still runs Hybrid");
    expect(requests.some(({ path, method }) => path === "/system/rag-search-config" && method === "PUT")).toBe(false);
  });
}

test("published index shows coverage and a stale recheck closes External", async ({ page }, testInfo) => {
  await installFixtures(page, "admin", "zh-CN", { publishedIndex: true });
  await page.setViewportSize({ width: 1440, height: 1600 });
  await page.goto("/system-management/ai");
  const panel = page.locator(".rag-config-panel").filter({ has: page.locator(".rag-index-status") });
  await expect(panel).toContainText("已保存的 DAP 模式 external · 可执行分支 external");
  await expect(panel).toContainText("索引一致性 · 一致");
  const summary = page.getByRole("region", { name: "当前账号的检索与问答" });
  await expect(summary).toContainText("数据表索引1");
  await expect(summary).toContainText("字段索引2");
  await expect(summary).toContainText("外部服务正常");
  await expect(summary).toContainText("检索模型匹配");
  await expect(summary).toContainText("普通表字段问答可用");
  await expect(panel).toContainText("表 1 / 1 · 字段 2 / 2");
  await expect(panel).toContainText("BAAI/bge-small-zh-v1.5");
  await expect(panel.locator(".rag-index-status")).toContainText("模型向量维度512");
  await panel.evaluate((el) => el.scrollIntoView({ block: "center" }));
  await panel.screenshot({ path: testInfo.outputPath("verified-index.png") });
  await panel.getByRole("button", { name: "检查 RAG Service" }).click();
  await expect(panel).toContainText("内容过期");
  await expect(summary).toContainText("普通表字段问答检索不可用");
  await expect(summary).not.toContainText("已发布 · 数据一致");
  await expect(panel).toContainText("已保存的 DAP 模式 external · 可执行分支 —");
  await expect(panel).toContainText("从新快照重建");
});

test("read-only users can inspect AI settings but cannot change them; English copy is available", async ({ page }) => {
  const requests = await installFixtures(page, "readonly", "en-US");
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/system-management/ai");

  await expect(page.locator(".page-title")).toHaveText("AI management");
  await expect(page.getByText("Daily AI question quota", { exact: true })).toBeVisible();
  await expect(page.getByText("AI retrieval and RAG settings", { exact: true })).toBeVisible();
  await expect(page.getByText(/Changes require system:param:write permission/)).toBeVisible();
  await expect(page.locator(".llm-quota-panel input[type=number]").first()).toBeDisabled();
  await expect(page.locator(".llm-quota-panel button")).toBeDisabled();
  await expect(page.getByRole("checkbox", { name: "Enable Indicator Development Assistant" })).toBeDisabled();
  await expect(page.locator(".rag-config-panel input").first()).toBeDisabled();
  await expect(page.locator(".rag-config-panel button").filter({ hasText: "Save settings" })).toBeDisabled();
  expect(requests.some(({ path, method }) => path === "/system/ai-llm-daily-quota" && method === "PUT")).toBe(false);
  expect(requests.some(({ path, method }) => path === "/system/rag-search-config" && method === "PUT")).toBe(false);

  await page.getByText("Site branding", { exact: true }).first().click();
  await expect(page).toHaveURL(/\/system-management\/branding$/);
  await expect(page.locator(".page-title")).toHaveText("Site branding settings");
  await expect(page.locator(".branding-config-panel")).toBeVisible();
  await expect(page.locator(".branding-actions button").first()).toBeDisabled();
  await expect(page.getByRole("switch", { name: "Show GitHub and release links" })).toBeDisabled();
});

test("footer link visibility follows saved branding and ignores failed changes", async ({ page }) => {
  let writeStatus = 503;
  let useFallback = false;
  const requests = await installFixtures(page, "admin", "en-US", {
    brandingWriteStatus: () => writeStatus,
    publicBrandingFallback: () => useFallback,
  });
  await page.goto("/system-management/branding");
  const toggle = page.getByRole("switch", { name: "Show GitHub and release links" });
  const save = page.getByRole("button", { name: "Save settings" });
  const footer = page.getByRole("contentinfo");
  await expect(toggle).toBeChecked();
  await expect(toggle).toHaveAccessibleDescription(/site-wide footer/);
  await expect(footer.getByRole("link")).toHaveCount(2);
  const version = await footer.locator(".app-footer-version").innerText();

  await toggle.click();
  await save.click();
  await expect(page.locator(".branding-config-panel").getByRole("alert")).toContainText("Branding storage unavailable");
  await expect(page.getByText(/Site branding settings were saved/)).toHaveCount(0);
  await expect(footer.getByRole("link")).toHaveCount(2);

  writeStatus = 200;
  let finishOldRead!: () => void;
  const oldReadGate = new Promise<void>((resolve) => { finishOldRead = resolve; });
  await page.route("**/api/system/public-config?*", async (route) => {
    await oldReadGate;
    await route.fulfill({ json: { data: { site: { show_footer_external_links: true } } } });
  }, { times: 1 });
  const oldRequest = page.waitForRequest("**/api/system/public-config?*");
  await page.evaluate(() => window.dispatchEvent(new Event("dap:branding-config-changed")));
  await oldRequest;
  try {
    const freshRead = page.waitForResponse("**/api/system/public-config?*");
    await save.click();
    expect((await (await freshRead).json()).data.site.show_footer_external_links).toBe(false);
    await expect(footer.getByRole("link")).toHaveCount(0);
  } finally {
    finishOldRead();
  }
  await expect(footer.locator(".app-footer-copy")).toHaveText(`Test site ${version}`);
  expect(requests.findLast(({ path, method }) => path === "/system/branding-config" && method === "PUT")?.body)
    .toMatchObject({ site: { show_footer_external_links: false } });

  await page.reload();
  await expect(toggle).toBeEnabled();
  await expect(toggle).not.toBeChecked();
  await expect(footer.getByRole("link")).toHaveCount(0);

  useFallback = true;
  await toggle.click();
  await save.click();
  await expect(footer.getByRole("link", { name: version })).toHaveAttribute("href", new RegExp(`/releases/tag/${version}$`));
  await expect(footer.getByRole("link", { name: /GitHub/ })).toHaveAttribute("href", "https://github.com/0verme/data-asset-portal-community");

  await toggle.click();
  await save.click();
  await expect(footer.getByRole("link")).toHaveCount(0);
  await page.getByRole("button", { name: "Restore all defaults" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Confirm restore" }).click();
  await expect(toggle).toBeChecked();
  await expect(footer.getByRole("link")).toHaveCount(2);
});

test("an older branding backend keeps existing settings editable and the footer switch read-only", async ({ page }) => {
  const requests = await installFixtures(page, "admin", "en-US", { legacyBranding: true });
  await page.goto("/system-management/branding");
  const toggle = page.getByRole("switch", { name: "Show GitHub and release links" });
  await expect(toggle).toBeChecked();
  await expect(toggle).toBeDisabled();
  await expect(toggle).toHaveAccessibleDescription("Update the backend to configure these links.");
  await expect(page.getByRole("contentinfo").getByRole("link")).toHaveCount(2);

  const title = page.getByRole("textbox", { name: "Browser and site title (en-US)" });
  await title.fill("Updated legacy site title");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText(/Site branding settings were saved/)).toBeVisible();
  const update = requests.find(({ path, method }) => path === "/system/branding-config" && method === "PUT");
  expect(update?.body).toMatchObject({ site: { title: { "en-US": "Updated legacy site title" } } });
  expect(update?.body).not.toHaveProperty("site.show_footer_external_links");
});

test("users without system parameter read permission cannot open AI configuration", async ({ page }) => {
  const requests = await installFixtures(page, "none");
  await page.goto("/system-management/ai");

  await expect(page.getByRole("heading", { name: "无权访问系统管理页面" })).toBeVisible();
  await expect(page.locator(".llm-quota-panel, .rag-config-panel")).toHaveCount(0);
  expect(requests.some(({ path }) => path === "/system/ai-llm-daily-quota")).toBe(false);
  expect(requests.some(({ path }) => path.startsWith("/system/rag-search-config"))).toBe(false);
});

test("branding can be edited and saved after the persisted configuration loads", async ({ page }) => {
  let finishRead!: () => void;
  const readGate = new Promise<void>((resolve) => { finishRead = resolve; });
  const requests = await installFixtures(page, "admin", "en-US", { brandingReadGate: () => readGate });
  await page.goto("/system-management/branding");

  await expect(page.getByRole("status").filter({ hasText: "Loading site branding settings" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Save settings" })).toHaveCount(0);
  finishRead();

  const title = page.getByRole("textbox", { name: "Browser and site title (zh-CN)" });
  await expect(title).toBeEnabled();
  await title.fill("Persisted QA Portal");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Site branding settings were saved" })).toBeVisible();

  const update = requests.find(({ path, method }) => path === "/system/branding-config" && method === "PUT");
  expect(update?.body).toMatchObject({ site: { title: { "zh-CN": "Persisted QA Portal" } } });
});

test("restoring all branding defaults uses the portal name in both locales", async ({ page }) => {
  const requests = await installFixtures(page, "admin");
  await page.goto("/system-management/branding");

  await expect(page.getByRole("textbox", { name: "浏览器标题与站点标题 (zh-CN)" })).toHaveValue("测试站点");
  const restore = page.getByRole("button", { name: "恢复全部默认" });
  await restore.click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toContainText("未保存的修改也会丢失");
  await dialog.getByRole("button", { name: "取消", exact: true }).click();
  expect(requests.some(({ path }) => path === "/system/branding-config/reset")).toBe(false);
  await restore.click();
  await dialog.getByRole("button", { name: "确认恢复", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "站点文案与资源已恢复默认值" })).toBeVisible();

  for (const field of ["浏览器标题与站点标题", "产品展示名称", "首页主标题"]) {
    await expect(page.getByRole("textbox", { name: `${field} (zh-CN)` })).toHaveValue("数据资产门户");
    await expect(page.getByRole("textbox", { name: `${field} (en-US)` })).toHaveValue("Data Asset Portal");
  }
  expect(requests.some(({ path, method }) => path === "/system/branding-config/reset" && method === "POST")).toBe(true);
});

test("failed branding reads expose only retry and never write local defaults", async ({ page }) => {
  const requests = await installFixtures(page, "admin", "en-US", { brandingReadStatus: () => 503 });
  await page.goto("/system-management/branding");

  await expect(page.getByRole("alert")).toContainText("Could not load site branding settings");
  const retry = page.getByRole("button", { name: "Reload settings" });
  await expect(retry).toBeEnabled();
  await retry.click();
  await expect(page.getByRole("alert")).toContainText("Could not load site branding settings");

  await expect(page.locator("input[type=file]")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Save settings" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Restore all defaults" })).toHaveCount(0);
  const brandingRequests = requests.filter(({ path }) => path === "/system/branding-config" || path.startsWith("/system/branding-config/assets/"));
  expect(brandingRequests.some(({ method }) => method === "GET")).toBe(true);
  expect(brandingRequests.every(({ method }) => method === "GET")).toBe(true);
});

test("retrying a failed branding read enables editing only after the persisted config loads", async ({ page }) => {
  const retryState = { available: false };
  const requests = await installFixtures(page, "admin", "en-US", { brandingReadStatus: () => retryState.available ? 200 : 503 });
  await page.goto("/system-management/branding");

  await expect(page.getByRole("alert")).toContainText("Could not load site branding settings");
  retryState.available = true;
  await page.getByRole("button", { name: "Reload settings" }).click();

  const title = page.getByRole("textbox", { name: "Browser and site title (zh-CN)" });
  await expect(title).toBeEnabled();
  await title.fill("Recovered QA Portal");
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Site branding settings were saved" })).toBeVisible();

  const updates = requests.filter(({ path, method }) => path === "/system/branding-config" && method === "PUT");
  expect(updates).toHaveLength(1);
  expect(updates[0]?.body).toMatchObject({ site: { title: { "zh-CN": "Recovered QA Portal" } } });
});

test("AI drafts are independent, checks use saved settings and invalid edits never reach the server", async ({ page }, testInfo) => {
  const requests = await installFixtures(page, "admin");
  await page.setViewportSize({ width: 1440, height: 1050 });
  await page.goto("/system-management/ai");
  const rag = page.locator(".rag-config-panel").filter({ hasText: "AI 检索与 RAG 配置" });
  const llm = page.locator(".llm-quota-panel");
  const local = rag.getByRole("radio", { name: /内置本地检索/ });
  const external = rag.getByRole("radio", { name: /外部 RAG/ });
  const limit = llm.getByRole("spinbutton", { name: "每日 AI 问答上限" });
  const meter = llm.getByRole("progressbar");
  await expect(local).toBeEnabled();
  await expect(meter).toHaveAttribute("value", "4");
  await expect(meter).toHaveAttribute("max", "50");
  const left = await rag.boundingBox();
  const right = await llm.boundingBox();
  expect(left!.x + left!.width).toBeLessThan(right!.x);
  await page.screenshot({ path: testInfo.outputPath("ai-settings-wide.png"), animations: "disabled" });

  await limit.fill("0");
  await llm.getByRole("button", { name: "保存 AI 配置" }).click();
  await expect(limit).toBeFocused();
  await expect(limit).toHaveAttribute("aria-invalid", "true");
  await limit.fill("75");
  await expect(meter).toHaveAttribute("max", "50");

  await local.focus();
  await local.press("ArrowRight");
  await expect(external).toBeChecked();
  await rag.getByRole("checkbox").check();
  await rag.getByRole("button", { name: "保存配置" }).click();
  const service = rag.getByRole("textbox", { name: "RAG Service URL" });
  await expect(service).toBeFocused();
  await expect(service).toHaveAttribute("aria-invalid", "true");
  await service.fill("https://example.test");
  const topK = rag.getByRole("spinbutton", { name: /topK/ });
  await topK.fill("21");
  await rag.getByRole("button", { name: "保存配置" }).click();
  await expect(topK).toBeFocused();
  const check = page.waitForRequest("**/api/system/rag-search-config/diagnostics");
  await rag.getByRole("button", { name: "检查 RAG Service" }).click();
  await check;
  await expect(rag).toContainText("已保存的 DAP 模式 local");
  await expect(external).toBeChecked();
  await expect(topK).toHaveValue("21");
  await rag.getByRole("button", { name: "撤销修改" }).click();
  await expect(local).toBeChecked();
  await expect(topK).toHaveValue("5");
  await expect(limit).toHaveValue("75");
  await llm.locator("summary").first().click();
  await expect(limit).toBeHidden();
  await llm.locator("summary").first().click();
  await expect(limit).toHaveValue("75");
  await llm.getByRole("button", { name: "撤销修改" }).click();
  await expect(limit).toHaveValue("50");
  expect(requests.filter(({ method }) => method === "PUT")).toEqual([]);
});

test("the narrow AI view stacks panels and recovers from a failed config read without dropping a quota draft", async ({ page }, testInfo) => {
  const options: FixtureOptions = { ragReadFailure: "config" };
  const requests = await installFixtures(page, "admin", "en-US", options);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/system-management/ai");
  const rag = page.locator(".rag-config-panel").filter({ hasText: "AI retrieval and RAG settings" });
  const llm = page.locator(".llm-quota-panel");
  const limit = llm.getByRole("spinbutton", { name: "Daily AI question limit" });
  const save = rag.getByRole("button", { name: "Save settings" });
  await expect(rag.getByRole("alert")).toBeVisible();
  await expect(save).toBeDisabled();
  await limit.fill("83");
  delete options.ragReadFailure;
  await rag.getByRole("button", { name: "Reload settings" }).click();
  await expect(save).toBeEnabled();
  await expect(limit).toHaveValue("83");
  const top = await rag.boundingBox();
  const bottom = await llm.boundingBox();
  expect(top!.y + top!.height).toBeLessThan(bottom!.y);
  for (const panel of [rag, llm]) {
    expect(await panel.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
  }
  await rag.evaluate((node) => node.scrollIntoView({ block: "start" }));
  await page.screenshot({ path: testInfo.outputPath("ai-settings-narrow-en.png"), animations: "disabled" });
  expect(requests.filter(({ method }) => method === "PUT")).toEqual([]);
});

test("RAG keeps a rejected draft and distinguishes a saved configuration from a failed diagnostic refresh", async ({ page }) => {
  const options: FixtureOptions = {};
  const requests = await installFixtures(page, "admin", "zh-CN", options);
  await page.goto("/system-management/ai");
  const rag = page.locator(".rag-config-panel").filter({ hasText: "AI 检索与 RAG 配置" });
  const topK = rag.getByRole("spinbutton", { name: /topK/ });
  const save = rag.getByRole("button", { name: "保存配置" });
  await expect(topK).toHaveValue("5");
  await page.route("**/api/system/rag-search-config", (route) =>
    route.fulfill({ status: 503, json: { error: { message: "RAG settings unavailable" } } }), { times: 1 });
  await topK.fill("13");
  await save.click();
  await expect(rag.getByRole("alert")).toBeVisible();
  await expect(topK).toHaveValue("13");
  await expect(rag.getByRole("button", { name: "撤销修改" })).toBeEnabled();
  options.ragReadFailure = "diagnostics";
  await save.click();
  await expect(rag).toContainText("AI 问答检索与 RAG 配置已保存");
  await expect(rag.getByRole("alert")).toContainText("RAG 服务诊断失败");
  await expect(rag.getByRole("button", { name: "撤销修改" })).toHaveCount(0);
  delete options.ragReadFailure;
  await rag.getByRole("button", { name: "检查 RAG Service" }).click();
  await expect(rag.getByRole("alert")).toHaveCount(0);
  await expect(rag).toContainText("已保存的 DAP 模式 local");
  await topK.fill("8");
  await rag.getByRole("button", { name: "撤销修改" }).click();
  await expect(topK).toHaveValue("13");
  const writes = requests.filter(({ method }) => method === "PUT");
  expect(writes).toHaveLength(1);
  expect(writes[0]?.body).toMatchObject({ topK: 13, retrievalMode: "local" });
});

test("branding preview switches languages independently and discards an unsaved draft", async ({ page }, testInfo) => {
  const requests = await installFixtures(page, "admin");
  await page.setViewportSize({ width: 1440, height: 1024 });
  await page.goto("/system-management/branding");
  const preview = page.getByRole("region", { name: "站点预览" });
  const name = page.getByRole("textbox", { name: "首页主标题 (zh-CN)" });
  await expect(name).toHaveValue("测试首页");
  await name.fill("首页预览草稿");
  await expect(preview).toContainText("首页预览草稿");
  await page.screenshot({ path: testInfo.outputPath("branding-draft.png"), animations: "disabled" });
  await preview.getByRole("button", { name: "English" }).click();
  await expect(preview).toContainText("Test home");
  await expect(page.locator("html")).toHaveAttribute("lang", "zh-CN");
  await page.getByRole("button", { name: "撤销修改" }).click();
  await expect(name).toHaveValue("测试首页");
  await page.setViewportSize({ width: 390, height: 844 });
  await preview.getByRole("button", { name: "简体中文" }).click();
  await expect(preview).toContainText("测试首页");
  expect(await preview.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  expect(requests.filter(({ method }) => method !== "GET")).toEqual([]);
});

test("model settings validate known empty values while independent quota updates omit model fields", async ({ page }) => {
  const requests = await installFixtures(page, "admin");
  await page.route("**/api/system/ai-llm-daily-quota", route => {
    if (route.request().method() !== "GET") return route.fallback();
    return route.fulfill({ json: { data: { ...quota, enabled: false, baseUrl: "", model: "", availability: "disabled" } } });
  });
  await page.goto("/system-management/ai");
  const panel = page.locator(".llm-quota-panel");
  const save = panel.getByRole("button", { name: "保存 AI 配置" });
  const puts = () => requests.filter(({ method }) => method === "PUT");
  await panel.getByRole("checkbox", { name: "启用 AI 问答服务" }).check();
  await save.click();
  const url = panel.getByRole("textbox", { name: /模型接口地址/ });
  await expect(url).toBeFocused();
  await url.fill("https://example.invalid/v1");
  await save.click();
  const model = panel.getByRole("textbox", { name: /模型名称/ });
  await expect(model).toBeFocused();
  await expect(model).toHaveAttribute("aria-invalid", "true");
  expect(puts()).toHaveLength(0);
  await panel.getByRole("button", { name: "撤销修改" }).click();
  await panel.getByRole("spinbutton", { name: /每日 AI 问答上限/ }).fill("75");
  await save.click();
  await expect.poll(() => puts().length).toBe(1);
  expect(puts()[0]?.body).toEqual({ dailyLimit: 75 });
});

test("bad diagnostic payloads do not crash RAG settings and readiness is skipped after a failed health check", async ({ page }) => {
  const requests = await installFixtures(page, "admin");
  let failed = false;
  await page.route("**/api/system/rag-search-config/diagnostics", route => route.fulfill({ json: { data: failed
    ? { status: "unavailable", health: "unavailable", reasonCode: "service_unavailable", ready: false }
    : { status: "ready", dapMode: "external", eligibleBranches: true } } }));
  await page.goto("/system-management/ai");
  const panel = page.locator(".rag-config-panel").filter({ hasText: "AI 检索与 RAG 配置" });
  await expect(panel.getByRole("alert")).toContainText("RAG 服务诊断失败");
  await panel.getByRole("spinbutton", { name: /topK/ }).fill("12");
  failed = true;
  await panel.getByRole("button", { name: "检查 RAG Service" }).click();
  await expect(panel.locator(".ai-probes span").filter({ hasText: "/healthz" })).toContainText("异常");
  await expect(panel.locator(".ai-probes span").filter({ hasText: "/readyz" })).toContainText("未探测");
  await expect(panel.getByRole("spinbutton", { name: /topK/ })).toHaveValue("12");
  expect(requests.some(({ method }) => method === "PUT")).toBe(false);
});

test("recommendations retry failed reads without showing an empty catalog or invented visibility", async ({ page }) => {
  const requests = await installFixtures(page, "admin");
  let listReads = 0;
  let groupReads = 0;
  await page.route("**/api/system/search-hot-keywords", route => {
    if (!listReads++) return route.fulfill({ status: 503, json: {} });
    return route.fulfill({ json: { items: [{
      id: 31, itemType: "ai_example", keyword: "线上销售", category: "ai_example", status: "enabled", sortOrder: 10,
    }] } });
  });
  await page.route("**/api/system/search-hot-keywords/groups", route => {
    if (!groupReads++) return route.fulfill({ status: 503, json: {} });
    return route.fulfill({ json: { groups: [
      { itemType: "ai_example", sortOrder: 10, visible: false },
      { itemType: "indicator_development", sortOrder: 20, visible: true },
      { itemType: "hot_keyword", sortOrder: 30, visible: true },
    ] } });
  });
  await page.goto("/system-management/search-recommendations");
  await page.getByRole("button", { name: "重新加载推荐项" }).click();
  await expect(page.locator("tbody")).toContainText("线上销售");
  const switches = page.locator(".recommendation-group-setting [role=switch]");
  await expect(switches).toHaveCount(0);
  await page.getByRole("button", { name: "重新加载分组" }).click();
  await expect(switches).toHaveCount(3);
  await expect(switches.first()).not.toBeChecked();
  expect(listReads).toBe(2);
  expect(groupReads).toBe(2);
  expect(requests.filter(({ method }) => method !== "GET")).toHaveLength(0);
});

test.describe("Metric authorization", () => {
  const endpoint = "**/api/system/indicator-authorization";
  const preview = {
    status: "pending", preview: "a".repeat(64), serviceUrl: "https://retrieval.example.test", catalogId: "sample",
    users: [], purposes: [],
    metrics: [{ code: "daily_count", name: "每日总量", attributes: ["code", "name", "meaning", "formula", "caliber"] }],
    tables: [{ name: "sample.events", fields: ["event_id", "event_at"] }, { name: "sample.history", fields: [] }],
  };

  test("separates publication, live service and account scope on desktop and mobile", async ({ page }, info) => {
    await installFixtures(page, "admin", "zh-CN", { publishedIndex: true });
    const metrics = Array.from({ length: 103 }, (_, i) => ({ ...preview.metrics[0], code: "metric_" + i }));
    let scope: Record<string, unknown> = {
      ...preview, status: "published", users: ["admin"], purposes: ["ask"], metrics,
      indexGeneration: "c".repeat(64), publishedAt: "2026-12-02T03:31:00+00:00", entityCount: metrics.length,
      chunkCount: 3 * metrics.length, accountListed: true, availability: { ask: true, development: false },
      purposeStatus: { ask: "configured", development: "unauthorized" },
    };
    await page.route(endpoint, route => route.fulfill({ json: { data: scope } }));
    await page.goto("/system-management/ai");
    const summary = page.getByRole("region", { name: "当前账号的检索与问答" });
    await expect(summary).toContainText("指标索引103");
    await expect(summary.getByText(/最近更新/)).toHaveCount(3);
    await expect(summary).toContainText("普通指标问答可用");
    await expect(summary).toContainText("指标研发当前账号未授权");
    await summary.screenshot({ path: info.outputPath("readiness.png"), animations: "disabled" });
    await page.setViewportSize({ width: 390, height: 844 });
    scope = { ...scope, availability: { ask: false, development: false },
      purposeStatus: { ask: "unavailable", development: "unauthorized" } };
    await page.evaluate(() => window.dispatchEvent(new Event("app:refresh-ai-availability")));
    await expect(summary).toContainText("普通指标问答暂时无法核验");
    await expect(summary).toContainText("请检查服务连接和当前代次后重试");
    expect(await summary.evaluate(node => node.scrollWidth <= node.clientWidth + 1)).toBe(true);
    await summary.screenshot({ path: info.outputPath("readiness-mobile.png"), animations: "disabled" });
    scope = { ...preview, status: "authorized", users: ["admin"], purposes: ["ask"],
      indexReason: "stale", purposeStatus: { ask: "stale", development: "unauthorized" } };
    await page.evaluate(() => window.dispatchEvent(new Event("app:refresh-ai-availability")));
    await expect(summary).toContainText("普通指标问答索引已失效");
    await expect(summary).not.toContainText("指标索引103");
    await expect(summary.getByText(/最近更新/)).toHaveCount(2);
  });

  test("reviews scope, grants, verifies publication, narrows and revokes without replay", async ({ page }, info) => {
    await installFixtures(page, "admin");
    await page.setViewportSize({ width: 1440, height: 1000 });
    const updates: unknown[] = [];
    let scope: Record<string, unknown> = preview;
    await page.route(endpoint, route => {
      if (route.request().method() === "PUT") {
        const body = route.request().postDataJSON();
        updates.push(body);
        scope = { ...preview, users: body.users, purposes: body.purposes,
          preview: String(updates.length).repeat(64), status: body.users.length ? "authorized" : "pending" };
      }
      return route.fulfill({ json: { data: scope } });
    });
    await page.goto("/system-management/ai");
    await page.evaluate(() => window.addEventListener("app:refresh-ai-availability", event => {
      if (event instanceof CustomEvent && event.detail === "authorization") {
        document.body.dataset.changes = String(Number(document.body.dataset.changes ?? 0) + 1);
      }
    }));
    const panel = page.locator(".indicator-authorization");
    const accounts = panel.getByRole("textbox", { name: "适用账号" });
    const confirm = panel.getByRole("button", { name: "确认授权" });
    const submit = page.getByRole("alertdialog").getByRole("button", { name: "确认授权" });
    const ask = panel.getByRole("checkbox", { name: "普通指标问答" });
    const development = panel.getByRole("checkbox", { name: "指标研发" });
    await expect(panel).toContainText("待授权");
    await expect(panel).toContainText(preview.serviceUrl);
    await expect(panel).toContainText("新增指标不自动纳入");
    await panel.getByText("1 个指标及允许的属性").click();
    await panel.getByText("已批准的依赖（2 张表，2 个字段）").click();
    await expect(panel.getByText("编码、名称、定义、登记公式、业务口径")).toBeVisible();
    await expect(panel.getByText("event_id、event_at")).toBeVisible();
    await expect(panel.getByText("仅表级依赖")).toBeVisible();
    await expect(panel).not.toContainText(preview.preview);
    await expect(confirm).toBeDisabled();
    await expect(ask).not.toBeChecked();
    await expect(development).not.toBeChecked();
    await accounts.fill("qa-admin\nqa-admin");
    await ask.check();
    await expect(confirm).toBeDisabled();
    await expect(panel.getByRole("alert")).toContainText("移除重复账号");
    await accounts.fill("qa-admin\nqa-reader");
    await development.check();
    await panel.screenshot({ path: info.outputPath("authorization-preview.png") });
    await confirm.click();
    const dialog = page.getByRole("alertdialog");
    await expect(dialog).toContainText("qa-admin, qa-reader");
    await expect(dialog).toContainText(preview.serviceUrl);
    await dialog.getByRole("button", { name: "取消" }).click();
    expect(updates).toEqual([]);
    await confirm.click();
    await submit.click();
    await expect(panel.getByRole("status")).toContainText("授权已保存");
    await expect(panel).toContainText("已授权，待发布");
    await expect(confirm).toBeDisabled();
    expect(updates).toEqual([{ preview: preview.preview, users: ["qa-admin", "qa-reader"], purposes: ["ask", "development"] }]);
    scope = { ...scope, status: "published", indexGeneration: "d".repeat(64),
      availability: { ask: true, development: false } };
    await panel.getByRole("button", { name: "刷新授权状态" }).click();
    await expect(panel).toContainText("已授权并发布");
    await expect(panel.locator(".ai-probes .ai-pill")).toHaveText(["可用", "不可用"]);
    await panel.screenshot({ path: info.outputPath("authorization-published.png") });
    await ask.uncheck();
    await accounts.fill("qa-admin");
    await confirm.click();
    await submit.click();
    await expect(panel).toContainText("已授权，待发布");
    expect(updates[1]).toEqual({ preview: "1".repeat(64), users: ["qa-admin"], purposes: ["development"] });
    await panel.getByRole("button", { name: "撤销授权" }).click();
    await dialog.getByRole("button", { name: "撤销授权" }).click();
    await expect(panel).toContainText("已撤销授权");
    await expect(panel).toContainText("待授权");
    await expect(accounts).toHaveValue("");
    await expect(development).not.toBeChecked();
    expect(updates[2]).toEqual({ preview: "2".repeat(64), users: [], purposes: [] });
    await expect(page.locator("body")).toHaveAttribute("data-changes", "4");
  });

  test("invalid accounts, stale previews and permission loss never grant or replay", async ({ page }) => {
    await installFixtures(page, "admin");
    let mode = 422;
    let attempts = 0;
    await page.route(endpoint, route => {
      if (route.request().method() === "PUT") {
        attempts++;
        return route.fulfill({ status: mode, json: { detail: "INTERNAL_FAILURE" } });
      }
      return mode === 403 ? route.fulfill({ status: 403, json: { detail: "INTERNAL_FAILURE" } })
        : route.fulfill({ json: { data: preview } });
    });
    await page.goto("/system-management/ai");
    const panel = page.locator(".indicator-authorization");
    const confirm = panel.getByRole("button", { name: "确认授权" });
    const submit = page.getByRole("alertdialog").getByRole("button", { name: "确认授权" });
    await panel.getByRole("textbox").fill("qa-admin");
    await panel.getByRole("checkbox", { name: "指标研发" }).check();
    await confirm.click();
    await submit.click();
    await expect(panel.getByRole("alert")).toContainText("完整读取权限");
    await expect(panel.getByRole("textbox")).toHaveValue("qa-admin");
    mode = 409;
    await confirm.click();
    await submit.click();
    await expect(panel.getByRole("alert")).toContainText("授权范围或来源已变化");
    await expect(panel.getByRole("textbox")).toHaveCount(0);
    await expect(panel).not.toContainText(preview.serviceUrl);
    mode = 403;
    await panel.getByRole("button", { name: "刷新授权状态" }).click();
    await expect(panel.getByRole("alert")).toContainText("当前账号无权");
    await expect(panel).not.toContainText("INTERNAL_FAILURE");
    await expect(confirm).toHaveCount(0);
    expect(attempts).toBe(2);
  });

  for (const mode of ["admin", "readonly"] as const) {
    test(`an unavailable source allows only explicit revocation by a writer (${mode})`, async ({ page }, info) => {
      await installFixtures(page, mode);
      const writes: unknown[] = [];
      const suspended = { status: "unavailable", preview: "e".repeat(64), users: ["qa-reader"],
        purposes: ["development"], metrics: [], tables: [] };
      await page.route(endpoint, route => {
        if (route.request().method() === "PUT") writes.push(route.request().postDataJSON());
        return route.fulfill({ json: { data: writes.length ? {
          status: "unavailable", users: [], purposes: [], metrics: [], tables: [],
        } : suspended } });
      });
      await page.goto("/system-management/ai");
      const panel = page.locator(".indicator-authorization");
      const revoke = panel.getByRole("button", { name: "撤销授权" });
      await expect(panel).toContainText("只能撤销已有授权");
      await expect(panel).toContainText("qa-reader");
      await expect(panel).toContainText("指标研发");
      await expect(panel.getByRole("textbox")).toHaveCount(0);
      await expect(panel.getByRole("checkbox")).toHaveCount(0);
      await expect(panel.getByRole("button", { name: "确认授权" })).toHaveCount(0);
      await expect(panel).not.toContainText(suspended.preview);
      if (mode === "admin") {
        await panel.screenshot({ path: info.outputPath("authorization-suspended.png") });
        await revoke.click();
        const dialog = page.getByRole("alertdialog");
        await expect(dialog).toContainText("qa-reader");
        await expect(dialog).toContainText("指标研发");
        expect(writes).toHaveLength(0);
        await dialog.getByRole("button", { name: "撤销授权" }).click();
        await expect(panel.getByRole("status")).toContainText("已撤销授权");
        await expect(panel).not.toContainText("qa-reader");
        await expect(panel).toContainText("暂不可用");
        expect(writes).toEqual([{ preview: suspended.preview, users: [], purposes: [] }]);
      } else {
        expect(writes).toHaveLength(0);
      }
      await expect(revoke).toHaveCount(0);
    });
  }

  test("changing AI settings invalidates an open decision and discards its audience", async ({ page }) => {
    await installFixtures(page, "admin");
    let approved = true;
    const methods: string[] = [];
    await page.route(endpoint, route => {
      methods.push(route.request().method());
      return route.fulfill({ json: { data: approved ? preview
        : { status: "review_required", users: [], purposes: [], metrics: [], tables: [] } } });
    });
    await page.goto("/system-management/ai");
    const panel = page.locator(".indicator-authorization");
    await panel.getByRole("textbox").fill("qa-admin");
    await panel.getByRole("checkbox", { name: "指标研发" }).check();
    await panel.getByRole("button", { name: "确认授权" }).click();
    await expect(page.getByRole("alertdialog")).toContainText("qa-admin");
    approved = false;
    await page.evaluate(() => window.dispatchEvent(new Event("app:refresh-ai-availability")));
    await expect(panel).toContainText("待登记");
    await expect(page.getByRole("alertdialog")).toHaveCount(0);
    await expect(panel.getByRole("textbox")).toHaveCount(0);
    expect(methods.every(method => method === "GET")).toBe(true);
  });

  test("read-only mobile view distinguishes unverified availability and unapproved sources", async ({ page }, info) => {
    await installFixtures(page, "readonly", "en-US");
    await page.setViewportSize({ width: 390, height: 844 });
    await page.emulateMedia({ colorScheme: "dark" });
    const requests: string[] = [];
    let approved = true;
    await page.route(endpoint, route => {
      requests.push(route.request().method());
      return route.fulfill({ json: { data: approved ? {
        ...preview, status: "published", users: ["qa-reader"], purposes: ["ask"], indexGeneration: "b".repeat(64),
      } : { status: "review_required", users: [], purposes: [], metrics: [], tables: [] } } });
    });
    await page.goto("/system-management/ai");
    const panel = page.locator(".indicator-authorization");
    await expect(panel).toContainText("Authorized and published");
    await expect(panel.locator(".ai-probes .ai-pill")).toHaveText(["Not verified", "Not authorized"]);
    await expect(panel.getByRole("textbox")).toBeDisabled();
    await expect(panel.getByRole("checkbox", { name: "Metric questions" })).toBeDisabled();
    await expect(panel.getByRole("button", { name: "Confirm authorization" })).toHaveCount(0);
    await expect(panel.getByRole("button", { name: "Revoke authorization" })).toHaveCount(0);
    expect(await panel.evaluate(node => node.scrollWidth <= node.clientWidth + 1)).toBe(true);
    await panel.evaluate(node => node.scrollIntoView({ block: "start" }));
    await page.screenshot({ path: info.outputPath("authorization-mobile.png"), animations: "disabled" });
    approved = false;
    await page.evaluate(() => window.dispatchEvent(new Event("app:refresh-ai-availability")));
    await expect(panel).toContainText("Enrollment required");
    await expect(panel).not.toContainText("qa-reader");
    await expect(panel.getByRole("textbox")).toHaveCount(0);
    expect(requests.every(method => method === "GET")).toBe(true);
  });
});

test.describe("Encrypted AI connections", () => {

  async function configure(page: Page, role: PermissionMode = "admin", language = "zh-CN") {
    await installFixtures(page, role, language);
    const calls: { action: string; fields: string[] }[] = [];
    const model = { ...quota, credentialEditable: true, apiKeyConfigured: false, enabled: false,
      baseUrl: "", model: "", availability: "disabled" };
    const rag = { ...ragConfig, credentialEditable: true };
    let fail = false;
    await page.route(/\/api\/system\/(ai-llm-daily-quota|rag-search-config)(\/test)?$/, async route => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      const target = path.includes("rag-search") ? rag : model;
      if (request.method() === "GET") return route.fulfill({ json: { data: target } });
      const body = request.postDataJSON();
      calls.push({ action: body.action || request.method(), fields: Object.keys(body).sort() });
      if (request.method() === "POST") {
        if (fail) return route.fulfill({ status: 422, json: { code: "AUTH_FAILED", error: "rejected" } });
        const data = { ok: true, latencyMs: 24, models: body.action === "models" ? ["catalog-model"] : undefined };
        return route.fulfill({ json: { data } });
      }
      const { credential, ...rest } = body;
      Object.assign(target, rest);
      if (credential !== undefined) {
        if (target === model) model.apiKeyConfigured = credential !== null;
        else rag.tokenConfigured = credential !== null;
      }
      model.availability = model.enabled ? "enabled" : "disabled";
      return route.fulfill({ json: { data: target } });
    });
    await page.goto("/system-management/ai");
    const llm = page.locator(".ai-model-panel");
    const usage = page.locator(".ai-usage-panel");
    const retrieval = page.locator(".rag-config-panel").filter({ has: page.locator(".ai-modes") });
    await expect(llm).toBeVisible();
    await expect(retrieval).toBeVisible();
    await expect(usage).toBeVisible();
    return { calls, llm, usage, retrieval, model, rag, reject: (value: boolean) => { fail = value; } };
  }

  test("saves separately, tests a draft, loads models and enables only by explicit switch", async ({ page }, info) => {
    await page.setViewportSize({ width: 1760, height: 1220 });
    const { calls, llm, model, usage, reject } = await configure(page);
    await expect(page.getByRole("button", { name: "保存并启用" })).toHaveCount(0);
    await page.screenshot({ path: info.outputPath("ai-wide.png"), animations: "disabled" });
    const toggle = llm.getByRole("checkbox", { name: "启用 AI 问答服务" });
    const fields = llm.locator(".ai-credential input");
    const url = llm.getByRole("textbox", { name: /模型接口地址/ });
    const save = llm.getByRole("button", { name: "保存配置" });
    const probe = llm.getByRole("button", { name: "测试连接" });
    await expect(toggle).toBeDisabled();
    await url.fill("https://example.invalid/v1");
    await save.click();
    await expect(llm).toContainText("模型配置已保存");
    expect(calls[0]?.fields).toEqual(["baseUrl"]);
    await fields.fill("synthetic-" + "x".repeat(15));
    await llm.getByRole("button", { name: "获取模型" }).click();
    await llm.getByLabel("选择模型").selectOption("catalog-model");
    reject(true);
    await probe.click();
    await expect(llm.getByRole("alert")).toContainText("认证失败");
    reject(false);
    await probe.click();
    await expect(llm).toContainText("24 ms");
    expect(model.enabled).toBe(false);
    expect(model.model).toBe("");
    expect(model.apiKeyConfigured).toBe(false);
    await usage.getByRole("spinbutton").fill("100");
    await usage.getByRole("button", { name: "保存额度" }).click();
    await expect(usage).toContainText("每日额度已保存");
    expect(calls.at(-1)?.fields).toEqual(["dailyLimit"]);
    expect(await page.evaluate(() => JSON.stringify([sessionStorage, localStorage]))).not.toContain("synthetic-");
    await save.click();
    await expect(llm).toContainText("已加密");
    await expect(fields).toHaveCount(0);
    expect(calls.at(-1)?.fields).toEqual(["baseUrl", "credential", "model"]);
    await expect(toggle).toBeEnabled();
    await expect(toggle).not.toBeChecked();
    const modelField = llm.getByRole("textbox", { name: /模型名称/ });
    const savedCalls = calls.length;
    await modelField.fill("catalog-model ");
    await save.click();
    await expect(modelField).toHaveValue("catalog-model");
    await expect(save).toBeDisabled();
    await expect(toggle).toBeEnabled();
    expect(calls).toHaveLength(savedCalls);
    await toggle.click();
    await expect(toggle).toBeChecked();
    expect(calls.at(-1)?.fields).toEqual(["enabled"]);
    await expect(llm.getByRole("button", { name: "移除" })).toBeDisabled();
    await url.fill("https://new.example.invalid/v1");
    await toggle.click();
    await expect(toggle).not.toBeChecked();
    expect(calls.at(-1)?.fields).toEqual(["enabled"]);
    await expect(url).toHaveValue("https://new.example.invalid/v1");
    await expect(probe).toBeDisabled();
    await expect(save).toBeDisabled();
    await llm.getByRole("button", { name: "移除" }).click();
    await save.click();
    await expect(fields).toHaveValue("");
    expect(model.apiKeyConfigured).toBe(false);
  });

  test("keeps non-sensitive drafts across reload and separates saved RAG diagnostics from tests", async ({ page }, info) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const { retrieval, llm, usage, rag, calls } = await configure(page);
    const url = retrieval.getByRole("textbox", { name: "RAG Service URL" });
    const model = llm.getByRole("textbox", { name: /模型名称/ });
    const limit = usage.getByRole("spinbutton");
    await url.fill("https://example.invalid");
    await model.fill("preview-model");
    await limit.fill("88");
    await llm.getByRole("textbox", { name: /模型接口地址/ }).fill("https://user:synthetic@example.invalid?token=dummy");
    await page.reload();
    await expect(url).toHaveValue("https://example.invalid");
    await expect(model).toHaveValue("preview-model");
    await expect(limit).toHaveValue("88");
    await expect(llm.getByRole("textbox", { name: /模型接口地址/ })).toHaveValue("");
    await page.screenshot({ path: info.outputPath("ai-mobile.png"), animations: "disabled" });
    const field = retrieval.locator(".ai-credential input");
    await field.fill("synthetic-" + "z".repeat(11));
    await retrieval.getByRole("button", { name: "测试连接" }).click();
    await expect(retrieval).toContainText("24 ms");
    expect(rag.tokenConfigured).toBe(false);
    expect(calls.at(-1)?.fields).toEqual(["credential", "serviceUrl"]);
    await retrieval.getByRole("button", { name: "保存配置" }).click();
    await expect(retrieval).toContainText("已加密");
    expect(rag.enabled).toBe(false);
    expect(calls.at(-1)?.fields).not.toContain("enabled");
    await retrieval.getByRole("button", { name: "刷新诊断" }).click();
    await retrieval.getByRole("checkbox").click();
    await expect(retrieval.getByRole("checkbox")).toBeChecked();
    expect(calls.at(-1)?.fields).toEqual(["enabled"]);
    await expect(model).toHaveValue("preview-model");
    await expect(limit).toHaveValue("88");
    for (const panel of [retrieval, llm, usage]) expect(await panel.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
  });

  test("read-only accounts cannot edit or probe either credential", async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 760 });
    await page.emulateMedia({ colorScheme: "dark" });
    const { llm, retrieval, calls } = await configure(page, "readonly", "en-US");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
    for (const panel of [llm, retrieval]) {
      await expect(panel.locator('input[type="password"]')).toHaveCount(0);
      await expect(panel.getByRole("button", { name: "Test connection" })).toHaveCount(0);
      await expect(panel.getByRole("button", { name: "Save settings" })).toBeDisabled();
    }
    expect(calls).toEqual([]);
  });
});

test("metric workspace loads before the homepage, including refresh and return to AI management", async ({ page }, info) => {
  const requests = await installFixtures(page, "admin");
  await page.route("**/api/system/ai-llm-daily-quota", route => route.fulfill({ json: {
    data: { ...quota, enabled: true, indicatorDevelopmentEnabled: true },
  } }));
  await page.route("**/api/system/menus", route => route.fulfill({ json: { items: [{
    id: "1", code: "system", name: "系统管理", path: "/system-management", icon: "settings",
    order: 1, status: "enabled", adminOnly: true, desc: "", navPlacement: "primary",
  }] } }));
  await page.route("**/api/ai/status", route => route.fulfill({ json: {
    enabled: true, indicatorDevelopmentEnabled: true, indicatorDevelopmentVisible: true,
    indicatorDevelopmentState: "pending", indicatorDevelopmentScope: `signed_in:${"a".repeat(64)}`,
  } }));
  await page.setViewportSize({ width: 1440, height: 960 });
  const entry = page.locator("#workspace-rail .workspace-development");
  await page.goto("/system-management/ai");
  await expect(page.locator(".llm-quota-panel")).toContainText("今日剩余");
  await expect(entry).toBeVisible();
  await page.screenshot({ path: info.outputPath("system-entry.png") });
  await page.reload();
  await expect(entry).toBeVisible();
  expect(requests.some(({ path }) => path === "/search/hot-keywords")).toBe(false);
  await entry.click();
  await expect(page.getByRole("heading", { name: "指标研发待配置" })).toBeVisible();
  await expect(page.locator(".sp-ask-btn")).toHaveCount(0);
  await page.screenshot({ path: info.outputPath("pending-admin.png") });
  await page.getByRole("button", { name: "前往 AI 管理" }).click();
  await expect(page).toHaveURL(/\/system-management\/ai$/);
  await expect(entry).toBeVisible();
  await page.locator("#workspace-rail").getByRole("button", { name: "首页" }).click();
  await expect(page.locator(".sp-stats")).toBeVisible();
  await page.locator("#workspace-rail").getByRole("button", { name: "系统管理" }).click();
  await expect(page).toHaveURL(/\/system-management\/param-dicts$/);
  await expect(entry).toBeVisible();
  expect(requests.some(({ path }) => path === "/ai/ask/stream")).toBe(false);
});
