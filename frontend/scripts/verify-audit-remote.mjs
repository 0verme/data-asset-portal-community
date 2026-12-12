// Record the isolated Remote retail fixture through the real application.
import assert from "node:assert/strict";
import { mkdir, readFile, rename, writeFile } from "node:fs/promises";
import path from "node:path";
import { chromium, expect } from "@playwright/test";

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
    await expect(rows).toHaveCount(8);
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
    const search = panel.getByRole("textbox", {
      name: zh ? "搜索原始作业标识或目标表" : "Search original job identifier or target table",
      exact: true,
    });
    const program = "FIXTURE_BUILD_DWD_TRADE_ORDER";
    await search.fill(program);
    await expect(rows).toHaveCount(2);
    const fact = rows.filter({ hasText: zh ? "自引用" : "Self-reference" });
    await expect(fact.locator(`[title="${program}"]`)).toHaveText(
      zh ? "演示加工 · 统一订单明细" : "Build unified order details",
    );
    await expect(fact).not.toContainText(program);
    await fact.getByRole("button").click();
    const witness = panel.locator(".audit-witness");
    await expect(witness.locator("code")).toHaveText([program, /^[a-f0-9]{64}$/]);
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
    await expect(rows).toHaveCount(2);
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
      const task = "task:RETAIL_DEMO:retail-fixture:" + program;
      await page.goto(base + "/lineage?" + new URLSearchParams({
        rootId: task, view: "detail", direction: "upstream", depth: "1",
      }));
      await page.locator(".lineage-canvas").waitFor();
      await open.click();
      const locate = witness.getByRole("button", { name: "Locate in current graph" });
      // The member program and its target are both outside this upstream subgraph.
      const member = "FIXTURE_BUILD_DWD_MEMBER_PROFILE";
      const memberCell = page.locator(`[title="${member}"]`);
      await expect(rows.locator(`[title="${member}"]`)).toHaveText("Build member profile details");
      await rows.filter({ has: memberCell }).getByRole("button").click();
      await expect(witness.locator("code").first()).toHaveText(member);
      assert.equal(await locate.count(), 0);
      // Only the order program is in the subgraph. Its target table is downstream.
      await rows.filter({ hasText: "Self-reference" }).getByRole("button").click();
      await locate.click();
      await expect(page.locator("#lineage-inspector select")).toHaveValue(task);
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
