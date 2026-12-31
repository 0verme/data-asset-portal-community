import { expect, test, type Page, type Route } from "@playwright/test";

const reportOptions = {
  reportTypes: ["CLIMATE_SUMMARY", "RESOURCE_INVENTORY", "CLIMATE_SUMMARY"],
  periods: ["P7", "P30", "P7"],
  statCalibers: ["source_event", "observation_window"],
  dataDelays: ["T+9"],
  departments: ["North region", "Field operations"],
};

type SavedReport = Record<string, unknown>;

function reportPage(items: SavedReport[]) {
  return {
    items,
    total: items.length,
    page: 1,
    pageSize: 20,
    facets: { type: {}, status: {}, ownerDept: {} },
    stats: { reportCount: items.length },
  };
}

async function delay(milliseconds: number): Promise<void> {
  await new Promise((resolve) => setTimeout(resolve, milliseconds));
}

async function fulfillJson(route: Route, json: unknown, status = 200): Promise<void> {
  await route.fulfill({ status, contentType: "application/json", json });
}

async function installBaseRemoteApi(
  page: Page,
  optionsHandler: (route: Route) => Promise<void>,
  historyDelay: () => number = () => 0,
  savedReport: () => SavedReport | null = () => null,
  onHistoryResponse: () => void = () => undefined,
  beforeHistoryResponse: () => Promise<void> = async () => undefined,
): Promise<void> {
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (!url.pathname.startsWith("/api/")) {
      await route.continue();
      return;
    }
    const path = url.pathname.replace(/^\/api/, "");

    if (path === "/auth/me") {
      await fulfillJson(route, {
        data: {
          role: "report_editor",
          user: "e2e-editor",
          name: "E2E 报表维护者",
          permissions: ["report:write", "asset:read", "indicator:read"],
        },
      });
      return;
    }
    if (path === "/public-catalog/config") {
      await fulfillJson(route, { profile: "internal", exportEnabled: false });
      return;
    }
    if (path === "/reports/options") {
      await optionsHandler(route);
      return;
    }
    if (path === "/reports" && request.method() === "GET") {
      expect(url.searchParams.has("page")).toBe(true);
      const current = savedReport();
      await fulfillJson(route, reportPage(current ? [current] : []));
      return;
    }
    if (path === "/reports/references/values") {
      const calibers = url.searchParams.get("kind") === "statCalibers";
      if (calibers) {
        await delay(historyDelay());
        await beforeHistoryResponse();
      }
      const value = calibers && savedReport()?.["statCaliber"];
      const items = value ? [value] : [];
      await fulfillJson(route, { page: 1, pageSize: 20, items, total: items.length });
      if (calibers) onHistoryResponse();
      return;
    }
    if (path === "/reports" && request.method() === "POST") {
      const body = request.postDataJSON() as SavedReport;
      const created = {
        ...body,
        updatedBy: "e2e-editor",
        updatedAt: "2026-01-01 00:00:00",
      };
      (page as Page & { __savedReport?: SavedReport }).__savedReport = created;
      await fulfillJson(route, { message: "报表创建成功", data: created }, 201);
      return;
    }
    if (path.startsWith("/reports/") && request.method() === "GET") {
      const current = savedReport();
      if (!current) {
        await fulfillJson(route, { error: { code: "REPORT_NOT_FOUND", message: "not found" } }, 404);
      } else {
        await fulfillJson(route, { data: current });
      }
      return;
    }
    if (path === "/assets/domains") {
      await fulfillJson(route, { items: [{ name: "climate" }] });
      return;
    }
    if (["/assets/references/tables", "/indicators/references/items"].includes(path)) {
      await fulfillJson(route, { items: [], page: 1, pageSize: 20, total: 0 });
      return;
    }

    await fulfillJson(route, { items: [] });
  });
}

function getSavedReport(page: Page): SavedReport | null {
  return (page as Page & { __savedReport?: SavedReport }).__savedReport || null;
}

async function chooseOption(page: Page, label: string, value: string): Promise<void> {
  const control = page.getByRole("combobox", { name: label });
  await control.click();
  await page.getByRole("option", { name: value, exact: true }).click();
}

