import { expect, test } from "@playwright/test";
import { observeLocaleSwitch } from "./fixtures/locale-switch";

const catalogs = [
  { path: "code-table-maintenance", titleZh: "手工码表管理", titleEn: /manual code|manual reference/i,
    columnZh: /表编码/, columnEn: /table code|table ID/i },
  { path: "upstream", titleZh: "上游卸数系统", titleEn: /upstream/i,
    columnZh: /数据库类型/, columnEn: /database type/i },
  { path: "push", titleZh: "下游系统推送", titleEn: /downstream/i,
    columnZh: /连接协议/, columnEn: /protocol/i },
] as const;

for (const catalog of catalogs) {
  for (const narrow of [false, true]) {
    const layout = narrow ? "narrow-dark" : "desktop-light";
    test(`Mock: bilingual ${catalog.path} list (${layout})`, async ({ page }, info) => {
      test.skip(process.env["VITE_API_MODE"] !== "mock", "Captures synthetic mock lists.");
      await page.setViewportSize(narrow ? { width: 390, height: 844 } : { width: 1440, height: 900 });
      const switchLocale = await observeLocaleSwitch(page, false);
      await page.goto(`/${catalog.path}${catalog.path === "code-table-maintenance" ? "" : "?view=list"}`);
      const title = page.locator(".page-title");
      const root = page.locator("html");
      const table = page.locator(".main table.dt");
      const rows = table.locator("tbody tr");
      await expect(title).toContainText(catalog.titleZh);
      await expect(rows.first()).toBeVisible();
      await expect(table.locator("thead")).toContainText(catalog.columnZh);
      if (narrow) await page.getByRole("button", { name: "切换到深色主题" }).click();
      const theme = narrow ? "dark" : "light";
      const ids = await rows.locator("td:first-child").allTextContents();
      expect(ids.length).toBeGreaterThan(0);
      const capture = (locale: string) => page.screenshot({
        path: info.outputPath(`p1-4-${catalog.path}-${layout}-${locale}.png`), animations: "disabled",
      });
      await expect(root).toHaveAttribute("data-theme", theme);
      await capture("zh-CN");
      await switchLocale("en-US", async () => {
        await expect(title).toContainText(catalog.titleEn);
        await expect(root).toHaveAttribute("data-theme", theme);
        await expect(table.locator("thead")).toContainText(catalog.columnEn);
        expect(await rows.locator("td:first-child").allTextContents()).toEqual(ids);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(page.viewportSize()?.width);
        await capture("en-US");
      });
    });
  }
}
