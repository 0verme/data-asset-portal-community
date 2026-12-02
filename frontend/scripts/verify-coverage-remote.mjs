// Run against a disposable, seeded Remote portal with the P4a audit package published.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { chromium } from "@playwright/test";

const [portal, api, output] = process.argv.slice(2);
if (!output || !portal || !api) throw Error("Expected portal URL, FastAPI URL and evidence directory");
const fixtures = new URL("../../examples/metadata_ingestion/coverage/", import.meta.url);
const password = (await readFile(process.env.DAP_TEST_PASSWORD_FILE, "utf8")).trim();
const records = [];
await mkdir(output, { recursive: true });
const browser = await chromium.launch();
function canonical(value) {
  if (!value || typeof value !== "object") return JSON.stringify(value);
  return (
    "{" +
    Object.keys(value)
      .sort()
      .map((k) => JSON.stringify(k) + ":" + canonical(value[k]))
      .join(",") +
    "}"
  );
}
try {
  const admin = await browser.newContext();
  const login = await admin.request.post(api + "/api/auth/login", {
    data: { username: process.env.DAP_TEST_USER, password },
  });
  assert.equal(login.status(), 200);
  async function publish(name, hour) {
    const body = JSON.parse(await readFile(new URL(name + ".publication.json", fixtures), "utf8"));
    body.package.generated_at = `2026-12-02T${hour}:00:00Z`;
    body.package.publication_id = "browser-" + name;
    body.package_sha256 = createHash("sha256").update(canonical(body.package)).digest("hex");
    const response = await admin.request.post(api + "/api/metadata/coverage/ingestions", { data: body });
    assert.equal(response.status(), 200);
  }
  for (const [width, height, lang, theme, accent] of [
    [1920, 1080, "zh-CN", "light", "purple"],
    [2560, 1440, "en-US", "light", "green"],
    [1440, 1024, "en-US", "dark", "purple"],
    [390, 844, "zh-CN", "dark", "green"],
  ]) {
    const zh = lang === "zh-CN";
    const ctx = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 1 });
    await ctx.addInitScript(
      ({ lang, theme, accent }) => {
        localStorage.setItem("dap-language", lang);
        localStorage.setItem("dap-theme", theme);
        localStorage.setItem("dap-accent", accent);
      },
      { lang, theme, accent },
    );
    const page = await ctx.newPage();
    await page.goto(portal + "/lineage");
    const button = (name) => page.getByRole("button", { name, exact: true });
    await button(zh ? "血缘审计" : "Lineage audit").click();
    await page.locator(".audit-panel .rec-table tbody tr").first().waitFor();
    const audit = await (await ctx.request.get(api + "/api/lineage/audit/current")).json();
    await button(zh ? "解析覆盖" : "Parsing coverage").click();
    const panel = page.locator(".lineage-coverage");
    if (width === 1920) {
      await panel.getByText("尚未接入可见的解析覆盖报告。").waitFor();
      await page.screenshot({ path: path.join(output, "not-connected.png") });
      await publish("all", "12");
      await button("重新读取").click();
    }
    await panel.getByText("28.57%", { exact: true }).waitFor();
    await panel.getByText("coverage-fixture-all", { exact: true }).waitFor({ state: "attached" });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    const appearance = await page
      .locator("html")
      .evaluate((el) => ({ theme: el.dataset.theme, accent: el.dataset.accent, lang: el.lang }));
    assert.deepEqual(appearance, { theme, accent, lang });
    await page.screenshot({ path: path.join(output, `all-${width}.png`) });
    if (width === 1440) {
      await panel.getByText("Naming and multi-step diagnostics", { exact: true }).click();
      const provenance = panel.getByText("coverage-fixture-all", { exact: true });
      await provenance.scrollIntoViewIfNeeded();
      assert.ok(await provenance.isVisible());
      await page.screenshot({ path: path.join(output, "source-and-diagnostics.png") });
    }
    records.push({ width, height, lang, theme, accent, rate: "28.57%", auditBatch: audit.data.batch });
    if (width === 390) {
      for (const [name, hour, expected] of [
        ["rebuilt", "13", "本次仅观察增量重建程序。覆盖率仅适用于本批重建集合。"],
        ["empty", "14", "观察程序数为零，覆盖率不可用。"],
        ["partial", "15", "本次来源扫描不完整。"],
        ["missing", "16", "缺少可核实的分母。"],
      ]) {
        await publish(name, hour);
        await button("重新读取").click();
        await panel.getByText(expected).waitFor();
        assert.equal(
          await panel.locator(".cov-rate strong").innerText(),
          name === "rebuilt" ? "0%" : "不可用",
        );
        await page.screenshot({ path: path.join(output, name + ".png") });
      }
      await ctx.setOffline(true);
      await button("重新读取").click();
      await panel.getByText("解析覆盖报告读取失败。").waitFor();
      await page.screenshot({ path: path.join(output, "network.png") });
      await ctx.setOffline(false);
      await button("重新读取").click();
      await panel.getByText("缺少可核实的分母。").waitFor();
    }
    await button(zh ? "问题清单" : "Findings").click();
    await page.locator(".audit-panel .rec-table tbody tr").first().waitFor();
    const after = await (await ctx.request.get(api + "/api/lineage/audit/current")).json();
    assert.equal(after.data.batch, audit.data.batch);
    await ctx.close();
  }
  await admin.close();
  await writeFile(path.join(output, "browser.json"), JSON.stringify(records, null, 2) + "\n");
} finally {
  await browser.close();
}
