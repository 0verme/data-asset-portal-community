// Disposable Remote portal with the published retail package and a fixture administrator.
import assert from "node:assert/strict";
import { mkdir, readFile, rename, writeFile } from "node:fs/promises";
import path from "node:path";
import { chromium } from "@playwright/test";

const [base, api, output] = process.argv.slice(2);
if (!base || !api || !output) throw Error("Expected portal URL, FastAPI URL and evidence directory");
const password = (await readFile(process.env.DAP_TEST_PASSWORD_FILE, "utf8")).trim();
await mkdir(output, { recursive: true });
const browser = await chromium.launch();
const checks = [];
try {
  for (const [width, height, lang, theme, accent] of [
    [1920, 1080, "zh-CN", "light", "purple"],
    [2560, 1440, "en-US", "light", "green"],
    [1440, 1024, "en-US", "dark", "green"],
    [390, 844, "zh-CN", "dark", "purple"],
  ]) {
    const record = width === 1920;
    const ctx = await browser.newContext({
      viewport: { width, height },
      deviceScaleFactor: 1,
      ...(record ? { recordVideo: { dir: output, size: { width: 1440, height: 810 } } } : {}),
    });
    const login = await ctx.request.post(api + "/api/auth/login", {
      data: { username: process.env.DAP_TEST_USER, password },
    });
    assert.equal(login.status(), 200);
    await ctx.addInitScript(
      ({ lang, theme, accent }) => {
        localStorage.setItem("dap-language", lang);
        localStorage.setItem("dap-theme", theme);
        localStorage.setItem("dap-accent", accent);
      },
      { lang, theme, accent },
    );
    const page = await ctx.newPage();
    // Keep each recorded state visible long enough to inspect in the walkthrough.
    const pause = () => (record ? page.waitForTimeout(2300) : Promise.resolve());
    await page.goto(base + "/lineage");
    const open = page.getByRole("button", {
      name: lang === "zh-CN" ? "依赖对账" : "Dependency reconciliation",
      exact: true,
    });
    await open.waitFor();
    await pause();
    await open.click();
    const panel = page.locator(".rec-panel");
    await panel.locator(".rec-table tbody tr").first().waitFor();
    assert.equal(await panel.locator(".impact-summary strong").first().innerText(), "29");
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.screenshot({ path: path.join(output, `list-${width}.png`) });
    await pause();
    const inputs = panel.locator(".rec-filters input");
    await inputs.first().fill("DWD.DWD_TRADE_ORDER");
    const target = "DWD.DWD_TRADE_ORDER";
    const targetButton = panel.getByRole("button", { name: target, exact: true }).first();
    await targetButton.waitFor();
    await panel.locator(".rec-filters").getByRole("combobox").click();
    const scheduleOnly = page.getByRole("option", { name: lang === "zh-CN" ? "仅调度" : "Schedule only", exact: true });
    await scheduleOnly.click();
    await panel.getByText("DWD.DWD_MEMBER_PROFILE", { exact: true }).first().waitFor();
    await pause();
    await targetButton.click();
    await pause();
    await panel.getByRole("button", { name: lang === "zh-CN" ? "差异叠加图" : "Comparison graph" }).click();
    const edge = panel.locator('path[part~="edge-match"]').first();
    await edge.waitFor();
    await panel.locator(".impact-graph").scrollIntoViewIfNeeded();
    await pause();
    await edge.scrollIntoViewIfNeeded();
    const point = await edge.evaluate((el) => {
      const p = el.getPointAtLength(el.getTotalLength() * 0.52).matrixTransform(el.getScreenCTM());
      return { x: p.x, y: p.y };
    });
    await page.mouse.click(point.x, point.y);
    const witness = panel.locator(".rec-witness");
    await witness.getByRole("link").waitFor();
    assert.match(await witness.innerText(), /MATCH/);
    await witness.scrollIntoViewIfNeeded();
    await pause();
    await panel.locator(".rec-snapshots summary").click();
    assert.match(await panel.locator(".rec-snapshots").innerText(), /retail-schedule-fixture-001/);
    await pause();
    if (record) await page.screenshot({ path: path.join(output, "snapshots.png") });
    await panel.locator(".impact-graph").scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(output, `overlay-${width}.png`) });
    for (const kind of ["suppressed", "self-reference"]) {
      await panel
        .locator(".rec-evidence-tabs button")
        .nth(kind === "suppressed" ? 0 : 1)
        .click();
      const styled = panel.locator(`path[part~="edge-${kind}"]`).first();
      await styled.waitFor({ state: "attached" });
      assert.ok(await styled.evaluate((el) => el.getTotalLength() > 0));
      assert.notEqual(await styled.evaluate((e) => getComputedStyle(e).strokeDasharray), "none");
      await panel.locator(".impact-graph").scrollIntoViewIfNeeded();
      await pause();
      await panel.locator(".rec-table tbody tr").first().getByRole("button").last().click();
      await witness.getByRole("link").waitFor();
      await witness.scrollIntoViewIfNeeded();
      if (kind === "suppressed") assert.match(await witness.innerText(), /NO_INTERNAL_PROGRAM/);
      await pause();
    }
    await witness.getByRole("link").click();
    await page.waitForURL(/data-warehouse\/DWD_TRADE_ORDER\?assetId=/);
    await pause();
    checks.push({
      width,
      height,
      lang,
      theme,
      accent,
      edgeClick: point,
      detail: new URL(page.url()).pathname,
    });
    const video = page.video();
    await ctx.close();
    if (video) await rename(await video.path(), path.join(output, "walkthrough.webm"));
  }
} finally {
  await browser.close();
}
await writeFile(path.join(output, "browser.json"), JSON.stringify(checks, null, 2) + "\n");
