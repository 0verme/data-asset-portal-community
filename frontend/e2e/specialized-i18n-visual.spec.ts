import { expect, test } from "@playwright/test";
import { observeLocaleSwitch } from "./fixtures/locale-switch";

const catalogs = [
  { path: "indicator-maintenance", chinese: "指标管理", english: /metric|indicator/i,
    labelZh: /指标 ID/, labelEn: /metric.*(id|code)|indicator.*(id|code)/i },
  { path: "report-assets", chinese: "报表资产", english: /report/i,
    labelZh: /报表编码/, labelEn: /report.*code/i },
  { path: "api-assets", chinese: "API 资产", english: /API assets/i,
    labelZh: /下游(调用)?系统/, labelEn: /downstream.*system/i },
] as const;

for (const catalog of catalogs) {
  for (const narrow of [false, true]) {
    const layout = narrow ? "narrow-dark" : "desktop-light";
    test(`Mock: bilingual ${catalog.path} list (${layout})`, async ({ page }, info) => {
      test.skip(process.env["VITE_API_MODE"] !== "mock", "Captures synthetic Mock catalog data.");
      await page.setViewportSize(narrow ? { width: 390, height: 844 } : { width: 1440, height: 900 });
      const switchLocale = await observeLocaleSwitch(page, false);
      await page.goto(`/${catalog.path}?view=list`);
      const title = page.locator(".page-title");
      const root = page.locator("html");
      const table = page.locator(".main table.dt");
      const rows = table.locator("tbody tr");
      await expect(title).toContainText(catalog.chinese);
      await expect(rows.first()).toBeVisible();
      await expect(table.locator("thead")).toContainText(catalog.labelZh);
      if (narrow) await page.getByRole("button", { name: "切换到深色主题" }).click();
      const theme = narrow ? "dark" : "light";
      const ids = await rows.locator("td:first-child").allTextContents();
      const capture = (locale: string) => page.screenshot({
        path: info.outputPath(`p1-3-${catalog.path}-${layout}-${locale}.png`), animations: "disabled",
      });
      await expect(root).toHaveAttribute("data-theme", theme);
      await capture("zh-CN");
      await switchLocale("en-US", async () => {
        await expect(title).toContainText(catalog.english);
        await expect(root).toHaveAttribute("data-theme", theme);
        await expect(table.locator("thead")).toContainText(catalog.labelEn);
        expect(await rows.locator("td:first-child").allTextContents()).toEqual(ids);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(page.viewportSize()?.width);
        await capture("en-US");
      });
    });
  }
}
