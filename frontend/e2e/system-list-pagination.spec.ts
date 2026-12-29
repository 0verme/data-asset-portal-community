import { expect, test, type Page, type Route } from '@playwright/test';
import type { MockUpstreamSystem } from '../src/data/upstreamSystems.ts';
import type { PushSystemItem } from '../src/data/pushSystems.ts';

type Kind = 'upstream' | 'push';
type CatalogItem = MockUpstreamSystem | PushSystemItem;
const remote = process.env['VITE_API_MODE'] === 'remote';

function upstream(index: number): MockUpstreamSystem {
  return {
    id: `up_${String(index).padStart(2, '0')}`, abbr: `SYS${String(index).padStart(2, '0')}`,
    name: `Remote upstream ${index}`, dbType: index === 21 ? 'TAIL_DB' : 'PostgreSQL',
    host: 'fixture.demo.invalid', db: 'fixture', schema: 'fixture', unloadTimes: ['02:00'],
    status: index % 2 ? 'enabled' : 'disabled', owner: 'Fixture owner',
    dept: index === 21 ? 'Tail department' : 'Fixture department', desc: 'Synthetic pagination fixture',
  };
}

function push(index: number): PushSystemItem {
  return {
    id: `PUSH_${String(index).padStart(2, '0')}`, abbr: `SYS${String(index).padStart(2, '0')}`,
    name: `Remote push ${index}`, protocol: index === 21 ? 'TAIL_PROTOCOL' : 'SFTP',
    host: 'fixture.demo.invalid', port: 22, account: 'fixture', auth: 'password',
    downstreamContact: 'Fixture contact', dataDeveloperContact: 'Fixture developer',
    dept: index === 21 ? 'Tail department' : 'Fixture department', desc: 'Synthetic pagination fixture',
    status: index % 2 ? 'enabled' : 'disabled', importanceLevel: index === 1 ? 'important' : 'normal', latestOutputTime: '',
    jobs: [{
      id: `JOB_${index}`, cn: `Remote job ${index}`, sourcePath: '/fixture', sourceFileName: `source_${index}.csv`,
      targetPath: '/fixture', targetFileName: `target_${index}.csv`, freqType: index === 21 ? 'only-last' : 'T+1', freq: '',
      delimiter: '|', encoding: 'UTF-8', rowCnt: '', enabled: true, desc: 'Synthetic job',
      fields: [{ name: 'fixture_id', cn: 'Fixture ID', src: 'DWM', type: 'string', meaning: 'Synthetic field' }],
    }],
  };
}

function text(item: CatalogItem, key: string): string {
  return String((item as unknown as Record<string, unknown>)[key] || '');
}

interface FixtureOptions {
  failLists?: boolean;
  holdNavigation?: Promise<void>;
  holdWrite?: Promise<void>;
  failOptionsFirst?: boolean;
  maxPageSize?: number;
  onProbe?: (route: Route, url: URL) => Promise<void>;
  onList?: (route: Route, url: URL, payload: unknown) => Promise<void>;
}

