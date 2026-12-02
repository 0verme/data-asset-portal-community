import { expect, test } from "@playwright/test";

test("the Remote comparison graph obeys the upstream filter and selects the same public evidence", async ({
  page,
}) => {
  test.skip(process.env["DAP_LINEAGE_REMOTE_E2E"] !== "1", "Requires the real fixture service");
  await page.goto("/lineage");
  await page.getByRole("button", { name: "依赖对账", exact: true }).click();
  const panel = page.locator(".rec-panel");
  await expect(panel.locator(".impact-summary strong").first()).toHaveText("29");
  await panel.locator(".rec-filters input").first().fill("DWD.DWD_TRADE_ORDER");
  await panel.getByRole("button", { name: "DWD.DWD_TRADE_ORDER", exact: true }).first().click();
  await panel.locator(".rec-filters input").nth(1).fill("ONLINE_ORDER");
  await panel.getByRole("button", { name: "差异叠加图" }).click();
  const paths = panel.locator("lineage-viewer path.edge");
  await expect(paths).toHaveCount(1);
  await expect(paths).toHaveAttribute("data-edge-source", "ODS.ONLINE_ORDER");
  await expect(paths).toHaveAttribute("part", "edge edge-match");
  await expect(panel.locator(".rec-table tbody tr")).toHaveCount(1);
  await panel.locator(".rec-table tbody").getByRole("button", { name: "关系证据" }).press("Enter");
  const witness = panel.locator(".rec-witness");
  await expect(witness).toContainText("MATCH");
  await expect(witness).toContainText("高级来源证据仅向授权管理员开放");
  await expect(witness.getByRole("link")).toHaveAttribute(
    "href",
    /data-warehouse\/DWD_TRADE_ORDER\?assetId=/,
  );
});
