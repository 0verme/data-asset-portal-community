// Record the isolated Remote retail fixture through the real application.
import assert from "node:assert/strict";
import { mkdir, readFile, rename, writeFile } from "node:fs/promises";
import path from "node:path";
import { chromium } from "@playwright/test";

const [base, output] = process.argv.slice(2);
const password = (
  await readFile(process.env.DAP_TEST_PASSWORD_FILE, "utf8")
).trim();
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
    const zh = lang === "zh-CN";
    const context = await browser.newContext({
      viewport: { width, height },
      ...(record
        ? { recordVideo: { dir: output, size: { width: 1440, height: 810 } } }
        : {}),
    });
    const login = await context.request.post(base + "/api/auth/login", {
      data: { username: process.env.DAP_TEST_USER, password },
    });
    assert.equal(login.status(), 200);
    await context.addInitScript(
      ({ lang, theme, accent }) => {
        localStorage.setItem("dap-language", lang);
        localStorage.setItem("dap-theme", theme);
        localStorage.setItem("dap-accent", accent);
      },
      { lang, theme, accent },
    );
    const page = await context.newPage();
    const pause = () =>
      record ? page.waitForTimeout(1100) : Promise.resolve();
    // The current trusted subgraph includes the explicitly bound order table.
    await page.goto(base + "/lineage?rootId=DWD_TRADE_ORDER&view=table");
    const open = page.getByRole("button", {
      name: zh ? "血缘审计" : "Lineage audit",
      exact: true,
    });
    await open.waitFor();
    await pause();
    await open.click();
    const panel = page.locator(".audit-panel");
    const rows = panel.locator("tbody tr");
    await rows.first().waitFor();
    assert.equal(await rows.count(), 8);
    assert.equal(
      await panel.locator(".audit-summary strong").first().innerText(),
      "8",
    );
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await page.screenshot({
      path: path.join(output, "list-" + width + ".png"),
    });
    await pause();
    const filters = panel.locator(".audit-filter-group");
    if (!await filters.evaluate(el => el.open)) await filters.locator("summary").click();
    const search = panel.getByLabel(
      zh ? "搜索程序或目标表" : "Search program or table",
    );
    await search.fill("FIXTURE_BUILD_DWD_TRADE_ORDER");
    const fact = rows.filter({ hasText: zh ? "自引用" : "Self-reference" });
    await fact.getByRole("button").click();
    const witness = panel.locator(".audit-witness");
    await witness.getByRole("link").waitFor();
    assert.match(await witness.innerText(), /retail-audit-active-001/);
    await witness.scrollIntoViewIfNeeded();
    await pause();
    await page.screenshot({
      path: path.join(output, "evidence-" + width + ".png"),
    });
    await witness
      .getByRole("button", {
        name: zh ? "在当前图谱定位" : "Locate in current graph",
      })
      .click();
    await page.locator(".lineage-canvas").waitFor();
    await pause();
    await open.click();
    if (!await filters.evaluate(el => el.open)) await filters.locator("summary").click();
    await panel
      .getByRole("combobox", { name: zh ? "处置状态" : "Disposition" })
      .click();
    await page
      .getByRole("option", { name: zh ? "已接受" : "Accepted", exact: true })
      .click();
    await rows.first().waitFor();
    assert.equal(await rows.count(), 2);
    await pause();
    await rows.first().getByRole("button").click();
    await witness.getByRole("link").click();
    await page.waitForURL(/data-warehouse\/DWD_TRADE_ORDER\?assetId=/);
    await pause();
    checks.push({
      width,
      height,
      lang,
      theme,
      accent,
      facts: 8,
      accepted: 2,
      asset: new URL(page.url()).pathname,
    });
    if (width === 2560) {
      const program = "FIXTURE_BUILD_DWD_TRADE_ORDER";
      const task = "task:RETAIL_DEMO:retail-fixture:" + program;
      await page.goto(base + "/lineage?" + new URLSearchParams({
        rootId: task, view: "detail", direction: "upstream", depth: "1",
      }));
      await page.locator(".lineage-canvas").waitFor();
      await open.click();
      const locate = witness.getByRole("button", { name: "Locate in current graph" });
      // The member program and its target are both outside this upstream subgraph.
      await rows.filter({ hasText: "FIXTURE_BUILD_DWD_MEMBER_PROFILE" }).getByRole("button").click();
      await witness.getByText("FIXTURE_BUILD_DWD_MEMBER_PROFILE", { exact: false }).waitFor();
      assert.equal(await locate.count(), 0);
      // Only the order program is in the subgraph. Its target table is downstream.
      await rows.filter({ hasText: "Self-reference" }).getByRole("button").click();
      await locate.click();
      assert.equal(await page.locator("#lineage-inspector select").inputValue(), task);
    }
    const video = page.video();
    await context.close();
    if (video)
      await rename(await video.path(), path.join(output, "walkthrough.webm"));
  }
} finally {
  await browser.close();
}
await writeFile(
  path.join(output, "browser.json"),
  JSON.stringify(checks, null, 2) + "\n",
);
