import { expect, test, type Page } from "@playwright/test";
import { observeLocaleSwitch } from "./fixtures/locale-switch";

interface RootRecord {
  abbr: string;
  en: string;
  cn: string;
  cat: string;
  desc: string;
  example: string;
}

async function installRootApiFixtures(page: Page): Promise<RootRecord[][]> {
  const imports: RootRecord[][] = [];
  let roots: RootRecord[] = [
    { abbr: "base", en: "base", cn: "基础词根", cat: "公共词根", desc: "fixture", example: "base_id" },
  ];

  await page.addInitScript(() => {
    localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "issue-475-e2e", name: "测试管理员" }));
  });

  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const { pathname } = new URL(request.url());
    if (!pathname.startsWith("/api/")) {
      await route.continue();
      return;
    }

    if (pathname === "/api/auth/me") {
      await route.fulfill({
        json: {
          role: "admin",
          user: "issue-475-e2e",
          name: "测试管理员",
          permissions: ["root:read", "root:write", "system:menu:read"],
        },
      });
      return;
    }
    if (pathname === "/api/public-catalog/config") {
      await route.fulfill({ json: { profile: "internal", exportEnabled: false } });
      return;
    }
    if (pathname === "/api/system/menus") {
      await route.fulfill({ json: { items: [] } });
      return;
    }
    if (pathname === "/api/roots/categories") {
      await route.fulfill({ json: { items: [{ name: "公共词根", count: roots.length }] } });
      return;
    }
    if (pathname === "/api/roots/_page" && request.method() === "GET") {
      await route.fulfill({ json: { items: roots, total: roots.length, page: 1, pageSize: 20, stats: { total: roots.length } } });
      return;
    }
    if (pathname === "/api/roots/_lookup" && request.method() === "GET") {
      const requested = new URL(request.url()).searchParams.getAll("abbr");
      await route.fulfill({ json: { items: roots.filter(row => requested.includes(row.abbr)) } });
      return;
    }
    if (pathname === "/api/roots/_abbreviations" && request.method() === "GET") {
      await route.fulfill({ json: { items: roots.map((item) => item.abbr) } });
      return;
    }
    if (pathname === "/api/roots" && request.method() === "GET") {
      await route.fulfill({ json: { items: roots } });
      return;
    }
    if (pathname === "/api/roots/import" && request.method() === "POST") {
      const payload = request.postDataJSON() as { items?: RootRecord[] };
      const items = payload.items ?? [];
      imports.push(items);
      roots = [
        ...roots.filter((root) => !items.some((item) => item.abbr === root.abbr)),
        ...items,
      ];
      await route.fulfill({
        json: { data: { inserted: items.length, updated: 0 } },
      });
      return;
    }

    await route.fulfill({ status: 404, json: { error: { message: `Unexpected API request: ${pathname}` } } });
  });

  return imports;
}

async function openRootImport(page: Page): Promise<void> {
  await page.goto("/root-management");
  await expect(page.locator(".root-page .page-title")).toContainText("词根库", { timeout: 20_000 });
  await page.getByRole("main").getByRole("button", { name: "批量导入" }).click();
  await expect(page.getByLabel("批量导入内容")).toBeVisible();
}

test("root CSV/TSV import previews and submits the same parsed records, excluding invalid rows", async ({ page }) => {
  const imports = await installRootApiFixtures(page);
  await openRootImport(page);

  const csv = '\uFEFFabbr,en,cn,cat,desc,example\r\nsku,"English, complete","中文\r\n名称","公共词根","Line one\r\nLine two with ""quoted"" text","sku_id / sku_name"\r\ninvalid,invalid,,公共词根,should not be submitted,invalid_id\r\n';
  await page.getByLabel("批量导入内容").fill(csv);

  const rows = page.locator(".fields tbody tr");
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0)).toContainText("sku");
  await expect(rows.nth(0)).toContainText("名称");
  await expect(rows.nth(0)).toContainText('Line two with "quoted" text');
  await expect(rows.nth(0).locator("td").first()).toHaveText("2");
  await expect(rows.nth(1)).toContainText("invalid");
  await expect(rows.nth(1)).toContainText("缺少中文名");
  await expect(rows.nth(1).locator("td").first()).toHaveText("5");
  await expect(page.getByText("错误 1", { exact: true })).toBeVisible();

  const textareaValue = await page.getByLabel("批量导入内容").inputValue();
  const newline = textareaValue.includes("\r\n") ? "\r\n" : "\n";
  const submittedItem = {
    abbr: "sku",
    en: "English, complete",
    cn: `中文${newline}名称`,
    cat: "公共词根",
    desc: `Line one${newline}Line two with "quoted" text`,
    example: "sku_id / sku_name",
  };
  const requestPromise = page.waitForRequest((request) =>
    request.method() === "POST" && new URL(request.url()).pathname === "/api/roots/import",
  );
  await page.getByRole("button", { name: "确认导入" }).click();
  const request = await requestPromise;
  expect(new URL(request.url()).searchParams.get("summary")).toBe("true");
  expect(request.postDataJSON()).toEqual({ items: [submittedItem] });
  // The request event can arrive before the route handler records the import.
  const response = await request.response();
  expect(response?.ok()).toBe(true);
  expect(imports).toEqual([[submittedItem]]);
  await expect(page.locator(".root-page .page-title")).toContainText("词根库");
});

