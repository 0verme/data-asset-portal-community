import { expect, test, type Page } from "@playwright/test";

const emptyReferencePage = { items: [], page: 1, pageSize: 20, total: 0 };

async function setMockAuth(page: Page, mode: "guest" | "admin"): Promise<void> {
  await page.addInitScript((authMode) => {
    localStorage.removeItem("dap_auth");
    if (authMode === "guest") return;
    localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin", name: "管理员" }));
  }, mode);
}

async function mockRemoteApiAssetApi(page: Page): Promise<{
  postCount: () => number;
  submittedPayloads: () => Record<string, unknown>[];
}> {
  let posts = 0;
  const submittedPayloads: Record<string, unknown>[] = [];
  await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
    const request = route.request();
    const pathname = new URL(request.url()).pathname.replace(/^\/api/, "");
    if (pathname === "/auth/me") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ data: { role: "admin", user: "admin", name: "管理员", permissions: ["api_asset:read", "api_asset:write"] } }),
      });
      return;
    }
    if (pathname === "/assets/references/tables" || pathname === "/indicators/references/items") {
      return route.fulfill({ json: emptyReferencePage });
    }
    if (pathname === "/api-assets/systems") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [{ id: 3, code: "ORDER_CENTER", name: "订单中心", short_name: "订单", type: "business", status: "enabled" }] }),
      });
      return;
    }
    if (pathname === "/api-assets" && request.method() === "POST") {
      posts += 1;
      const payload = request.postDataJSON() as Record<string, unknown>;
      submittedPayloads.push(payload);
      if (posts === 1) {
        await route.fulfill({
          status: 422,
          contentType: "application/json",
          body: JSON.stringify({
            error: {
              code: "API_ASSET_VALIDATION_FAILED",
              message: "API asset validation failed",
              details: [
                { field: "params[0]", message: "required fields are invalid" },
                { field: "name", message: "name is required" },
              ],
            },
          }),
        });
        return;
      }
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ message: "API asset created", data: payload }),
      });
      return;
    }
    if (pathname === "/api-assets/page" && request.method() === "GET") {
      await route.fulfill({ json: { items: [], total: 0, page: 1, pageSize: 20, facets: { status: {}, method: {}, downstreamSystemId: {} }, stats: { total: 0 } } });
      return;
    }
    if (pathname === "/api-assets" && request.method() === "GET") {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [] }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [] }) });
  });
  return {
    postCount: () => posts,
    submittedPayloads: () => submittedPayloads,
  };
}

test("guest api asset list stays read-only and opens the detail view", async ({ page }) => {
  await setMockAuth(page, "guest");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/api-assets?view=list");

  await expect(page.locator(".page-title")).toContainText("API 资产", { timeout: 20_000 });
  const row = page.locator("table.dt tbody tr").filter({ hasText: "PRODUCT_QUERY" }).first();
  await expect(row).toBeVisible();
  await expect(page.getByRole("button", { name: "新增 API" })).toHaveCount(0);

  await row.getByRole("button").first().click();
  await expect(page).toHaveURL(/\/api-assets\/PRODUCT_QUERY$/);
  await expect(page.getByText("商品详情查询 API").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "编辑" })).toHaveCount(0);
});