async function fixture(page: Page, kind: Kind, options: FixtureOptions = {}) {
  let items: CatalogItem[] = Array.from({ length: 21 }, (_, offset) => kind === 'upstream' ? upstream(offset + 1) : push(offset + 1));
  const lists: URL[] = [];
  const navigation: URL[] = [];
  const probes: URL[] = [];
  const details: string[] = [];
  const views: URL[] = [];
  const writes: string[] = [];
  const optionRequests: string[] = [];
  const endpoint = kind === 'upstream' ? '/api/upstreams/systems' : '/api/push/systems';
  await page.addInitScript(() => {
    localStorage.setItem('dap_auth', JSON.stringify({ role: 'admin', user: 'pagination-fixture', name: 'Pagination fixture' }));
    localStorage.setItem('dap-theme', 'light');
  });
  await page.route(/^https?:\/\/[^/]+\/api(?:\/|$)/, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (path === '/api/auth/me') {
      await route.fulfill({ json: { data: { role: 'admin', user: 'pagination-fixture', name: 'Pagination fixture',
        permissions: ['upstream:read', 'upstream:write', 'push:read', 'push:write', 'system:menu:read'] } } });
      return;
    }
    if (path === '/api/public-catalog/config') {
      await route.fulfill({ json: { profile: 'internal', exportEnabled: false } });
      return;
    }
    const optionEndpoint = kind === 'upstream' ? '/api/upstreams/options' : '/api/push/options';
    if (path === optionEndpoint && request.method() === 'GET') {
      optionRequests.push(path);
      if (options.failOptionsFirst && optionRequests.length === 1) {
        await route.fulfill({ status: 503, json: { error: { message: 'Synthetic dictionary unavailable' } } });
        return;
      }
      const categories = kind === 'upstream'
        ? {
            UPSTREAM_DB_TYPE: [{ code: 'CUSTOM_DB', name: '制造数据库', value: '制造数据库' }],
            UPSTREAM_DEPT: [{ code: 'EQUIPMENT', name: '设备管理部', value: '设备管理部' }],
          }
        : {
            PUSH_PROTOCOL: [{ code: 'CUSTOM_PROTOCOL', name: 'Custom HTTPS', value: 'CUSTOM_HTTPS' }],
            PUSH_AUTH_TYPE: [{ code: 'OIDC', name: 'OIDC', value: 'OIDC workload identity' }],
            UPSTREAM_DEPT: [{ code: 'EQUIPMENT', name: '设备管理部', value: '设备管理部' }],
            PUSH_DELIMITER: [{ code: 'CARET', name: 'Caret', value: '^' }],
            FILE_ENCODING: [{ code: 'UTF16LE', name: 'UTF-16LE', value: 'UTF-16LE' }],
            FREQ_TYPE: [{ code: 'EVERY_QUARTER', name: 'Every quarter', value: 'EVERY_QUARTER' }],
          };
      await route.fulfill({ json: { categories, missingCategories: [] } });
      return;
    }
    if (path === '/api/push/system-id' && request.method() === 'GET') {
      probes.push(url);
      if (options.onProbe) await options.onProbe(route, url);
      else await route.fulfill({ json: {
        exists: items.some((item) => item.id === url.searchParams.get('systemId') && item.id !== url.searchParams.get('excludeId')),
      } });
      return;
    }
    if (path === endpoint && request.method() === 'GET') {
      if (url.searchParams.get('view') === 'navigation') navigation.push(url);
      else lists.push(url);
      if (options.failLists) {
        await route.fulfill({ status: 500, json: { error: { message: 'Synthetic list unavailable' } } });
        return;
      }
      const query = url.searchParams;
      const facets: Record<string, Record<string, number>> = {};
      const keys = kind === 'upstream' ? ['status', 'dbType', 'dept'] : ['status', 'protocol', 'dept', 'importanceLevel'];
      for (const key of keys) {
        facets[key] = {};
        for (const item of items) {
          const value = text(item, key);
          if (value) facets[key]![value] = (facets[key]![value] || 0) + 1;
        }
      }
      if (query.get('view') === 'navigation') {
        if (navigation.length === 1) await options.holdNavigation;
        const { dept: _dept, ...visible } = facets;
        await route.fulfill({ json: { facets: visible, stats: { systemCount: items.length } } });
        return;
      }
      let matches = items.filter((item) => {
        if (keys.some((key) => query.get(key) && text(item, key) !== query.get(key))) return false;
        const keyword = (query.get('keyword') || '').toLowerCase();
        return !keyword || [item.id, item.name, item.abbr, item.dept, item.desc,
          ...('jobs' in item ? item.jobs.flatMap((job) => [job.id, job.cn, job.sourceFileName, job.targetFileName]) : []),
        ].some((value) => String(value || '').toLowerCase().includes(keyword));
      });
      const key = query.get('sortKey') || (kind === 'upstream' ? 'abbr' : 'importanceLevel');
      const direction = query.get('sortDirection') === 'desc' ? -1 : 1;
      matches = matches.sort((left, right) => {
        const primary = key === 'importanceLevel'
          ? Number(text(left, key) !== 'important') - Number(text(right, key) !== 'important')
          : text(left, key).localeCompare(text(right, key));
        return primary * direction || left.id.localeCompare(right.id);
      });
      if (!query.has('page') && !query.has('pageSize')) {
        await route.fulfill({ json: { items: matches } });
        return;
      }
      const requestedPage = Number(query.get('page') || 1);
      const pageSize = Math.min(options.maxPageSize ?? 100, Number(query.get('pageSize') || 20));
      const payload = {
        items: matches.slice((requestedPage - 1) * pageSize, requestedPage * pageSize).map((item) =>
          'jobs' in item ? { ...item, jobs: [], jobCount: item.jobs.length } : item),
        total: matches.length, page: requestedPage, pageSize, facets,
        options: kind === 'upstream'
          ? { dbTypes: Object.keys(facets['dbType']!), depts: Object.keys(facets['dept']!) }
          : { systemIds: query.get('includeSystemIds') === 'false' ? [] : items.map((item) => item.id), protocols: Object.keys(facets['protocol']!), depts: Object.keys(facets['dept']!),
            freqTypes: ['T+1', 'only-last'] },
        stats: { systemCount: items.length, jobCount: kind === 'push' ? items.length : 0 },
      };
      if (options.onList) await options.onList(route, url, payload);
      else await route.fulfill({ json: payload });
      return;
    }
    if (path === endpoint && request.method() === 'POST') {
      writes.push('POST');
      await route.fulfill({ status: 201, json: { data: request.postDataJSON() } });
      return;
    }
    if (path.startsWith(`${endpoint}/`)) {
      const id = decodeURIComponent(path.slice(endpoint.length + 1).split('/')[0]!);
      if (request.method() === 'DELETE') {
        writes.push(`DELETE ${id}`);
        items = items.filter((item) => item.id !== id);
        await route.fulfill({ json: { message: 'Deleted synthetic item' } });
        return;
      }
      if (request.method() === 'PUT') {
        writes.push(`PUT ${id}`);
        await options.holdWrite;
        if (kind === 'push' && path.includes('/jobs/')) {
          const item = items.find((entry) => entry.id === id);
          if (!item || !('jobs' in item)) throw new Error('Unknown job owner');
          const job = request.postDataJSON() as PushSystemItem['jobs'][number];
          expect(path).toBe(`${endpoint}/${id}/jobs/${job.id}`);
          item.jobs = [job];
          await route.fulfill({ json: { data: job } });
          return;
        }
        if (kind === 'push') {
          expect(path).toBe(`${endpoint}/${id}/metadata`);
          expect(request.postDataJSON()).not.toHaveProperty('jobs');
          expect(request.postDataJSON()).not.toHaveProperty('jobCount');
        }
        const payload = request.postDataJSON() as CatalogItem;
        items = items.map((item) => item.id === id ? { ...item, ...payload } : item);
        await route.fulfill({ json: { data: items.find((item) => item.id === id) } });
        return;
      }
      details.push(path);
      const item = items.find((item) => item.id === id);
      if (item && 'jobs' in item) {
        views.push(url);
        const view = url.searchParams.get('view');
        const jobs = view === 'summary' ? [] : view === 'job'
          ? item.jobs.filter((job) => job.id === url.searchParams.get('jobId')) : item.jobs;
        await route.fulfill({ json: { data: { ...item, jobs, jobCount: item.jobs.length,
          ...(view === 'jobs' && { page: 1, pageSize: 20, total: jobs.length }) } } });
        return;
      }
      await route.fulfill({ status: item ? 200 : 404, json: item ? { data: item } : { error: { message: 'Fixture not found' } } });
      return;
    }
    await route.fulfill({ json: { items: [] } });
  });
  return { lists, navigation, details, views, writes, optionRequests, probes };
}

