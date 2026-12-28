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
          externalBlockReason: reason, indexConsistency: {
            reason, indexGeneration: "gen-3319d1c40fa3ca8c1ea84d69", sourceRevision: "a39de28c".repeat(8),
            indexedTables: 1, sourceTables: 1, indexedFields: 2, sourceFields: 2,
            modelId: "BAAI/bge-small-zh-v1.5", verifiedAt: reason ? undefined : "2026-12-01T12:00:00Z",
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
  await expect(panel.getByRole("button")).toBeDisabled();
});

test("the LLM panel saves the child switch and preserves it when Ask AI is turned off", async ({ page }) => {
  const requests = await installFixtures(page, "admin");
  await page.goto("/system-management/ai");
  const panel = page.locator(".llm-quota-panel");
  const master = panel.getByRole("checkbox", { name: "启用 AI 问答服务" });
  const child = panel.getByRole("checkbox", { name: "启用指标研发辅助" });
  const save = panel.getByRole("button");
  // The fixture initially returns a legacy response without either switch.
  await expect(child).toBeDisabled();
  await expect(child).not.toBeChecked();
  await master.check();
  await child.check();
  await save.click();
  await expect(panel).toContainText("已保存");
  const updates = () => requests.filter(({ path, method }) => path === "/system/ai-llm-daily-quota" && method === "PUT");
  expect(updates()[0]?.body).toMatchObject({ enabled: true, indicatorDevelopmentEnabled: true });
  await master.uncheck();
  await expect(child).toBeChecked();
  await expect(child).toBeDisabled();
  await expect(child).toHaveAccessibleDescription(/关闭 Ask AI 会保留此设置/);
  await save.click();
  await expect.poll(() => updates().length).toBe(2);
  expect(updates()[1]?.body).toMatchObject({ enabled: false });
  expect(updates()[1]?.body).not.toHaveProperty("indicatorDevelopmentEnabled");
  await expect(child).toBeChecked();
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
  await panel.getByRole("combobox", { name: "AI 问答检索模式" }).click();
  await expect(page.getByRole("option", { name: "混合检索（Hybrid）" })).toHaveCount(0);
  await expect(page.getByRole("option", { name: "外部 RAG Search Service" })).toBeVisible();
  await page.getByRole("option", { name: "内置本地检索（DAP 目录）" }).click();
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
  await panel.getByRole("combobox", { name: "AI 问答检索模式" }).click();
  await page.getByRole("option", { name: "内置本地检索（DAP 目录）" }).click();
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
  await expect(panel).toContainText("表 1 / 1 · 字段 2 / 2");
  await expect(panel).toContainText("BAAI/bge-small-zh-v1.5");
  await panel.evaluate((el) => el.scrollIntoView({ block: "center" }));
  await panel.screenshot({ path: testInfo.outputPath("verified-index.png") });
  await panel.getByRole("button", { name: "检查 RAG Service" }).click();
  await expect(panel).toContainText("内容过期");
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
  await page.getByRole("button", { name: "恢复全部默认" }).click();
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
