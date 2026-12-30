import { readFile } from "node:fs/promises";
import { expect, test, type Download, type Locator, type Page, type Route, type TestInfo } from "@playwright/test";
import { observeLocaleSwitch } from "./fixtures/locale-switch";

const remoteFixturesEnabled = String(process.env["VITE_API_MODE"] || "")
  .trim()
  .toLowerCase() === "remote";

interface RequestLog {
  stats: URL[];
  tables: URL[];
  fields: URL[];
  exports: URL[];
}

interface MappingFixtureOptions {
  permissions?: string[];
  onStats?: (route: Route, url: URL) => Promise<void>;
  onTables?: (route: Route, url: URL) => Promise<void>;
  onFields?: (route: Route, url: URL) => Promise<void>;
  onExport?: (route: Route, url: URL) => Promise<void>;
}

const tableRow = (srcTable: string) => ({
  tablePk: `pk-${srcTable}`,
  sourceSystemId: "1",
  upstreamSystemId: "1",
  systemCode: "SYS-1",
  srcSystem: "测试源系统",
  srcTable,
  srcTableCn: `${srcTable} 中文表名`,
  targetLayer: "DWF",
  targetTable: `DWF_${srcTable}`,
  loadMode: "full",
  fieldCount: 4,
  mappedCount: 3,
  emptyCommentCount: 1,
  emptyCommentRate: 25,
  updatedAt: "2026-10-12T00:00:00Z",
});

const fieldRow = {
  tablePk: "pk-FIELD_ON_DEMAND",
  sourceSystemId: "1",
  upstreamSystemId: "1",
  srcSystem: "测试源系统",
  srcTable: "FIELD_ON_DEMAND",
  srcField: "FIELD_ID",
  srcType: "VARCHAR",
  srcComment: "字段详情按需加载",
  targetLayer: "DWF",
  targetTable: "DWF_FIELD_ON_DEMAND",
  targetField: "FIELD_ID",
  mappingRule: "直接映射",
};

const statsPayload = (fieldCount = 7, sourceTableCount = 4) => ({
  sourceSystemCount: 1,
  sourceTableCount,
  fieldCount,
  mappedFieldCount: fieldCount,
  unmappedFieldCount: 0,
  configuredTableCount: sourceTableCount,
  incompleteTableCount: 0,
  emptyCommentCount: 0,
  coverage: fieldCount ? 100 : null,
  tableConfigCoverage: sourceTableCount ? 100 : null,
});

async function installApiFixtures(
  page: Page,
  options: MappingFixtureOptions = {},
): Promise<RequestLog> {
  const requests: RequestLog = { stats: [], tables: [], fields: [], exports: [] };
  await page.addInitScript(() => {
    localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "field-mapping-e2e", name: "字段映射 E2E" }));
    localStorage.setItem("dap-theme", "light");
  });
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    if (!path.startsWith("/api/")) {
      await route.continue();
      return;
    }

    if (path === "/api/auth/me") {
      await route.fulfill({
        json: {
          role: "admin",
          user: "field-mapping-e2e",
          name: "字段映射 E2E",
          permissions: options.permissions ?? ["field_mapping:read", "system:menu:read"],
        },
      });
      return;
    }
    if (path === "/api/system/public-config") {
      await route.fulfill({ json: { data: { site: { show_footer_external_links: true } } } });
      return;
    }
    if (path === "/api/public-catalog/config") {
      await route.fulfill({ json: { profile: "internal", exportEnabled: true } });
      return;
    }
    if (path === "/api/system/menus") {
      await route.fulfill({ json: { items: [] } });
      return;
    }
    if (path === "/api/field-mappings/source-systems") {
      await route.fulfill({
        json: { items: [{ id: "1", sourceSystemId: "1", name: "测试源系统", systemCode: "SYS-1" }],
          page: 1, pageSize: Number(url.searchParams.get("pageSize")), total: 1 },
      });
      return;
    }
    if (path === "/api/field-mappings/stats") {
      requests.stats.push(url);
      if (options.onStats) {
        await options.onStats(route, url);
      } else {
        await route.fulfill({ json: statsPayload() });
      }
      return;
    }
    if (path === "/api/field-mappings/tables") {
      requests.tables.push(url);
      if (options.onTables) {
        await options.onTables(route, url);
      } else {
        await route.fulfill({
          json: {
            items: [tableRow("TABLE_READY")],
            total: 1,
            page: Number(url.searchParams.get("page") || 1),
            pageSize: Number(url.searchParams.get("pageSize") || 50),
          },
        });
      }
      return;
    }
    if (path === "/api/field-mappings/fields") {
      requests.fields.push(url);
      if (options.onFields) {
        await options.onFields(route, url);
      } else {
        await route.fulfill({
          json: {
            items: [fieldRow],
            total: 1,
            page: Number(url.searchParams.get("page") || 1),
            pageSize: Number(url.searchParams.get("pageSize") || 50),
          },
        });
      }
      return;
    }
    if (path === "/api/field-mappings/export") {
      requests.exports.push(url);
      if (options.onExport) {
        await options.onExport(route, url);
      } else {
        await route.fulfill({ contentType: "text/csv; charset=utf-8", body: "source,target\nFIELD_ID,FIELD_ID\n" });
      }
      return;
    }

    await route.fulfill({ json: [] });
  });
  return requests;
}

function statCard(page: Page, label: string) {
  return page.locator(".fm-stat-card").filter({ hasText: label }).locator(".fm-stat-value");
}

async function downloadText(download: Download, testInfo: TestInfo, fileName: string): Promise<string> {
  const path = testInfo.outputPath(fileName);
  await download.saveAs(path);
  return (await readFile(path, "utf8")).replace(/^\uFEFF/, "");
}

function parseCsv(content: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  for (let index = 0; index < content.length; index += 1) {
    const character = content[index];
    if (character === '"') {
      if (quoted && content[index + 1] === '"') {
        cell += '"';
        index += 1;
      } else {
        quoted = !quoted;
      }
    } else if (character === "," && !quoted) {
      row.push(cell);
      cell = "";
    } else if (character === "\n" && !quoted) {
      row.push(cell.replace(/\r$/, ""));
      if (row.some((value) => value !== "")) rows.push(row);
      row = [];
      cell = "";
    } else {
      cell += character;
    }
  }
  if (cell || row.length) {
    row.push(cell.replace(/\r$/, ""));
    if (row.some((value) => value !== "")) rows.push(row);
  }
  return rows;
}

async function exportAndAssertColumns(
  page: Page,
  testInfo: TestInfo,
  view: "field" | "table",
  expectedHeaders: string[],
  expectedDataRows = 1,
): Promise<string[][]> {
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出 CSV" }).click();
  const download = await downloadPromise;
  expect(await download.failure()).toBeNull();
  const rows = parseCsv(await downloadText(download, testInfo, `${view}-view.csv`));
  expect(rows).toHaveLength(expectedDataRows + 1);
  for (const row of rows) expect(row).toHaveLength(expectedHeaders.length);
  expect(rows[0]).toEqual(expectedHeaders);
  return rows;
}

async function countEffectiveHeaderColumns(table: Locator): Promise<number[]> {
  return table.locator("thead").evaluate((thead: HTMLTableSectionElement) => {
    const occupiedUntil = new Map<number, number>();
    const rowWidths: number[] = [];
    Array.from(thead.rows).forEach((row, rowIndex) => {
      let column = 0;
      Array.from(row.cells).forEach((cell) => {
        while ((occupiedUntil.get(column) ?? 0) > rowIndex) column += 1;
        const end = column + cell.colSpan;
        for (let position = column; position < end; position += 1) {
          occupiedUntil.set(position, Math.max(occupiedUntil.get(position) ?? 0, rowIndex + cell.rowSpan));
        }
        column = end;
      });
      rowWidths.push(column);
    });
    return rowWidths;
  });
}

test("source options failure stays visible and can be retried independently", async ({ page }) => {
  await installApiFixtures(page);
  let attempts = 0;
  await page.route("**/api/field-mappings/source-systems*", async (route) => {
    attempts += 1;
    await route.fulfill(attempts === 1
      ? { status: 503, json: { error: { message: "选项暂时不可用" } } }
      : { json: { items: [], page: 1, pageSize: 20, total: 0 } });
  });
  await page.goto("/field-mapping");
  await expect(page.getByText("源系统清单加载失败", { exact: true })).toBeVisible();
  await page.locator(".mapping-system-retry").click();
  await expect(page.getByText("暂无可用源系统", { exact: true })).toBeVisible();
  await expect(page.getByText("源系统清单加载失败", { exact: true })).toHaveCount(0);
  expect(attempts).toBe(2);
});

test("mapping navigation retains in-flight global readiness while the filtered cards finish first", async ({ page }) => {
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  const readiness = {
    moduleId: "mapping", status: "ready", numerator: 16, denominator: 16, percentage: 100, excludedDisabledCount: 0,
  };
  const requests = await installApiFixtures(page, {
    onStats: async (route, url) => {
      if (url.searchParams.get("includeReadiness") === "1") {
        await gate;
        await route.fulfill({ json: { data: statsPayload(16), readiness } });
      } else {
        await route.fulfill({ json: { data: statsPayload(1) } });
      }
    },
  });
  let standalone = 0;
  await page.route("**/api/portal/readiness*", async route => {
    standalone++;
    await route.fulfill({ json: { data: readiness } });
  });
  try {
    await page.goto("/field-mapping");
    await expect.poll(() => requests.stats.length).toBe(1);
    await page.getByRole("button", { name: "测试源系统 · SYS-1" }).click();
    await expect(statCard(page, "字段维度")).toHaveText("1");
  } finally {
    release();
  }
  await expect(page.locator('.module-readiness[data-module="mapping"] [role="status"]')).toContainText("16 / 16");
  await expect(statCard(page, "字段维度")).toHaveText("1");
  expect(requests.stats.map(url => url.searchParams.get("includeReadiness"))).toEqual(["1", null]);
  expect(standalone).toBe(0);
});