test("Remote zero-report first creation uses server candidates, then list and edit reload", async ({ page }) => {
  let optionsRequests = 0;
  let optionsResponses = 0;
  let historyRequests = 0;
  let historyResponses = 0;
  let firstHistoryReleased = false;
  let releaseFirstHistory: () => void = () => undefined;
  const firstHistoryGate = new Promise<void>((resolve) => {
    releaseFirstHistory = resolve;
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await installBaseRemoteApi(
    page,
    async (route) => {
      optionsRequests += 1;
      await delay(20);
      await fulfillJson(route, { options: reportOptions });
      optionsResponses += 1;
    },
    () => {
      historyRequests += 1;
      return 0;
    },
    () => getSavedReport(page),
    () => { historyResponses += 1; },
    async () => {
      if (!firstHistoryReleased) await firstHistoryGate;
    },
  );

  const optionsResponse = page.waitForResponse((response) =>
    new URL(response.url()).pathname.endsWith("/api/reports/options"),
  );
  await page.goto("/report-assets/new");
  await optionsResponse;
  await expect(page.getByRole("heading", { name: "新增报表" })).toBeVisible({ timeout: 20_000 });
  const reportType = page.getByRole("combobox", { name: "报表类型" });
  await expect(reportType).toContainText("请选择报表类型");
  await expect.poll(() => optionsResponses).toBe(1);
  await expect.poll(() => historyRequests).toBeGreaterThan(0);
  expect(historyResponses).toBe(0);
  await chooseOption(page, "报表类型", "CLIMATE_SUMMARY");
  firstHistoryReleased = true;
  releaseFirstHistory();
  await expect.poll(() => historyResponses).toBeGreaterThan(0);
  await chooseOption(page, "主题域", "climate");
  await chooseOption(page, "归属部门", "North region");
  await chooseOption(page, "统计周期", "P7");

  await page.getByLabel("报表编码").fill("RPT_CLIMATE_001");
  await page.getByLabel("报表名称").fill("Climate summary");
  await page.getByLabel("负责人").fill("E2E editor");
  await page.getByRole("combobox", { name: "统计口径" }).fill("source_event");
  await page.getByRole("button", { name: "创建报表" }).click();

  await expect(page.locator(".page-title")).toContainText("报表资产");
  await expect(page.getByText("RPT_CLIMATE_001", { exact: false })).toBeVisible();
  await expect.poll(() => historyRequests).toBeGreaterThan(0);
  expect(optionsRequests).toBeGreaterThanOrEqual(1);
  expect(getSavedReport(page)?.["type"]).toBe("CLIMATE_SUMMARY");
  expect(getSavedReport(page)?.["statPeriod"]).toBe("P7");
  expect(getSavedReport(page)?.["ownerDept"]).toBe("North region");

  await page.goto("/report-assets/RPT_CLIMATE_001/edit");
  await expect(page.getByRole("heading", { name: "编辑报表" })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("combobox", { name: "报表类型" })).toContainText("CLIMATE_SUMMARY");
  await expect(page.getByRole("combobox", { name: "归属部门" })).toContainText("North region");
  await expect(page.getByRole("combobox", { name: "统计周期" })).toContainText("P7");
  expect(optionsRequests).toBeGreaterThanOrEqual(2);
});

async function installEditableReport(page: Page) {
  const report = {
    code: "RPT_CLIMATE_001", name: "Climate summary", type: "CLIMATE_SUMMARY", domain: "climate",
    ownerName: "Editor", ownerDept: "North region", statPeriod: "P7", statCaliber: "source_event",
    status: "enabled", relatedTables: [], relatedIndicators: [],
  };
  await installBaseRemoteApi(page, (route) => fulfillJson(route, { options: reportOptions }), undefined, () => report);
  const submissions: SavedReport[] = [];
  await page.route(url => url.pathname === "/api/reports/RPT_CLIMATE_001", (route) => {
    if (route.request().method() !== "PUT") return route.fallback();
    submissions.push(route.request().postDataJSON() as SavedReport);
    return fulfillJson(route, { error: { code: "SERVICE_UNAVAILABLE" } }, 503);
  });
  return submissions;
}

test("Remote short report editor keeps the save error visible after keyboard submission", async ({ page, browserName }) => {
  await installEditableReport(page);
  await page.setViewportSize({ width: 568, height: 320 });
  await page.goto("/report-assets/RPT_CLIMATE_001/edit");
  const name = page.getByLabel("报表名称");
  await name.fill("Edited summary");
  await expect(page.locator(".report-picker-grid")).toHaveAttribute("aria-busy", "false");
  await page.locator(".report-picker-search input").last().focus();
  const tab = browserName === "webkit" && process.platform === "darwin" ? "Alt+Tab" : "Tab";
  await page.keyboard.press(tab);
  await expect(page.getByRole("combobox", { name: "每页条数" }).last()).toBeFocused();
  await page.keyboard.press(tab);
  await expect(page.locator(".fab-actions button").first()).toBeFocused();
  await page.keyboard.press(tab);
  const save = page.getByRole("button", { name: "保存修改", exact: true });
  await expect(save).toBeFocused();
  await page.keyboard.press("Enter");
  const error = page.getByRole("region", { name: "Notifications" }).getByText("服务暂时不可用，请稍后重试。");
  const surface = error.locator("xpath=ancestor::*[@data-kumo-part='surface'][1]");
  await expect(surface).toBeInViewport({ ratio: 1 });
  await expect(save).toBeInViewport({ ratio: 1 });
  await expect(name).toHaveValue("Edited summary");
});

for (const [width, height] of [[568, 320], [320, 461]] as const) {
  test(`Remote report editor keeps the save error clear of the header at ${width}×${height}`, async ({ page }) => {
    const submissions = await installEditableReport(page);
    await page.setViewportSize({ width, height });
    await page.goto("/report-assets/RPT_CLIMATE_001/edit");
    const name = page.getByLabel("报表名称");
    await name.fill("Edited summary");
    await expect(page.locator(".report-picker-grid")).toHaveAttribute("aria-busy", "false");
    const save = page.getByRole("button", { name: "保存修改", exact: true });
    await save.evaluate((button) => {
      const main = button.closest("main")!;
      main.scrollTop = main.scrollHeight;
      main.scrollTop += button.getBoundingClientRect().top - main.getBoundingClientRect().top - 4;
    });
    await expect(save).toBeInViewport({ ratio: 1 });
    const notifications = page.getByRole("region", { name: "Notifications" });
    // Capture the placement before the next frame can correct a stale offset.
    const placement = await notifications.evaluateHandle((region) => {
      const first = { gap: null as number | null };
      const observer = new MutationObserver(() => {
        const surface = region.querySelector('[data-kumo-part="surface"]');
        if (!surface) return;
        observer.disconnect();
        queueMicrotask(() => {
          const bar = document.querySelector(".form-action-bar")!;
          first.gap = surface.getBoundingClientRect().top - bar.getBoundingClientRect().bottom;
        });
      });
      observer.observe(region, { childList: true, subtree: true });
      return first;
    });
    await save.click();

    await expect(notifications.getByText("服务暂时不可用，请稍后重试。")).toBeVisible();
    const firstGap = await placement.evaluate((first) => first.gap);
    await placement.dispose();
    expect(firstGap).toBeGreaterThanOrEqual(8);
    expect(firstGap).toBeLessThanOrEqual(24);
    const surface = notifications.locator('[data-kumo-part="surface"]');
    await expect(surface.locator("..")).toHaveCSS("opacity", "1");
    // A toast can intersect the viewport but still be hidden behind the header.
    const bounds = await surface.evaluate((element) => {
      const message = element.getBoundingClientRect();
      const bar = document.querySelector(".form-action-bar")!.getBoundingClientRect();
      const roomAbove = bar.top - document.querySelector("main")!.getBoundingClientRect().top;
      return { roomAbove, height: message.height, gap: message.top - bar.bottom, bottom: message.bottom };
    });
    expect(bounds.roomAbove).toBeLessThan(bounds.height);
    expect(bounds.gap).toBeGreaterThanOrEqual(8);
    expect(bounds.gap).toBeLessThanOrEqual(24);
    expect(bounds.bottom).toBeLessThanOrEqual(height);
    await notifications.locator('[data-kumo-part="close"]').click();
    await expect(surface).toBeHidden();
    await expect(name).toHaveValue("Edited summary");
    expect(submissions).toEqual([expect.objectContaining({ name: "Edited summary" })]);
  });
}

for (const outcome of ["success", "failure"]) {
  test(`Remote short report editor keeps Save under the pointer on reference load ${outcome}`, async ({ page }) => {
    const submissions = await installEditableReport(page);
    let release!: () => void;
    const pending = new Promise<void>((resolve) => { release = resolve; });
    await page.route("**/api/indicators/references/items*", async (route) => {
      await pending;
      if (outcome === "failure") return fulfillJson(route, { error: { code: "SERVICE_UNAVAILABLE" } }, 503);
      const items = Array.from({ length: 8 }, (_, i) => ({ indicatorId: `CLIMATE_${i}`, indicatorName: `Climate ${i}` }));
      await fulfillJson(route, { page: 1, pageSize: 20, total: items.length, items });
    });

    await page.setViewportSize({ width: 568, height: 320 });
    await page.goto("/report-assets/RPT_CLIMATE_001/edit");
    await page.getByLabel("报表名称").fill("Edited summary");
    await expect(page.getByText("正在加载服务端报表候选…")).toHaveCount(0);
    await expect(page.getByText("正在加载可关联资产…").first()).toBeVisible();
    const save = page.getByRole("button", { name: "保存修改", exact: true });
    await save.evaluate((button) => button.scrollIntoView({ block: "center" }));
    await expect(save).toBeInViewport({ ratio: 1 });
    const box = await save.boundingBox();
    if (!box) throw new Error("Missing save button");
    // Locator.click() would follow a moving target. Keep the original pointer coordinates.
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    release();
    if (outcome === "failure") {
      await expect(page.getByRole("button", { name: "重试加载关联数据" })).toBeVisible();
    } else {
      await expect(page.locator(".report-picker-item")).toHaveCount(8);
    }
    const moved = await save.boundingBox();
    await page.mouse.up();
    if (!moved) throw new Error("Save disappeared during reference load");
    expect(Math.abs(moved.y - box.y)).toBeLessThan(1);
    await expect.poll(() => submissions).toEqual([
      expect.objectContaining({ name: "Edited summary", relatedTables: [], relatedIndicators: [] }),
    ]);
  });
}

test("Remote report editor explains missing options only after historical values arrive", async ({ page }) => {
  let release!: () => void;
  const pending = new Promise<void>((resolve) => { release = resolve; });
  await installBaseRemoteApi(
    page,
    (route) => fulfillJson(route, { options: { ...reportOptions, statCalibers: [], departments: [] } }),
    undefined,
    () => ({ code: "RPT_PREVIOUS", statCaliber: "legacy_caliber" }),
    undefined,
    () => pending,
  );

  await page.goto("/report-assets/new");
  await expect(page.getByText("正在加载服务端报表候选…")).toHaveCount(0);
  const missing = page.getByRole("status").filter({ hasText: "尚未配置" });
  try {
    await chooseOption(page, "报表类型", "CLIMATE_SUMMARY");
    await expect(page.getByText("正在加载可关联资产…").first()).toBeVisible();
    await expect(missing).toHaveCount(0);
  } finally {
    release();
  }
  await expect(page.locator('#report-stat-caliber-options option[value="legacy_caliber"]')).toHaveCount(1);
  await expect(missing).toHaveCount(1);
  await expect(missing).toContainText("尚未配置归属部门");
  await expect(page.getByRole("combobox", { name: "报表类型" })).toContainText("CLIMATE_SUMMARY");
});

test("Remote report history finishing first cannot overwrite authoritative candidates", async ({ page }) => {
  const completed = new Set<string>();
  let releaseOptions!: () => void;
  const optionsGate = new Promise<void>((resolve) => { releaseOptions = resolve; });
  await installBaseRemoteApi(
    page,
    async (route) => {
      await optionsGate;
      await fulfillJson(route, { options: reportOptions });
      completed.add("options");
    },
    undefined,
    () => ({ code: "RPT_PREVIOUS", statCaliber: "legacy_caliber" }),
    () => { completed.add("history"); },
  );

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/report-assets/new");
  await expect(page.getByRole("heading", { name: "新增报表" })).toBeVisible({ timeout: 20_000 });
  const historical = page.locator('#report-stat-caliber-options option[value="legacy_caliber"]');
  const configured = page.locator('#report-stat-caliber-options option[value="source_event"]');
  try {
    // Wait until the editor has actually consumed history, even on a busy runner.
    await expect(historical).toHaveCount(1);
    await expect.poll(() => [...completed]).toEqual(["history"]);
    await expect(page.getByText("正在加载服务端报表候选…")).toBeVisible();
    await expect(configured).toHaveCount(0);
    await expect(page.getByRole("option", { name: "CLIMATE_SUMMARY", exact: true })).toHaveCount(0);
  } finally {
    releaseOptions();
  }
  await expect(configured).toHaveCount(1);
  await expect(historical).toHaveCount(1);
  await page.getByRole("combobox", { name: "报表类型" }).click();
  await expect(page.getByRole("option", { name: "CLIMATE_SUMMARY", exact: true })).toBeVisible();
  await expect.poll(() => completed.size).toBe(2);
  expect([...completed]).toEqual(["history", "options"]);
});

test("Remote option failures and stalled responses show an actionable error, preserve input, and never use Mock values", async ({ page }) => {
  const failures: Array<number | "network" | "stall"> = [403, 500, 503, "network", "stall"];
  let attempt = 0;
  await page.setViewportSize({ width: 390, height: 844 });
  await installBaseRemoteApi(page, async (route) => {
    const failure = failures[attempt];
    attempt += 1;
    if (failure === "network") {
      await route.abort("failed");
      return;
    }
    if (failure === "stall") {
      // The focused runner sets VITE_API_TIMEOUT=2000 to exercise the actual timeout branch;
      // other CI runs still verify that a stalled request fails closed and can be retried.
      await delay(2_500);
      try {
        await route.abort("timedout");
      } catch {
        // The browser's request timeout may have already aborted the route.
      }
      return;
    }
    if (failure !== undefined) {
      await fulfillJson(
        route,
        { error: { code: "SYNTHETIC_ERROR", message: "internal fixture detail" } },
        failure,
      );
      return;
    }
    await fulfillJson(route, { options: reportOptions });
  });

  await page.goto("/report-assets/new");
  await expect(page.getByRole("heading", { name: "新增报表" })).toBeVisible({ timeout: 20_000 });
  const optionsError = page.getByRole("alert").filter({ hasText: "报表候选加载失败" });
  await expect(optionsError).toBeVisible();
  await expect(optionsError).toContainText("不会使用本地演示候选");
  await expect(optionsError.getByRole("button", { name: "重试加载报表候选" })).toBeVisible();
  await page.getByLabel("报表编码").fill("RPT_KEEP_INPUT");
  await page.getByLabel("报表名称").fill("Preserved input");
  const typeSelect = page.getByRole("combobox", { name: "报表类型" });
  await typeSelect.click();
  const placeholderOption = page.getByRole("option", { name: "请选择报表类型", exact: true });
  await expect(placeholderOption).toBeVisible();
  await expect(page.getByRole("option", { name: "经营分析", exact: true })).toHaveCount(0);
  await placeholderOption.click();
  await expect(placeholderOption).toBeHidden();

  for (let failureIndex = 1; failureIndex <= failures.length; failureIndex += 1) {
    const failure = failures[failureIndex];
    await page.getByRole("button", { name: "重试加载报表候选" }).click();
    const configuredTimeout = Number(process.env["VITE_API_TIMEOUT"]);
    if (failure === "stall" && configuredTimeout > 0 && configuredTimeout < 2_500) {
      await expect(optionsError).toContainText("超时");
    }
    if (failureIndex < failures.length) {
      await expect(optionsError).toBeVisible();
      await expect(page.getByLabel("报表编码")).toHaveValue("RPT_KEEP_INPUT");
      await expect(page.getByLabel("报表名称")).toHaveValue("Preserved input");
    }
  }

  await expect(optionsError).toHaveCount(0);
  await expect(page.getByRole("option", { name: "CLIMATE_SUMMARY", exact: true })).toHaveCount(0);
  await typeSelect.click();
  await expect(page.getByRole("option", { name: "CLIMATE_SUMMARY", exact: true })).toBeVisible();
  await expect(page.getByLabel("报表编码")).toHaveValue("RPT_KEEP_INPUT");
  await expect(page.getByLabel("报表名称")).toHaveValue("Preserved input");
  expect(attempt).toBe(failures.length + 1);
});

test("an empty authoritative dictionary is explained without inventing Remote candidates", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await installBaseRemoteApi(page, async (route) => {
    await fulfillJson(route, {
      options: {
        reportTypes: [],
        periods: [],
        statCalibers: [],
        dataDelays: [],
        departments: [],
      },
    });
  });

  await page.goto("/report-assets/new");
  await expect(page.getByRole("heading", { name: "新增报表" })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("status").filter({ hasText: "尚未配置报表类型" })).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "尚未配置统计周期" })).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "尚未配置归属部门" })).toBeVisible();
  await page.getByRole("combobox", { name: "报表类型" }).click();
  await expect(page.getByRole("option", { name: "经营分析", exact: true })).toHaveCount(0);
  await page.keyboard.press("Escape");
  const caliber = page.getByRole("combobox", { name: "统计口径" });
  await caliber.fill("source_event");
  await expect(caliber).toHaveValue("source_event");
});