test("disabled anonymous catalog defers API detail reads until login grants catalog access", async ({ page }) => {
  let authenticated = false;
  const detailAccessStates: boolean[] = [];
  const item = {
    code: "PROTECTED_API", name: "受保护的 API 资产", method: "GET", path: "/protected", version: "v1",
    systemId: 1, downstreamSystemId: 1, downstreamSystemName: "业务系统", downstreamSystemShortName: "业务",
    type: "query", status: "enabled", ownerDept: "测试", ownerName: "测试", maintainerName: "测试",
    description: "synthetic", remark: "", params: [], responseFields: [], relations: [], updatedBy: "test", updatedAt: "2026-11-05",
  };
  await page.addInitScript(() => {
    localStorage.removeItem("dap_auth");
    sessionStorage.removeItem("dap_auth");
  });
  await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/auth/me") {
      return authenticated
        ? route.fulfill({ json: { data: { role: "admin", user: "operator", name: "测试管理员", permissions: ["api_asset:read", "api_asset:write"] } } })
        : route.fulfill({ status: 401, json: { message: "anonymous" } });
    }
    if (path === "/api/public-catalog/config") return route.fulfill({ json: { profile: "disabled", exportEnabled: false } });
    if (path === "/api/auth/login" && request.method() === "POST") {
      authenticated = true;
      return route.fulfill({ json: { data: { role: "admin", user: "operator", name: "测试管理员", permissions: ["api_asset:read", "api_asset:write"] } } });
    }
    if (path === "/api/api-assets/PROTECTED_API" && request.method() === "GET") {
      detailAccessStates.push(authenticated);
      return authenticated
        ? route.fulfill({ json: { data: item } })
        : route.fulfill({ status: 403, json: { error: { message: "catalog access disabled" } } });
    }
    if (path === "/api/api-assets/page") {
      return route.fulfill({ json: { items: [item], total: 1, page: 1, pageSize: 20, facets: { status: { enabled: 1 }, method: { GET: 1 }, downstreamSystemId: { "1": 1 } }, stats: { total: 1 } } });
    }
    if (path === "/api/api-assets/systems" || path === "/api/api-assets/downstream-systems") {
      return route.fulfill({ json: { items: [{ id: 1, code: "BUSINESS", name: "业务系统", short_name: "业务", type: "business", status: "enabled" }] } });
    }
    if (path === "/api/system/menus") return route.fulfill({ json: { items: [] } });
    return route.fulfill({ json: { items: [] } });
  });

  await page.goto("/api-assets/PROTECTED_API");
  await expect(page.getByText("匿名目录访问已关闭")).toBeVisible({ timeout: 20_000 });
  expect(detailAccessStates).toEqual([]);

  await page.getByRole("button", { name: "登录后继续" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByPlaceholder("请输入管理员账号").fill("operator");
  await dialog.getByPlaceholder("请输入密码").fill("test-password");
  await dialog.getByRole("button", { name: "登录", exact: true }).click();

  await expect(page.getByText(item.name, { exact: true }).first()).toBeVisible({ timeout: 20_000 });
  expect(detailAccessStates).toEqual([true]);
});

