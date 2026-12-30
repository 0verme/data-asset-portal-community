import assert from "node:assert/strict";
import test from "node:test";

import {
  filterFieldMappingRows,
  getFieldMappingMockExportRows,
  getFieldMappingSourceSystems,
  getFieldMappingStats,
  getFieldMappings,
  matchesMappingSource,
  normalizeFieldMappingStats,
  summarizeTables,
} from "./fieldMapping.ts";
import { formatSystemLabel } from "../components/fieldMapping/fieldMappingUtils.ts";
import {
  formatFieldMappingLoadMode,
  isCompleteFieldMappingTableConfig,
} from "./fieldMappingModel.ts";

const validStats = (overrides: Record<string, unknown> = {}) => ({
  sourceSystemCount: 0,
  sourceTableCount: 0,
  fieldCount: 0,
  mappedFieldCount: 0,
  unmappedFieldCount: 0,
  configuredTableCount: 0,
  incompleteTableCount: 0,
  emptyCommentCount: 0,
  coverage: null,
  tableConfigCoverage: null,
  ...overrides,
});

test("same-name mock systems are filtered by stable source system id", () => {
  const rows = [
    { tablePk: 301, sourceSystemId: 101, srcSystem: "会员档案数据源", systemCode: "MEM", srcTable: "MEMBER_A" },
    { tablePk: 302, sourceSystemId: 102, srcSystem: "会员档案数据源", systemCode: "MEM_TEST", srcTable: "MEMBER_B" },
  ];

  assert.deepEqual(
    filterFieldMappingRows(rows, { sourceSystemId: "101" }).map((row) => row.srcTable),
    ["MEMBER_A"],
  );
  assert.deepEqual(
    filterFieldMappingRows(rows, { sourceSystemId: "102" }).map((row) => row.srcTable),
    ["MEMBER_B"],
  );
  assert.deepEqual(
    filterFieldMappingRows(rows, { tablePk: 302 }).map((row) => row.srcTable),
    ["MEMBER_B"],
  );
});

test("table summaries keep mappings separate by complete business identity", () => {
  const rows = [
    {
      sourceSystemId: 166,
      srcTable: "EXTR_FINANCE_BOOK",
      targetLayer: "DWF",
      targetTable: "DWF.F_AGT_EXTR_FINANCE_BOOK",
      loadMode: "incr_zip",
      srcField: "BOOK_ID",
      targetField: "BOOK_ID",
    },
    {
      sourceSystemId: 166,
      srcTable: "EXTR_FINANCE_BOOK",
      targetLayer: "DWF",
      targetTable: "DWF.F_AGT_EXTR_FINANCE_BOOK",
      loadMode: "incr_zip",
      srcField: "AMOUNT",
      targetField: "AMOUNT",
    },
    {
      sourceSystemId: 166,
      srcTable: "EXTR_FINANCE_BOOK",
      targetLayer: "DWF",
      targetTable: "DWF.F_EVT_EXTR_FINANCE_BOOK",
      loadMode: "incr",
      srcField: "BOOK_ID",
      targetField: "BOOK_ID",
    },
    {
      sourceSystemId: 166,
      srcTable: "EXTR_FINANCE_BOOK",
      targetLayer: "DWF",
      targetTable: "DWF.F_AGT_EXTR_FINANCE_BOOK",
      loadMode: "full",
      srcField: "BOOK_ID",
      targetField: "BOOK_ID",
    },
  ];

  const tables = summarizeTables(rows);

  assert.equal(tables.length, 3);
  assert.equal(
    tables.find((row) => row.loadMode === "incr_zip")?.fieldCount,
    2,
  );
  assert.equal(
    tables.filter((row) => row.targetTable === "DWF.F_AGT_EXTR_FINANCE_BOOK").length,
    2,
  );
});

