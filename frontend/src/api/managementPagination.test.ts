import assert from 'node:assert/strict';
import test from 'node:test';

import {
  getApiAssetPage, getApiAssets, getApiAsset, getApiDownstreamSystems, getApiSystemPage, normalizeApiSystemPage,
} from './apiAssets.ts';
import {
  createManualCodeValue,
  deleteManualCodeValue,
  getManualCodeTablePage,
  getManualCodeTables,
  getManualCodeValue,
  getManualCodeValuePage,
  updateManualCodeValue,
  updateManualCodeValueStatus,
} from './manualCodeTables.ts';
import { getPortalStats } from './portal.ts';
import {
  getRootAbbreviations, getRootCategories, getRootPage, getRoots, importRoots, lookupRoots, resetRootOverrides,
} from './root.ts';

test('API asset page is ordered, filtered before mock slicing, and retains complete legacy list/detail', async () => {
  const all = await getApiAssets();
  assert.ok(all.length > 1);
  const pageSize = 2;
  const first = await getApiAssetPage({ page: 1, pageSize });
  assert.equal(first.total, all.length);
  assert.equal(first.items.length, Math.min(pageSize, all.length));
  const collected = [];
  for (let page = 1; page <= Math.ceil(first.total / pageSize); page += 1) {
    collected.push(...(await getApiAssetPage({ page, pageSize })).items);
  }
  assert.deepEqual(
    collected.map((item) => item.code),
    [...all].sort((left, right) => left.code.localeCompare(right.code)).map((item) => item.code),
  );
  assert.equal(new Set(collected.map((item) => item.code)).size, all.length);
  const target = all[0];
  assert.ok(target);
  const filtered = await getApiAssetPage({ status: target.status, method: target.method, keyword: target.code, page: 1, pageSize: 1 });
  assert.equal(filtered.total, 1);
  assert.equal(filtered.items[0]?.code, target.code);
  assert.equal(filtered.stats.total, all.length);
  assert.equal((await getApiAssets()).length, all.length);
  assert.equal((await getApiAsset(target.code)).code, target.code);
});

test('API asset read views and paged system selection agree with the complete mock catalog', async () => {
  const signal = new AbortController().signal;
  const full = await getApiAssets();
  const legacy = await getApiDownstreamSystems();
  const query = { keyword: '', page: 1, pageSize: 2, selectedId: '', usedOnly: false };
  const editor = await getApiSystemPage(query, signal);
  assert.equal(editor.total, legacy.length);
  const offPage = legacy.find(row => !editor.items.some(item => item.id === row.id))!;
  const chosen = await getApiSystemPage({ ...query, keyword: 'not-present-99', selectedId: String(offPage.id) }, signal);
  assert.deepEqual(chosen.items, []);
  assert.deepEqual(chosen.selected, offPage);
  const used = await getApiSystemPage({ ...query, usedOnly: true, pageSize: 100 }, signal);
  assert.equal(used.total, legacy.filter(system => full.some(api => api.systemId === system.id)).length);
  for (const system of used.items) {
    assert.equal(system.count, full.filter(api => api.systemId === system.id).length);
  }
  const summary = await getApiAssetPage({ view: 'summary', includeSystemFacets: false });
  const nav = await getApiAssetPage({ view: 'navigation' });
  assert.deepEqual(nav.items, []);
  assert.deepEqual(nav.facets, summary.facets);
  assert.deepEqual(nav.stats, { total: full.length });
  assert.deepEqual(summary.facets.downstreamSystemId, {});
  const record = await getApiAsset(summary.items[0]!.code);
  assert.deepEqual(summary.items[0], { ...record, description: '', remark: '', params: [], responseFields: [], relations: [] });
  assert.deepEqual(await getApiAsset(record.code, { reader: true }), { ...record, params: [], responseFields: [] });
});

test('API system pages reject unbounded, mismatched or incomplete responses and keep the server page size', () => {
  const query = { keyword: '', page: 1, pageSize: 20, selectedId: '5', usedOnly: true };
  const item = { id: 1, name: 'Orders', short_name: 'O', status: 'enabled', count: 3 };
  const page = { page: 1, pageSize: 1, total: 3, items: [item], selected: { ...item, id: 5, status: 'disabled' } };
  assert.deepEqual(normalizeApiSystemPage(page, query), page);
  const exact = { ...page, selected: { ...item, id: '9007199254740993' } };
  assert.deepEqual(normalizeApiSystemPage(exact, { ...query, selectedId: exact.selected.id }), exact);
  for (const id of [2 ** 53, '9223372036854775808', '03', '3.5', '1e1', null]) {
    assert.throws(() => normalizeApiSystemPage({ ...page, items: [{ ...item, id }] }, query));
  }
  for (const bad of [
    null, { items: [item] }, { ...page, items: [] }, { ...page, items: [null] }, { ...page, items: [{ ...item, count: 0 }] },
    { ...page, page: 2 }, { ...page, pageSize: 21 }, { ...page, total: 0 }, { ...page, selected: item },
    { ...page, items: [item, item], pageSize: 2 }, { ...page, items: [item, item] },
  ]) assert.throws(() => normalizeApiSystemPage(bad, query), /Invalid API system page/);
});

test('root mock mode stays empty until confirmed database content is available', async () => {
  const all = await getRoots();
  assert.deepEqual(all, []);
  const first = await getRootPage({ page: 1, pageSize: 2, cat: '业务对象' });
  assert.deepEqual(first.items, []);
  assert.equal(first.total, 0);
  assert.equal(first.stats.total, 0);
  const categories = await getRootCategories();
  assert.ok(categories.length > 0);
  assert.ok(categories.every((category) => category.count === 0));
  const abbreviations = await getRootAbbreviations();
  assert.deepEqual(abbreviations, []);
});

