import assert from "node:assert/strict";
import test from "node:test";
import {
  catalogComment, deleteAssetTable, getAssetCatalog, getAssetDetail, getAssetFieldPage, getFieldReferencePage, getSelectedFields,
  getSelectedTables, getTableReferencePage, resetAssetOverrides, saveAssetTable,
} from "./assets.ts";
import { getIndicatorReferencePage } from "./indicator.ts";
import { createReport, deleteReport, getReportCaliberPage, getReportDelayPage, getReportPeoplePage } from "./report.ts";
import { REPORTS } from "../data/reports.ts";
import { parseReferencePage, ReferencePageError } from "./referenceOptions.ts";

const query = { page: 1, pageSize: 2, keyword: "" };

test("a reference page rejects a full collection, inconsistent totals and wrong pages", () => {
  const valid = { page: 1, pageSize: 2, items: ["a", "b"], total: 9 };
  const parse = (body: unknown) => parseReferencePage(body, query, value => String(value));
  assert.deepEqual(parse(valid), valid);
  for (const invalid of [
    null, valid.items, { items: [] }, { ...valid, page: 2 }, { ...valid, pageSize: 3 },
    { ...valid, items: [...valid.items, "c"] }, { ...valid, total: 1 }, { ...valid, total: -1 },
    { ...valid, items: [] }, { ...valid, total: "9" },
  ]) assert.throws(() => parse(invalid), ReferencePageError);
  const past = { page: 2, pageSize: 2, items: [], total: 1 };
  assert.deepEqual(parseReferencePage(past, { ...query, page: 2 }, value => value), past);
});

test("Mock candidate pages expose only labels and preserve search beyond page one", async () => {
  const first = await getTableReferencePage(query);
  const next = await getTableReferencePage({ ...query, page: 2 });
  assert.equal(first.items.length, 2);
  assert.equal(first.total, next.total);
  const choice = next.items[0]!;
  assert.ok(!first.items.some(t => t.assetId === choice.assetId));
  assert.ok(!("fields" in choice));
  const selected = await getTableReferencePage({ ...query, keyword: choice.tableName });
  assert.ok(selected.items.some(t => t.assetId === choice.assetId));
  const indicator = (await getIndicatorReferencePage({ ...query, page: 2 })).items[0]!;
  assert.deepEqual(Object.keys(indicator).sort(), ["dimension", "indicatorId", "indicatorName", "path"]);
  const found = await getIndicatorReferencePage({ ...query, keyword: indicator.indicatorId });
  assert.ok(found.items.some(i => i.indicatorId === indicator.indicatorId));
});

test("new Mock tables remain selectable without contaminating other candidates", async () => {
  const name = "tmp_reference_option_年";
  const table = await saveAssetTable({ name, cn: "临时表", layer: "DWD", fields: [] });
  try {
    const result = await getTableReferencePage({ ...query, keyword: name });
    assert.equal(result.total, 1);
    assert.ok(typeof result.items[0]!.assetId === "number" && result.items[0]!.assetId > 0);
    assert.equal(result.items[0]!.tableName, name);
    const identity = { assetId: result.items[0]!.assetId };
    const renamed = await saveAssetTable({ ...table, name: "renamed_reference_表" }, identity);
    assert.equal(renamed.assetId, identity.assetId);
    assert.equal((await getAssetDetail(identity)).name, renamed.name);
    assert.equal((await getTableReferencePage({ ...query, keyword: name })).total, 0);
    await deleteAssetTable(identity);
    assert.equal((await getTableReferencePage({ ...query, keyword: renamed.name })).total, 0);
  } finally {
    await resetAssetOverrides();
  }
});

test("resetting the Mock catalog restores original identities after renaming a seeded table", async () => {
  const original = (await getTableReferencePage(query)).items[0]!;
  const identity = { assetId: original.assetId };
  try {
    const table = await getAssetDetail(identity);
    await saveAssetTable({ ...table, name: "renamed_seed_table" }, identity);
    assert.equal((await getAssetDetail(identity)).name, "renamed_seed_table");
  } finally {
    await resetAssetOverrides();
  }
  assert.equal((await getAssetDetail(identity)).name, original.tableName);
  assert.deepEqual((await getTableReferencePage(query)).items[0], original);
});

test("Mock report history combines active sources without returning report bodies", async () => {
  const name = "tmp_people_source";
  const code = "TEST_REF_HISTORY";
  const signal = new AbortController().signal;
  const people = { ...query, keyword: "TEST_PERSON_" };
  await saveAssetTable({ name, cn: "临时表", layer: "DWD", fields: [], owner: "TEST_PERSON_3" });
  try {
    await createReport({
      ...REPORTS[0]!, code, ownerName: " TEST_PERSON_1 ", maintainerName: "TEST_PERSON_2",
      statCaliber: "", dateCaliberOther: "TEST_RULE_1", dataDelay: "", dataTimelinessCustom: "TEST_DELAY_1",
    });
    try {
      const first = await getReportPeoplePage(people, signal);
      assert.equal(first.total, 3);
      assert.deepEqual(first.items, ["TEST_PERSON_1", "TEST_PERSON_2"]);
      assert.deepEqual((await getReportPeoplePage({ ...people, page: 2 }, signal)).items, ["TEST_PERSON_3"]);
      assert.deepEqual((await getReportCaliberPage({ ...query, keyword: "test_rule_" }, signal)).items, ["TEST_RULE_1"]);
      assert.deepEqual((await getReportDelayPage({ ...query, keyword: "test_delay_" }, signal)).items, ["TEST_DELAY_1"]);
    } finally {
      await deleteReport(code);
    }
    assert.deepEqual((await getReportPeoplePage(people, signal)).items, ["TEST_PERSON_3"]);
  } finally {
    await resetAssetOverrides();
  }
  assert.equal((await getReportPeoplePage(people, signal)).total, 0);
});