test("mock field export includes every filtered row regardless of current page and keeps sort order", async () => {
  const fields = getFieldMappingMockExportRows("field");
  const options = await getFieldMappingSourceSystems({ page: 1, pageSize: 20 });
  const sourceSystem = options.items.find(item =>
    fields.filter(row => row.sourceSystemId === item.sourceSystemId).length > 1);
  assert.ok(sourceSystem, "mock catalog should contain a source system with multiple fields");
  const params = {
    sourceSystemId: sourceSystem.sourceSystemId,
    page: 2,
    pageSize: 1,
    sortKey: "srcField",
    sortDirection: "asc",
  };
  const currentPage = await getFieldMappings(params);
  const exportedRows = getFieldMappingMockExportRows("field", params);
  assert.equal(currentPage.items.length, 1);
  assert.equal(exportedRows.length, fields.filter(row => row.sourceSystemId === sourceSystem.sourceSystemId).length);
  assert.ok(exportedRows.length > currentPage.items.length);
  const fieldNames = exportedRows.map((row) => row.srcField);
  for (let index = 1; index < fieldNames.length; index += 1) {
    const previousField = fieldNames[index - 1] ?? "";
    const currentField = fieldNames[index] ?? "";
    assert.ok(previousField.localeCompare(currentField) <= 0);
  }
});

test("field mapping stats preserve zero counts without inventing percentages", () => {
  const stats = normalizeFieldMappingStats({ data: validStats() });
  assert.equal(stats.fieldCount, 0);
  assert.equal(stats.coverage, null);
  assert.equal(stats.tableConfigCoverage, null);
});

test("field mapping stats keep mapping coverage separate from table configuration coverage", () => {
  const stats = normalizeFieldMappingStats({
    data: validStats({
      sourceTableCount: 2,
      fieldCount: 3,
      mappedFieldCount: 2,
      unmappedFieldCount: 1,
      configuredTableCount: 1,
      incompleteTableCount: 1,
      coverage: 67,
      tableConfigCoverage: 50,
    }),
  });
  assert.equal(stats.coverage, 67);
  assert.equal(stats.tableConfigCoverage, 50);
  assert.equal(stats.mappedFieldCount, 2);
  assert.equal(stats.incompleteTableCount, 1);
});

test("field mapping stats use the backend's ties-to-even coverage rounding", () => {
  const stats = normalizeFieldMappingStats({
    data: validStats({
      sourceTableCount: 8,
      fieldCount: 8,
      mappedFieldCount: 1,
      unmappedFieldCount: 7,
      configuredTableCount: 1,
      incompleteTableCount: 7,
      coverage: 12,
      tableConfigCoverage: 12,
    }),
  });

  assert.equal(stats.coverage, 12);
  assert.equal(stats.tableConfigCoverage, 12);
  assert.throws(
    () => normalizeFieldMappingStats({
      data: validStats({
        sourceTableCount: 8,
        fieldCount: 8,
        mappedFieldCount: 1,
        unmappedFieldCount: 7,
        configuredTableCount: 1,
        incompleteTableCount: 7,
        coverage: 13,
        tableConfigCoverage: 12,
      }),
    }),
    /字段映射覆盖率/,
  );
});

test("field mapping stats reject missing or invalid counts instead of defaulting to zero", () => {
  for (const fieldCount of [undefined, null, -1, 1.5, "0"]) {
    assert.throws(
      () => normalizeFieldMappingStats({ data: validStats({ fieldCount }) }),
      /有效的字段计数/,
    );
  }
  assert.throws(
    () => normalizeFieldMappingStats({ data: validStats({ configuredTableCount: undefined }) }),
    /入仓配置完整表计数/,
  );
  assert.throws(
    () => normalizeFieldMappingStats({ data: validStats({ fieldCount: 1, unmappedFieldCount: 1, coverage: null }) }),
    /字段映射覆盖率/,
  );
  assert.throws(
    () => normalizeFieldMappingStats({ data: validStats({
      sourceTableCount: 2,
      configuredTableCount: 1,
      incompleteTableCount: 1,
      tableConfigCoverage: 100,
    }) }),
    /入仓配置完整率/,
  );
});