async function choose(page: Page, label: string, option: string) {
  await page.getByRole('combobox', { name: label, exact: true }).click();
  await page.getByRole('option', { name: option, exact: true }).click();
}

async function openList(page: Page, kind: Kind) {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`/${kind}?view=list`);
  await expect(page.locator('table.dt tbody tr')).toHaveCount(20, { timeout: 20_000 });
}

for (const kind of ['upstream', 'push'] as const) {
  const title = kind === 'upstream' ? '上游系统分页' : '下游系统分页';
  const sortLabel = kind === 'upstream' ? '上游系统排序' : '下游系统排序';
  const lastId = kind === 'upstream' ? 'up_21' : 'PUSH_21';
  const lastName = `Remote ${kind} 21`;
  const tail = kind === 'upstream' ? 'TAIL_DB' : 'TAIL_PROTOCOL';

  test(`system list pagination ${kind}: first, last, pageSize, sort/filter reset, empty and global facets`, async ({ page }) => {
    test.skip(!remote, 'Explicit remote HTTP fixture contract');
    const api = await fixture(page, kind);
    await openList(page, kind);
    const pager = page.getByRole('navigation', { name: title, exact: true });
    await expect(pager).toContainText('1 / 2');
    await expect(page.locator('.side-item').filter({ hasText: tail }).locator('.count')).toHaveText('1');
    if (kind === 'push') await expect(page.locator('td[data-label="作业数"] .t-num').first()).toHaveText('1');
    await pager.getByRole('button', { name: '下一页' }).click();
    await expect(page.locator('table.dt tbody tr')).toHaveCount(1);
    await expect(page.locator('table.dt tbody')).toContainText(lastName);
    await expect(pager.getByRole('button', { name: '下一页' })).toBeDisabled();
    await choose(page, '每页条数', '10');
    await expect(page.locator('table.dt tbody tr')).toHaveCount(10);
    await expect(pager).toContainText('1 / 3');
    await pager.getByRole('button', { name: '下一页' }).click();
    await expect(pager).toContainText('2 / 3');
    await choose(page, sortLabel, '标识降序');
    await expect(pager).toContainText('1 / 3');
    await expect(page.locator('table.dt tbody tr').first()).toContainText(lastName);
    await page.locator('.side-item').filter({ hasText: tail }).click();
    await expect(page.locator('table.dt tbody tr')).toHaveCount(1);
    await expect(pager).toContainText('1 / 1');
    await expect(page.locator('.side-item').filter({ hasText: kind === 'upstream' ? '全部类型' : '全部协议' }).locator('.count')).toHaveText('21');
    await page.locator('.search-input').fill('missing-pagination-fixture');
    await expect(page.locator('table.dt tbody tr')).toHaveCount(0);
    await expect(pager).toContainText('共 0 条');
    await expect(page.locator('.side-item').filter({ hasText: tail }).locator('.count')).toHaveText('1');
    if (kind === 'upstream') {
      await expect(page.locator('.upstream-summary-number')).toHaveText('11 / 21');
      await expect(page.locator('.upstream-summary-types')).toContainText('2 类');
    }
    expect(api.lists.length).toBeGreaterThan(3);
    if (kind === 'push') {
      expect(api.lists.every((url) => url.searchParams.get('includeSystemIds') === 'false')).toBe(true);
      expect(api.probes).toHaveLength(0);
    }
    expect(api.lists.every((url) => url.searchParams.has('page') && url.searchParams.has('pageSize'))).toBe(true);
    expect(api.lists.at(-1)?.searchParams.get('page')).toBe('1');
  });

  test(`system list pagination ${kind}: server pageSize normalization keeps every page reachable`, async ({ page }) => {
    test.skip(!remote, 'Explicit remote HTTP fixture contract');
    for (const size of [10, 7]) {
      await fixture(page, kind, { maxPageSize: size });
      await page.goto(`/${kind}?view=list`);
      await expect(page.locator('table.dt tbody tr')).toHaveCount(size, { timeout: 20_000 });
      const pager = page.getByRole('navigation', { name: title, exact: true });
      await expect(page.getByRole('combobox', { name: '每页条数', exact: true })).toContainText(String(size));
      await expect(pager).toContainText('1 / 3');
      await pager.getByRole('button', { name: '下一页' }).click();
      await expect(pager).toContainText('2 / 3');
      await pager.getByRole('button', { name: '下一页' }).click();
      await expect(page.locator('table.dt tbody tr')).toHaveCount(21 - 2 * size);
      await expect(page.locator('table.dt tbody')).toContainText(lastName);
    }
  });

  test(`system list pagination ${kind}: late page response cannot overwrite a newer page`, async ({ page }) => {
    test.skip(!remote, 'Explicit remote HTTP fixture contract');
    let release!: () => void;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    let held = false;
    await fixture(page, kind, { onList: async (route, url, payload) => {
      if (url.searchParams.get('page') === '2' && url.searchParams.get('pageSize') === '10') {
        held = true;
        await gate;
      }
      if (!page.isClosed()) await route.fulfill({ json: payload });
    } });
    try {
      await openList(page, kind);
      await choose(page, '每页条数', '10');
      await expect(page.locator('table.dt tbody tr')).toHaveCount(10);
      const pager = page.getByRole('navigation', { name: title, exact: true });
      await pager.getByRole('button', { name: '下一页' }).click();
      await expect.poll(() => held).toBe(true);
      await pager.getByRole('button', { name: '下一页' }).click();
      await expect(page.locator('table.dt tbody tr')).toHaveCount(1);
      await expect(page.locator('table.dt tbody')).toContainText(lastName);
      const lateResponse = page.waitForResponse((response) => {
        const url = new URL(response.url());
        return url.pathname.endsWith('/systems') && url.searchParams.get('page') === '2' && url.searchParams.get('pageSize') === '10';
      });
      release();
      await lateResponse;
      await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
      await expect(pager).toContainText('3 / 3');
      await expect(page.locator('table.dt tbody tr')).toHaveCount(1);
      await expect(page.locator('table.dt tbody')).toContainText(lastName);
    } finally {
      release();
    }
  });

  test(`system list pagination ${kind}: cross-page detail/edit/save/reload is independent of list membership`, async ({ page }) => {
    test.skip(!remote, 'Explicit remote HTTP fixture contract');
    const api = await fixture(page, kind);
    await page.goto(`/${kind}/${lastId}/edit`);
    const name = page.getByLabel('系统名称', { exact: true });
    await expect(name).toHaveValue(lastName, { timeout: 20_000 });
    const legacyOptionLabel = kind === 'upstream' ? '数据库类型' : '连接协议';
    await expect(page.getByRole('combobox', { name: legacyOptionLabel, exact: true })).toContainText(tail);
    if (kind === 'push') {
      expect(api.views.map((url) => url.searchParams.get('view'))).toEqual(['summary']);
      expect(api.views[0]!.pathname).toMatch(/admin-detail$/);
    }
    await name.fill(`Edited ${lastName}`);
    await page.getByRole('button', { name: '保存', exact: true }).click();
    const detailTitle = page.locator(kind === 'upstream' ? '.upstream-detail-title' : '.push-title');
    await expect(detailTitle).toHaveText(`Edited ${lastName}`);
    await page.reload();
    await expect(detailTitle).toHaveText(`Edited ${lastName}`);
    expect(api.writes).toContain(`PUT ${lastId}`);
    expect(api.probes).toHaveLength(0);
    expect(api.details.some((path) => path.includes(lastId))).toBe(true);
    expect(api.lists.every((url) => url.searchParams.has('page'))).toBe(true);
  });

  test(`system list pagination ${kind}: direct detail remains accessible when the unrelated list fails`, async ({ page }) => {
    test.skip(!remote, 'Explicit remote HTTP fixture contract');
    await fixture(page, kind, { failLists: true });
    await page.goto(`/${kind}/${lastId}`);
    await expect(page.locator(kind === 'upstream' ? '.upstream-detail-title' : '.push-title')).toHaveText(lastName, { timeout: 20_000 });
    await expect(page.getByText('Synthetic list unavailable', { exact: true })).toHaveCount(0);
  });

  test(`system list pagination ${kind}: deleting the last item on a page falls back without resetting filters`, async ({ page }) => {
    test.skip(!remote, 'Explicit remote HTTP fixture contract');
    const api = await fixture(page, kind);
    await openList(page, kind);
    const pager = page.getByRole('navigation', { name: title, exact: true });
    await page.locator('.search-input').fill('Remote');
    await expect.poll(() => api.lists.at(-1)?.searchParams.get('keyword')).toBe('Remote');
    await choose(page, '每页条数', '10');
    await pager.getByRole('button', { name: '下一页' }).click();
    await expect(pager).toContainText('2 / 3');
    await pager.getByRole('button', { name: '下一页' }).click();
    await expect(page.locator('table.dt tbody tr')).toHaveCount(1);
    await page.locator('table.dt tbody tr').click();
    await page.getByRole('button', { name: kind === 'upstream' ? '编辑' : '编辑系统', exact: true }).click();
    await page.getByRole('button', { name: kind === 'upstream' ? '删除上游系统' : '删除下游系统', exact: true }).click();
    const confirmation = page.getByRole('alertdialog');
    await confirmation.getByRole('textbox').fill(lastId);
    await confirmation.getByRole('button', { name: '确认删除', exact: true }).click();
    await expect(page.getByRole('navigation', { name: title, exact: true })).toContainText('2 / 2');
    await expect(page.locator('table.dt tbody tr')).toHaveCount(10);
    await expect(page.locator('table.dt tbody')).not.toContainText(lastName);
    expect(api.writes).toContain(`DELETE ${lastId}`);
    expect(api.lists.at(-1)?.searchParams.get('page')).toBe('2');
    expect(api.lists.at(-1)?.searchParams.get('pageSize')).toBe('10');
    expect(api.lists.at(-1)?.searchParams.get('keyword')).toBe('Remote');
    await expect(page.locator('.search-input')).toHaveValue('Remote');
  });
}

