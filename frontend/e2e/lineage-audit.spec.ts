import { expect, test } from "@playwright/test";

test("Remote audit filters retain the current authorized query when an older request completes", async ({ page }) => {
  test.skip(process.env["DAP_LINEAGE_REMOTE_E2E"] !== "1", "Requires the materialized retail snapshot");
  await page.goto("/lineage");
  await page.getByRole("button", { name: "血缘审计", exact: true }).click();
  const panel = page.locator(".audit-panel");
  const rows = panel.locator("tbody tr");
  await expect(rows).toHaveCount(8);
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  let pending!: () => void;
  const started = new Promise<void>((resolve) => { pending = resolve; });
  await page.route("**/api/lineage/audit/issues?**", async route => {
    if (new URL(route.request().url()).searchParams.get("search") !== "FIXTURE_AUDIT_CYCLE") {
      await route.continue();
      return;
    }
    const response = await route.fetch();
    pending();
    await gate;
    await route.fulfill({ response }).catch(() => {});
  });
  const search = panel.getByRole("textbox", { name: "搜索原始作业标识或目标表" });
  try {
    await search.fill("FIXTURE_AUDIT_CYCLE");
    await started;
    await search.fill("FIXTURE_AUDIT_EMPTY");
    await expect(rows).toHaveCount(1);
    await expect(rows.first()).toContainText("静态恒空查询");
  } finally {
    release();
  }
  await rows.first().getByRole("button").click();
  await expect(panel.locator(".audit-witness")).toContainText("retail-audit-active-001");
  await expect(panel.locator(".audit-witness code")).toHaveText(["FIXTURE_AUDIT_EMPTY", /^[a-f0-9]{64}$/]);
  await expect(rows.first()).toContainText("检查订单提取的空结果");
  await expect(rows.first().locator("[title=FIXTURE_AUDIT_EMPTY]")).toHaveText("检查订单提取的空结果");
  await expect(rows.first()).not.toContainText("FIXTURE_AUDIT_EMPTY");
});

test("Remote audit filters can be corrected after the API rejects a query", async ({ page }) => {
  test.skip(process.env["DAP_LINEAGE_REMOTE_E2E"] !== "1", "Requires the materialized retail snapshot");
  await page.goto("/lineage");
  await page.getByRole("button", { name: "血缘审计", exact: true }).click();
  const panel = page.locator(".audit-panel");
  const rows = panel.locator("tbody tr");
  await expect(rows).toHaveCount(8);
  const severity = panel.getByRole("textbox", { name: "风险等级" });
  const rejected = page.waitForResponse(response =>
    new URL(response.url()).pathname.endsWith("/audit/issues") && response.status() === 422,
  );
  await severity.fill("HIGH ");
  await rejected;
  await expect(panel.getByRole("alert")).toBeVisible();
  await expect(severity).toBeEditable();
  await severity.fill("HIGH");
  await expect(rows).toHaveCount(3);
  await expect(panel.getByRole("alert")).toHaveCount(0);
  await severity.clear();
  await expect(rows).toHaveCount(8);
});
