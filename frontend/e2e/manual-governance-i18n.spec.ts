import { expect, test } from "@playwright/test";
import { observeLocaleSwitch } from "./fixtures/locale-switch";

test.beforeEach(async ({ page }) => {
  test.skip(process.env["VITE_API_MODE"] !== "remote", "Governance registration uses the remote API.");
  await page.route(url => url.pathname.startsWith("/api/"), async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/me") return route.fulfill({ json: { data: {
      role: "admin", user: "admin", permissions: ["code_table:read", "code_table:write", "asset:read", "lineage:read", "operation_log:read"],
    } } });
    if (path === "/api/public-catalog/config") return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
    if (path === "/api/manual-code-tables/registrations/page") return route.fulfill({ json: {
      items: [], total: 0, page: 1, pageSize: 20,
      stats: { total: 0, enabled: 0, disabled: 0, styleCount: 0, bound: 0, legacy: 0, standards: 0 },
      facets: { styleTotal: 0, statusTotal: 0, styles: {}, statuses: { enabled: 0, disabled: 0 } },
    } });
    return route.fulfill({ json: { items: [], hasMore: false } });
  });
});

test("Remote: governance registration keeps its draft, validation and asset search across language changes", async ({ page }) => {
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.goto("/code-table-maintenance");
  await page.getByRole("button", { name: "登记物理资产", exact: true }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("查找数仓资产").fill("prod.dim_地区");
  await dialog.getByRole("combobox", { name: "码表分类" }).click();
  await page.getByRole("option", { name: "业务码表" }).click();
  await dialog.getByRole("combobox", { name: "维护方式" }).click();
  await page.getByRole("option", { name: "待核实" }).click();
  await dialog.getByLabel("码表用途").fill("业务枚举 / V2");
  await dialog.getByRole("button", { name: "确认保存" }).click();
  await expect(dialog.getByRole("alert")).toHaveText("请填写操作原因。");
  await page.waitForLoadState("networkidle");
  await switchLocale("en-US", async () => {
    await expect(dialog.getByRole("heading", { name: "Register physical asset" })).toBeVisible();
    await expect(dialog.getByRole("alert")).toHaveText("Enter a reason for this change.");
    await expect(dialog.getByRole("combobox", { name: "Code table classification" })).toContainText("Business code table");
    await expect(dialog.getByRole("combobox", { name: "Maintenance source" })).toContainText("Pending verification");
    await expect(dialog.getByLabel("Code table purpose")).toHaveValue("业务枚举 / V2");
    await expect(dialog.getByLabel("Find a warehouse asset")).toHaveValue("prod.dim_地区");
  }, { modalOpen: true });
});

test("Remote: candidate classification switches language and preserves unknown history codes", async ({ page }) => {
  const candidate = {
    key: "region", sourceTable: "dim_地区", sourceAssetId: 1, relationCount: 0, reviewState: "CONFIRMED",
    version: 2, canConfirm: true, classification: "STATIC_REFERENCE", evidenceRevision: "rev-2",
  };
  await page.route(url => url.pathname.startsWith("/api/reference-candidates"), route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/decision")) return route.fulfill({ json: { data: {} } });
    if (path.endsWith("/history")) return route.fulfill({ json: { data: { total: 1, items: [
      { version: 1, classification: "LEGACY_REFERENCE", reason: "历史原因", actor: "admin", assetId: 1 },
    ] } } });
    if (path.endsWith("/region")) return route.fulfill({ json: { data: { ...candidate, evidence: [] } } });
    return route.fulfill({ json: { data: { items: [candidate], total: 1, state: "READY", scope: null } } });
  });
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.goto("/code-table-maintenance");
  await page.getByRole("button", { name: "静态来源候选" }).click();
  await page.getByRole("button", { name: candidate.sourceTable }).click();
  await expect(page.getByText(/静态参考表/)).toBeVisible();
  await page.getByRole("button", { name: "治理历史" }).click();
  await expect(page.getByRole("button", { name: /版本 1 · LEGACY_REFERENCE/ })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await switchLocale("en-US", async () => {
    await expect(page.getByText(/Confirmed · Static reference table/)).toBeVisible();
    await expect(page.getByRole("button", { name: /Version 1 · LEGACY_REFERENCE/ })).toBeVisible();
  });
  await page.getByRole("button", { name: "Confirm classification" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("combobox", { name: "Source classification" }).click();
  await page.getByRole("option", { name: "External input" }).click();
  await dialog.getByLabel("Reason for the decision").fill("人工核实");
  const decision = page.waitForRequest(request => request.url().endsWith("/region/decision") && request.method() === "PUT");
  await dialog.getByRole("button", { name: "Confirm and save" }).click();
  expect((await decision).postDataJSON()).toMatchObject({ classification: "EXTERNAL_INPUT", reason: "人工核实" });
});