test('system list pagination upstream: refreshing global options must not discard unsaved edits', async ({ page }) => {
  test.skip(!remote, 'Explicit remote HTTP fixture contract');
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  const api = await fixture(page, 'upstream', { onList: async (route, _url, payload) => {
    await gate;
    if (!page.isClosed()) await route.fulfill({ json: payload });
  } });
  try {
    const refreshed = page.waitForResponse((response) => new URL(response.url()).pathname === '/api/upstreams/systems');
    await page.goto('/upstream/up_21/edit');
    const name = page.getByLabel('系统名称', { exact: true });
    await expect(name).toHaveValue('Remote upstream 21', { timeout: 20_000 });
    await name.fill('Unsaved upstream name');
    release();
    await refreshed;
    await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
    await expect(name).toHaveValue('Unsaved upstream name');
    expect(api.writes).toEqual([]);
  } finally {
    release();
  }
});

test('system list pagination upstream: restoring pristine inputs retains validation', async ({ page }) => {
  test.skip(!remote, 'Explicit remote HTTP fixture contract');
  const api = await fixture(page, 'upstream');
  await page.goto('/upstream/new');
  const name = page.getByLabel('系统名称', { exact: true });
  await expect(name).toHaveValue('', { timeout: 20_000 });
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(name).toHaveAttribute('aria-invalid', 'true');
  await name.fill('Temporary name');
  await expect(name).not.toHaveAttribute('aria-invalid', 'true');
  await name.fill('');
  await expect(name).toHaveAttribute('aria-invalid', 'true');
  expect(api.writes).toEqual([]);
});

