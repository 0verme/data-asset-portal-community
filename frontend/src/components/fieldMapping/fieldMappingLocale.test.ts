import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { FieldMappingResponseError, normalizeFieldMappingStats } from "../../api/fieldMapping.ts";
import { i18n, i18nReady } from "../../i18n/index.ts";

const page = readFileSync(new URL("../FieldMappingPage.tsx", import.meta.url), "utf8");
const controls = readFileSync(new URL("./FieldMappingControls.tsx", import.meta.url), "utf8");

test("localized mapping context and tooltips preserve source labels and mapping rules verbatim", async () => {
  await i18nReady;
  const source = "业务来源 · SOURCE_A";
  const rule = "字典翻译";
  for (const lng of ["zh-CN", "en-US"] as const) {
    const t = i18n.getFixedT(lng, "fieldMapping");
    assert.equal(t("context.currentOnly", { source }), lng === "zh-CN"
      ? `当前仅查看：${source}` : `Viewing only: ${source}`);
    assert.equal(t("cells.transformRequired", { rule }), lng === "zh-CN"
      ? `需要转换：${rule}` : `Transformation required: ${rule}`);
  }
  assert.match(page, /title=\{row\.mappingRule\}>\s*\{row\.mappingRule\}/);
});

test("canonical load modes have distinct Chinese and English labels", async () => {
  await i18nReady;
  const zh = i18n.getFixedT("zh-CN", "fieldMapping");
  const en = i18n.getFixedT("en-US", "fieldMapping");
  assert.deepEqual([zh("loadModes.incr"), en("loadModes.incr")], ["增量", "Incremental"]);
  assert.deepEqual([zh("loadModes.full"), en("loadModes.full")], ["全量", "Full"]);
  assert.deepEqual([zh("loadModes.incr_zip"), en("loadModes.incr_zip")], ["增量拉链", "Incremental with history"]);
  assert.deepEqual([zh("loadModes.full_zip"), en("loadModes.full_zip")], ["全量拉链", "Full with history"]);
});

test("translated comment options keep the original filter values", () => {
  assert.match(controls, /value=\{draftFilters\.emptyComment\}\s+onChange=\{onChange\("emptyComment"\)\}/);
  assert.match(controls, /<option value="">\{t\("filters\.all"\)\}/);
  assert.match(controls, /<option value="yes">\{t\("filters\.commentEmpty"\)\}/);
  assert.match(controls, /<option value="no">\{t\("filters\.commentPresent"\)\}/);
});

test("both mock CSV views retain their column names and order across UI language changes", () => {
  const columnHeaders = (declaration: string) => {
    const start = page.indexOf(declaration);
    assert.notEqual(start, -1);
    const columns = page.slice(start, page.indexOf("];", start));
    return Array.from(columns.matchAll(/key: "(?!__)[^"]+", csvLabel: "([^"]+)"/g), match => match[1]);
  };
  assert.deepEqual(columnHeaders("const FIELD_COLUMNS:"), [
    "源系统", "源系统表", "源字段", "字段类型", "字段注释", "目标层", "目标表", "入仓方式", "目标字段", "映射规则",
  ]);
  assert.deepEqual(columnHeaders("const tableColumns:"), [
    "源系统", "源系统表", "表中文名", "目标层", "目标表", "已映射", "入仓方式", "空注释率",
  ]);
  assert.match(page, /downloadCsv\("字段映射_字段视图\.csv", \[\s*FIELD_CSV_COLUMNS\.map\(\(item\) => item\.csvLabel\)/);
  assert.match(page, /downloadCsv\("字段映射_表视图\.csv", \[\s*tableCsvColumns\.map\(\(item\) => item\.csvLabel\)/);
  assert.match(page, /return formatFieldMappingLoadMode\(loadMode\)/);
});

test("remote CSV downloads return the API content unchanged with the stable view filename", () => {
  assert.match(page, /const csv = await exportFieldMappingCsv\(tab, exportParams\)/);
  assert.match(page, /downloadCsvContent\(\s*tab === "field" \? "字段映射_字段视图\.csv" : "字段映射_表视图\.csv",\s*csv,?\s*\)/);
});

test("malformed mapping statistics retain a diagnostic that resolves in either UI language", async () => {
  await i18nReady;
  assert.throws(() => normalizeFieldMappingStats({ sourceSystemCount: 1, sourceTableCount: 1 }), (error) => {
    assert.ok(error instanceof FieldMappingResponseError);
    assert.equal(error.code, "fieldCount");
    const key = `responseErrors.${error.code}` as const;
    assert.equal(i18n.t(key, { lng: "zh-CN", ns: "fieldMapping" }), error.message);
    assert.match(i18n.t(key, { lng: "en-US", ns: "fieldMapping" }), /field count/i);
    return true;
  });
});