test("mapping navigation isolates in-flight list and readiness across a signed-out visit", async ({ page }) => {
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  let signedIn = true;
  const finished: string[] = [];
  page.on("requestfinished", request => {
    const kind = new URL(request.url()).pathname.match(/\/field-mappings\/(tables|stats)$/)?.[1];
    if (kind) finished.push(kind);
  });
  const requests = await installApiFixtures(page, {
    onStats: async route => {
      const total = signedIn ? 123 : 9;
      if (signedIn) await gate;
      const readiness = { moduleId: "mapping", status: "ready", numerator: total, denominator: total,
        percentage: 100, excludedDisabledCount: 0 };
      await route.fulfill({ json: { data: statsPayload(total), readiness } });
    },
    onTables: async route => {
      const table = signedIn ? "BEFORE_LOGOUT" : "AFTER_LOGOUT";
      if (signedIn) await gate;
      await route.fulfill({ json: { items: [tableRow(table)], page: 1, pageSize: 50, total: 1 } });
    },
  });
  try {
    await page.goto("/field-mapping");
    await expect.poll(() => [requests.stats.length, requests.tables.length]).toEqual([1, 1]);
    signedIn = false;
    await page.evaluate(() => { window.dispatchEvent(new Event("app:unauthorized")); });
    await expect.poll(() => [requests.stats.length, requests.tables.length]).toEqual([2, 2]);
    await expect(page.locator(".module-readiness[data-module=mapping]")).toContainText("9 / 9");
    await expect(page.getByText("AFTER_LOGOUT", { exact: true })).toBeAttached();
  } finally {
    release();
  }
  await expect.poll(() => [...finished].sort()).toEqual(["stats", "stats", "tables", "tables"]);
  await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
  await expect(page.locator(".module-readiness[data-module=mapping]")).toContainText("9 / 9");
  await expect(page.getByText("AFTER_LOGOUT", { exact: true })).toBeAttached();
  await expect(page.locator(".module-readiness[data-module=mapping]")).not.toContainText("123 / 123");
  await expect(page.getByText("BEFORE_LOGOUT", { exact: true })).toHaveCount(0);
});

test("mapping navigation can retry malformed ready summaries independently", async ({ page }) => {
  const partial = { moduleId: "mapping", status: "ready", numerator: 1, denominator: 2 };
  const requests = await installApiFixtures(page, {
    onStats: async route => route.fulfill({ json: { data: statsPayload(2), readiness: partial } }),
  });
  let attempts = 0;
  await page.route("**/api/portal/readiness*", async route => {
    attempts++;
    await route.fulfill({ json: { data: { ...partial, percentage: 50, excludedDisabledCount: 0 } } });
  });
  await page.goto("/field-mapping");
  const readiness = page.locator('.module-readiness[data-module="mapping"]');
  await readiness.getByRole("button").click();
  await expect(readiness.getByRole("status")).toContainText("1 / 2");
  expect(attempts).toBe(1);
  expect(requests.stats).toHaveLength(1);
});

test("mapping navigation carries explicit decimal keys through drill-down and export", async ({ page }) => {
  const key = "-０２７";
  const source = { sourceSystemId: -27, upstreamSystemId: -27, srcSystem: "Legacy", systemCode: "LG" };
  const requests = await installApiFixtures(page, {
    onTables: route => route.fulfill({ json: {
      page: 1, pageSize: 50, total: 1, items: [{ ...tableRow("SIGNED"), ...source, tablePk: 123 }],
    } }),
    onFields: route => route.fulfill({ json: {
      page: 1, pageSize: 50, total: 1, items: [{ ...fieldRow, ...source, tablePk: 123 }],
    } }),
  });
  await page.route("**/api/field-mappings/source-systems*", route => route.fulfill({ json: {
    page: 1, pageSize: 20, total: 1, items: [{ id: -27, name: "Legacy", ...source }],
  } }));
  await page.goto("/field-mapping?sourceSystemPk=" + encodeURIComponent(key));
  await page.getByRole("button", { name: "查看字段映射", exact: true }).click();
  await expect(page.getByText("FIELD_ON_DEMAND", { exact: true })).toBeVisible();
  await expect(page).toHaveURL(url => url.searchParams.get("sourceSystemPk") === key);
  await expect(page.getByRole("button", { name: "Legacy · LG" })).toHaveAttribute("aria-pressed", "true");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出 CSV" }).click();
  expect(await (await download).failure()).toBeNull();
  expect(requests.exports).toHaveLength(1);
  for (const url of [...requests.tables, ...requests.fields, ...requests.stats, ...requests.exports]) {
    expect(url.searchParams.get("sourceSystemPk")).toBe(key);
    expect(url.searchParams.has("sourceSystemId")).toBe(false);
  }
});