test("API asset validation blocks an empty form and focuses the first missing field", async ({ page }) => {
  test.setTimeout(60_000);
  const api = await mockRemoteApiAssetApi(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/api-assets/new");
  await expect(page.getByRole("heading", { name: "新增 API" })).toBeVisible({ timeout: 20_000 });

  const codeInput = page.getByLabel("API 编码");
  await page.getByRole("button", { name: "保存" }).click();

  await expect(codeInput).toHaveAttribute("aria-invalid", "true");
  await expect(page.getByLabel("API 名称")).toHaveAttribute("aria-invalid", "true");
  await expect(page.getByRole("alert")).toContainText("API 编码");
  await expect(page.getByRole("alert")).toContainText("下游调用系统");
  await expect.poll(() => api.postCount()).toBe(0);
  await expect(codeInput).toBeFocused();
});

test("API asset validation locates overlong text without sending or clearing it", async ({ page }) => {
  const api = await mockRemoteApiAssetApi(page);
  await page.goto("/api-assets/new");
  await page.getByLabel("API 编码").fill("LENGTH_API");
  await page.getByLabel("API 名称").fill("长度测试");
  await page.getByLabel("请求路径").fill("/items");
  await page.getByLabel("归属部门").fill("原部门");
  await page.getByLabel("负责人").fill("原负责人");
  await page.locator(".system-picker select").selectOption("3");
  const description = page.getByLabel("说明", { exact: true });
  const value = "字".repeat(2001);
  await description.fill(value);
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(description).toBeFocused();
  await expect(description).toHaveAttribute("aria-invalid", "true");
  await expect(description).toHaveAccessibleDescription("说明不能超过 2000 个字符。");
  await expect(description).toHaveValue(value);
  expect(api.postCount()).toBe(0);
});

test("API asset validation edit saves the selected system and child options on reopening", async ({ page }) => {
  await setMockAuth(page, "admin");
  let item = {
    code: "REBIND_API", name: "关联测试", method: "HEAD", path: "/items", version: "legacy-v",
    systemId: 8, downstreamSystemId: 8, downstreamSystemName: "停用系统", downstreamSystemShortName: "旧",
    type: "legacy-custom", status: "archived", ownerDept: "原部门", ownerName: "原负责人",
    maintainerName: "", description: "", remark: "", relations: [],
    params: [{ name: "id", in: "query", dataType: "custom", required: false, description: "", example: "old" }],
    responseFields: [{ name: "result", dataType: "custom", description: "", example: "old-response" }],
  };
  let saved = false;
  let saveCount = 0;
  let releaseSave!: () => void;
  const saveGate = new Promise<void>((resolve) => { releaseSave = resolve; });
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (!path.startsWith("/api/")) return route.continue();
    if (path === "/api/assets/references/tables" || path === "/api/indicators/references/items") {
      return route.fulfill({ json: emptyReferencePage });
    }
    if (path === "/api/auth/me") return route.fulfill({ json: { data: { role: "admin", user: "tester", permissions: ["api_asset:read", "api_asset:write"] } } });
    if (path === "/api/public-catalog/config") return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
    if (path === "/api/api-assets/systems") return route.fulfill({ json: { items: [
      { id: 8, name: "停用系统", short_name: "旧", status: "disabled" },
      { id: 3, name: "订单中心", short_name: "订单", status: "enabled" },
    ] } });
    if (path === "/api/api-assets/page") return route.fulfill({ json: {
      items: [item], total: 1, page: 1, pageSize: 20,
      facets: { status: { enabled: 1 }, method: { HEAD: 1 }, downstreamSystemId: { "8": 1 } }, stats: { total: 1 },
    } });
    if (path === "/api/api-assets/REBIND_API" && route.request().method() === "GET") return route.fulfill({ json: { data: item } });
    if (route.request().method() === "PUT") {
      saveCount += 1;
      item = route.request().postDataJSON();
      saved = true;
      await saveGate;
      return route.fulfill({ json: { data: item } });
    }
    return route.fulfill({ json: { items: path === "/api/api-assets" ? [item] : [] } });
  });
  await page.goto("/api-assets/REBIND_API/edit");
  await expect(page.getByLabel("请求方式")).toHaveText("HEAD");
  await expect(page.getByRole("status").filter({ hasText: "未知历史状态：archived" })).toBeVisible();
  await page.getByRole("combobox", { name: "选择有效的 API 状态" }).click();
  await page.getByRole("option", { name: "启用", exact: true }).click();
  await expect(page.locator(".system-picker select")).toHaveValue("8");
  await page.getByLabel("搜索系统名称或简称").fill("订单");
  await expect(page.locator('.system-picker option[value="8"]')).toHaveCount(1);
  await page.locator(".system-picker select").selectOption("3");
  const params = page.locator("table.mobile-edit-table").first();
  await params.getByRole("checkbox", { name: "第 1 行必填" }).check();
  await params.getByLabel("第 1 行示例").fill("new-param");
  await page.locator("table.mobile-edit-table").nth(1).getByLabel("第 1 行示例").fill("new-response");
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect.poll(() => saved).toBe(true);
  await expect(page.getByRole("button", { name: "保存中...", exact: true })).toBeDisabled();
  await expect(page.getByRole("button", { name: "取消", exact: true })).toBeDisabled();
  expect(saveCount).toBe(1);
  releaseSave();
  await expect(page.locator(".form-card")).toHaveCount(0);
  expect(item).toMatchObject({ systemId: 3, downstreamSystemId: 3, type: "legacy-custom", method: "HEAD",
    params: [{ required: true, example: "new-param", dataType: "custom" }],
    responseFields: [{ example: "new-response" }],
  });
  await page.goto("/api-assets/REBIND_API/edit");
  await expect(page.locator(".system-picker select")).toHaveValue("3");
  await expect(params.getByRole("checkbox", { name: "第 1 行必填" })).toBeChecked();
  await expect(params.getByLabel("第 1 行示例")).toHaveValue("new-param");
});

