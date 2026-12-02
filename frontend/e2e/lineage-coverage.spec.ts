import { expect, test } from "@playwright/test";

test("coverage uses the rebuilt denominator and keeps audit and business snapshots separate", async ({ page }) => {
  test.skip(process.env["DAP_LINEAGE_REMOTE_E2E"] !== "1", "Requires the real fixture service");
  await page.goto("/lineage");
  await page.getByRole("button", { name: "血缘审计", exact: true }).click();
  await page.getByRole("button", { name: "解析覆盖", exact: true }).click();
  const panel = page.locator(".lineage-coverage");
  await expect(panel.locator(".cov-rate strong")).toHaveText("0%");
  await expect(panel.locator(".cov-summary dd")).toHaveText(["1", "1", "0"]);
  await expect(panel).toContainText("本次仅观察增量重建程序");
  await expect(panel).toContainText("coverage-fixture-rebuilt");
  await expect(panel).toContainText("SQL_ARGUMENT_DYNAMIC");
  await expect(panel.locator(".cov-fields").last()).toContainText("7");
  await page.getByRole("button", { name: "问题清单", exact: true }).click();
  await expect(panel).toHaveCount(0);
});