test("mapping navigation keeps one global snapshot and the exact source across linked routes", async ({ page }) => {
  const wide = "9007199254740993";
  const readiness = {
    moduleId: "mapping", status: "ready", numerator: 1, denominator: 16, percentage: 6.2, excludedDisabledCount: 0,
  };
  const requests = await installApiFixtures(page, {
    onFields: async (route, url) => {
      if (url.searchParams.get("srcField") === "MISSING") {
        return route.fulfill({ json: { items: [], total: 0, page: 1, pageSize: 50 } });
      }
      const id = url.searchParams.get("sourceSystemId");
      const row = { ...fieldRow, sourceSystemId: id, upstreamSystemId: id,
        srcSystem: id === "0" ? "Zero updated" : "Wide", systemCode: id === "0" ? "Z" : "W" };
      await route.fulfill({ json: { items: [row], total: 1, page: 1, pageSize: 50 } });
    },
    onTables: async route => {
      const data = { items: [{ ...tableRow("TARGET"), sourceSystemId: wide, upstreamSystemId: wide,
        srcSystem: "Wide", systemCode: "W" }],
        total: 1, page: 1, pageSize: 50 };
      await route.fulfill({ contentType: "application/json", body: JSON.stringify(data).replaceAll('"' + wide + '"', wide) });
    },
    onStats: async (route, url) => {
      const global = url.searchParams.get("includeReadiness") === "1";
      const data = global ? { ...statsPayload(16), mappedFieldCount: 1, unmappedFieldCount: 15, coverage: 6 } : statsPayload(1);
      await route.fulfill({ json: global ? { data, readiness } : { data } });
    },
  });
  let standalone = 0;
  await page.route("**/api/portal/readiness*", async route => {
    standalone++;
    await route.fulfill({ json: { data: readiness } });
  });
  const sources: URL[] = [];
  await page.route("**/api/field-mappings/source-systems*", async route => {
    sources.push(new URL(route.request().url()));
    await route.fulfill({ contentType: "application/json", body:
      '{"items":[{"id":0,"sourceSystemId":0,"name":"Zero","systemCode":"Z"},' +
      '{"id":9007199254740993,"sourceSystemId":9007199254740993,"name":"Wide","systemCode":"W"}],' +
      '"total":2,"page":1,"pageSize":20}' });
  });
  await page.goto("/field-mapping");
  const status = page.locator('.module-readiness[data-module="mapping"] [role="status"]');
  await expect(status).toContainText("1 / 16");
  await expect(status).toContainText("6.2%");
  await page.getByRole("button", { name: "查看字段映射", exact: true }).first().click();
  await expect(page.getByRole("button", { name: "Wide · W" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("FIELD_ON_DEMAND", { exact: true })).toBeVisible();
  await expect(page.locator(".fm-context-title")).toContainText("Wide · W");
  await page.getByRole("button", { name: "Zero · Z" }).click();
  await expect(page).toHaveURL(/sourceSystemId=0/);
  await expect.poll(() => requests.fields.at(-1)?.searchParams.get("sourceSystemId")).toBe("0");
  await expect(page.getByText("FIELD_ON_DEMAND", { exact: true })).toBeVisible();
  await expect(status).toContainText("1 / 16");
  await expect(page.locator(".fm-context-title")).toContainText("Zero updated · Z");
  expect(requests.stats.map(url => url.searchParams.get("includeReadiness"))).toEqual(["1", null, null]);
  expect(requests.fields.map(url => [url.searchParams.get("sourceSystemId"), url.searchParams.get("tablePk")]))
    .toEqual([[wide, "pk-TARGET"], ["0", null]]);
  expect(requests.fields[1]?.searchParams.get("srcTable")).toBe("TARGET");
  await page.getByLabel("源字段名").fill("MISSING");
  await page.getByRole("button", { name: "查询", exact: true }).click();
  await expect(page.getByRole("heading", { name: "暂无匹配记录" })).toBeVisible();
  await expect(page.locator(".fm-context-title")).toContainText("Zero updated · Z");
  await page.getByRole("button", { name: "清除源系统筛选" }).click();
  await expect(page.locator(".fm-context-title")).toHaveCount(0);
  await page.getByRole("button", { name: "Zero · Z" }).click();
  await expect(page.getByRole("heading", { name: "暂无匹配记录" })).toBeVisible();
  await expect(page.locator(".fm-context-title")).toHaveText("当前仅查看：Zero · Z");
  expect(sources.map(url => url.searchParams.get("view"))).toEqual(["options"]);
  expect(standalone).toBe(0);
});

test("mapping navigation leaves server order intact and sorts only the current page locally", async ({ page }) => {
  const requests = await installApiFixtures(page, {
    onFields: async (route, url) => {
      const page = Number(url.searchParams.get("page"));
      const items = ["Z", "a"].map((srcComment, index) => ({
        ...fieldRow, fieldPk: page * 10 + index, srcComment, srcField: "ROW_" + page + "_" + index,
        loadMode: index === 0 ? "incr" : "full",
      }));
      await route.fulfill({ json: { page, pageSize: 50, total: 52, items } });
    },
  });
  await page.goto("/field-mapping?tab=field");
  const table = page.locator("#field-mapping-results-table");
  await table.getByRole("columnheader", { name: /字段注释/ }).click();
  await expect.poll(() => requests.fields.at(-1)?.searchParams.get("sortKey")).toBe("srcComment");
  await page.getByRole("button", { name: "下一页", exact: true }).click();
  const top = table.locator("tbody tr").first();
  await expect(top).toContainText("ROW_2_0");
  const previous = requests.fields.length;
  const mode = table.getByRole("columnheader", { name: /入仓方式/ });
  await mode.click();
  await expect(top).toContainText("ROW_2_1");
  await mode.click();
  await expect(top).toContainText("ROW_2_0");
  expect(requests.fields).toHaveLength(previous);
  expect(requests.fields.at(-1)?.searchParams.get("page")).toBe("2");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出 CSV" }).click();
  expect(await (await download).failure()).toBeNull();
  expect(requests.exports).toHaveLength(1);
  const exported = requests.exports[0]?.searchParams;
  expect(exported?.get("sortKey")).toBe("srcComment");
  expect(exported?.get("sortDirection")).toBe("asc");
  expect(exported?.get("page")).toBeNull();
  expect(exported?.get("pageSize")).toBeNull();
});

test("default table results render independently of slow stats and field details are on demand", async ({ page }) => {
  let markStatsStarted!: () => void;
  let releaseStats!: () => void;
  const statsStarted = new Promise<void>((resolve) => { markStatsStarted = resolve; });
  const statsGate = new Promise<void>((resolve) => { releaseStats = resolve; });
  const requests = await installApiFixtures(page, {
    onStats: async (route) => {
      markStatsStarted();
      await statsGate;
      await route.fulfill({ json: statsPayload(7, 4) });
    },
    onTables: async (route, url) => {
      await route.fulfill({
        json: {
          items: [tableRow("TABLE_READY")],
          total: 120,
          page: Number(url.searchParams.get("page") || 1),
          pageSize: Number(url.searchParams.get("pageSize") || 50),
        },
      });
    },
  });

  await page.goto("/field-mapping");
  await statsStarted;
  await expect(page.locator("#field-mapping-results-table tbody tr")).toHaveCount(1);
  await expect(page.getByText("TABLE_READY", { exact: true })).toBeVisible();
  await expect(statCard(page, "字段维度")).toHaveText("…");
  expect(requests.tables.length).toBeGreaterThan(0);
  expect(requests.fields).toHaveLength(0);

  await page.getByRole("button", { name: "下一页" }).click();
  await expect.poll(() => requests.tables.at(-1)?.searchParams.get("page")).toBe("2");
  await expect.poll(() => requests.tables.at(-1)?.searchParams.get("pageSize")).toBe("50");
  await page.getByRole("combobox", { name: "每页条数" }).click();
  await page.getByRole("option", { name: "100", exact: true }).click();
  await expect.poll(() => requests.tables.at(-1)?.searchParams.get("page")).toBe("1");
  await expect.poll(() => requests.tables.at(-1)?.searchParams.get("pageSize")).toBe("100");
  expect(requests.stats).toHaveLength(1);

  releaseStats();
  await expect(statCard(page, "字段维度")).toHaveText("7");
  await page.getByRole("button", { name: /字段维度/ }).click();
  await expect(page).toHaveURL(/tab=field/);
  await expect(page.getByRole("cell", { name: "FIELD_ID", exact: true }).first()).toBeVisible();
  await expect.poll(() => requests.fields.length).toBe(1);
  expect(requests.fields[0]?.searchParams.get("pageSize")).toBe("100");
  expect(requests.stats).toHaveLength(1);

  await page.locator("#field-mapping-results-table").getByRole("columnheader", { name: /源字段/ }).click();
  await expect.poll(() => requests.fields.length).toBe(2);
  expect(requests.fields.at(-1)?.searchParams.get("sortKey")).toBe("srcField");
  expect(requests.fields.at(-1)?.searchParams.get("sortDirection")).toBe("asc");
  await page.evaluate(() => {
    document.addEventListener("click", (event) => {
      const anchor = (event.target as Element | null)?.closest<HTMLAnchorElement>("a[download]");
      if (anchor) document.documentElement.dataset.csvDownloadName = anchor.download;
    }, true);
  });
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出 CSV" }).click();
  const download = await downloadPromise;
  expect(await download.failure()).toBeNull();
  await expect(page.locator("html")).toHaveAttribute("data-csv-download-name", "字段映射_字段视图.csv");
  expect(requests.exports).toHaveLength(1);
  expect(requests.exports[0]?.searchParams.get("view")).toBe("field");
  expect(requests.exports[0]?.searchParams.get("page")).toBeNull();
  expect(requests.exports[0]?.searchParams.get("pageSize")).toBeNull();
  expect(requests.exports[0]?.searchParams.get("sortKey")).toBe("srcField");
  expect(requests.exports[0]?.searchParams.get("sortDirection")).toBe("asc");
  expect(requests.stats).toHaveLength(1);

  await page.getByRole("button", { name: /表维度/ }).click();
  await expect.poll(() => new URL(page.url()).searchParams.get("tab")).toBeNull();
  await expect(page.getByText("TABLE_READY", { exact: true })).toBeVisible();
  expect(requests.fields).toHaveLength(2);
});

test("field-mapping pagination adopts the server-clamped page size", async ({ page }) => {
  const requests = await installApiFixtures(page, {
    onTables: async (route, url) => {
      const requestedPage = Math.max(1, Number(url.searchParams.get("page") || 1));
      const pageSize = Math.min(100, Number(url.searchParams.get("pageSize") || 50));
      const total = 250;
      const start = (requestedPage - 1) * pageSize;
      const count = Math.max(0, Math.min(pageSize, total - start));
      await route.fulfill({
        json: {
          items: Array.from({ length: count }, (_, offset) => tableRow(`SERVER_CAP_${start + offset + 1}`)),
          total,
          page: requestedPage,
          pageSize,
        },
      });
    },
  });

  await page.goto("/field-mapping");
  await expect(page.getByRole("cell", { name: "SERVER_CAP_1", exact: true })).toBeVisible();
  const pager = page.getByRole("navigation", { name: "字段映射分页" });
  const pageSize = pager.getByRole("combobox", { name: "每页条数" });
  await expect(pageSize).toContainText("50");
  await pageSize.click();
  await page.getByRole("option", { name: "150", exact: true }).click();
  await expect.poll(() => requests.tables.at(-1)?.searchParams.get("pageSize")).toBe("100");
  await expect(pageSize).toContainText("100");
  await expect(pager).toContainText("1 / 3");
  await pager.getByRole("button", { name: "下一页" }).click();
  await expect.poll(() => requests.tables.at(-1)?.searchParams.get("page")).toBe("2");
  await expect(page.getByRole("cell", { name: "SERVER_CAP_101", exact: true })).toBeVisible();
});

test("complete field-mapping export ignores the current page and preserves filter and sort", async ({ page }, testInfo) => {
  const requests = await installApiFixtures(page, {
    onFields: async (route, url) => {
      await route.fulfill({
        json: {
          items: [fieldRow],
          total: 120,
          page: Number(url.searchParams.get("page") || 1),
          pageSize: Number(url.searchParams.get("pageSize") || 50),
        },
      });
    },
    onExport: async (route) => {
      const rows = Array.from({ length: 120 }, (_, index) => `SYS-1,FILTERED_TABLE,FIELD_${index + 1}`);
      const lineEnding = String.fromCharCode(13, 10);
      await route.fulfill({
        contentType: "text/csv; charset=utf-8",
        body: `${String.fromCharCode(0xfeff)}源系统,源系统表,源字段${lineEnding}${rows.join(lineEnding)}${lineEnding}`,
      });
    },
  });

  await page.goto("/field-mapping");
  await expect(page.getByText("TABLE_READY", { exact: true })).toBeVisible();
  await page.getByRole("textbox", { name: "源系统表名" }).fill("FILTERED_TABLE");
  await page.getByRole("button", { name: "查询", exact: true }).click();
  await expect.poll(() => requests.tables.at(-1)?.searchParams.get("srcTable")).toBe("FILTERED_TABLE");

  await page.getByRole("button", { name: /字段维度/ }).click();
  await expect.poll(() => requests.fields.at(-1)?.searchParams.get("srcTable")).toBe("FILTERED_TABLE");
  await expect(page.getByText("FIELD_ON_DEMAND", { exact: true })).toBeVisible();
  await page.locator("#field-mapping-results-table").getByRole("columnheader", { name: /源字段/ }).click();
  await expect.poll(() => requests.fields.at(-1)?.searchParams.get("sortKey")).toBe("srcField");
  await page.getByRole("button", { name: "下一页" }).click();
  await expect.poll(() => requests.fields.at(-1)?.searchParams.get("page")).toBe("2");

  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出 CSV" }).click();
  const download = await downloadPromise;
  expect(await download.failure()).toBeNull();
  const csvRows = parseCsv(await downloadText(download, testInfo, "complete-field-export.csv"));
  expect(csvRows).toHaveLength(121);

  expect(requests.exports).toHaveLength(1);
  const exportParams = requests.exports[0]?.searchParams;
  expect(exportParams?.get("view")).toBe("field");
  expect(exportParams?.get("srcTable")).toBe("FILTERED_TABLE");
  expect(exportParams?.get("sortKey")).toBe("srcField");
  expect(exportParams?.get("sortDirection")).toBe("asc");
  expect(exportParams?.get("page")).toBeNull();
  expect(exportParams?.get("pageSize")).toBeNull();
});

test("complete field-mapping export preserves table sort across the current page boundary", async ({ page }, testInfo) => {
  const requests = await installApiFixtures(page, {
    onTables: async (route, url) => {
      await route.fulfill({
        json: {
          items: [tableRow("FILTERED_TABLE")],
          total: 120,
          page: Number(url.searchParams.get("page") || 1),
          pageSize: Number(url.searchParams.get("pageSize") || 50),
        },
      });
    },
    onExport: async (route) => {
      const rows = Array.from({ length: 120 }, (_, index) => `SYS-1,FILTERED_TABLE_${index + 1}`);
      const lineEnding = String.fromCharCode(13, 10);
      await route.fulfill({
        contentType: "text/csv; charset=utf-8",
        body: `${String.fromCharCode(0xfeff)}源系统,源系统表${lineEnding}${rows.join(lineEnding)}${lineEnding}`,
      });
    },
  });

  await page.goto("/field-mapping");
  await expect(page.getByText("FILTERED_TABLE", { exact: true })).toBeVisible();
  await page.getByRole("textbox", { name: "源系统表名" }).fill("FILTERED_TABLE");
  await page.getByRole("button", { name: "查询", exact: true }).click();
  await expect.poll(() => requests.tables.at(-1)?.searchParams.get("srcTable")).toBe("FILTERED_TABLE");
  await page.locator("#field-mapping-results-table").getByRole("columnheader", { name: /源系统表/ }).click();
  await page.getByRole("button", { name: "下一页" }).click();
  await expect.poll(() => requests.tables.at(-1)?.searchParams.get("page")).toBe("2");

  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出 CSV" }).click();
  const download = await downloadPromise;
  expect(await download.failure()).toBeNull();
  const csvRows = parseCsv(await downloadText(download, testInfo, "complete-table-export.csv"));
  expect(csvRows).toHaveLength(121);

  const exportParams = requests.exports[0]?.searchParams;
  expect(requests.exports).toHaveLength(1);
  expect(exportParams?.get("view")).toBe("table");
  expect(exportParams?.get("srcTable")).toBe("FILTERED_TABLE");
  expect(exportParams?.get("sortKey")).toBe("srcTable");
  expect(exportParams?.get("sortDirection")).toBe("asc");
  expect(exportParams?.get("page")).toBeNull();
  expect(exportParams?.get("pageSize")).toBeNull();
});

test("stats failure and retry do not clear or refetch the active table list", async ({ page }) => {
  let statsAttempts = 0;
  const requests = await installApiFixtures(page, {
    onStats: async (route) => {
      statsAttempts += 1;
      if (statsAttempts === 1) {
        await route.fulfill({ status: 503, json: { detail: "stats temporarily unavailable" } });
        return;
      }
      await route.fulfill({ json: statsPayload(0, 0) });
    },
  });

  await page.goto("/field-mapping");
  await expect(page.getByText("TABLE_READY", { exact: true })).toBeVisible();
  await expect(page.getByRole("alert").filter({ hasText: "统计加载失败" })).toBeVisible();
  await expect(statCard(page, "有效映射字段")).toHaveText("—");
  await expect(statCard(page, "入仓配置完整")).toHaveText("—");
  await expect(page.getByText("TABLE_READY", { exact: true })).toBeVisible();
  expect(requests.tables).toHaveLength(1);

  await page.getByRole("button", { name: "重试统计" }).click();
  await expect(statCard(page, "字段维度")).toHaveText("0");
  await expect(statCard(page, "入仓配置完整")).toHaveText("—");
  await page.locator(".fm-definitions summary").click();
  await expect(page.locator(".fm-definitions dl > div").filter({ hasText: "有效映射字段" })).toContainText("没有已登记字段，无法计算覆盖率");
  await expect(page.locator(".fm-definitions dl > div").filter({ hasText: "入仓配置完整" })).toContainText("没有可统计的表映射");
  await expect(page.getByRole("alert").filter({ hasText: "统计加载失败" })).toHaveCount(0);
  await expect(page.getByText("TABLE_READY", { exact: true })).toBeVisible();
  expect(requests.tables).toHaveLength(1);
});

test("latest filter response wins for both list and stats", async ({ page }) => {
  let releaseOldStats!: () => void;
  let releaseOldTables!: () => void;
  let markOldStatsStarted!: () => void;
  let markOldTablesStarted!: () => void;
  let markNewStatsStarted!: () => void;
  let markNewTablesStarted!: () => void;
  const oldStatsStarted = new Promise<void>((resolve) => { markOldStatsStarted = resolve; });
  const oldTablesStarted = new Promise<void>((resolve) => { markOldTablesStarted = resolve; });
  const newStatsStarted = new Promise<void>((resolve) => { markNewStatsStarted = resolve; });
  const newTablesStarted = new Promise<void>((resolve) => { markNewTablesStarted = resolve; });
  const oldStatsGate = new Promise<void>((resolve) => { releaseOldStats = resolve; });
  const oldTablesGate = new Promise<void>((resolve) => { releaseOldTables = resolve; });
  let oldStatsFinished!: () => void;
  let oldTablesFinished!: () => void;
  const oldStatsDone = new Promise<void>((resolve) => { oldStatsFinished = resolve; });
  const oldTablesDone = new Promise<void>((resolve) => { oldTablesFinished = resolve; });

  await installApiFixtures(page, {
    onStats: async (route, url) => {
      const filter = url.searchParams.get("srcTable") || "";
      if (filter === "OLD") {
        markOldStatsStarted();
        await oldStatsGate;
        await route.fulfill({ json: statsPayload(1, 1) });
        oldStatsFinished();
        return;
      }
      if (filter === "NEW") {
        markNewStatsStarted();
        await route.fulfill({ json: statsPayload(3, 2) });
        return;
      }
      await route.fulfill({ json: statsPayload(5, 3) });
    },
    onTables: async (route, url) => {
      const filter = url.searchParams.get("srcTable") || "";
      if (filter === "OLD") {
        markOldTablesStarted();
        await oldTablesGate;
        await route.fulfill({
          json: { items: [tableRow("OLD_RESULT")], total: 1, page: 1, pageSize: 50 },
        });
        oldTablesFinished();
        return;
      }
      const srcTable = filter === "NEW" ? "NEW_RESULT" : "INITIAL_RESULT";
      if (filter === "NEW") markNewTablesStarted();
      await route.fulfill({ json: { items: [tableRow(srcTable)], total: 1, page: 1, pageSize: 50 } });
    },
  });

  await page.goto("/field-mapping");
  await expect(page.getByText("INITIAL_RESULT", { exact: true })).toBeVisible();
  const tableName = page.getByRole("textbox", { name: "源系统表名" });
  await tableName.fill("OLD");
  await page.getByRole("button", { name: "查询", exact: true }).click();
  await Promise.all([oldStatsStarted, oldTablesStarted]);

  await tableName.fill("NEW");
  await page.getByRole("button", { name: "查询", exact: true }).click();
  await Promise.all([newStatsStarted, newTablesStarted]);
  await expect(page.getByText("NEW_RESULT", { exact: true })).toBeVisible();
  await expect(statCard(page, "字段维度")).toHaveText("3");

  releaseOldStats();
  releaseOldTables();
  await Promise.all([oldStatsDone, oldTablesDone]);
  await expect(page.getByText("NEW_RESULT", { exact: true })).toBeVisible();
  await expect(page.getByText("OLD_RESULT", { exact: true })).toHaveCount(0);
  await expect(statCard(page, "字段维度")).toHaveText("3");
});

test("late field response cannot replace the latest view after fast tab switches", async ({ page }) => {
  let releaseOldField!: () => void;
  let markOldFieldStarted!: () => void;
  let markOldFieldFinished!: () => void;
  const oldFieldStarted = new Promise<void>((resolve) => { markOldFieldStarted = resolve; });
  const oldFieldGate = new Promise<void>((resolve) => { releaseOldField = resolve; });
  const oldFieldDone = new Promise<void>((resolve) => { markOldFieldFinished = resolve; });
  let fieldAttempts = 0;

  const requests = await installApiFixtures(page, {
    onFields: async (route) => {
      const attempt = ++fieldAttempts;
      const srcField = attempt === 1 ? "OLD_FIELD_RESULT" : "NEW_FIELD_RESULT";
      if (attempt === 1) {
        markOldFieldStarted();
        await oldFieldGate;
      }
      await route.fulfill({
        json: {
          items: [{ ...fieldRow, srcField }],
          total: 1,
          page: 1,
          pageSize: 50,
        },
      });
      if (attempt === 1) markOldFieldFinished();
    },
  });

  await page.goto("/field-mapping");
  await expect(page.getByText("TABLE_READY", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: /字段维度/ }).click();
  await oldFieldStarted;

  await page.getByRole("button", { name: /表维度/ }).click();
  await expect(page.getByText("TABLE_READY", { exact: true })).toBeVisible();
  await page.getByRole("textbox", { name: "源系统表名" }).fill("NEW");
  await page.getByRole("button", { name: "查询", exact: true }).click();
  await expect.poll(() => requests.tables.at(-1)?.searchParams.get("srcTable")).toBe("NEW");
  await page.getByRole("button", { name: /字段维度/ }).click();
  await expect(page).toHaveURL(/tab=field/);
  await expect.poll(() => requests.fields.length).toBe(2);
  await expect(page.getByRole("cell", { name: "NEW_FIELD_RESULT", exact: true })).toBeVisible();

  releaseOldField();
  await oldFieldDone;
  await expect(page.getByRole("cell", { name: "NEW_FIELD_RESULT", exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: "OLD_FIELD_RESULT", exact: true })).toHaveCount(0);
  expect(fieldAttempts).toBe(2);
});

test("table-list failure preserves stats and retries only the active list", async ({ page }) => {
  let tableAttempts = 0;
  const requests = await installApiFixtures(page, {
    onTables: async (route) => {
      tableAttempts += 1;
      if (tableAttempts === 1) {
        await route.fulfill({ status: 503, json: { detail: "table list temporarily unavailable" } });
        return;
      }
      await route.fulfill({
        json: { items: [tableRow("TABLE_AFTER_RETRY")], total: 1, page: 1, pageSize: 50 },
      });
    },
  });

  await page.goto("/field-mapping");
  await expect(page.getByRole("alert").filter({ hasText: "表维度加载失败" })).toBeVisible();
  await expect(statCard(page, "字段维度")).toHaveText("7");
  expect(requests.stats).toHaveLength(1);

  await page.getByRole("button", { name: "重试列表" }).click();
  await expect(page.getByText("TABLE_AFTER_RETRY", { exact: true })).toBeVisible();
  expect(requests.tables).toHaveLength(2);
  expect(requests.stats).toHaveLength(1);
});

test("direct linked field URL loads only field details with its route filters", async ({ page }) => {
  const requests = await installApiFixtures(page);
  await page.goto("/field-mapping?tab=field&sourceSystemId=1&sourceTable=LINKED_SRC&dwfTable=LINKED_DWF&tablePk=pk-linked");

  await expect(page.getByRole("cell", { name: "FIELD_ID", exact: true }).first()).toBeVisible();
  expect(requests.tables).toHaveLength(0);
  expect(requests.fields).toHaveLength(1);
  expect(requests.stats).toHaveLength(1);
  for (const request of [requests.fields[0], requests.stats[0]]) {
    expect(request?.searchParams.get("sourceSystemId")).toBe("1");
    expect(request?.searchParams.get("srcTable")).toBe("LINKED_SRC");
    expect(request?.searchParams.get("targetTable")).toBe("LINKED_DWF");
    expect(request?.searchParams.get("tablePk")).toBe("pk-linked");
  }
  await expect(page).toHaveURL(/tab=field/);
});

test("field-mapping column contract keeps legacy load modes distinct from known codes", async ({ page }) => {
  await installApiFixtures(page, {
    onTables: async (route) => {
      const items = ["full ", "FULL", "   ", "full"].map((loadMode, index) => ({
        ...tableRow("LEGACY_" + index), loadMode,
      }));
      await route.fulfill({ json: { items, total: items.length, page: 1, pageSize: 50 } });
    },
  });
  await page.goto("/field-mapping");
  const modes = page.locator("#field-mapping-results-table tbody tr td:nth-child(5)");
  await expect(modes).toHaveText(["未知（full ）", "未知（FULL）", "未设置", "全量"]);
});

test("field-mapping column contract aligns target values, distinguishes load modes and preserves CSV columns", async ({ page }, testInfo) => {
  const rows = [
    {
      ...fieldRow,
      tablePk: "pk-populated",
      srcField: "AMOUNT",
      srcComment: "销售金额",
      targetLayer: "DWF",
      targetTable: "DWF_SALES",
      loadMode: "incr",
      targetField: "AMOUNT_VALUE",
      mappingRule: "日期格式化",
    },
    {
      ...fieldRow,
      tablePk: "pk-empty",
      srcField: "EMPTY_LAYER",
      srcComment: "未知入仓方式",
      targetLayer: "DWD",
      targetTable: "DWD_UNKNOWN_MODE",
      loadMode: "future_mode",
      targetField: "EMPTY_LAYER_VALUE",
    },
    {
      ...fieldRow,
      tablePk: "pk-missing",
      srcField: "MISSING_METADATA",
      srcComment: "缺少入仓方式",
      targetLayer: "DWS",
      targetTable: "DWS_MISSING_MODE",
      loadMode: undefined,
      targetField: "MISSING_METADATA_VALUE",
    },
    {
      ...fieldRow,
      tablePk: "pk-empty-target",
      srcField: "EMPTY_TARGET",
      srcComment: "目标字段为空但表配置完整",
      targetLayer: "DWM",
      targetTable: "DWM_EMPTY_TARGET",
      loadMode: "full_zip",
      targetField: "   ",
    },
    {
      ...fieldRow,
      tablePk: "pk-missing-layer",
      srcField: "MISSING_LAYER",
      srcComment: "缺少目标层时不推断默认 Schema",
      targetLayer: "",
      targetTable: "TARGET_NO_LAYER",
      loadMode: "full",
      targetField: "TARGET_FIELD",
    },
  ];
  const fieldCsv = [
    "源系统,源系统表,源字段,字段类型,字段注释,目标层,目标表,入仓方式,目标字段,映射规则",
    "测试源系统 · SYS-1,SRC_SALES,AMOUNT,DECIMAL,销售金额,DWF,DWF_SALES,增量,AMOUNT_VALUE,日期格式化",
    "测试源系统 · SYS-1,FIELD_ON_DEMAND,EMPTY_LAYER,VARCHAR,未知入仓方式,DWD,DWD_UNKNOWN_MODE,未知（future_mode）,EMPTY_LAYER_VALUE,直接映射",
    "测试源系统 · SYS-1,FIELD_ON_DEMAND,MISSING_METADATA,VARCHAR,缺少入仓方式,DWS,DWS_MISSING_MODE,未设置,MISSING_METADATA_VALUE,直接映射",
    "测试源系统 · SYS-1,FIELD_ON_DEMAND,EMPTY_TARGET,VARCHAR,目标字段为空但表配置完整,DWM,DWM_EMPTY_TARGET,全量拉链,   ,直接映射",
    "测试源系统 · SYS-1,FIELD_ON_DEMAND,MISSING_LAYER,VARCHAR,缺少目标层时不推断默认 Schema,,TARGET_NO_LAYER,全量,TARGET_FIELD,直接映射",
  ].join("\r\n");
  const tableCsv = [
    "源系统,源系统表,表中文名,目标层,目标表,入仓方式,已映射,空注释率",
    "测试源系统 · SYS-1,SRC_SALES,销售表,DWF,DWF_SALES,增量,3,0",
  ].join("\r\n");
  const requests = await installApiFixtures(page, {
    onStats: async (route) => {
      await route.fulfill({ json: {
        ...statsPayload(5, 5),
        mappedFieldCount: 4,
        unmappedFieldCount: 1,
        configuredTableCount: 2,
        incompleteTableCount: 3,
        coverage: 80,
        tableConfigCoverage: 40,
      } });
    },
    onFields: async (route, url) => {
      const pageSize = Number(url.searchParams.get("pageSize") || 50);
      const pageNumber = Number(url.searchParams.get("page") || 1);
      const start = (pageNumber - 1) * pageSize;
      await route.fulfill({ json: { items: rows.slice(start, start + pageSize), total: rows.length, page: pageNumber, pageSize } });
    },
    onExport: async (route, url) => {
      await route.fulfill({
        contentType: "text/csv; charset=utf-8",
        body: url.searchParams.get("view") === "field" ? fieldCsv : tableCsv,
      });
    },
  });
  await page.goto("/field-mapping");
  await expect(statCard(page, "有效映射字段")).toHaveText("4 / 5");
  await page.locator(".fm-definitions summary").click();
  await expect(page.locator(".fm-definitions dl > div").filter({ hasText: "有效映射字段" })).toContainText("字段映射覆盖率 80%（字段粒度：已映射目标字段 / 已登记字段）");
  await expect(statCard(page, "入仓配置完整")).toHaveText("2 / 5");
  await expect(page.locator(".fm-definitions dl > div").filter({ hasText: "入仓配置完整" })).toContainText("表级入仓配置完整率 40%（表粒度：目标层/目标表/入仓方式均已配齐的表 / 全量源表）");

  const table = page.locator("#field-mapping-results-table");
  await expect(table.locator("tbody tr")).toHaveCount(1);
  await expect(table.locator("thead th")).toHaveCount(8);
  await expect(table.locator("colgroup col")).toHaveCount(8);
  await expect(table.locator("tbody tr").first().locator("td")).toHaveCount(8);
  await expect(table.locator("thead")).not.toContainText("目标层");
  const tableCsvRows = await exportAndAssertColumns(page, testInfo, "table", [
    "源系统", "源系统表", "表中文名", "目标层", "目标表", "入仓方式", "已映射", "空注释率",
  ]);
  expect(tableCsvRows[1]).toEqual([
    "测试源系统 · SYS-1", "SRC_SALES", "销售表", "DWF", "DWF_SALES", "增量", "3", "0",
  ]);
  expect(requests.exports.at(-1)?.searchParams.get("view")).toBe("table");

  await page.getByRole("button", { name: /字段维度/ }).click();
  await expect(table.locator("tbody tr")).toHaveCount(5);
  await expect(table.locator("colgroup col")).toHaveCount(11);
  expect(await countEffectiveHeaderColumns(table)).toEqual([11, 11]);
  const fieldHeaders = (await table.locator("thead tr").last().locator("th").allInnerTexts())
    .map((label) => label.trim());
  expect(fieldHeaders).toEqual([
    "源系统", "源系统表", "源字段", "字段类型", "字段注释",
    "目标层", "目标表", "入仓方式", "目标字段", "映射规则",
  ]);
  await expect(table.locator("thead .fm-arrow-col")).toHaveAttribute("rowspan", "2");

  const fieldRows = await table.locator("tbody tr").all();
  for (const row of fieldRows) await expect(row.locator("td")).toHaveCount(11);
  const populatedCells = (await fieldRows[0]!.locator("td").allInnerTexts())
    .map((value) => value.trim());
  expect(populatedCells).toEqual([
    "测试源系统", "FIELD_ON_DEMAND", "AMOUNT", "VARCHAR", "销售金额", "→",
    "DWF", "DWF_SALES", "增量", "AMOUNT_VALUE", "日期格式化",
  ]);
  expect(Object.fromEntries(fieldHeaders.slice(0, 5).map((header, index) => [header, populatedCells[index]]))).toEqual({
    "源系统": "测试源系统",
    "源系统表": "FIELD_ON_DEMAND",
    "源字段": "AMOUNT",
    "字段类型": "VARCHAR",
    "字段注释": "销售金额",
  });
  expect(Object.fromEntries(fieldHeaders.slice(5).map((header, index) => [header, populatedCells[index + 6]]))).toEqual({
    "目标层": "DWF",
    "目标表": "DWF_SALES",
    "入仓方式": "增量",
    "目标字段": "AMOUNT_VALUE",
    "映射规则": "日期格式化",
  });
  await expect(fieldRows[0]!.locator("td").nth(8).locator(".tag")).toHaveClass(/tag-ok/);
  for (const rowIndex of [1, 2]) {
    const targetCells = (await fieldRows[rowIndex]!.locator("td").allInnerTexts()).slice(6).map((value) => value.trim());
    expect(targetCells[0]).toBe(rowIndex === 1 ? "DWD" : "DWS");
    expect(targetCells[2]).toBe(rowIndex === 1 ? "未知（future_mode）" : "未设置");
    await expect(fieldRows[rowIndex]!.locator("td").nth(8).locator(".fm-empty")).toHaveText(targetCells[2]!);
  }
  const emptyTargetCells = (await fieldRows[3]!.locator("td").allInnerTexts()).map((value) => value.trim());
  expect(emptyTargetCells[6]).toBe("DWM");
  expect(emptyTargetCells[7]).toBe("DWM_EMPTY_TARGET");
  expect(emptyTargetCells[8]).toBe("全量拉链");
  expect(emptyTargetCells[9]).toBe("待补充");
  const missingLayerCells = (await fieldRows[4]!.locator("td").allInnerTexts()).map((value) => value.trim());
  expect(missingLayerCells[6]).toBe("-");
  expect(missingLayerCells[7]).toBe("TARGET_NO_LAYER");
  expect(missingLayerCells[8]).toBe("全量");

  const fieldCsvRows = await exportAndAssertColumns(page, testInfo, "field", [
    "源系统", "源系统表", "源字段", "字段类型", "字段注释",
    "目标层", "目标表", "入仓方式", "目标字段", "映射规则",
  ], 5);
  expect(fieldCsvRows[1]).toEqual([
    "测试源系统 · SYS-1", "SRC_SALES", "AMOUNT", "DECIMAL", "销售金额",
    "DWF", "DWF_SALES", "增量", "AMOUNT_VALUE", "日期格式化",
  ]);
  expect(fieldCsvRows.slice(1).map((row) => row[7])).toEqual([
    "增量", "未知（future_mode）", "未设置", "全量拉链", "全量",
  ]);
  expect(requests.exports.at(-1)?.searchParams.get("view")).toBe("field");

  await page.getByRole("button", { name: /表维度/ }).click();
  await expect(table.locator("tbody tr")).toHaveCount(1);
  await expect(table.locator("colgroup col")).toHaveCount(8);
  await expect(table.locator("thead th")).toHaveCount(8);
  await expect(table.locator("tbody tr").first().locator("td")).toHaveCount(8);
  await expect(table.locator("thead")).not.toContainText("目标层");
  expect(requests.tables.length).toBeGreaterThan(1);
});

async function expectVisibleRowAction(action: Locator) {
  await expect(action).toBeFocused();
  await expect.poll(() => action.evaluate((button) => {
    const cell = button.closest("td")!.getBoundingClientRect();
    const rect = button.getBoundingClientRect();
    // A focused button can still be behind the pinned columns or fixed header.
    return rect.left >= cell.left && rect.right <= cell.right
      && [rect.left + 4, rect.right - 4].every((x) =>
        [rect.top + 4, rect.bottom - 4].every((y) => button.contains(document.elementFromPoint(x, y))));
  })).toBe(true);
}

test("field-mapping column contract lets the keyboard sort and reset table rows", async ({ page, browserName }) => {
  // At the bottom of a short workspace, the focused button can still be partially clipped.
  await page.setViewportSize({ width: 1440, height: 580 });
  const items = [tableRow("TABLE_B"), tableRow("TABLE_A"), tableRow("TABLE_C")];
  const requests = await installApiFixtures(page, {
    onTables: (route) => route.fulfill({ json: { items, total: items.length, page: 1, pageSize: 50 } }),
  });
  await page.goto("/field-mapping?tab=table");
  const table = page.locator("#field-mapping-results-table");
  const names = table.locator("tbody tr td:nth-child(2)");
  const trigger = page.getByRole("button", { name: /^排序/ });
  await expect(names).toHaveText(["TABLE_B", "TABLE_A", "TABLE_C"]);
  await page.getByRole("button", { name: /字段维度/ }).focus();
  await page.keyboard.press(browserName === "webkit" && process.platform === "darwin" ? "Alt+Tab" : "Tab");
  await expect(trigger).toBeFocused();
  await expect(trigger).toBeInViewport({ ratio: 1 });
  for (const [direction, action, first] of [
    ["ascending", "升序", "TABLE_A"],
    ["descending", "降序", "TABLE_C"],
    ["", "取消排序", "TABLE_B"],
  ] as const) {
    await page.keyboard.press("Enter");
    await expect(page.getByRole("menuitem")).toHaveCount(7);
    await expect(page.getByRole("menuitem").first()).toBeFocused();
    await page.keyboard.press("ArrowDown");
    await expect(page.getByRole("menuitem", { name: new RegExp(`源系统表.*仅本页.*${action}`) })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(trigger).toBeFocused();
    await expect(names.first()).toHaveText(first);
    await expect(table.locator("th[aria-sort]")).toHaveCount(direction ? 1 : 0);
    if (direction) {
      await expect(table.getByRole("columnheader", { name: /源系统表/ })).toHaveAttribute("aria-sort", direction);
      await expect(trigger).toHaveAccessibleName(new RegExp(`源系统表.*仅本页.*${action}`));
    }
  }
  expect(requests.tables).toHaveLength(1);
  expect(requests.fields).toHaveLength(0);
});

test("field-mapping column contract keeps keyboard sort in sync with field headers and page requests", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const requests = await installApiFixtures(page, {
    onFields: (route, url) => route.fulfill({
      json: { items: [fieldRow], total: 51, page: Number(url.searchParams.get("page")), pageSize: 50 },
    }),
  });
  await page.goto("/field-mapping?tab=field");
  const table = page.locator("#field-mapping-results-table");
  const trigger = page.getByRole("button", { name: /^排序/ });
  await page.getByRole("button", { name: "下一页" }).click();
  await expect.poll(() => requests.fields.at(-1)?.searchParams.get("page")).toBe("2");
  await trigger.press("Space");
  await expect(page.getByRole("menuitem")).toHaveCount(10);
  await expect(page.getByRole("menuitem", { name: /仅本页/ })).toHaveText([/目标层/, /入仓方式/]);
  await expect(page.getByRole("menuitem").first()).toBeFocused();
  await page.keyboard.press("End");
  await expect(page.getByRole("menuitem", { name: /映射规则.*升序/ })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
  expect(requests.fields.at(-1)?.searchParams.get("page")).toBe("2");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("menuitem").first()).toBeFocused();
  await page.keyboard.press("End");
  await expect(page.getByRole("menuitem").last()).toBeFocused();
  await page.keyboard.press("Enter");
  const header = table.getByRole("columnheader", { name: /映射规则/ });
  await expect(header).toHaveAttribute("aria-sort", "ascending");
  await expect(trigger).toBeFocused();
  const params = requests.fields.at(-1)?.searchParams;
  expect(params?.get("page")).toBe("1");
  expect(params?.get("sortKey")).toBe("mappingRule");
  expect(params?.get("sortDirection")).toBe("asc");
  await header.click();
  await expect(header).toHaveAttribute("aria-sort", "descending");
  await expect(trigger).toHaveAccessibleName(/映射规则.*降序/);
  await page.getByRole("button", { name: /表维度/ }).click();
  await expect(table.locator("tbody tr")).toHaveCount(1);
  await expect(trigger).toHaveAccessibleName("排序");
  await expect(table.locator("th[aria-sort]")).toHaveCount(0);
});

test("field-mapping column contract keeps the sort menu above fixed cells on short screens", async ({ page }) => {
  await page.setViewportSize({ width: 844, height: 390 });
  const items = Array.from({ length: 12 }, (_, index) => ({ ...fieldRow, srcField: `FIELD_${index}` }));
  await installApiFixtures(page, {
    onFields: (route) => route.fulfill({ json: { items, total: items.length, page: 1, pageSize: 50 } }),
  });
  await page.goto("/field-mapping?tab=field");
  await expect(page.locator(".fm-table-wrap tbody tr")).toHaveCount(items.length);
  const trigger = page.getByRole("button", { name: "排序" });
  await trigger.focus();
  await trigger.evaluate((button) => {
    button.closest<HTMLElement>(".main")!.scrollTop += button.getBoundingClientRect().top - 140;
  });
  await page.keyboard.press("Enter");
  const options = page.getByRole("menuitem");
  await expect(options).toHaveCount(10);
  for (const [index, option] of (await options.all()).entries()) {
    if (index > 0) await page.keyboard.press("ArrowDown");
    await expect(option).toBeFocused();
    await expect.poll(() => option.evaluate((item) => {
      const rect = item.getBoundingClientRect();
      return [rect.left + 5, rect.right - 5].every((x) =>
        [rect.top + 5, rect.bottom - 5].every((y) => item.contains(document.elementFromPoint(x, y))));
    })).toBe(true);
  }
});

test("field-mapping column contract keeps the keyboard action beside the pinned columns", async ({ page, browserName }) => {
  await page.setViewportSize({ width: 960, height: 340 });
  await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
  const items = Array.from({ length: 12 }, (_, index) => tableRow("TABLE_" + index));
  await installApiFixtures(page, {
    onTables: (route) => route.fulfill({ json: { items, total: items.length, page: 1, pageSize: 50 } }),
  });
  await page.goto("/field-mapping?tab=table");
  const action = page.locator(".fm-table-wrap tbody button").first();
  await expect(action).toBeVisible();
  await page.locator(".fm-result-head button").last().focus();
  await page.keyboard.press(browserName === "webkit" && process.platform === "darwin" ? "Alt+Tab" : "Tab");
  await expect(page.locator(".fm-sticky-horizontal-scrollbar")).toBeVisible();
  await expectVisibleRowAction(action);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL((url) => url.searchParams.get("tablePk") === "pk-TABLE_0");
});

test("field-mapping column contract keeps the keyboard action below the fixed header on reverse Tab", async ({ page, browserName }) => {
  await page.setViewportSize({ width: 1440, height: 680 });
  const items = Array.from({ length: 20 }, (_, index) => ({
    ...fieldRow, fieldPk: index + 1, srcField: "FIELD_" + index,
  }));
  await installApiFixtures(page, {
    permissions: ["field_mapping:read", "code_table:read", "asset:read", "system:menu:read"],
    onFields: (route) => route.fulfill({ json: { items, total: items.length, page: 1, pageSize: 50 } }),
  });
  await page.goto("/field-mapping?tab=field");
  const rows = page.locator(".fm-table-wrap tbody");
  const details = rows.getByRole("button", { name: /查看字段映射明细/ });
  const references = rows.getByRole("button", { name: "辅助引用", exact: true });
  await expect(details).toHaveCount(items.length);
  await expect(references).toHaveCount(items.length);
  // Shift+Tab from the next row's first action should expose the previous
  // reference button, even though the two actions occupy different columns.
  await details.nth(8).focus();
  const previous = references.nth(7);
  await previous.evaluate((button) => {
    const main = button.closest<HTMLElement>(".main")!;
    main.scrollTop += button.getBoundingClientRect().top - main.getBoundingClientRect().top - 4;
  });
  await expect(page.locator(".fm-sticky-table-head")).toBeVisible();
  await page.keyboard.press(browserName === "webkit" && process.platform === "darwin" ? "Alt+Shift+Tab" : "Shift+Tab");
  await expectVisibleRowAction(previous);
});

test("field-mapping column contract preserves wide scrolling and the fixed header", async ({ page }) => {
  const rows = Array.from({ length: 60 }, (_, index) => ({
    ...fieldRow,
    tablePk: `pk-wide-${index}`,
    srcField: `SOURCE_FIELD_${index}`,
    targetField: `TARGET_FIELD_${index}`,
  }));
  await installApiFixtures(page, {
    onFields: async (route, url) => {
      const pageSize = Number(url.searchParams.get("pageSize") || 50);
      const pageNumber = Number(url.searchParams.get("page") || 1);
      const start = (pageNumber - 1) * pageSize;
      await route.fulfill({ json: { items: rows.slice(start, start + pageSize), total: rows.length, page: pageNumber, pageSize } });
    },
  });
  await page.goto("/field-mapping?tab=field");

  const table = page.locator("#field-mapping-results-table");
  const bodyRows = table.locator("tbody tr");
  await expect(bodyRows).toHaveCount(50);
  for (const row of await bodyRows.all()) await expect(row.locator("td")).toHaveCount(11);

  const main = page.locator(".main");
  const wrapper = page.locator(".fm-table-wrap");
  await expect.poll(() => wrapper.evaluate((element) => element.scrollWidth > element.clientWidth)).toBe(true);
  await main.evaluate((element) => {
    const tableWrapper = element.querySelector<HTMLElement>(".fm-table-wrap");
    if (!tableWrapper) throw new Error("field mapping table wrapper missing");
    const distance = tableWrapper.getBoundingClientRect().top - element.getBoundingClientRect().top + 120;
    element.scrollTop += distance;
  });

  const stickyHeader = page.locator(".fm-sticky-table-head");
  await expect(stickyHeader).toBeVisible();
  await expect.poll(() => stickyHeader.evaluate((element) => getComputedStyle(element).position)).toBe("fixed");
  await expect(stickyHeader.locator("colgroup col")).toHaveCount(11);
  const horizontalScrollbar = page.getByRole("scrollbar", { name: "字段映射表格横向滚动" });
  await expect(horizontalScrollbar).toBeVisible();
  await horizontalScrollbar.focus();
  await horizontalScrollbar.press("End");
  await expect.poll(() => wrapper.evaluate((element) => element.scrollLeft)).toBeGreaterThan(0);
  await expect.poll(async () => {
    const [tableScrollLeft, stickyScrollLeft] = await Promise.all([
      wrapper.evaluate((element) => element.scrollLeft),
      stickyHeader.evaluate((element) => element.scrollLeft),
    ]);
    return Math.abs(tableScrollLeft - stickyScrollLeft);
  }).toBeLessThanOrEqual(1);
});

test("field-mapping mock CSV contract keeps ten business fields and excludes the arrow", async ({ page }, testInfo) => {
  test.skip(remoteFixturesEnabled, "Client-generated CSV is exercised in the VITE_API_MODE=mock run.");
  await page.addInitScript(() => {
    localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "field-mapping-e2e", name: "字段映射 E2E" }));
    localStorage.setItem("dap-theme", "light");
  });
  await page.goto("/field-mapping?tab=field");
  const table = page.locator("#field-mapping-results-table");
  await expect(table.locator("tbody tr").first()).toBeVisible();

  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出 CSV" }).click();
  const download = await downloadPromise;
  expect(await download.failure()).toBeNull();
  const csvRows = parseCsv(await downloadText(download, testInfo, "mock-field-view.csv"));
  expect(csvRows[0]).toEqual([
    "源系统", "源系统表", "源字段", "字段类型", "字段注释",
    "目标层", "目标表", "入仓方式", "目标字段", "映射规则",
  ]);
  expect(csvRows.length).toBeGreaterThan(1);
  for (const row of csvRows) expect(row).toHaveLength(10);
  expect(csvRows[0]).not.toContain("映射方向");
});