test("Mock fields keep stable IDs across save and rename, without descriptions or enum bodies", async () => {
  const table = await saveAssetTable({
    name: "editor_tmp", cn: "新表", layer: "DWD", fields: [1, 2, 3].map(n => ({
      name: "column_" + n, cn: "字段" + n, type: "string", enum: "large value",
    })),
  });
  const assetId = table.assetId;
  assert.ok(typeof assetId === 'number' && Number.isSafeInteger(assetId));
  const signal = new AbortController().signal;
  try {
    const summary = await getAssetCatalog({ assetId }, signal);
    assert.equal(summary.fieldCount, 3);
    assert.equal("fields" in summary, false);
    const columnPage = await getAssetFieldPage(assetId, "manual", { ...query, page: 2 }, signal);
    assert.equal(columnPage.total, 3);
    assert.equal(columnPage.items[0]?.name, "column_3");
    assert.equal("enum" in columnPage.items[0]!, false);
    const matched = await getAssetFieldPage(assetId, "lineage", { ...query, keyword: "字段3" }, signal);
    assert.equal(matched.total, 1);
    assert.equal(catalogComment(matched.items[0]!), "字段3");
    assert.equal(catalogComment({ ...matched.items[0]!, description: "额外说明" }), "字段3 · 额外说明");
    const first = await getFieldReferencePage(assetId, query);
    const last = await getFieldReferencePage(assetId, { ...query, page: 2 });
    assert.equal(first.total, 3);
    assert.equal(first.items.length, 2);
    assert.equal(last.items.length, 1);
    const item = last.items[0]!;
    assert.ok(typeof item.fieldId === 'number' && item.fieldId > 0);
    assert.deepEqual(item, { assetId, fieldId: table.fields[2]!.fieldId, name: "column_3", cn: "字段3" });
    assert.deepEqual((await getFieldReferencePage(assetId, { ...query, keyword: "字段3" })).items, [item]);
    assert.deepEqual(await getSelectedFields([item, item], signal), [item]);
    assert.deepEqual(await getSelectedFields([], signal), []);
    assert.deepEqual(await getSelectedTables([], signal), []);
    await assert.rejects(getFieldReferencePage(0, query), ReferencePageError);
    // TableEditor submits editable columns only, including on a metadata-only edit.
    const columns = table.fields.map(({ name, cn, type, nullable, pk, part, enum: value }) =>
      ({ name, cn, type, nullable, pk, part, enum: value }));
    await saveAssetTable({ ...table, fields: columns, desc: "updated" }, { assetId });
    assert.deepEqual(await getSelectedFields([item], signal), [item]);
    await saveAssetTable({ ...table, fields: columns, name: "renamed_editor_tmp" }, { assetId });
    const selected = await getSelectedTables([assetId, assetId], signal);
    assert.equal(selected.length, 1);
    assert.equal(selected[0]!.tableName, "renamed_editor_tmp");
    assert.deepEqual(await getSelectedFields([item], signal), [item]);
    await deleteAssetTable({ assetId });
    assert.deepEqual(await getSelectedFields([item], signal), []);
    assert.deepEqual(await getSelectedTables([assetId], signal), []);
  } finally {
    await resetAssetOverrides();
  }
});

test("a seeded Mock table keeps added column IDs on edit and does not resurrect deleted IDs", async () => {
  const { assetId } = (await getTableReferencePage(query)).items[0]!;
  const original = await getAssetDetail({ assetId });
  const field = { name: "extra_column", cn: "补充", type: "string", nullable: true, part: false, pk: false, enum: null };
  const fields = [...original.fields, field];
  try {
    const added = await saveAssetTable({ ...original, fields }, { assetId });
    await assert.rejects(saveAssetTable({
      ...original, fields: [...fields, { ...field, name: field.name.toUpperCase() }],
    }, { assetId }));
    const updated = await saveAssetTable({ ...original, desc: "edited", fields }, { assetId });
    assert.equal(added.fields.at(-1)!.fieldId, updated.fields.at(-1)!.fieldId);
    await saveAssetTable(original, { assetId });
    const restored = await saveAssetTable({ ...original, fields }, { assetId });
    assert.notEqual(added.fields.at(-1)!.fieldId, restored.fields.at(-1)!.fieldId);
  } finally {
    await resetAssetOverrides();
  }
});