test("field mapping statistics do not treat missing targets or unknown modes as complete", () => {
  const target = { targetLayer: "DWD", targetTable: "DWD_EXAMPLE" };
  for (const [loadMode, label, complete] of [
    ["full", "全量", true],
    ["incr", "增量", true],
    ["incr_zip", "增量拉链", true],
    ["full_zip", "全量拉链", true],
    ["incremental", "未知（incremental）", false],
    ["future_mode", "未知（future_mode）", false],
    ["full ", "未知（full ）", false],
    ["FULL", "未知（FULL）", false],
    [" incr", "未知（ incr）", false],
    ["   ", "未设置", false],
    [null, "未设置", false],
    ["", "未设置", false],
  ] as const) {
    assert.equal(formatFieldMappingLoadMode(loadMode), label);
    assert.equal(isCompleteFieldMappingTableConfig({ ...target, loadMode }), complete);
  }
  assert.equal(isCompleteFieldMappingTableConfig({ ...target, loadMode: "incr", targetLayer: "" }), false);
  assert.equal(isCompleteFieldMappingTableConfig({ ...target, loadMode: "incr", targetTable: " " }), false);
  const summary = summarizeTables([{
    sourceSystemId: 1,
    srcTable: "source",
    targetLayer: "DWS",
    targetTable: "DWS_EXAMPLE",
    loadMode: "full",
    targetField: "   ",
  }]);
  assert.equal(summary[0]?.mappedCount, 0);
});

test("source lookup keeps padded decimal IDs exact and delegates technical aliases to the server", () => {
  assert.ok(matchesMappingSource("٠٠０", 0));
  assert.ok(matchesMappingSource("００٢٧", 27));
  assert.ok(matchesMappingSource("𝟎𝟐𝟕", 27));
  assert.ok(matchesMappingSource("legacy-source", 27));
  const signed = "-9223372036854775808";
  const rows = [{ sourceSystemId: signed }, { sourceSystemId: 1 }];
  assert.deepEqual(filterFieldMappingRows(rows, { sourceSystemPk: signed, sourceSystemId: 1 }), [rows[0]]);
  assert.deepEqual(filterFieldMappingRows(rows, { sourceSystemPk: "not-a-number" }), []);
  assert.ok(matchesMappingSource("-２７", -27, true));
  assert.ok(!matchesMappingSource("-27", 27, true));
  assert.ok(!matchesMappingSource("٠٠٢٧", 28));
  assert.ok(!matchesMappingSource("9007199254740993", "9007199254740992"));
});

test("mock source links canonicalize the same decimals for navigation, results, stats and export", async () => {
  const snapshot = async (sourceSystemId: string) => {
    const params = { page: 1, pageSize: 20, sourceSystemId };
    return [
      await getFieldMappingSourceSystems(params), await getFieldMappings(params), await getFieldMappingStats(params),
      getFieldMappingMockExportRows("field", params),
    ] as const;
  };
  const canonical = await snapshot("1");
  assert.equal(canonical[0].total, 1);
  assert.ok(canonical[1].total > 0);
  for (const key of ["01", "００１", "٠١"]) assert.deepEqual(await snapshot(key), canonical);
  assert.equal((await snapshot("not-a-source"))[1].total, 0);
});

test("source-system options retain duplicate names and expose name/code labels", async () => {
  const first = await getFieldMappingSourceSystems({ page: 1, pageSize: 1 });
  const second = await getFieldMappingSourceSystems({ page: 2, pageSize: 1 });
  assert.ok(first.total > 1);
  assert.equal(first.items.length, 1);
  assert.equal(first.total, second.total);
  assert.notEqual(first.items[0]?.id, second.items[0]?.id);
  const { items: options } = await getFieldMappingSourceSystems({ page: 1, pageSize: first.total });
  assert.equal(options.length, first.total);
  assert.equal(new Set(options.map((item) => item.id)).size, options.length);
  options.forEach((item) => {
    assert.equal(formatSystemLabel(item), `${item.name} · ${item.systemCode}`);
    assert.doesNotMatch(formatSystemLabel(item), new RegExp(`#${item.id}`));
  });
});