test('system list pagination push: duplicate outside the page is checked on save', async ({ page }) => {
  test.skip(!remote, 'Explicit remote HTTP fixture contract');
  const api = await fixture(page, 'push');
  await page.goto('/push/new');
  const id = page.getByLabel('系统编号', { exact: true });
  await expect(id).toBeVisible({ timeout: 20_000 });
  await id.fill('PUSH_21');
  expect(api.probes).toHaveLength(0);
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('系统编号 PUSH_21 已存在。');
  await expect(page.getByRole('alert')).toContainText('服务器地址不能为空。');
  expect(api.probes.map((url) => url.searchParams.get('systemId'))).toEqual(['PUSH_21']);
  expect(api.probes[0]!.searchParams.has('excludeId')).toBe(false);
  await id.fill('NEW_ID');
  await expect(page.getByRole('alert')).not.toContainText('已存在');
  expect(api.writes).toEqual([]);
});

test('system list pagination push: ID probe failure, retry and editing during a late response', async ({ page }) => {
  test.skip(!remote, 'Explicit remote HTTP fixture contract');
  let release!: () => void;
  const pending = new Promise<void>((resolve) => { release = resolve; });
  const api = await fixture(page, 'push', {
    onProbe: async (route, url) => {
      if (url.searchParams.get('systemId') === 'DRAFT') {
        await pending;
        await route.fulfill({ json: { exists: false } });
      } else if (api.probes.length === 1) {
        await route.fulfill({ status: 503, json: { error: { message: 'Synthetic unavailable' } } });
      } else {
        await route.fulfill({ json: { exists: true } });
      }
    },
  });
  await page.goto('/push/PUSH_01/edit');
  const id = page.getByLabel('系统编号', { exact: true });
  const save = page.getByRole('button', { name: '保存', exact: true });
  await expect(id).toHaveValue('PUSH_01', { timeout: 20_000 });
  await id.fill('PUSH_21');
  await save.click();
  await expect(page.getByRole('alert')).toContainText('无法核对系统编号');
  expect(api.writes).toEqual([]);
  await save.click();
  await expect(page.getByRole('alert')).toContainText('系统编号 PUSH_21 已存在。');
  try {
    await id.fill('DRAFT');
    await save.click();
    await expect.poll(() => api.probes.length).toBe(3);
    await id.fill('LATEST');
  } finally {
    release();
  }
  await expect(save).toBeEnabled();
  await expect(id).toHaveValue('LATEST');
  expect(api.probes.every((url) => url.searchParams.get('excludeId') === 'PUSH_01')).toBe(true);
  expect(api.writes).toEqual([]);
});

