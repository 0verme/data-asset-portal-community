import assert from 'node:assert/strict';
import test from 'node:test';
import {
  normalizeSystemManagementPage,
  sliceSystemManagementPage,
  systemManagementPageUrl,
} from './systemManagementPagination.ts';

test('system page URL always sends page metadata and safely encodes list search terms', () => {
  const url = systemManagementPageUrl('/system/param-dicts/page', {
    keyword: '分类 A/值', page: 2, pageSize: 10,
  }, { categoryCode: 'SYS_STATUS' });
  const parsed = new URL(url, 'http://fixture.invalid');
  assert.equal(parsed.pathname, '/system/param-dicts/page');
  assert.equal(parsed.searchParams.get('page'), '2');
  assert.equal(parsed.searchParams.get('pageSize'), '10');
  assert.equal(parsed.searchParams.get('keyword'), '分类 A/值');
  assert.equal(parsed.searchParams.get('categoryCode'), 'SYS_STATUS');
  assert.equal(systemManagementPageUrl('/system/users/page', { page: 1, pageSize: 20 }), '/system/users/page?page=1&pageSize=20');
});

test('system page normalizer requires an explicit, internally typed envelope', () => {
  assert.deepEqual(normalizeSystemManagementPage<number>(
    { items: [1, 2], total: 23, page: 2, pageSize: 10 }, '用户列表',
  ), { items: [1, 2], total: 23, page: 2, pageSize: 10 });
  assert.throws(
    () => normalizeSystemManagementPage({ items: [], total: 0 }, '用户列表'),
    /用户列表接口返回格式无效/,
  );
  assert.throws(
    () => normalizeSystemManagementPage({ items: null, total: 0, page: 1, pageSize: 20 }, '菜单列表'),
    /菜单列表接口返回格式无效/,
  );
  assert.throws(
    () => normalizeSystemManagementPage({ items: [], total: -1, page: 0, pageSize: 0 }, '参数字典列表'),
    /参数字典列表接口返回格式无效/,
  );
});

test('mock system pages are slices but keep complete collection totals and stable out-of-range metadata', () => {
  const records = Array.from({ length: 23 }, (_, index) => index + 1);
  assert.deepEqual(sliceSystemManagementPage(records, 2, 10), {
    items: records.slice(10, 20), total: 23, page: 2, pageSize: 10,
  });
  assert.deepEqual(sliceSystemManagementPage(records, 99, 10), {
    items: [], total: 23, page: 99, pageSize: 10,
  });
});

test('role options reject wrong selections, partial pages, duplicate codes and disabled candidates', async () => {
  const { normalizeRoleOptions } = await import('./systemRoles.ts');
  const option = { roleCode: 'edit', name: 'Editor', enabled: 'enabled' };
  const retired = { roleCode: 'old', name: 'Retired', enabled: 'disabled' };
  const query = { page: 2, pageSize: 2, selectedId: 'old' };
  const page = { page: 2, pageSize: 2, total: 3, items: [option], selected: retired };
  assert.deepEqual(normalizeRoleOptions(page, query), page);
  for (const patch of [
    { page: 1 }, { pageSize: 3 }, { items: [] }, { total: 4, items: [option, option] },
    { selected: option }, { selected: undefined }, { items: [retired] }, { items: [null] },
  ]) {
    assert.throws(() => normalizeRoleOptions({ ...page, ...patch }, query));
  }
});

test('mock role options mirror selection, filtering and projection without changing full role management', async () => {
  const { getRoleOptions, getRoles, createRole, deleteRole } = await import('./systemRoles.ts');
  const signal = new AbortController().signal;
  const draft = { roleCode: 'read_old', name: 'Reader', enabled: 'disabled', permissionCodes: [] };
  const old = await createRole(draft);
  try {
    const full = await getRoles();
    assert.deepEqual(full.find(row => row.roleCode === old.roleCode), old);
    const result = await getRoleOptions({ page: 2, pageSize: 1, selectedId: old.roleCode }, signal);
    assert.equal(result.total, full.length - 1);
    assert.deepEqual(result.selected, { roleCode: 'read_old', name: 'Reader', enabled: 'disabled' });
    assert.deepEqual(Object.keys(result.items[0]!).sort(), ['enabled', 'name', 'roleCode']);
    const filtered = await getRoleOptions({ page: 1, pageSize: 20, keyword: 'AdMiN', selectedId: old.roleCode }, signal);
    assert.deepEqual(filtered.items.map(x => x.roleCode), ['admin']);
    assert.deepEqual(filtered.selected, result.selected);
  } finally {
    await deleteRole(old.roleCode);
  }
});

test('mock role options sort builtins first, then codes, before slicing the page', async () => {
  const { getRoleOptions, getRoles, createRole, deleteRole } = await import('./systemRoles.ts');
  const signal = new AbortController().signal;
  const custom = ['zeta', 'alpha'];
  try {
    for (const roleCode of custom) await createRole({ roleCode, name: roleCode, permissionCodes: [] });
    const original = await getRoles();
    const page = await getRoleOptions({ page: 1, pageSize: 3, selectedId: 'zeta' }, signal);
    assert.deepEqual(page.items.map(row => row.roleCode), ['admin', 'maintainer', 'alpha']);
    assert.deepEqual(page.selected, { roleCode: 'zeta', name: 'zeta', enabled: 'enabled' });
    assert.deepEqual(await getRoles(), original);
  } finally {
    for (const code of custom) await deleteRole(code);
  }
});