test("field mapping preserves applied filters, a pending edit and the associated field route across locales", async ({ page }) => {
  const remote = remoteFixturesEnabled;
  const source = remote ? "SRC_ORDER" : "PIM_SKU";
  const target = remote ? "DWF_SRC_ORDER" : "DWD_PRODUCT_SKU";
  const field = remote ? "ORDER_CODE" : "SKU_CODE";
  const comment = remote ? "订单原始编码" : "SKU 编码";
  const targetField = remote ? "order_id" : "sku_id";
  const rule = remote ? "coalesce(订单, 'N/A')" : "直接映射";
  const requests = await installApiFixtures(page, {
    onTables: route => route.fulfill({ json: { items: [tableRow(source)], page: 1, pageSize: 50, total: 1 } }),
    onFields: route => route.fulfill({ json: {
      items: [{ ...fieldRow, tablePk: `pk-${source}`, srcTable: source, targetTable: target,
        srcField: field, srcComment: comment, targetField, mappingRule: rule }],
      page: 1, pageSize: 50, total: 1,
    } }),
  });
  const switchLocale = await observeLocaleSwitch(page, remote);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/field-mapping");
  const results = page.locator("#field-mapping-results-table");
  const row = results.getByRole("row").filter({ has: page.getByRole("cell", { name: source, exact: true }) });
  await expect(row.getByRole("button", { name: "查看字段映射" })).toBeVisible();
  await page.getByLabel("源系统表名").fill(source);
  await page.getByLabel("注释是否为空").selectOption("no");
  await page.getByRole("button", { name: "查询", exact: true }).click();
  await expect(results.locator("tbody tr")).toHaveCount(1);
  if (remote) {
    await expect.poll(() => requests.tables.at(-1)?.searchParams.get("srcTable")).toBe(source);
    expect(requests.tables.at(-1)?.searchParams.get("emptyComment")).toBe("no");
  }
  const draft = "未提交 <draft>";
  await page.getByLabel("源字段名").fill(draft);
  await switchLocale("en-US", async () => {
    await expect(page.getByRole("textbox", { name: "Source table", exact: true })).toHaveValue(source);
    await expect(page.getByRole("textbox", { name: "Source field", exact: true })).toHaveValue(draft);
    await expect(page.getByRole("combobox", { name: "Comment status" })).toHaveValue("no");
    await expect(row.getByRole("cell", { name: target, exact: true })).toBeVisible();
    await expect(row.getByRole("button", { name: "View field mappings", exact: true })).toBeVisible();
  });

  await row.getByRole("button", { name: "View field mappings", exact: true }).click();
  const fieldRowLocator = results.getByRole("row").filter({ has: page.getByRole("cell", { name: field, exact: true }) });
  await expect(fieldRowLocator.getByRole("cell", { name: rule, exact: true })).toBeVisible();
  const routeParams = Object.fromEntries(new URL(page.url()).searchParams);
  expect(routeParams).toMatchObject({
    tab: "field", sourceSystemId: remote ? "1" : "2", sourceTable: source, dwfTable: target,
  });
  if (remote) {
    expect(routeParams.tablePk).toBe(`pk-${source}`);
    expect(Object.fromEntries(requests.fields.at(-1)!.searchParams)).toMatchObject({
      tablePk: routeParams.tablePk, sourceSystemId: "1", srcTable: source, targetTable: target, emptyComment: "no",
    });
  }
  await expect(results.getByRole("columnheader", { name: /Mapping rule/ })).toBeVisible();
  await switchLocale("zh-CN", async () => {
    await expect(results.getByRole("columnheader", { name: "映射规则" })).toBeVisible();
    await expect(page.getByLabel("源系统表名")).toHaveValue(source);
    await expect(page.getByLabel("目标表", { exact: true })).toHaveValue(target);
    for (const value of [source, field, comment, target, targetField, rule]) {
      await expect(fieldRowLocator.getByRole("cell", { name: value, exact: true })).toBeVisible();
    }
  });
});

