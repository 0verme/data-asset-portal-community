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
        json: { inserted: items.length, updated: 0, items: roots },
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
