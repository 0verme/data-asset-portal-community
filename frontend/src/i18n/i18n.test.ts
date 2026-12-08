import assert from "node:assert/strict";
import test from "node:test";
import { readdirSync, readFileSync } from "node:fs";

import { i18n, i18nReady } from "./index.ts";

test("i18next registers every discovered locale file at runtime", async () => {
  await i18nReady;
  for (const locale of ["zh-CN", "en-US"]) {
    const directory = new URL(`./locales/${locale}/`, import.meta.url);
    const namespaces = readdirSync(directory).filter(file => file.endsWith(".json")).sort();
    assert.ok(Array.isArray(i18n.options.ns));
    assert.deepEqual([...i18n.options.ns].sort(), namespaces.map(file => file.slice(0, -5)));
    for (const file of namespaces) {
      assert.deepEqual(
        i18n.getResourceBundle(locale, file.slice(0, -5)),
        JSON.parse(readFileSync(new URL(file, directory), "utf8")),
      );
    }
  }
});

test("i18next uses Chinese fallback before suppressing unknown key names", async () => {
  await i18nReady;
  const probe = i18n.cloneInstance({ forkResourceStore: true });
  probe.removeResourceBundle("zh-CN", "common");
  probe.removeResourceBundle("en-US", "common");
  probe.addResourceBundle("zh-CN", "common", {
    action: { cancel: "仅中文" },
    aiAsk: { citations: { count_other: "{{count}} 项结果" } },
  });
  probe.addResourceBundle("en-US", "common", { aiAsk: { citations: { count_one: "One result" } } });
  assert.equal(probe.t("action.cancel", { lng: "en-US" }), "仅中文");
  assert.equal(probe.t("aiAsk.citations.count", { lng: "en-US", count: 1 }), "One result");
  assert.equal(probe.t("aiAsk.citations.count", { lng: "en-US", count: 2 }), "2 项结果");
  assert.equal(probe.t("action.close", { lng: "en-US" }), "");
});

test("both locales resolve known messages; missing keys never render a raw key", async () => {
  await i18nReady;
  assert.equal(i18n.t("app.documentTitle", { lng: "zh-CN", ns: "common" }), "数据资产门户");
  assert.equal(i18n.t("app.documentTitle", { lng: "en-US", ns: "common" }), "Data Asset Portal");
  assert.equal(i18n.t("app.footer", { lng: "zh-CN", ns: "common" }), "数据资产门户");
  assert.equal(i18n.t("app.footer", { lng: "en-US", ns: "common" }), "Data Asset Portal");
  assert.equal(i18n.t("menus.dwm", { lng: "en-US", ns: "navigation" }), "Data Warehouse");
  assert.equal(i18n.t("missing.phase0.key", { lng: "en-US", ns: "common", defaultValue: "Fallback label" }), "Fallback label");
});

test("count and query interpolation is localized without changing the inserted value", async () => {
  await i18nReady;
  assert.equal(i18n.t("tableCountPrefix", { lng: "en-US", ns: "warehouse" }), "Total: ");
  assert.equal(i18n.t("tableCountSuffix", { lng: "en-US", ns: "warehouse", count: 1 }), " table");
  assert.equal(i18n.t("tableCountSuffix", { lng: "en-US", ns: "warehouse", count: 5 }), " tables");
  assert.equal(i18n.t("tableCountPrefix", { lng: "zh-CN", ns: "warehouse" }) + 5 + i18n.t("tableCountSuffix", { lng: "zh-CN", ns: "warehouse", count: 5 }), "共 5 张表");
  assert.equal(i18n.t("querySummary", { lng: "en-US", ns: "warehouse", query: "dwd.orders" }), ", matching “dwd.orders”");
});

test("number and date interpolation use the selected locale's Intl formatting", async () => {
  await i18nReady;
  const value = 12_345.67;
  const date = new Date("2024-01-02T00:00:00.000Z");
  assert.equal(i18n.t("formatting.number", { lng: "zh-CN", ns: "common", value }), "12,345.67");
  assert.equal(i18n.t("formatting.number", { lng: "en-US", ns: "common", value }), "12,345.67");
  const chineseDate = i18n.t("formatting.date", { lng: "zh-CN", ns: "common", value: date });
  const englishDate = i18n.t("formatting.date", { lng: "en-US", ns: "common", value: date });
  assert.notEqual(chineseDate, englishDate);
  assert.match(chineseDate, /2024/);
  assert.match(englishDate, /2024/);
});