test("remote registered reference retains its associated asset and field links when translated", async ({ page }) => {
  test.skip(!remoteFixturesEnabled, "Registered references use the remote transport.");
  const mapping = { tablePk: 31, sourceTable: "SRC_ORDER", sourceField: "SKU",
    targetTable: "DWF_ORDER", targetField: "sku_id", rule: "直接映射" };
  const note = "核对 <SKU> & {{count}}";
  const join = "src.SKU = dim.sku_id";
  await installApiFixtures(page, {
    permissions: ["field_mapping:read", "code_table:read", "asset:read", "system:menu:read"],
    onFields: route => route.fulfill({ json: {
      items: [{ ...fieldRow, fieldPk: 17, tablePk: mapping.tablePk, srcTable: mapping.sourceTable,
        srcField: mapping.sourceField, targetTable: mapping.targetTable, targetField: mapping.targetField }],
      page: 1, pageSize: 50, total: 1,
    } }),
  });
  let reads = 0;
  await page.route(url => url.pathname === "/api/field-mappings/fields/17/references", route => {
    reads++;
    return route.fulfill({ json: {
      mapping, mappingRevision: "rev-1", hasMore: false,
      items: [{ id: "ref-1", fieldPk: 17, mapping, mappingAvailable: true,
        assetId: 42, assetName: "dim_sku", assetAvailable: true, fieldId: 99, fieldName: "sku_id",
        schema: "commerce", sourceKey: "商品目录", sourceRole: "AUX_LOOKUP", status: "ACTIVE",
        joinCondition: join, processingNote: note, standardVersionId: null, edition: null, editionStatus: null }],
    } });
  });
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.goto("/field-mapping?tab=field&tablePk=31");
  await page.getByRole("button", { name: "辅助引用" }).click();
  const dialog = page.getByRole("dialog");
  const asset = dialog.getByRole("link", { name: "商品目录 / commerce / dim_sku / sku_id" });
  const assetPath = "/data-warehouse/dim_sku?assetId=42&fieldId=99";
  const mappingPath = "/field-mapping?tab=field&tablePk=31";
  await expect(asset).toHaveAttribute("href", assetPath);
  await expect(dialog.getByRole("link", { name: "字段映射 #17" })).toHaveAttribute("href", mappingPath);
  expect(reads).toBe(1);

  await switchLocale("en-US", async () => {
    await expect(dialog).toHaveAccessibleName("Manually registered field mapping references");
    await expect(dialog.getByText("Auxiliary lookup", { exact: true })).toBeVisible();
    await expect(dialog.locator("code")).toHaveText(join);
    await expect(dialog).toContainText(`Processing notes: ${note}`);
    await expect(asset).toHaveAttribute("href", assetPath);
    await expect(dialog.getByRole("link", { name: "Field mapping #17" })).toHaveAttribute("href", mappingPath);
    expect(reads).toBe(1);
  }, { modalOpen: true });
});