test("API asset validation preserves 422 details, row context, and retry values", async ({ page }) => {
  test.setTimeout(60_000);
  const api = await mockRemoteApiAssetApi(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/api-assets/new");
  await expect(page.getByRole("heading", { name: "新增 API" })).toBeVisible({ timeout: 20_000 });

  await page.getByLabel("API 编码").fill("ORDER_QUERY");
  await page.getByLabel("API 名称").fill("订单查询");
  await page.getByLabel("请求路径").fill("/orders");
  await page.getByLabel("归属部门").fill("数据平台");
  await page.getByLabel("负责人").fill("维护人");
  await page.locator(".system-picker select").selectOption("3");

  const paramsTable = page.locator("table.mobile-edit-table").nth(0);
  await page.getByRole("button", { name: "+ 添加" }).nth(0).click();
  await paramsTable.getByRole("textbox", { name: "第 1 行名称" }).fill("orderId");
  const responseTable = page.locator("table.mobile-edit-table").nth(1);
  await page.getByRole("button", { name: "+ 添加" }).nth(1).click();
  await responseTable.getByRole("textbox", { name: "第 1 行名称" }).fill("orderId");

  await page.getByRole("button", { name: "保存" }).click();
  await expect(page.getByLabel("API 名称")).toHaveAttribute("aria-invalid", "true");
  await expect(page.getByRole("alert")).toContainText("API 资产校验未通过");
  await expect(page.getByRole("alert")).toContainText("请求参数第 1 行");
  await expect(page.getByText("第 1 行内容未通过服务端校验，请检查名称、位置和类型。")).toBeVisible();
  await expect(page.getByLabel("API 编码")).toHaveValue("ORDER_QUERY");
  await expect(page.getByLabel("API 名称")).toHaveValue("订单查询");
  await expect(page.getByLabel("请求路径")).toHaveValue("/orders");
  await expect(paramsTable.getByRole("textbox", { name: "第 1 行名称" })).toHaveValue("orderId");
  await expect(paramsTable.getByRole("textbox", { name: "第 1 行名称" })).toBeFocused();
  await expect.poll(() => api.postCount()).toBe(1);

  await page.getByLabel("API 名称").fill("订单查询（已修正）");
  await expect(page.getByText("请输入 API 名称。", { exact: true })).toHaveCount(0);
  await expect(page.getByText("第 1 行内容未通过服务端校验，请检查名称、位置和类型。")).toBeVisible();
  await paramsTable.getByRole("textbox", { name: "第 1 行名称" }).fill("order_id");
  await expect(page.getByText("第 1 行内容未通过服务端校验，请检查名称、位置和类型。")).toHaveCount(0);

  await page.getByRole("button", { name: "保存" }).click();
  await expect.poll(() => api.postCount()).toBe(2);
  expect(api.submittedPayloads()).toHaveLength(2);
  expect(api.submittedPayloads()[1]).toMatchObject({
    code: "ORDER_QUERY",
    name: "订单查询（已修正）",
    path: "/orders",
    ownerDept: "数据平台",
    ownerName: "维护人",
    systemId: 3,
    downstreamSystemId: 3,
    params: [{ name: "order_id", in: "query", dataType: "string" }],
    responseFields: [{ name: "orderId", dataType: "string" }],
  });
  await expect(page.locator(".page-title")).toContainText("API 资产");
  await expect(page.locator(".form-card")).toHaveCount(0);
});

test("admin api asset editor uses adapter controls and row editing", async ({ page }) => {
  await setMockAuth(page, "admin");
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/api-assets/new");

  await expect(page.getByRole("heading", { name: "新增 API" })).toBeVisible({ timeout: 20_000 });

  const codeInput = page.getByLabel("API 编码");
  await expect(codeInput).toHaveClass(/dap-ui-input/);
  await expect(codeInput).toHaveClass(/inp/);

  await expect(page.getByRole("combobox", { name: "请求方式" })).toHaveText("GET");
  await expect(page.getByLabel("说明")).toHaveClass(/dap-ui-textarea/);
  await expect(page.getByLabel("备注")).toHaveClass(/dap-ui-textarea/);

  await expect(page.getByLabel("搜索系统名称或简称")).toHaveClass(/dap-ui-input/);
  await expect(page.locator(".system-picker select")).toBeVisible();

  const paramsTable = page.locator("table.mobile-edit-table").first();
  const paramRows = paramsTable.locator("tbody tr");
  const initial = await paramRows.count();
  const addButton = page.getByRole("button", { name: "+ 添加" }).first();
  await addButton.click();
  await expect(paramRows).toHaveCount(initial + 1);
  const rowNameInput = paramRows.last().locator("input").first();
  await expect(rowNameInput).toHaveClass(/dap-ui-input/);
  await paramRows.last().getByRole("button", { name: "删除" }).click();
  await expect(paramRows).toHaveCount(initial);

  await codeInput.fill("API_E2E");
  await page.getByRole("button", { name: "取消", exact: true }).click();
  await expect(page.locator(".page-title")).toContainText("API 资产");
});

test("API asset list refreshes keep unsaved editor drafts mounted", async ({ page }) => {
  const item = {
    code: "DRAFT_API", name: "Original API name", method: "GET", path: "/draft", version: "v1",
    systemId: 1, downstreamSystemId: 1, downstreamSystemName: "业务系统", downstreamSystemShortName: "业务",
    type: "query", status: "enabled", ownerDept: "测试", ownerName: "测试", maintainerName: "测试",
    description: "synthetic", remark: "", params: [], responseFields: [], relations: [], updatedBy: "test", updatedAt: "2026-11-05",
  };
  let releaseRefresh: (() => void) | undefined;
  let observeRefresh: (() => void) | undefined;
  const refreshStarted = new Promise<void>((resolve) => { observeRefresh = resolve; });
  const refreshGate = new Promise<void>((resolve) => { releaseRefresh = resolve; });
  await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (path === "/api/assets/references/tables" || path === "/api/indicators/references/items") {
      return route.fulfill({ json: emptyReferencePage });
    }
    if (path === "/api/auth/me") return route.fulfill({ json: { data: { role: "admin", user: "operator", name: "测试管理员", permissions: ["api_asset:read", "api_asset:write"] } } });
    if (path === "/api/public-catalog/config") return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
    if (path === "/api/api-assets/DRAFT_API" && request.method() === "GET") return route.fulfill({ json: { data: item } });
    if (path === "/api/api-assets/page") {
      if (url.searchParams.get("method") === "POST") {
        observeRefresh?.();
        await refreshGate;
      }
      return route.fulfill({ json: { items: [item], total: 1, page: 1, pageSize: 20, facets: { status: { enabled: 1 }, method: { GET: 1, POST: 1 }, downstreamSystemId: { "1": 1 } }, stats: { total: 1 } } });
    }
    if (path === "/api/api-assets/systems" || path === "/api/api-assets/downstream-systems") {
      return route.fulfill({ json: { items: [{ id: 1, code: "BUSINESS", name: "业务系统", short_name: "业务", type: "business", status: "enabled" }] } });
    }
    if (path === "/api/system/menus") return route.fulfill({ json: { items: [] } });
    return route.fulfill({ json: { items: [] } });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/api-assets/DRAFT_API/edit");
  await expect(page.getByRole("heading", { name: "编辑 API" })).toBeVisible({ timeout: 20_000 });
  const name = page.getByLabel("API 名称");
  await name.fill("Unsaved API draft");
  await page.locator(".side-group").filter({ hasText: "请求方式" }).getByRole("button", { name: /POST/ }).click();

  try {
    await refreshStarted;
    await expect(page.getByRole("heading", { name: "编辑 API" })).toBeVisible();
    await expect(name).toHaveValue("Unsaved API draft");
  } finally {
    releaseRefresh?.();
  }
  await expect(name).toHaveValue("Unsaved API draft");
});

test("API asset validation uses saved references on detail and pages the two pickers independently", async ({ page }) => {
  const historical = [
    { type: "table", targetCode: "old_table", targetName: "历史表" },
    { type: "indicator", targetCode: "OLD_INDEX", targetName: "旧指标" },
    { type: "system", targetCode: "S1", targetName: "旧系统" },
  ];
  const item = {
    code: "REF_API", name: "分页校验", method: "GET", path: "/items", version: "v1", type: "query",
    systemId: 3, downstreamSystemId: 3, downstreamSystemName: "订单中心", downstreamSystemShortName: "订单",
    status: "enabled", ownerDept: "数据部", ownerName: "负责人", maintainerName: "维护人", remark: "",
    params: [], responseFields: [], relations: historical,
  };
  const tables = Array.from({ length: 22 }, (_, i) => ({
    assetId: i + 1, tableName: i < 20 ? `table_${i}` : "transactions", tableCn: `订单${i}`,
    schemaName: `area_${i}`, qualifiedName: `area_${i}.transactions`, domain: "", layer: "DWD",
  }));
  // A masked identifier cannot be saved verbatim in a name-based API relation.
  tables[0]!.tableName = "prefix_[已隐藏]";
  tables[1]!.tableName = "[已隐藏]";
  tables[2]!.tableCn = "[已隐藏]";
  const indicators = Array.from({ length: 21 }, (_, i) => ({
    indicatorId: `METRIC_${i}`, indicatorName: `指标${i}`, path: "", dimension: "",
  }));
  const requests: string[] = [];
  const searches: string[] = [];
  let saved: unknown;
  let releaseSave!: () => void;
  const saving = new Promise<void>(resolve => { releaseSave = resolve; });
  let failIndicator = true;
  let failSecondPage = true;
  const pageSizes: number[] = [];
  let finishSlow!: () => void;
  const slow = new Promise<void>((resolve) => { finishSlow = resolve; });
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const req = route.request();
    const { pathname, searchParams } = new URL(req.url());
    if (/^\/api\/(assets|indicators)(\/|$)/.test(pathname)) requests.push(pathname);
    const envelope = (data: unknown) => route.fulfill({ json: data });
    switch (pathname) {
      case "/api/auth/me":
        return envelope({ data: { role: "admin", user: "tester", permissions: ["api_asset:read", "api_asset:write", "asset:read", "indicator:read"] } });
      case "/api/system/public-config": return envelope({ data: { site: {} } });
      case "/api/public-catalog/config": return envelope({ profile: "internal", exportEnabled: false });
      case "/api/api-assets/systems":
        return envelope({ items: [{ id: 3, name: "订单中心", short_name: "订单", status: "enabled" }] });
      case "/api/api-assets/page":
        return envelope({ items: [item], total: 1, page: 1, pageSize: 20, stats: { total: 1 },
          facets: { status: { enabled: 1 }, method: { GET: 1 }, downstreamSystemId: { "3": 1 } } });
      case "/api/api-assets/REF_API":
        if (req.method() === "PUT") {
          saved = req.postDataJSON().relations;
          await saving;
        }
        return envelope({ data: item });
      case "/api/assets/references/tables":
      case "/api/indicators/references/items": {
        const isTable = pathname.startsWith("/api/assets/");
        const number = Number(searchParams.get("page"));
        const pageSize = Number(searchParams.get("pageSize"));
        pageSizes.push(pageSize);
        if (pageSize === 100) return envelope({ items: [null], page: number, pageSize, total: 1 });
        expect(pageSize).toBe(20);
        const keyword = searchParams.get("keyword") || "";
        if (isTable && number === 2 && failSecondPage) {
          failSecondPage = false;
          return route.fulfill({ status: 503, json: { error: { message: "第二页暂时不可用" } } });
        }
        if (!isTable && failIndicator) {
          failIndicator = false;
          return route.fulfill({ status: 503, json: { error: { message: "稍后再试" } } });
        }
        if (keyword) {
          searches.push(keyword);
          expect(number).toBe(1);
        }
        if (keyword === "slow") await slow;
        const rows = !isTable ? indicators : keyword === "area_21" ? tables.slice(21)
          : keyword === "none" ? [] : tables;
        return envelope({ page: number, pageSize, total: rows.length, items: rows.slice((number - 1) * pageSize, number * pageSize) });
      }
      default: return envelope({ items: [] });
    }
  });
  await page.goto("/api-assets/REF_API");
  await expect(page.locator(".report-ref-chip-text")).toHaveText(["old_table", "OLD_INDEX"]);
  await page.waitForLoadState("networkidle");
  expect(requests).toEqual([]);
  await expect(page.locator(".report-picker input, .report-picker button")).toHaveCount(0);
  await expect(page.getByText("历史表", { exact: true })).toBeVisible();
  await expect(page.getByText("旧指标", { exact: true })).toBeVisible();

  await page.goto("/api-assets/REF_API/edit");
  const first = page.locator(".report-picker").filter({ has: page.getByRole("textbox", { name: "搜索关联表" }) });
  const second = page.locator(".report-picker").filter({ has: page.getByRole("textbox", { name: "搜索关联指标" }) });
  await expect(first.locator(".report-picker-item")).toHaveCount(20);
  await expect(first.getByRole("button", { name: /prefix_/ })).toBeDisabled();
  await expect(first.getByRole("button", { name: /prefix_/ })).toContainText("标识已脱敏");
  await expect(first.getByRole("button", { name: /area_1\.transactions/ })).toBeDisabled();
  await expect(first.getByRole("button", { name: /area_2\.transactions/ })).toBeEnabled();
  await expect(second.getByRole("alert")).toContainText("稍后再试");
  const tablePath = "/api/assets/references/tables";
  const indicatorPath = "/api/indicators/references/items";
  expect(requests.slice().sort()).toEqual([tablePath, indicatorPath]);
  await second.getByRole("button", { name: "重试加载关联资产" }).click();
  await expect(second.locator(".report-picker-item")).toHaveCount(20);
  expect(requests.filter(path => path === tablePath)).toHaveLength(1);
  await first.getByRole("button", { name: "下一页" }).click();
  await expect(first.getByRole("alert")).toContainText("第二页暂时不可用");
  await first.getByRole("button", { name: "上一页", exact: true }).click();
  await expect(first.locator(".report-picker-item")).toHaveCount(20);
  const size = first.getByRole("combobox", { name: "每页条数" });
  await size.click();
  await page.getByRole("option", { name: "100", exact: true }).click();
  await expect(first.getByRole("alert")).toContainText("关联资产分页数据格式无效");
  await expect(size).toBeEnabled();
  await size.click();
  await page.getByRole("option", { name: "20", exact: true }).click();
  await expect(first.locator(".report-picker-item")).toHaveCount(20);
  await first.getByRole("button", { name: "下一页" }).click();
  await expect(first.locator(".report-picker-item")).toHaveCount(2);
  await expect(first.getByRole("button", { name: /area_20/ })).toBeVisible();
  await first.getByRole("button", { name: /area_21/ }).press("Enter");
  await expect(first.getByRole("button", { name: /area_20/ })).toBeDisabled();
  await second.getByRole("button", { name: "下一页" }).click();
  await second.getByRole("button", { name: /METRIC_20/ }).click();
  await expect(first.locator(".report-ref-chip-text")).toHaveText(["old_table", "transactions"]);
  const input = first.getByRole("textbox");
  try {
    await input.fill("slow");
    await expect.poll(() => searches).toEqual(["slow"]);
    await input.fill("area_21");
    await expect(first.locator(".report-picker-item")).toHaveCount(1);
  } finally {
    finishSlow();
  }
  await page.waitForLoadState("networkidle");
  await expect(first.locator(".report-picker-item")).toHaveCount(1);
  await expect(first.locator(".report-picker-item")).toContainText("area_21");
  await input.fill("none");
  await expect(first.getByText("未找到关联表")).toBeVisible();
  await expect(first.locator(".report-ref-chip-text")).toHaveText(["old_table", "transactions"]);
  expect(searches).toEqual(["slow", "area_21", "none"]);
  expect(requests.filter(path => path === tablePath)).toHaveLength(9);
  expect(requests.filter(path => path === indicatorPath)).toHaveLength(3);
  expect(requests).toHaveLength(12);
  expect(pageSizes.filter(size => size !== 20)).toEqual([100]);
  await page.getByRole("button", { name: "保存", exact: true }).click();
  try {
    await expect(input).toBeDisabled();
    await expect(second.getByRole("textbox")).toBeDisabled();
    await expect.poll(() => saved).toEqual([
      historical[0], { type: "table", targetCode: "transactions", targetName: "订单21" },
      historical[1], { type: "indicator", targetCode: "METRIC_20", targetName: "指标20" },
      historical[2],
    ]);
  } finally {
    releaseSave();
  }
  await expect(page.locator(".form-card")).toHaveCount(0);
});