test("malformed root CSV quotes show the source row and cannot be submitted", async ({ page }) => {
  const imports = await installRootApiFixtures(page);
  await openRootImport(page);

  await page.getByLabel("批量导入内容").fill('abbr,en,cn\r\nGOOD,valid,有效\r\nBROKEN,"unterminated,未完成\r\n');

  await expect(page.getByText("第 3 行格式错误：引号未闭合", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "确认导入" })).toHaveCount(0);
  expect(imports).toEqual([]);
});

const remote = process.env["VITE_API_MODE"] === "remote";

test("word root draft and its validation survive a live language switch", async ({ page }) => {
  await installRootApiFixtures(page);
  const switchLocale = await observeLocaleSwitch(page, remote);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/root-management");
  await page.locator(".root-page .page-head").getByRole("button", { name: "新增词根" }).click();
  const category = remote ? "公共词根" : "时间周期";
  await page.getByRole("combobox", { name: "分类" }).click();
  await page.getByRole("option", { name: category, exact: true }).click();
  await page.getByLabel("词根缩写").fill("sku");
  await page.getByLabel("用途说明").fill("原始用途 <SKU> & {{count}}");
  await page.getByLabel("示例字段名").fill("sku_code");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  const summary = page.locator(".dap-ui-form-error-summary");
  await expect(summary).toContainText("中文名不能为空");

  await switchLocale("en-US", async () => {
    await expect(page.getByRole("combobox", { name: "Category" })).toHaveText(category);
    await expect(page.getByLabel("Root abbreviation")).toHaveValue("sku");
    await expect(page.getByLabel("Usage description")).toHaveValue("原始用途 <SKU> & {{count}}");
    await expect(page.getByLabel("Example field name")).toHaveValue("sku_code");
    await expect(page.getByLabel("Chinese name", { exact: true })).toHaveAttribute("aria-invalid", "true");
    await expect(summary).toContainText("Chinese name is required");
  });
  await switchLocale("zh-CN", async () => {
    await expect(page.getByLabel("词根缩写")).toHaveValue("sku");
    await expect(summary).toContainText("中文名不能为空");
  });
});

test("word root import keeps its pasted source, parsed cells and invalid row across locales", async ({ page }) => {
  const imports = await installRootApiFixtures(page);
  const switchLocale = await observeLocaleSwitch(page, remote);
  await page.setViewportSize({ width: 1440, height: 900 });
  await openRootImport(page);
  const csv = [
    "abbr,en,cn,cat,desc,example",
    'sku,"Stock, unit",商品原文,公共词根,保留 <SKU> & {{count}},sku_id',
    "bad,invalid,,公共词根,缺失,bad_id",
  ].join("\n");
  await page.getByLabel("批量导入内容").fill(csv);
  const rows = page.locator(".fields tbody tr");
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(1)).toContainText("缺少中文名");

  await switchLocale("en-US", async () => {
    await expect(page.getByRole("textbox", { name: "Bulk import content", exact: true })).toHaveValue(csv);
    await expect(rows.first().getByRole("cell")).toHaveText([
      "2", "New", "sku", "Stock, unit", "商品原文", "公共词根", "保留 <SKU> & {{count}}", "sku_id",
    ]);
    await expect(rows.nth(1)).toContainText("Chinese name is missing");
    await expect(rows.nth(1).locator("td").first()).toHaveText("3");
    await expect(page.getByRole("button", { name: "Confirm import", exact: true })).toBeEnabled();
  });
  await switchLocale("zh-CN", async () => {
    await expect(page.getByLabel("批量导入内容")).toHaveValue(csv);
    await expect(rows.nth(1)).toContainText("缺少中文名");
  });
  expect(imports).toEqual([]);
});

function recordRootReads(page: Page) {
  const full: string[] = [];
  const batches: string[][] = [];
  page.on("request", request => {
    const url = new URL(request.url());
    if (request.method() !== "GET") return;
    if (["/api/roots", "/api/roots/_abbreviations"].includes(url.pathname)) full.push(url.pathname);
    if (url.pathname === "/api/roots/_lookup") batches.push(url.searchParams.getAll("abbr"));
  });
  return { full, batches };
}