test('root Mock keeps full legacy imports and looks up exactly the requested abbreviations', async () => {
  const signal = new AbortController().signal;
  const rows = Array.from({ length: 105 }, (_, i) => ({
    abbr: 'sample' + i, en: 'Sample', cn: '词根' + i, cat: '类别', desc: '说明', example: 'example_id',
  }));
  try {
    const legacy = await importRoots(rows);
    assert.equal(legacy.inserted, rows.length);
    assert.equal(legacy.items.length, rows.length);
    const tail = { ...rows[104]!, cn: '末行' };
    assert.deepEqual(await importRoots([tail], true), { inserted: 0, updated: 1 });
    assert.deepEqual(await lookupRoots([], signal), []);
    assert.deepEqual(await lookupRoots(['sample104', 'missing', 'sample104'], signal), [tail]);
    assert.equal((await lookupRoots(rows.slice(0, 100).map(row => row.abbr), signal)).length, 100);
    await assert.rejects(lookupRoots(Array(101).fill('sample0'), signal));
    for (const invalid of ['   ', ' x ', 'a'.repeat(65), 'bad_value']) {
      await assert.rejects(lookupRoots([invalid], signal));
    }
    assert.equal((await getRootAbbreviations()).length, rows.length);
    assert.equal((await getRoots()).length, rows.length);
  } finally {
    await resetRootOverrides();
  }
});

test('manual code-table management page keeps global status/style stats and legacy list complete', async () => {
  const all = await getManualCodeTables();
  assert.equal(all.length, 11);
  assert.equal((await getPortalStats()).find((stat) => stat.label === '码值表')?.value, String(all.length));
  const pageSize = 1;
  const first = await getManualCodeTablePage({}, 1, pageSize);
  assert.equal(first.total, all.length);
  assert.equal(first.items.length, 1);
  assert.equal(first.stats.total, all.length);
  assert.equal(first.stats.enabled, all.filter((item) => item.status === 'enabled').length);
  assert.equal(first.stats.disabled, all.filter((item) => item.status === 'disabled').length);
  assert.equal(first.stats.styleCount, 5);
  assert.deepEqual(first.facets.styles, { enum: 5, dim: 2, status: 1, map: 2, custom: 1 });
  assert.equal(first.facets.styleTotal, all.length);
  assert.equal(first.facets.statusTotal, all.length);
  assert.equal(first.facets.statuses.enabled, all.filter((item) => item.status === 'enabled').length);
  const target = all[0];
  assert.ok(target);
  const filtered = await getManualCodeTablePage({ style: target.style, status: target.status, keyword: target.tableCode }, 1, 20);
  assert.equal(filtered.total, 1);
  assert.equal(filtered.items[0]?.tableCode, target.tableCode);
  assert.equal(filtered.facets.styleTotal, 1);
  assert.equal(filtered.facets.statusTotal, 1);
  assert.equal(filtered.facets.statuses.enabled, target.status === 'enabled' ? 1 : 0);
  assert.equal(filtered.facets.statuses.disabled, target.status === 'disabled' ? 1 : 0);
  assert.equal((await getManualCodeTables()).length, all.length);
});

test('manual code values page filters, paginates, opens details, and manages only stored values', async () => {
  const legacy = (await getManualCodeTables()).find((table) => table.tableCode === "ORDER_STATUS");
  assert.ok(legacy);
  assert.equal((await getManualCodeValuePage(legacy.id)).total, 6);
  await assert.rejects(createManualCodeValue(legacy.id, {
    code: "FIXTURE", label: "历史只读", description: "", status: "enabled",
  }), /仅供兼容读取/);

  const table = (await getManualCodeTables()).find((item) => item.tableCode === "ADMIN_DIVISION");
  assert.ok(table);
  const tableId = table.id;
  const empty = await getManualCodeValuePage(tableId, {}, 1, 5);
  assert.equal(empty.total, 0);
  assert.equal(empty.stats.total, 0);
  assert.deepEqual(empty.items, []);

  const created = await createManualCodeValue(tableId, {
    code: 'PENDING', label: '待处理', description: '等待业务处理', status: 'enabled',
  });
  assert.equal(created.code, 'PENDING');
  assert.equal((await getManualCodeValue(tableId, created.id)).label, '待处理');

  const firstPage = await getManualCodeValuePage(tableId, {}, 1, 1);
  assert.equal(firstPage.total, 1);
  assert.equal(firstPage.stats.total, 1);
  assert.equal(firstPage.items[0]?.id, created.id);
  const filtered = await getManualCodeValuePage(tableId, { keyword: '业务', status: 'enabled' }, 1, 5);
  assert.equal(filtered.total, 1);
  assert.equal(filtered.items[0]?.code, 'PENDING');

  await updateManualCodeValue(tableId, created.id, {
    code: 'PENDING', label: '等待中', description: '等待业务处理', status: 'enabled',
  });
  await updateManualCodeValueStatus(tableId, created.id, 'disabled');
  const disabled = await getManualCodeValuePage(tableId, { status: 'disabled' }, 1, 5);
  assert.equal(disabled.total, 1);
  assert.equal(disabled.items[0]?.label, '等待中');
  await deleteManualCodeValue(tableId, created.id);
  assert.equal((await getManualCodeValuePage(tableId)).stats.total, 0);
});