test("report-options-authority pages references and free text without fetching a full catalog", async ({ page }) => {
  const requests: string[] = [];
  const saved = {
    code: "RPT_LINKED", name: "Linked report", type: "CLIMATE_SUMMARY", domain: "climate",
    ownerName: "Former owner", ownerDept: "North region", statPeriod: "P7", statCaliber: "Former rule",
    dataDelay: "Former delay", status: "enabled",
    relatedTables: [{ tableName: "legacy", tableCn: "Old label" }],
    relatedIndicators: [{ indicatorId: "OLD", indicatorName: "Historical" }],
  };
  const submissions: SavedReport[] = [];
  let failPeople = true;
  await installBaseRemoteApi(page, route => fulfillJson(route, { options: reportOptions }), undefined, () => saved);
  page.on("request", request => {
    const u = new URL(request.url());
    if (/^\/api\/(assets\/tables|reports|indicators)$/.test(u.pathname) && !u.searchParams.has("page")) {
      requests.push("unpaged:" + u.pathname);
    }
  });
  await page.route(url => url.pathname === "/api/reports/RPT_LINKED", async route => {
    if (route.request().method() !== "PUT") return route.fallback();
    submissions.push(route.request().postDataJSON());
    await fulfillJson(route, { data: saved });
  });
  await page.route(url => url.pathname.includes("/references/"), async route => {
    const { pathname, searchParams } = new URL(route.request().url());
    const isTable = pathname.endsWith("/tables");
    const kind = searchParams.get("kind") ?? (isTable ? "tables" : "indicators");
    const keyword = searchParams.get("keyword") || "";
    const number = Number(searchParams.get("page"));
    const pageSize = Number(searchParams.get("pageSize"));
    expect(pageSize).toBe(20);
    requests.push(`${kind}:${number}:${keyword}`);
    if (kind === "people" && failPeople) {
      failPeople = false;
      return fulfillJson(route, { error: { message: "人员暂不可用" } }, 503);
    }
    const matches = Array.from({ length: 22 }, (_, i) => {
      if (kind === "tables") return {
        assetId: i + 1, tableName: i >= 20 ? "sales" : `table_${i}`, tableCn: `Label ${i}`,
        schemaName: `area${i}`, qualifiedName: `area${i}.sales`, domain: "climate", layer: "DWD",
      };
      if (kind === "indicators") return { indicatorId: `ENTRY_${i}`, indicatorName: `Choice ${i}` };
      return `${kind}_${i}`;
    }).filter(row => JSON.stringify(row).includes(keyword));
    await fulfillJson(route, {
      page: number, pageSize, total: matches.length,
      items: matches.slice((number - 1) * pageSize, number * pageSize),
    });
  });

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/report-assets/RPT_LINKED/edit");
  await expect(page.getByLabel("报表名称")).toHaveValue(saved.name);
  // Reference requests are scheduled after the editor renders, independently of navigation.
  const initial = ["dataDelays:1:", "indicators:1:", "people:1:", "statCalibers:1:", "tables:1:"];
  await expect.poll(() => [...requests].sort()).toEqual(initial);
  await expect(page.locator(".report-ref-chip-text")).toHaveText(["legacy", "OLD"]);
  await expect(page.getByLabel("负责人")).toHaveValue(saved.ownerName);
  const peopleError = page.getByRole("alert").filter({ hasText: "人员暂不可用" });
  await peopleError.getByRole("button").click();
  await expect(page.locator('#report-person-options option[value="people_0"]')).toHaveCount(1);
  expect([...requests].sort()).toEqual([...initial, "people:1:"].sort());

  const panel = page.locator(".report-history-panel:visible");
  await page.getByRole("button", { name: "浏览负责人候选" }).click();
  await panel.getByRole("button", { name: "下一页" }).click();
  await panel.getByRole("button", { name: "people_21", exact: true }).press("Enter");
  await expect(page.getByLabel("负责人")).toHaveValue("people_21");
  await page.getByRole("checkbox", { name: "维护人不同" }).check();
  await page.getByRole("button", { name: "浏览维护人候选" }).click();
  await panel.getByRole("textbox").fill("people_20");
  await expect(page.locator('#report-person-options option[value="people_20"]')).toHaveCount(1);
  await panel.getByRole("button", { name: "people_20", exact: true }).click();
  await expect(page.getByLabel("维护人", { exact: true })).toHaveValue("people_20");
  await expect(page.getByLabel("负责人")).toHaveValue("people_21");
  await page.getByRole("button", { name: "浏览统计口径候选" }).click();
  await panel.getByRole("button", { name: "下一页" }).click();
  await panel.getByRole("button", { name: "statCalibers_21", exact: true }).click();
  await expect(page.locator('#report-stat-caliber-options option[value="source_event"]')).toHaveCount(1);
  await page.getByRole("combobox", { name: "统计口径" }).fill("手动录入口径");
  await expect(page.getByRole("combobox", { name: "统计口径" })).toHaveValue("手动录入口径");
  await expect(page.getByText("服务端尚未配置统计口径候选", { exact: false })).toHaveCount(0);

  const tables = page.locator(".report-picker").filter({ has: page.getByRole("textbox", { name: "搜索关联表" }) });
  const indicators = page.locator(".report-picker").filter({ has: page.getByRole("textbox", { name: "搜索关联指标" }) });
  await tables.getByRole("button", { name: "下一页" }).click();
  await tables.getByRole("button", { name: /area20\.sales/ }).click();
  await tables.getByRole("button", { name: /area21\.sales/ }).click();
  await indicators.getByRole("textbox").fill("ENTRY_21");
  await indicators.getByRole("button", { name: /ENTRY_21/ }).click();
  await tables.getByRole("textbox").fill("absent");
  await expect(tables.locator(".report-picker-item")).toHaveCount(0);
  await expect.poll(() => requests.includes("tables:1:absent")).toBe(true);
  await expect(tables.locator(".report-ref-chip-text")).toHaveText(["legacy", "sales", "sales"]);
  await page.getByRole("button", { name: "保存修改", exact: true }).click();
  await expect.poll(() => submissions).toHaveLength(1);
  expect(submissions[0]).toMatchObject({
    ownerName: "people_21", maintainerName: "people_20", statCaliber: "手动录入口径", dataDelay: saved.dataDelay,
    relatedTables: [saved.relatedTables[0], { assetId: 21, tableName: "sales" }, { assetId: 22, tableName: "sales" }],
    relatedIndicators: [saved.relatedIndicators[0], { indicatorId: "ENTRY_21" }],
  });
  expect(requests.filter(value => value.startsWith("unpaged:") || value.includes("手动录入口径"))).toEqual([]);
  expect(requests).toEqual(expect.arrayContaining([
    "people:2:", "people:1:people_20", "statCalibers:2:", "tables:2:", "indicators:1:ENTRY_21",
  ]));
});

