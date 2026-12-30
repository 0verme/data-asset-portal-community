import { expect, test } from "@playwright/test";
import type { LineageViewerElement } from "lineage-viewer";
import type { Evidence, Rows } from "../src/api/reconciliation";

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
  await expect(paths).toHaveAttribute("data-edge-target", "DWD.DWD_TRADE_ORDER");
  await expect(paths).toHaveAttribute("part", "edge edge-match");
  // The comparison queries upstream dependencies, but the arrows still flow left to right.
  const card = (id: string) => panel.locator(`lineage-viewer [data-node-id="${id}"]`);
  const source = await card("ODS.ONLINE_ORDER").locator('[part~="node-surface"]').boundingBox();
  const target = await card("DWD.DWD_TRADE_ORDER").locator('[part~="node-surface"]').boundingBox();
  expect(target!.x).toBeGreaterThan(source!.x + source!.width);
  await expect(card("DWD.DWD_TRADE_ORDER").locator('[part~="node-emphasis"]')).toBeVisible();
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

const order = "DWD.DWD_TRADE_ORDER";
for (const [kind, target, dash, legendStyle] of [
  ["MATCH", order, "none", "solid"],
  ["SQL_ONLY", "DWM.DWM_FULFILLMENT_DELIVERY_1D", "8px, 3px", "dashed"],
  ["SCHEDULE_ONLY", order, "2px, 3px", "dotted"],
  ["SUPPRESSED", order, "8px, 3px, 2px, 3px", "dashed"],
] as const) {
  test(`Remote ${kind} line agrees with its legend and opens the published relation`, async ({ page }, info) => {
    test.skip(process.env["DAP_LINEAGE_REMOTE_E2E"] !== "1", "Requires the real fixture service");
    await page.goto("/lineage");
    await page.getByRole("button", { name: "依赖对账", exact: true }).click();
    const panel = page.locator(".rec-panel");
    await panel.locator(".rec-filters input").first().fill(target);
    await panel.getByRole("button", { name: target, exact: true }).first().click();
    if (kind === "SUPPRESSED") await panel.locator(".rec-evidence-tabs button").first().click();
    const overlay = page.waitForResponse(r => r.url().includes("/reconciliation/overlay?") && r.ok());
    await panel.getByRole("button", { name: "差异叠加图" }).click();
    const rows: Rows = (await (await overlay).json()).data;
    const fact = rows.items.find(row => (row.category === "NORMAL" ? row.raw_status : row.category) === kind)!;
    expect(fact).toBeDefined();
    const part = "edge-" + kind.toLowerCase().replaceAll("_", "-");
    const line = panel.locator(`path[part~="${part}"][data-edge-source="${fact.source_table}"]`);
    await line.scrollIntoViewIfNeeded();
    const legend = panel.locator(`.rec-legend [data-kind="${kind}"]`);
    const swatch = await legend.evaluate(el => {
      const style = getComputedStyle(el, "::before");
      return { color: style.borderTopColor, pattern: style.borderTopStyle };
    });
    expect(swatch.pattern).toBe(legendStyle);
    await expect(line).toHaveCSS("stroke", swatch.color);
    await expect(line).toHaveCSS("stroke-dasharray", dash);
    const point = await line.evaluate(el => {
      const curve = el as SVGPathElement;
      const mid = curve.getPointAtLength(curve.getTotalLength() / 2).matrixTransform(curve.getScreenCTM()!);
      return { x: mid.x, y: mid.y };
    });
    const detail = page.waitForResponse(r => new URL(r.url()).pathname.endsWith("/relations/" + fact.relation_id));
    await page.mouse.click(point.x, point.y);
    const evidence: Evidence = (await (await detail).json()).data;
    expect(evidence.source_table).toBe(fact.source_table);
    expect(evidence.target.identity).toBe(fact.target_table);
    expect(evidence.provenance).toBeNull();
    await expect(panel.locator(".rec-witness")).toContainText(kind);
    await expect(line).toHaveAttribute("data-inspected", "");
    // The image API snapshots the inspected relationship. Match visible directed geometry
    // to the exported paths, then decode the PNG and its vector reference in this browser.
    const snapshot = await panel.locator("lineage-viewer").evaluate(async element => {
      const viewer = element as LineageViewerElement;
      const svg = await viewer.exportSvg({ scope: "scene" });
      const png = await viewer.exportPng({ scope: "scene" });
      const xml = new DOMParser().parseFromString(await svg.text(), "image/svg+xml");
      const exported = Array.from(xml.querySelectorAll("path[marker-end]"));
      const ctx = document.createElement("canvas").getContext("2d")!;
      const strokes = (value: string) => { ctx.fillStyle = value; return ctx.fillStyle; };
      const painted = Array.from(viewer.shadowRoot!.querySelectorAll("path.edge"));
      const geometryAndStyle = painted.every(edge => {
        const match = exported.find(path => path.getAttribute("d") === edge.getAttribute("d"));
        const style = getComputedStyle(edge);
        return match && strokes(match.getAttribute("stroke")!) === strokes(style.stroke) &&
          (match.getAttribute("stroke-dasharray") || "none") === style.strokeDasharray;
      });
      async function pixels(blob: Blob) {
        const image = new Image();
        const url = URL.createObjectURL(blob);
        try {
          image.src = url;
          await image.decode();
          ctx.canvas.width = image.width;
          ctx.canvas.height = image.height;
          ctx.drawImage(image, 0, 0);
          return ctx.getImageData(0, 0, image.width, image.height).data;
        } finally { URL.revokeObjectURL(url); }
      }
      const vector = await pixels(svg);
      const raster = await pixels(png);
      return { count: exported.length, geometryAndStyle,
        safe: !xml.querySelector("script,foreignObject,image,metadata"),
        pixelsEqual: raster.length === vector.length && raster.every((v, i) => v === vector[i]) };
    });
    expect(snapshot).toEqual({ count: rows.items.length, geometryAndStyle: true, safe: true, pixelsEqual: true });
    await panel.locator(".rec-witness").getByRole("button").click();
    await expect(line).not.toHaveAttribute("data-inspected", "");
    await info.attach("relation.json", { contentType: "application/json",
      body: JSON.stringify({ fact, point, stroke: swatch.color, dash, legendStyle, evidence }) });
  });
}