test('system list pagination push: cross-page job fields and editing keep complete detail', async ({ page }) => {
  test.skip(!remote, 'Explicit remote HTTP fixture contract');
  const api = await fixture(page, 'push');
  await page.goto('/push/PUSH_21/JOB_21');
  await expect(page.locator('.push-title')).toHaveText('Remote job 21', { timeout: 20_000 });
  await expect(page.locator('table.fields')).toContainText('fixture_id');
  // Another editor committed a field after this detail was opened.
  await page.route((url) => url.pathname === '/api/push/systems/PUSH_21/admin-detail', async (route) => {
    const url = new URL(route.request().url());
    api.views.push(url);
    const current = push(21);
    current.jobs[0]!.fields[0]!.name = 'revised_id';
    await route.fulfill({ json: { data: { ...current, jobCount: 1 } } });
  });
  await page.getByRole('button', { name: '编辑接口', exact: true }).click();
  await expect(page.getByRole('heading', { name: '编辑推送接口' })).toBeVisible();
  await expect(page.getByLabel('作业名称', { exact: true })).toHaveValue('Remote job 21');
  await expect(page.getByLabel('字段1字段名', { exact: true })).toHaveValue('revised_id');
  await expect(page.getByRole('combobox', { name: '推送频率', exact: true })).toContainText('only-last');
  expect(api.views.map((url) => url.searchParams.get('view'))).toEqual(['job', 'job']);
  for (const url of api.views) {
    expect(url.pathname).toMatch(/admin-detail$/);
    expect(url.searchParams.get('jobId')).toBe('JOB_21');
  }
});

test('configured upstream options show a visible retry and never substitute Demo candidates', async ({ page }) => {
  test.skip(!remote, 'Explicit remote HTTP fixture contract');
  const api = await fixture(page, 'upstream', { failOptionsFirst: true });
  await page.goto('/upstream/new');
  await expect(page.getByRole('heading', { name: '上游业务候选加载失败' })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText('Synthetic dictionary unavailable')).toBeVisible();
  await page.getByRole('button', { name: '重新加载' }).click();
  await expect(page.getByRole('heading', { name: '新增上游卸数系统' })).toBeVisible();
  expect(api.optionRequests).toHaveLength(2);
  const dbType = page.getByRole('combobox', { name: '数据库类型' });
  await expect(dbType).toContainText('制造数据库');
  await dbType.click();
  await expect(page.getByRole('option', { name: '制造数据库', exact: true })).toBeVisible();
  await expect(page.getByRole('option', { name: 'PostgreSQL', exact: true })).toHaveCount(0);
});

test('configured push options accept cross-industry protocol, delimiter, encoding and frequency values', async ({ page }) => {
  test.skip(!remote, 'Explicit remote HTTP fixture contract');
  const api = await fixture(page, 'push', { failOptionsFirst: true });
  await page.goto('/push/new');
  await expect(page.getByRole('heading', { name: '下游推送业务候选加载失败' })).toBeVisible({ timeout: 20_000 });
  await page.getByRole('button', { name: '重新加载' }).click();
  await expect(page.getByRole('heading', { name: '新增下游系统' })).toBeVisible();
  expect(api.optionRequests).toHaveLength(2);
  await expect(page.getByRole('combobox', { name: '连接协议', exact: true })).toContainText('Custom HTTPS');
  await expect(page.getByRole('combobox', { name: '认证方式', exact: true })).toContainText('OIDC');
  for (const [label, candidate] of [
    ['连接协议', 'Custom HTTPS'],
    ['认证方式', 'OIDC'],
    ['归属部门', '设备管理部'],
  ]) {
    await page.getByRole('combobox', { name: label, exact: true }).click();
    await expect(page.getByRole('option', { name: candidate, exact: true })).toBeVisible();
    if (label === '连接协议') await expect(page.getByRole('option', { name: 'SFTP', exact: true })).toHaveCount(0);
    await page.keyboard.press('Escape');
  }
  await page.goto('/push/PUSH_01/new');
  await expect(page.getByRole('heading', { name: '新增推送接口' })).toBeVisible();
  expect(api.optionRequests).toHaveLength(3);
  await expect(page.getByRole('combobox', { name: '字段分隔符', exact: true })).toContainText('Caret');
  await expect(page.getByRole('combobox', { name: '文件编码', exact: true })).toContainText('UTF-16LE');
  await expect(page.getByRole('combobox', { name: '推送频率', exact: true })).toContainText('Every quarter');
  for (const [label, candidate] of [
    ['字段分隔符', 'Caret'],
    ['文件编码', 'UTF-16LE'],
    ['推送频率', 'Every quarter'],
  ]) {
    await page.getByRole('combobox', { name: label, exact: true }).click();
    await expect(page.getByRole('option', { name: candidate, exact: true })).toBeVisible();
    if (label === '字段分隔符') await expect(page.getByRole('option', { name: '|', exact: true })).toHaveCount(0);
    if (label === '文件编码') await expect(page.getByRole('option', { name: 'UTF-8', exact: true })).toHaveCount(0);
    if (label === '推送频率') await expect(page.getByRole('option', { name: 'T+1', exact: true })).toHaveCount(0);
    await page.keyboard.press('Escape');
  }
});