test("report-options-authority keeps private drafts local and rejects stale or malformed history", async ({ page }) => {
  await installBaseRemoteApi(page, route => fulfillJson(route, { options: reportOptions }));
  let release!: () => void;
  const blocked = new Promise<void>(resolve => { release = resolve; });
  const keywords: string[] = [];
  await page.route("**/api/reports/references/values?*", async route => {
    const params = new URL(route.request().url()).searchParams;
    if (params.get("kind") !== "dataDelays") return route.fallback();
    const keyword = params.get("keyword") || "";
    keywords.push(keyword);
    if (keywords.length === 1) return fulfillJson(route, { items: ["invalid"] });
    if (keyword === "old") await blocked;
    const items = keyword ? [keyword + " value"] : ["[已隐藏]", "Initial"];
    return fulfillJson(route, { items, page: 1, pageSize: 20, total: items.length });
  });

  await page.setViewportSize({ width: 320, height: 568 });
  await page.goto("/report-assets/new");
  await page.getByText("更多设置（数据延迟、业务范围标签）").click();
  const delayInput = page.getByRole("combobox", { name: "数据延迟" });
  await delayInput.fill("私人草稿");
  const invalid = page.getByRole("alert").filter({ hasText: "关联资产分页数据格式无效" });
  await invalid.getByRole("button").click();
  await expect(page.locator('#report-data-delay-options option[value="Initial"]')).toHaveCount(1);
  await expect(page.locator('#report-data-delay-options option[value="[已隐藏]"]')).toHaveCount(0);
  await page.getByRole("button", { name: "浏览数据延迟候选" }).click();
  const panel = page.locator(".report-history-panel");
  await expect(panel.getByRole("button", { name: "[已隐藏]" })).toBeDisabled();
  expect(await panel.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  const search = panel.getByRole("textbox");
  try {
    await search.fill("old");
    await expect.poll(() => keywords).toContain("old");
    await search.fill("new");
    await expect(panel.getByRole("button", { name: "new value" })).toBeVisible();
  } finally {
    release();
  }
  await page.waitForLoadState("networkidle");
  await expect(panel.getByRole("button", { name: "old value" })).toHaveCount(0);
  await expect(page.locator('#report-data-delay-options option[value="new value"]')).toHaveCount(1);
  await search.press("Escape");
  await expect(page.getByRole("button", { name: "浏览数据延迟候选" })).toBeFocused();
  await expect(delayInput).toHaveValue("私人草稿");
  expect(keywords).toEqual(["", "", "old", "new"]);
});

test("report-options-authority keeps adjacent BIGINT references distinct through selection, navigation and save", async ({ page }) => {
  const left = "9007199254740992";
  const right = "9007199254740993";
  const fieldId = "9223372036854775807";
  const options = [
    { assetId: left, tableName: "observations", qualifiedName: "west.observations" },
    { assetId: right, tableName: "observations", qualifiedName: "east.observations" },
  ];
  const report = {
    code: "RPT_WIDE", name: "Measurements", type: "CLIMATE_SUMMARY", domain: "climate",
    ownerName: "Observer", ownerDept: "North region", statPeriod: "P7", statCaliber: "source_event",
    dataDelay: "T+9", status: "enabled", relatedTables: [
      options[1], { assetId: 55, tableName: "", availability: "unknown" },
    ], relatedIndicators: [],
  };
  // Write integer tokens directly. Converting the fixture to JS numbers would round it before delivery.
  const wire = (route: Route, payload: unknown) => route.fulfill({
    contentType: "application/json",
    body: JSON.stringify(payload).replace(/"(assetId|fieldId)":"(\d+)"/g, '"$1":$2'),
  });
  await installBaseRemoteApi(page, route => fulfillJson(route, { options: reportOptions }), undefined, () => report);
  const writes: SavedReport[] = [];
  await page.route(url => url.pathname === "/api/reports/RPT_WIDE", route => {
    if (route.request().method() === "PUT") {
      expect(new URL(route.request().url()).searchParams.get("exactCode")).toBe("true");
      writes.push(route.request().postDataJSON());
    }
    return wire(route, { data: report });
  });
  await page.route("**/api/assets/references/tables?*", route =>
    wire(route, { items: options, total: 2, page: 1, pageSize: 20 }));
  await page.route("**/api/assets/" + right, route => wire(route, { data: {
    assetId: right, name: "observations", schema: "east", cn: "Observations", layer: "DWD", fieldCount: 1,
    fields: [{ assetId: right, fieldId, name: "reading", cn: "Reading", type: "BIGINT" }],
  } }));
  await page.goto("/report-assets/RPT_WIDE");
  const link = page.getByRole("link", { name: "east.observations" });
  await expect(link).toHaveAttribute("href", "/data-warehouse/observations?assetId=" + right);
  await expect(page.locator(".report-ref-chip-text").filter({ hasText: "#55" })).toHaveCount(1);
  await page.goto((await link.getAttribute("href"))! + "&fieldId=" + fieldId);
  await expect(page.locator("#asset-field-" + fieldId)).toBeVisible();

  await page.goto("/report-assets/RPT_WIDE/edit");
  const picker = page.locator(".report-picker").filter({ has: page.getByRole("textbox", { name: "搜索关联表" }) });
  const choices = picker.locator(".report-picker-item");
  await expect(choices).toHaveCount(2);
  await expect(choices.nth(1)).toBeDisabled();
  await choices.first().click();
  await expect(choices.first()).toBeDisabled();
  await picker.locator(".report-ref-chip-remove").first().click();
  await expect(choices.nth(1)).toBeEnabled();
  await expect(choices.first()).toBeDisabled();
  await choices.nth(1).click();
  await page.getByRole("button", { name: "保存修改", exact: true }).click();
  await expect.poll(() => writes).toHaveLength(1);
  expect(writes[0]).toMatchObject({
    relatedTables: [{ assetId: 55, availability: "unknown" }, { assetId: left }, { assetId: right }],
  });
});
