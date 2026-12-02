// Run against a disposable FastAPI + SQLite Remote portal. See docs/lineage-impact.md.
import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { chromium } from "@playwright/test";

const [base, output, rootName = "DWD_TRADE_ORDER", report = "RPT_RETAIL_DAILY"] = process.argv.slice(2);
if (!base || !output) throw new Error("Expected portal URL and output directory");
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ slowMo: 250 });
const checks = [];
try {
  for (const [width, height, lang, theme, accent] of [
    [1920, 1080, "zh-CN", "light", "purple"], [2560, 1440, "en-US", "light", "green"],
    [1440, 1024, "en-US", "dark", "green"], [390, 844, "zh-CN", "dark", "purple"],
  ]) {
    const record = width === 1920;
    const context = await browser.newContext({ viewport: { width, height },
      ...(record ? { recordVideo: { dir: output, size: { width: 1440, height: 810 } } } : {}) });
    await context.addInitScript(({ lang, theme, accent }) => {
      localStorage.setItem("dap-language", lang);
      localStorage.setItem("dap-theme", theme);
      localStorage.setItem("dap-accent", accent);
    }, { lang, theme, accent });
    const page = await context.newPage();
    const pauseForRecording = () => record ? page.waitForTimeout(1300) : Promise.resolve();
    await page.goto(new URL("/lineage", base).href);
    const input = page.locator("#lineage-node-name");
    await input.fill(rootName);
    const loaded = page.waitForResponse(r => r.url().includes("/lineage/initial-view?") && r.status() === 200);
    await input.press("Enter");
    await loaded;
    const button = page.getByRole("button", { name: lang === "zh-CN" ? "下游影响分析" : "Downstream impact", exact: true });
    await pauseForRecording();
    const analysis = page.waitForResponse(r => r.url().includes("/lineage/impact?") && r.status() === 200);
    await button.click();
    const { data } = await (await analysis).json();
    assert.equal(data.root.name, rootName);
    assert.ok(data.items.length > 0);
    const panel = page.locator(".impact-panel");
    await panel.locator(".impact-list li").first().waitFor();
    assert.equal(await panel.locator(".impact-summary strong").first().textContent(), String(data.summary.direct));
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    const appearance = await page.locator("html").evaluate(el => Object.fromEntries(Object.entries(el.dataset)));
    assert.equal(appearance.theme, theme);
    assert.equal(appearance.accent, accent);
    await page.screenshot({ path: path.join(output, `summary-${width}.png`) });
    await pauseForRecording();
    await panel.getByRole("button", { name: lang === "zh-CN" ? "查看图谱" : "Show graph", exact: true }).click();
    await panel.locator(".impact-graph [data-node-id]").first().waitFor();
    assert.equal(await panel.locator(".impact-graph [data-node-id]").count(), data.assets.length);
    await page.screenshot({ path: path.join(output, `graph-${width}.png`) });
    await pauseForRecording();
    await panel.getByRole("button", { name: lang === "zh-CN" ? "资产清单" : "Asset list", exact: true }).click();
    if (record) {
      const next = panel.locator(".dap-table-pagination").getByRole("button", {name: /下一页/});
      if (data.items.length > 10) {
        const first = await panel.locator(".impact-list li").first().textContent();
        await next.click();
        assert.notEqual(await panel.locator(".impact-list li").first().textContent(), first);
      }
    }
    await panel.locator(".impact-filters select").first().selectOption("report");
    await pauseForRecording();
    await panel.locator(".impact-list button").filter({ hasText: report }).click();
    const witness = panel.locator(".impact-witness");
    await witness.locator("details summary").first().click();
    await witness.locator("code").first().waitFor();
    await witness.scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(output, `evidence-${width}.png`) });
    await pauseForRecording();
    await witness.getByRole("button").click();
    await panel.locator(".lineage-canvas svg").first().waitFor();
    await panel.locator(".impact-graph").scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(output, `path-${width}.png`) });
    const detail = witness.locator("a").first();
    const href = await detail.getAttribute("href");
    await pauseForRecording();
    await detail.click();
    await page.waitForURL(new URL(href, base).href);
    await page.getByText(report, {exact: true}).first().waitFor();
    checks.push({ width, height, lang, theme, accent, root: data.root.name, snapshot: data.snapshot.id,
      summary: data.summary, graphNodes: data.assets.length, witnessSteps: data.paths.length, detail: href });
    await pauseForRecording();
    const video = page.video();
    await context.close();
    if (video) { await video.saveAs(path.join(output, "walkthrough.webm")); await video.delete(); }
  }
  await writeFile(path.join(output, "remote.json"), JSON.stringify(checks, null, 2) + "\n");
} finally { await browser.close(); }