test("Remote root lookup reads only input keys and preserves omitted cells after a failed batch", async ({ page }) => {
  test.skip(!remote, "Checks the remote request boundary.");
  const imports = await installRootApiFixtures(page);
  const reads = recordRootReads(page);
  let rejectTail = true;
  await page.route("**/api/roots/_lookup?**", async route => {
    const codes = new URL(route.request().url()).searchParams.getAll("abbr");
    if (rejectTail && codes.includes("base")) {
      rejectTail = false;
      await route.fulfill({ status: 503, json: { message: "offline" } });
      return;
    }
    await route.fallback();
  });
  await openRootImport(page);
  expect(reads.full).toEqual([]);
  expect(reads.batches).toEqual([]);
  const input = page.getByLabel("批量导入内容");
  const rows = page.locator(".fields tbody tr");
  const codes = Array.from({ length: 100 }, (_, index) => "input" + index);
  const text = ["abbr,cn", ...codes.map(code => code + ",导入"), '" base ",新名称', "base,重复", "bad_key,错误",
    "a".repeat(65) + ",超长"].join("\n");
  await input.fill(text);
  await expect(page.getByRole("button", { name: "重新核对缩写" })).toBeVisible();
  expect(reads.batches).toEqual([codes, ["base"]]);
  await expect(input).toHaveValue(text);
  await expect(rows).toHaveCount(0);
  const submit = page.getByRole("button", { name: "确认导入" });
  await expect(submit).toHaveCount(0);
  await page.getByRole("button", { name: "重新核对缩写" }).click();
  await expect(rows).toHaveCount(104);
  await expect(rows.nth(100)).toContainText("base_id");
  await expect(rows.nth(100)).toContainText("fixture");
  await expect(rows.last()).toContainText("64");
  expect(reads.batches).toEqual([codes, ["base"], ["base"]]);
  await submit.click();
  await expect.poll(() => imports.length).toBe(1);
  expect(imports[0]).toHaveLength(101);
  expect(imports[0]?.at(-1)).toEqual({
    abbr: "base", cn: "新名称", en: "base", cat: "公共词根", desc: "fixture", example: "base_id",
  });
  await expect(page.locator(".root-page .page-title")).toContainText("词根库");
  expect(reads.full).toEqual([]);
  expect(reads.batches).toHaveLength(3);
});

test("Remote root lookup prevents a stale, malformed or unrequested match from enabling import", async ({ page }) => {
  test.skip(!remote, "Checks remote retry and cancellation.");
  const imports = await installRootApiFixtures(page);
  const reads = recordRootReads(page);
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  const row = { abbr: "base", en: "base", cn: "基础词根", cat: "公共词根", desc: "fixture", example: "base_id" };
  await page.route("**/api/roots/_lookup?**", async route => {
    const abbr = new URL(route.request().url()).searchParams.get("abbr");
    if (abbr === "slow") {
      await gate;
      await route.fulfill({ json: { items: [] } });
    } else if (abbr === "partial") {
      await route.fulfill({ json: { items: [{ abbr, cn: "不完整" }] } });
    } else if (abbr === "doubled") {
      await route.fulfill({ json: { items: [{ ...row, abbr }, { ...row, abbr }] } });
    } else {
      await route.fulfill({ json: { items: [row] } });
    }
  });
  await openRootImport(page);
  const input = page.getByLabel("批量导入内容");
  const submit = page.getByRole("button", { name: "确认导入" });
  await input.fill("abbr,cn\nslow,旧草稿");
  await expect.poll(() => reads.batches).toEqual([["slow"]]);
  await expect(submit).toHaveCount(0);
  await input.fill("abbr,cn\nbase,基础词根");
  await expect(submit).toBeDisabled();
  release();
  await expect(page.locator(".fields tbody tr")).toContainText("base_id");
  for (const code of ["other", "partial", "doubled"]) {
    await input.fill("abbr,cn\n" + code + ",错误数据");
    await expect.poll(() => reads.batches.at(-1)).toEqual([code]);
    await expect(page.getByRole("alert")).toContainText("词根数据格式无效");
    await expect(submit).toHaveCount(0);
  }
  await input.fill("abbr,cn\nbad_abbr,非法");
  await expect(page.locator(".fields tbody tr")).toContainText("不允许下划线");
  await expect(submit).toBeDisabled();
  expect(reads.batches).toEqual([["slow"], ["base"], ["other"], ["partial"], ["doubled"]]);
  expect(imports).toEqual([]);
});