test('system list pagination upstream: pending and empty coverage', async ({ page }) => {
  test.skip(!remote, 'Explicit remote HTTP fixture contract');
  let release!: () => void;
  const pending = new Promise<void>((resolve) => { release = resolve; });
  await fixture(page, 'upstream', { onList: async (route) => {
    await pending;
    await route.fulfill({ json: { items: [], page: 1, pageSize: 20, total: 0,
      facets: { dbType: {}, status: {}, dept: {} }, options: { dbTypes: [], depts: [] }, stats: { systemCount: 0 } } });
  } });
  await page.goto('/upstream');
  const summary = page.locator('.upstream-summary');
  try {
    await expect(summary).toContainText('正在加载统计');
  } finally { release(); }
  await expect(summary.locator('.upstream-summary-number')).toHaveText('0 / 0');
  await expect(summary.getByRole('progressbar')).toHaveCount(0);
  await expect(summary.locator('.sidebar-progress-track--empty')).toHaveAttribute('aria-hidden', 'true');
  await expect(summary).toContainText('0 类');
});

test('system list pagination push: job summaries page independently and only one job loads fields', async ({ page }) => {
  test.skip(!remote, 'Explicit remote HTTP fixture contract');
  const api = await fixture(page, 'push');
  const jobs = Array.from({ length: 41 }, (_, i) => push(i + 1).jobs[0]!);
  const pages: string[] = [];
  await page.route((url) => url.pathname === '/api/push/systems/PUSH_21', async (route) => {
    const query = new URL(route.request().url()).searchParams;
    const n = Number(query.get('page') || '1');
    const size = Number(query.get('pageSize') || '20');
    pages.push([query.get('view'), query.get('page'), query.get('pageSize')].join('/'));
    const matches = jobs.filter((job) => job.targetFileName.includes(query.get('keyword') ?? ''));
    const rows = matches.slice((n - 1) * size, n * size).map((job) => ({ ...job, fields: [] }));
    await route.fulfill({ json: { data: { ...push(21), page: n, pageSize: size, total: matches.length,
      jobCount: jobs.length, jobs: query.has('view') ? rows : jobs } } });
  });
  await page.goto('/push/PUSH_21');
  const rows = page.locator('.push-job-table tbody tr');
  await expect(rows.first()).toBeVisible({ timeout: 20_000 });
  expect(pages).toEqual(['jobs/1/20']);
  await expect(rows).toHaveCount(20);
  await expect(page.locator('.push-subtitle .sub-count')).toContainText('41');
  expect(api.lists).toHaveLength(0);
  expect(api.navigation).toHaveLength(1);
  const next = page.getByRole('button', { name: '下一页' });
  await next.click();
  await expect(rows.first()).toContainText('Remote job 21');
  await next.click();
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText('Remote job 41');
  await choose(page, '每页条数', '10');
  await expect(rows).toHaveCount(10);
  await expect(rows.first()).toContainText('Remote job 1');
  expect(pages).toEqual(['jobs/1/20', 'jobs/2/20', 'jobs/3/20', 'jobs/1/10']);
  const search = page.getByRole('searchbox', { name: '按作业名称或文件名搜索' });
  await search.fill('target_41.csv');
  expect(pages).toHaveLength(4);
  await search.press('Enter');
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText('Remote job 41');
  await page.locator('.push-job-filter').getByRole('button', { name: '清除' }).click();
  await expect(rows).toHaveCount(10);
  expect(pages.slice(4)).toEqual(['jobs/1/10', 'jobs/1/10']);
  expect(api.lists).toHaveLength(0);
  expect(api.navigation).toHaveLength(1);
});

for (const isJob of [true, false]) {
  test(`system list pagination push: delayed save refreshes the current ${isJob ? 'job' : 'list'} without taking over navigation`, async ({ page }) => {
    test.skip(!remote, 'Explicit remote HTTP fixture contract');
    let release!: () => void;
    const holdWrite = new Promise<void>((resolve) => { release = resolve; });
    const api = await fixture(page, 'push', { holdWrite });
    try {
      await page.goto(isJob ? '/push/PUSH_01/JOB_1/edit' : '/push/PUSH_01/edit');
      const input = page.getByLabel(isJob ? '作业名称' : '系统名称', { exact: true });
      await expect(input).toHaveValue(isJob ? 'Remote job 1' : 'Remote push 1', { timeout: 20_000 });
      await input.fill('Updated after navigation');
      await page.getByRole('button', { name: '保存', exact: true }).click();
      await expect.poll(() => api.writes).toEqual(['PUT PUSH_01']);
      await page.locator('.crumb').getByRole('button', { name: isJob ? 'JOB_1' : '系统列表', exact: true }).click();
      const target = isJob ? page.locator('.push-title') : page.locator('.sys-card').filter({ hasText: 'PUSH_01' });
      await expect(target).toContainText(isJob ? 'Remote job 1' : 'Remote push 1');
      release();
      await expect(target).toContainText('Updated after navigation');
      if (isJob) expect(api.views).toHaveLength(3);
      else expect(api.lists).toHaveLength(2);
    } finally {
      release();
    }
  });
}