test("remote registered reference retains a historical zero field key and excludes missing keys", async ({ page }) => {
  test.skip(!remoteFixturesEnabled, "Registered references use the remote transport.");
  const mapping = { tablePk: 31, sourceTable: "SRC", sourceField: "ZERO", targetTable: "T", targetField: "key" };
  await installApiFixtures(page, {
    permissions: ["field_mapping:read", "code_table:read", "asset:read", "system:menu:read"],
    onFields: route => route.fulfill({ json: {
      items: [{ ...fieldRow, fieldPk: 0, tablePk: 31, srcField: "ZERO" },
        { ...fieldRow, fieldPk: null, tablePk: 31, srcField: "MISSING" }],
      page: 1, pageSize: 50, total: 2,
    } }),
  });
  await page.route(url => url.pathname === "/api/field-mappings/fields/0/references", route => route.fulfill({
    json: { mapping, mappingRevision: "rev", items: [], hasMore: false },
  }));
  await page.goto("/field-mapping?tab=field&tablePk=31");
  await expect(page.getByRole("cell", { name: "MISSING", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "辅助引用" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("SRC.ZERO");
  await expect(dialog).toContainText("#0");
  await expect(dialog.getByRole("button", { name: "保存辅助引用" })).toHaveCount(0);
});

test("remote registered reference retains wide registration, field and edition keys on save", async ({ page }) => {
  test.skip(!remoteFixturesEnabled, "Registered references use the remote transport.");
  const keys: Record<string, string> = {
    fieldPk: "9007199254740993", tablePk: "9007199254740995", tableId: "9007199254740997",
    assetId: "9007199254740999", fieldId: "9007199254741001", standardVersionId: "9007199254741003",
  };
  const send = (route: Route, data: unknown) => route.fulfill({
    contentType: "application/json",
    body: JSON.stringify(data).replace(/"WIDE_(\w+)"/g, (_, key: string) => keys[key]),
  });
  const mapping = { tablePk: "WIDE_tablePk", sourceTable: "SRC", sourceField: "SKU", targetTable: "T", targetField: "key" };
  await installApiFixtures(page, {
    permissions: ["field_mapping:read", "field_mapping:write", "code_table:read", "asset:read", "system:menu:read"],
    onTables: route => send(route, {
      items: [{ ...tableRow("SRC"), tablePk: "WIDE_tablePk" }], page: 1, pageSize: 50, total: 1,
    }),
    onFields: (route, url) => {
      const linked = url.searchParams.get("tablePk");
      if (!linked) return send(route, { items: [], page: 1, pageSize: 50, total: 0 });
      expect(linked).toBe(keys.tablePk);
      return send(route, {
        items: [{ ...fieldRow, fieldPk: "WIDE_fieldPk", tablePk: "WIDE_tablePk" }], page: 1, pageSize: 50, total: 1,
      });
    },
  });
  const saved: unknown[] = [];
  const reads: string[] = [];
  const references = "/api/field-mappings/fields/" + keys.fieldPk + "/references";
  const registrations = "/api/manual-code-tables/registrations";
  await page.route(url => url.pathname.includes("/references") || url.pathname.startsWith(registrations)
    || url.pathname.endsWith("/catalog"), route => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "PUT") {
      expect(url.pathname.startsWith(references + "/")).toBe(true);
      saved.push(req.postDataJSON());
      return send(route, { id: "ok" });
    }
    if (url.pathname.endsWith("/references")) {
      expect(url.pathname).toBe(references);
      return send(route, { mapping, mappingRevision: "rev", items: [], hasMore: false });
    }
    if (url.pathname === registrations) return send(route, { total: 1, items: [{
      version: 2, tableId: "WIDE_tableId", identity: { assetId: "WIDE_assetId", tableName: "dim_sku", schema: "shop" },
    }] });
    reads.push(url.pathname);
    if (url.pathname.endsWith("/standards")) return send(route, { items: [
      { id: 2 ** 53 + 10, status: "active", edition: "older" },
      { id: "WIDE_standardVersionId", status: "active", edition: "latest" },
    ] });
    return send(route, { assetId: "WIDE_assetId", name: "dim_sku", schema: "shop", page: 1, pageSize: 20, total: 1,
      items: [{ assetId: "WIDE_assetId", fieldId: "WIDE_fieldId", name: "sku_id" }] });
  });
  await page.goto("/field-mapping?tab=table");
  await page.locator(".fm-table-wrap tbody button").first().click();
  await expect(page).toHaveURL(url => url.searchParams.get("tablePk") === keys.tablePk);
  await page.getByRole("button", { name: "辅助引用" }).click();
  const dialog = page.getByRole("dialog");
  for (const [name, value] of [["已登记资产", "dim_sku"], ["辅助字段", "sku_id"], ["标准版次", "latest"]] as const) {
    await dialog.getByRole("combobox", { name, exact: true }).click();
    await page.getByRole("option").filter({ hasText: value }).click();
  }
  expect(reads.sort()).toEqual(["/api/assets/" + keys.assetId + "/catalog", registrations + "/" + keys.tableId + "/standards"]);
  await expect(dialog).toContainText("#" + keys.fieldPk);
  await dialog.getByLabel("加工说明").fill("核对商品");
  const refreshed = page.waitForResponse(response =>
    new URL(response.url()).pathname === registrations && response.ok());
  await dialog.getByRole("button", { name: "保存辅助引用" }).click();
  await expect.poll(() => saved).toEqual([expect.objectContaining({
    registrationVersion: 2, tableId: keys.tableId, assetId: keys.assetId,
    fieldId: keys.fieldId, standardVersionId: keys.standardVersionId,
  })]);
  await refreshed;
  await expect(dialog.getByLabel("加工说明")).toHaveValue("");
});