test("Remote root lookup checks duplicates on submit and cancels an outdated save", async ({ page }) => {
  test.skip(!remote, "Checks remote requests.");
  await installRootApiFixtures(page);
  const reads = recordRootReads(page);
  const saved: RootRecord[] = [];
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/roots/_lookup?**", async route => {
    const abbr = new URL(route.request().url()).searchParams.get("abbr");
    if (abbr === "pending") await gate;
    if (abbr === "offline" && reads.batches.filter(b => b[0] === "offline").length === 1) {
      await route.fulfill({ status: 503, json: { message: "offline" } });
      return;
    }
    await route.fallback();
  });
  await page.route("**/api/roots", async route => {
    if (route.request().method() !== "POST") return route.fallback();
    const item = route.request().postDataJSON();
    saved.push(item);
    await route.fulfill({ status: 201, json: { data: item } });
  });
  await page.goto("/root-management");
  await page.locator(".root-page .page-head").getByRole("button", { name: "新增词根" }).click();
  const abbr = page.getByLabel("词根缩写");
  const cn = page.getByLabel("中文名", { exact: true });
  const save = page.getByRole("button", { name: "保存", exact: true });
  await abbr.fill("base");
  await cn.fill("保留草稿");
  expect(reads.batches).toEqual([]);
  await save.click();
  await expect(page.locator(".dap-ui-form-error-summary")).toContainText("词根 base 已存在");
  await expect(abbr).toBeFocused();
  await abbr.fill("pending");
  await save.click();
  await expect.poll(() => reads.batches.at(-1)).toEqual(["pending"]);
  await abbr.fill("offline");
  release();
  await save.click();
  await expect(page.getByRole("alert")).toContainText("暂时无法核对缩写");
  await expect(cn).toHaveValue("保留草稿");
  expect(saved).toEqual([]);
  await save.click();
  await expect(page.locator(".root-page .page-title")).toContainText("词根库");
  expect(saved.map(item => item.abbr)).toEqual(["offline"]);
  expect(reads.full).toEqual([]);
  expect(reads.batches).toEqual([["base"], ["pending"], ["offline"], ["offline"]]);
});

test("Remote root import keeps a previous draft blocked after the replacement file fails", async ({ page }) => {
  test.skip(!remote, "Checks the remote preview boundary.");
  const imports = await installRootApiFixtures(page);
  const reads = recordRootReads(page);
  await page.addInitScript(() => {
    FileReader.prototype.readAsText = function () {
      queueMicrotask(() => this.dispatchEvent(new Event("error")));
    };
  });
  await openRootImport(page);
  const input = page.getByLabel("批量导入内容");
  const submit = page.getByRole("button", { name: "确认导入" });
  const draft = "abbr,cn\nbase,上次草稿";
  await input.fill(draft);
  await expect(submit).toBeEnabled();
  await page.locator(".import-zone input[type=file]").setInputFiles({
    name: "replacement.csv", mimeType: "text/csv", buffer: Buffer.from("abbr,cn\nother,另一份数据"),
  });
  await expect(page.getByRole("alert")).toContainText("文件读取失败");
  await expect(submit).toHaveCount(0);
  await expect(input).toHaveValue(draft);
  expect(reads.batches).toEqual([["base"]]);
  await page.getByRole("button", { name: "重新预览原有内容" }).click();
  await expect(submit).toBeEnabled();
  await expect(page.locator(".fields tbody tr")).toContainText("上次草稿");
  expect(reads.batches).toEqual([["base"], ["base"]]);
  expect(imports).toEqual([]);
});


test("root template, row changes and preview filters preserve the full valid submission", async ({ page }) => {
  const imports = await installRootApiFixtures(page);
  await openRootImport(page);
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "下载 CSV 模板" }).click();
  expect((await download).suggestedFilename()).toBe("word-roots.csv");
  await page.getByLabel("批量导入内容").fill([
    "abbr,en,cn,cat,desc,example",
    "base,base,新版基础词根,公共词根,fixture,base_id",
    "amt,amount,金额,公共词根,,",
    "bad,invalid,,公共词根,,",
  ].join("\n"));
  const rows = page.locator(".fields tbody tr");
  await page.getByRole("button", { name: "更新 1", exact: true }).click();
  await expect(rows).toHaveCount(1);
  await expect(rows.locator(".std-import-diff")).toContainText("更新前为「基础词根」");
  await page.getByRole("button", { name: "错误 1", exact: true }).click();
  await expect(rows).toContainText("缺少中文名");
  await expect(page.getByText(/筛选只影响预览.*共 2 条/)).toBeVisible();
  await page.getByRole("button", { name: "确认导入" }).click();
  await expect.poll(() => imports[0]?.map(item => item.abbr)).toEqual(["base", "amt"]);
});