test('system list pagination push: delayed save cannot reuse a pending list from before commit', async ({ page }) => {
  test.skip(!remote, 'Explicit remote HTTP fixture contract');
  let releaseWrite!: () => void;
  let releaseList!: () => void;
  const holdWrite = new Promise<void>((resolve) => { releaseWrite = resolve; });
  const holdList = new Promise<void>((resolve) => { releaseList = resolve; });
  let pending = false;
  const api = await fixture(page, 'push', {
    holdWrite,
    onList: async (route, _url, payload) => {
      if (!pending) {
        pending = true;
        await holdList;
      }
      if (!page.isClosed()) await route.fulfill({ json: payload });
    },
  });
  try {
    await page.goto('/push/PUSH_01/edit');
    const input = page.getByLabel('系统名称', { exact: true });
    await expect(input).toHaveValue('Remote push 1', { timeout: 20_000 });
    await input.fill('Committed during list read');
    await page.getByRole('button', { name: '保存', exact: true }).click();
    await expect.poll(() => api.writes).toEqual(['PUT PUSH_01']);
    await page.locator('.crumb').getByRole('button', { name: '系统列表', exact: true }).click();
    await expect.poll(() => pending).toBe(true);
    releaseWrite();
    await expect.poll(() => api.lists.length).toBe(2);
    const target = page.locator('.sys-card').filter({ hasText: 'PUSH_01' });
    await expect(target).toContainText('Committed during list read');
    releaseList();
    await expect(target).toContainText('Committed during list read');
  } finally {
    releaseWrite();
    releaseList();
  }
});

test('system list pagination push: reopening a job waits for its delayed save before reading fields', async ({ page }) => {
  test.skip(!remote, 'Explicit remote HTTP fixture contract');
  let release!: () => void;
  const holdWrite = new Promise<void>((resolve) => { release = resolve; });
  const api = await fixture(page, 'push', { holdWrite });
  try {
    await page.goto('/push/PUSH_01/JOB_1/edit');
    const fieldName = page.getByLabel('字段1字段名', { exact: true });
    await expect(fieldName).toHaveValue('fixture_id', { timeout: 20_000 });
    await fieldName.fill('committed_id');
    await page.getByRole('button', { name: '保存', exact: true }).click();
    await expect.poll(() => api.writes).toEqual(['PUT PUSH_01']);
    await page.locator('.crumb').getByRole('button', { name: 'JOB_1', exact: true }).click();
    await expect(page.locator('table.fields')).toContainText('fixture_id');
    await page.getByRole('button', { name: '编辑接口', exact: true }).click();
    await expect(page).toHaveURL(/\/push\/PUSH_01\/JOB_1\/edit$/);
    await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
    expect(api.views).toHaveLength(2);
    release();
    await expect(fieldName).toHaveValue('committed_id');
    await page.getByLabel('作业名称', { exact: true }).fill('Edited again');
    await page.getByRole('button', { name: '保存', exact: true }).click();
    await expect(page.locator('.push-title')).toHaveText('Edited again');
    await expect(page.locator('table.fields')).toContainText('committed_id');
    expect(api.writes).toHaveLength(2);
  } finally {
    release();
  }
});

test('system list pagination push: a slow sidebar cannot override refreshed facets after saving', async ({ page }) => {
  test.skip(!remote, 'Explicit remote HTTP fixture contract');
  let release!: () => void;
  const holdNavigation = new Promise<void>((resolve) => { release = resolve; });
  const api = await fixture(page, 'push', { holdNavigation });
  try {
    await page.goto('/push/PUSH_21/edit');
    const protocol = page.getByRole('combobox', { name: '连接协议', exact: true });
    await expect(protocol).toContainText('TAIL_PROTOCOL', { timeout: 20_000 });
    await expect.poll(() => api.navigation.length).toBe(1);
    await protocol.click();
    await page.getByRole('option', { name: /Custom HTTPS/ }).click();
    await page.getByRole('button', { name: '保存', exact: true }).click();
    await expect(page.locator('.push-title')).toHaveText('Remote push 21');
    await expect.poll(() => api.navigation.length).toBe(2);
    release();
    await expect(page.locator('.sidebar-filter-group')).not.toHaveCount(0);
    await expect(page.locator('.sidebar-filter-group').filter({ hasText: '全部协议' })).toContainText('CUSTOM_HTTPS');
    await expect(page.locator('.sidebar-filter-group').filter({ hasText: '全部协议' })).not.toContainText('TAIL_PROTOCOL');
    expect(api.lists).toHaveLength(0);
  } finally {
    release();
  }
});
