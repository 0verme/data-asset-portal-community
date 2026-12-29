import { expect, test, type Page, type Route } from '@playwright/test';

const remote = process.env['VITE_API_MODE'] === 'remote';

type ApiAsset = {
  code: string;
  name: string;
  method: string;
  path: string;
  version: string;
  systemId: number;
  downstreamSystemId: number;
  downstreamSystemName: string;
  downstreamSystemShortName: string;
  type: string;
  status: string;
  ownerDept: string;
  ownerName: string;
  maintainerName: string;
  description: string;
  remark: string;
  params: { name: string; in: string; dataType: string; required: boolean; description: string; example: string }[];
  responseFields: { name: string; dataType: string; description: string; example: string }[];
  relations: { type: string; targetCode: string; targetName: string }[];
  updatedBy: string;
  updatedAt: string;
};

type Root = { abbr: string; en: string; cn: string; cat: string; desc: string; example: string; status: string };
type ManualCodeTable = {
  id: string;
  tableCode: string;
  tableName: string;
  style: string;
  owner: string;
  status: string;
  remark: string;
  updatedAt: string;
};
type ManualCodeValue = {
  id: string;
  code: string;
  label: string;
  description: string;
  status: string;
  updatedAt: string;
};

function apiAsset(index: number): ApiAsset {
  const systemId = index % 2 ? 1 : 2;
  return {
    code: `PAGE_API_${String(index).padStart(3, '0')}`,
    name: `Pagination API ${index}`,
    method: index % 2 ? 'GET' : 'POST',
    path: `/fixture/${index}`,
    version: 'v1',
    systemId,
    downstreamSystemId: systemId,
    downstreamSystemName: systemId === 1 ? 'Fixture system A' : 'Fixture system B',
    downstreamSystemShortName: systemId === 1 ? 'A' : 'B',
    type: 'query',
    status: index % 2 ? 'enabled' : 'disabled',
    ownerDept: 'Synthetic fixtures',
    ownerName: 'Pagination test',
    maintainerName: 'Pagination test',
    description: 'Synthetic API pagination acceptance fixture',
    remark: '',
    params: [],
    responseFields: [],
    relations: [],
    updatedBy: 'Pagination test',
    updatedAt: '2026-11-04 00:00:00',
  };
}

function root(index: number): Root {
  return {
    abbr: `root${String(index).padStart(3, '0')}`,
    en: `Fixture root ${index}`,
    cn: `分页词根 ${index}`,
    cat: '业务对象',
    desc: 'Synthetic root pagination fixture',
    example: `root${index}_id`,
    status: 'enabled',
  };
}

function codeTable(index: number): ManualCodeTable {
  const styles = ['enum', 'dim', 'status', 'map', 'custom'];
  return {
    id: String(index),
    tableCode: `PAGE_CODE_${String(index).padStart(3, '0')}`,
    tableName: `Pagination code table ${index}`,
    style: styles[(index - 1) % styles.length]!,
    owner: 'Pagination test',
    status: index % 2 ? 'enabled' : 'disabled',
    remark: 'Synthetic code-table pagination fixture',
    updatedAt: `2026-11-${String((index % 27) + 1).padStart(2, '0')} 00:00:00`,
  };
}

function pagePayload<T>(items: readonly T[], url: URL, pageItems: (item: T) => boolean, sortKey: (item: T) => string, direction: 'asc' | 'desc' = 'asc', maxPageSize = Number.MAX_SAFE_INTEGER) {
  const matches = items.filter(pageItems).slice().sort((left, right) =>
    sortKey(left).localeCompare(sortKey(right)) * (direction === 'desc' ? -1 : 1),
  );
  const pageSize = Math.min(Number(url.searchParams.get('pageSize') || 20), maxPageSize);
  const pageCount = Math.max(1, Math.ceil(matches.length / pageSize));
  const page = Math.min(Math.max(1, Number(url.searchParams.get('page') || 1)), pageCount);
  return { items: matches.slice((page - 1) * pageSize, page * pageSize), total: matches.length, page, pageSize };
}

async function installRemoteApiFixtures(page: Page, options: { apiAssetPageSizeLimit?: number; apiAssetTotal?: number; permissions?: string[] } = {}) {
  const apis = Array.from({ length: options.apiAssetTotal ?? 23 }, (_, index) => apiAsset(index + 1));
  const roots = Array.from({ length: 23 }, (_, index) => root(index + 1));
  const codeTables = Array.from({ length: 23 }, (_, index) => codeTable(index + 1));
  const codeValues: ManualCodeValue[] = Array.from({ length: 25 }, (_, index) => ({
    id: String(index + 1),
    code: `VALUE_${String(index + 1).padStart(3, '0')}`,
    label: `合成条目 ${index + 1}`,
    description: 'Synthetic code-value pagination fixture',
    status: index % 2 ? 'disabled' : 'enabled',
    updatedAt: `2026-11-${String((index % 27) + 1).padStart(2, '0')} 00:00:00`,
  }));
  const requests: URL[] = [];
  const details: string[] = [];
  const fullRootListCalls: number[] = [];
  const exports: URL[] = [];
  const codeValuePageRequests: URL[] = [];
  const codeValueDetails: string[] = [];

  await page.addInitScript(() => {
    localStorage.setItem('dap_auth', JSON.stringify({ role: 'admin', user: 'pagination-test', name: '分页测试管理员' }));
    localStorage.setItem('dap-theme', 'light');
  });
  await page.route(/^https?:\/\/[^/]+\/api(?:\/|$)/, async (route: Route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (path === '/api/auth/me') {
      await route.fulfill({ json: { data: {
        role: 'admin', user: 'pagination-test', name: '分页测试管理员',
        permissions: options.permissions ?? ['api_asset:read', 'api_asset:write', 'root:read', 'root:write', 'code_table:read', 'code_table:write', 'code_table:export', 'system:menu:read'],
      } } });
      return;
    }
    if (path === '/api/public-catalog/config') {
      await route.fulfill({ json: { profile: 'internal', exportEnabled: true } });
      return;
    }
    if (path === '/api/system/menus') {
      await route.fulfill({ json: { items: [] } });
      return;
    }
    if (path === '/api/api-assets/page' && request.method() === 'GET') {
      requests.push(url);
      const result = pagePayload(apis, url, (item) => {
        const status = url.searchParams.get('status');
        const method = url.searchParams.get('method');
        const systemId = url.searchParams.get('downstreamSystemId');
        const keyword = (url.searchParams.get('keyword') || '').trim().toLowerCase();
        return (!status || item.status === status) && (!method || item.method === method) &&
          (!systemId || item.downstreamSystemId === Number(systemId)) &&
          (!keyword || `${item.code} ${item.name} ${item.path}`.toLowerCase().includes(keyword));
      }, (item) => item.code, 'asc', options.apiAssetPageSizeLimit);
      const count = (select: (item: ApiAsset) => string) => Object.fromEntries(
        [...new Set(apis.map(select))].map((key) => [key, apis.filter((item) => select(item) === key).length]),
      );
      await route.fulfill({ json: {
        ...result,
        facets: { status: count((item) => item.status), method: count((item) => item.method),
          downstreamSystemId: url.searchParams.get('includeSystemFacets') === 'false' ? {} : count((item) => String(item.downstreamSystemId)) },
        stats: { total: apis.length },
      } });
      return;
    }
    if (path === '/api/api-assets/systems' || path === '/api/api-assets/downstream-systems') {
      requests.push(url);
      const items = [
        { id: 1, code: 'FIXTURE_A', name: 'Fixture system A', short_name: 'A', type: 'business', status: 'enabled' },
        { id: 2, code: 'FIXTURE_B', name: 'Fixture system B', short_name: 'B', type: 'business', status: 'enabled' },
      ].map(s => ({ ...s, count: apis.filter(item => item.downstreamSystemId === s.id).length }));
      const selected = items.find(s => s.id === Number(url.searchParams.get('selectedId'))) ?? null;
      await route.fulfill({ json: { items, total: items.length, page: 1, pageSize: 20, selected } });
      return;
    }
    if (path.startsWith('/api/api-assets/')) {
      const code = decodeURIComponent(path.slice('/api/api-assets/'.length));
      details.push(code);
      const item = apis.find((candidate) => candidate.code === code);
      await route.fulfill({ status: item ? 200 : 404, json: item ? { data: item } : { error: { message: 'Fixture API asset not found' } } });
      return;
    }
    if (path === '/api/roots/_page' && request.method() === 'GET') {
      requests.push(url);
      const category = url.searchParams.get('cat');
      const keyword = (url.searchParams.get('keyword') || '').trim().toLowerCase();
      const result = pagePayload(roots, url, (item) =>
        (!category || item.cat === category) && (!keyword || `${item.abbr} ${item.en} ${item.cn} ${item.desc}`.toLowerCase().includes(keyword)),
      (item) => item.abbr);
      await route.fulfill({ json: { ...result, stats: { total: roots.length } } });
      return;
    }
    if (path === '/api/roots/categories') {
      await route.fulfill({ json: { items: [{ name: '业务对象', count: roots.length }] } });
      return;
    }
    if (path === '/api/roots/_lookup') {
      requests.push(url);
      const requested = url.searchParams.getAll('abbr');
      await route.fulfill({ json: { items: roots.filter(item => requested.includes(item.abbr)) } });
      return;
    }
    if (path === '/api/roots/_abbreviations') {
      requests.push(url);
      await route.fulfill({ json: { items: roots.map((item) => item.abbr) } });
      return;
    }
    if (path === '/api/roots' && request.method() === 'GET') {
      fullRootListCalls.push(roots.length);
      await route.fulfill({ json: { items: roots } });
      return;
    }
    if (path.startsWith('/api/roots/')) {
      const abbr = decodeURIComponent(path.slice('/api/roots/'.length));
      details.push(abbr);
      const item = roots.find((candidate) => candidate.abbr === abbr);
      await route.fulfill({ status: item ? 200 : 404, json: item ? { data: item } : { error: { message: 'Fixture root not found' } } });
      return;
    }
    if (path === '/api/manual-code-tables/page' && request.method() === 'GET') {
      requests.push(url);
      const style = url.searchParams.get('style');
      const status = url.searchParams.get('status');
      const keyword = (url.searchParams.get('keyword') || '').trim().toLowerCase();
      const result = pagePayload(codeTables, url, (item) =>
        (!style || item.style === style) && (!status || item.status === status) &&
        (!keyword || `${item.tableCode} ${item.tableName} ${item.owner} ${item.remark}`.toLowerCase().includes(keyword)),
      (item) => item.updatedAt, 'desc');
      const queryItems = codeTables.filter((item) => !keyword ||
        `${item.tableCode} ${item.tableName} ${item.owner} ${item.remark}`.toLowerCase().includes(keyword));
      const styleFacetItems = queryItems.filter((item) => !status || item.status === status);
      const statusFacetItems = queryItems.filter((item) => !style || item.style === style);
      const styleValues = [...new Set(codeTables.map((item) => item.style))];
      await route.fulfill({ json: {
        ...result,
        stats: {
          total: codeTables.length,
          enabled: codeTables.filter((item) => item.status === 'enabled').length,
          disabled: codeTables.filter((item) => item.status === 'disabled').length,
          styleCount: new Set(codeTables.map((item) => item.style)).size,
        },
        facets: {
          styleTotal: styleFacetItems.length,
          styles: Object.fromEntries(styleValues.map((key) => [key, styleFacetItems.filter((item) => item.style === key).length])),
          statusTotal: statusFacetItems.length,
          statuses: {
            enabled: statusFacetItems.filter((item) => item.status === 'enabled').length,
            disabled: statusFacetItems.filter((item) => item.status === 'disabled').length,
          },
        },
      } });
      return;
    }
    if (path === '/api/manual-code-tables/export' && request.method() === 'GET') {
      exports.push(url);
      await route.fulfill({ headers: { 'content-type': 'text/csv; charset=utf-8' }, body: 'table_code,table_name\nPAGE_CODE_001,fixture\n' });
      return;
    }
    const codeValuesPageMatch = path.match(/^\/api\/manual-code-tables\/(\d+)\/items\/page$/);
    if (codeValuesPageMatch && request.method() === 'GET') {
      codeValuePageRequests.push(url);
      const values = codeValues.filter((item) => codeValuesPageMatch[1] === '23');
      const status = url.searchParams.get('status');
      const keyword = (url.searchParams.get('keyword') || '').trim().toLowerCase();
      const result = pagePayload(values, url, (item) =>
        (!status || item.status === status) &&
        (!keyword || `${item.code} ${item.label} ${item.description}`.toLowerCase().includes(keyword)),
      (item) => item.code);
      await route.fulfill({ json: { ...result, stats: { total: values.length } } });
      return;
    }
    const codeValueDetailMatch = path.match(/^\/api\/manual-code-tables\/(\d+)\/items\/(\d+)$/);
    if (codeValueDetailMatch && request.method() === 'GET') {
      const item = codeValueDetailMatch[1] === '23'
        ? codeValues.find((value) => value.id === codeValueDetailMatch[2])
        : undefined;
      if (item) codeValueDetails.push(item.id);
      await route.fulfill({ status: item ? 200 : 404, json: item ? { data: item } : { error: { message: 'Fixture code value not found' } } });
      return;
    }
    if (path === '/api/manual-code-tables' && request.method() === 'GET') {
      await route.fulfill({ json: { items: codeTables } });
      return;
    }
    await route.fulfill({ status: 404, json: { error: { message: `Unexpected pagination fixture request: ${path}` } } });
  });
  return { apis, roots, codeTables, codeValues, requests, details, fullRootListCalls, exports, codeValuePageRequests, codeValueDetails };
}

test.skip(!remote, 'requires VITE_API_MODE=remote and synthetic intercepted API responses');

test('API assets request server pages and load a cross-page detail by code', async ({ page }) => {
  const fixture = await installRemoteApiFixtures(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/api-assets?view=list');
  await expect(page.locator('.page-title')).toContainText('API 资产', { timeout: 20_000 });
  const pager = page.locator('.dap-table-pagination[aria-label="API 资产分页"]');
  await expect(pager.locator('.dap-table-pagination__page-index')).toHaveText('1 / 2');
  await expect(page.locator('table.dt tbody tr')).toHaveCount(20);
  await page.getByRole('button', { name: '下一页' }).click();
  await expect(pager.locator('.dap-table-pagination__page-index')).toHaveText('2 / 2');
  const lastRow = page.locator('table.dt tbody tr').filter({ hasText: 'PAGE_API_023' });
  await expect(lastRow).toBeVisible();
  expect(fixture.requests.some((url) => url.pathname === '/api/api-assets/page' && url.searchParams.get('page') === '2' && url.searchParams.get('pageSize') === '20')).toBe(true);
  await page.goto('/api-assets/PAGE_API_001');
  await expect(page.getByText('Pagination API 1').first()).toBeVisible();
  await expect.poll(() => fixture.details.includes('PAGE_API_001')).toBe(true);
});

test('API asset validation retries unavailable readiness independently of list pagination', async ({ page }) => {
  const fixture = await installRemoteApiFixtures(page);
  let attempts = 0;
  await page.route('**/api/portal/readiness*', route => {
    attempts++;
    if (attempts === 1) return route.fulfill({ status: 503, json: {} });
    return route.fulfill({ json: { status: 'ready', numerator: 7, denominator: 23, percentage: 30.43 } });
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/api-assets?view=list');
  await expect(page.locator('table.dt tbody tr')).toHaveCount(20);
  const section = page.locator('.module-readiness');
  await section.getByRole('button', { name: '再次检查就绪度', exact: true }).click({ timeout: 5000 });
  await expect(section.locator('progress')).toBeVisible();
  expect(fixture.requests.filter(url => url.pathname === '/api/api-assets/page')).toHaveLength(1);
  await page.getByRole('button', { name: '下一页', exact: true }).click();
  await expect(page.locator('table.dt tbody tr')).toHaveCount(3);
  expect(attempts).toBe(2);
});

test('API asset validation keeps the selected system on a padded numeric deep link', async ({ page }) => {
  const fixture = await installRemoteApiFixtures(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/api-assets?view=list&downstreamSystemId=%20%2B0002%20');
  await expect(page.locator('table.dt tbody tr')).toHaveCount(11);
  const selected = page.locator('.sidebar .side-item[aria-pressed="true"] .api-system-name');
  await expect(selected).toContainText('Fixture system B');
  expect(fixture.requests.find(url => url.pathname === '/api/api-assets/systems')?.searchParams.get('selectedId')).toBe('2');
  expect(fixture.requests.find(url => url.pathname === '/api/api-assets/page')?.searchParams.get('downstreamSystemId')).toBe('2');
  await selected.click();
  await expect(page.locator('table.dt tbody tr')).toHaveCount(20);
});

test('API asset validation synchronizes a server-clamped page size and keeps all 100 rows reachable', async ({ page }) => {
  const fixture = await installRemoteApiFixtures(page, { apiAssetPageSizeLimit: 10, apiAssetTotal: 100 });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/api-assets?view=list');
  await expect(page.locator('.page-title')).toContainText('API 资产', { timeout: 20_000 });
  const pager = page.locator('.dap-table-pagination[aria-label="API 资产分页"]');
  const rows = page.locator('table.dt tbody tr');
  const visitedCodes = new Set<string>();
  const apiPageRequests = (): URL[] => fixture.requests.filter((url) => url.pathname === '/api/api-assets/page');

  await expect(pager.locator('.dap-table-pagination__page-index')).toHaveText('1 / 10');
  await expect(pager.locator('.dap-table-pagination__range')).toContainText('第 1–10 条 / 共 100 条');
  expect(apiPageRequests().some((url) => url.searchParams.get('page') === '1' && url.searchParams.get('pageSize') === '20')).toBe(true);
  for (let pageNumber = 1; pageNumber <= 10; pageNumber += 1) {
    await expect(pager.locator('.dap-table-pagination__page-index')).toHaveText(`${pageNumber} / 10`);
    const pageRows = await rows.allTextContents();
    expect(pageRows).toHaveLength(10);
    for (const row of pageRows) {
      const code = row.match(/PAGE_API_\d{3}/)?.[0];
      if (!code) throw new Error(`API asset row has no fixture code: ${row}`);
      visitedCodes.add(code);
    }
    if (pageNumber < 10) await page.getByRole('button', { name: '下一页' }).click();
  }

  expect([...visitedCodes].sort()).toEqual(Array.from({ length: 100 }, (_, index) => `PAGE_API_${String(index + 1).padStart(3, '0')}`));
  expect(apiPageRequests().some((url) => url.searchParams.get('page') === '10' && url.searchParams.get('pageSize') === '10')).toBe(true);
  expect(apiPageRequests().map(url => Number(url.searchParams.get('page')))).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
  expect(apiPageRequests().map(url => Number(url.searchParams.get('pageSize')))).toEqual([20, ...Array(9).fill(10)]);
  expect(apiPageRequests().every(url => url.searchParams.get('view') === 'summary'
    && url.searchParams.get('includeSystemFacets') === 'false')).toBe(true);
  const systems = fixture.requests.filter(url => url.pathname === '/api/api-assets/systems');
  expect(systems).toHaveLength(1);
  expect(systems[0]?.searchParams.get('usedOnly')).toBe('true');
  expect(systems[0]?.searchParams.get('pageSize')).toBe('20');
});

test('root library pages rows and resolves only requested off-page import candidates', async ({ page }) => {
  const fixture = await installRemoteApiFixtures(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/root-management');
  await expect(page.locator('.root-page .page-title')).toContainText('词根库', { timeout: 20_000 });
  const pager = page.locator('.dap-table-pagination[aria-label="词根列表分页"]');
  await expect(pager.locator('.dap-table-pagination__page-index')).toHaveText('1 / 2');
  await expect(page.locator('.root-page table.dt tbody tr')).toHaveCount(20);
  const rootSidebar = page.locator('.side-group').filter({ has: page.locator('.side-title', { hasText: '词根分类' }) });
  await expect(rootSidebar.locator('.side-item').first().locator('.count')).toHaveText('23');
  await page.getByRole('button', { name: '下一页' }).click();
  await expect(pager.locator('.dap-table-pagination__page-index')).toHaveText('2 / 2');
  const lastRow = page.locator('.root-page table.dt tbody tr').filter({ hasText: 'root023' });
  await expect(lastRow).toBeVisible();
  await expect.poll(() => fixture.requests.some((url) => url.pathname === '/api/roots/_page' && url.searchParams.get('page') === '2')).toBe(true);
  await lastRow.click();
  await expect(page.getByRole('heading', { name: '词根详情' })).toBeVisible();
  await page.getByRole('button', { name: '编辑词根' }).click();
  await expect(page.getByRole('heading', { name: '编辑词根' })).toBeVisible();
  await expect.poll(() => fixture.details.includes('root023')).toBe(true);
  await page.goto('/root-management');
  await page.getByRole('main').getByRole('button', { name: '批量导入' }).click();
  await expect(page.getByLabel('批量导入内容')).toBeVisible();
  const candidates = () => fixture.requests.filter(url => ['/api/roots/_abbreviations', '/api/roots/_lookup'].includes(url.pathname));
  expect(candidates()).toHaveLength(0);
  await page.getByLabel('批量导入内容').fill('abbr,cn\nroot023,分页词根 23');
  const preview = page.locator('.fields tbody tr');
  await expect(preview).toContainText('root23_id');
  await expect(preview).toContainText('Fixture root 23');
  await expect(page.getByRole('button', { name: '确认导入' })).toBeDisabled();
  expect(candidates().map(url => url.searchParams.getAll('abbr'))).toEqual([['root023']]);
  expect(fixture.fullRootListCalls).toHaveLength(0);
  expect(fixture.roots).toHaveLength(23);
});

test('root editor retains unsaved drafts during category-triggered list refreshes', async ({ page }) => {
  await installRemoteApiFixtures(page);
  let delayNextRootPage = false;
  let releaseRefresh!: () => void;
  let observeRefresh!: () => void;
  const refreshStarted = new Promise<void>((resolve) => { observeRefresh = resolve; });
  const refreshGate = new Promise<void>((resolve) => { releaseRefresh = resolve; });
  let categoryRefreshActive = false;
  await page.route(/^https?:\/\/[^/]+\/api(?:\/|$)/, async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/roots/categories') {
      await route.fulfill({ json: { items: [{ name: '业务对象', count: categoryRefreshActive ? 22 : 23 }] } });
      return;
    }
    if (url.pathname === '/api/roots/_page' && delayNextRootPage) {
      delayNextRootPage = false;
      observeRefresh();
      await refreshGate;
    }
    await route.fallback();
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/root-management');
  await expect(page.locator('.root-page .page-title')).toContainText('词根库', { timeout: 20_000 });
  const row = page.locator('.root-page table.dt tbody tr').filter({ hasText: 'root020' });
  await row.click();
  await expect(page.getByRole('heading', { name: '词根详情' })).toBeVisible();
  await page.getByRole('button', { name: '编辑词根' }).click();
  await expect(page.getByRole('heading', { name: '编辑词根' })).toBeVisible();
  const englishName = page.getByLabel('英文全称');
  await englishName.fill('Unsaved root editor draft');

  delayNextRootPage = true;
  categoryRefreshActive = true;
  const categoryButton = page.locator('.side-group').filter({ has: page.locator('.side-title', { hasText: '词根分类' }) })
    .getByRole('button', { name: /业务对象/ });
  await categoryButton.click();
  try {
    await refreshStarted;
    await expect(page.getByRole('heading', { name: '编辑词根' })).toBeVisible();
    await expect(englishName).toHaveValue('Unsaved root editor draft');
  } finally {
    releaseRefresh();
  }
  await expect(categoryButton).toContainText('22');
  categoryRefreshActive = false;
  await expect(englishName).toHaveValue('Unsaved root editor draft');
});

test('management pagination controls remain inside the mobile viewport', async ({ page }) => {
  await installRemoteApiFixtures(page);
  await page.setViewportSize({ width: 390, height: 844 });
  for (const [path, label] of [
    ['/api-assets?view=list', 'API 资产分页'],
    ['/root-management', '词根列表分页'],
    ['/code-table-maintenance', '码值表管理分页'],
  ]) {
    await page.goto(path);
    const pager = page.locator(`.dap-table-pagination[aria-label="${label}"]`);
    await expect(pager).toBeVisible();
    const bounds = await pager.evaluate((element) => {
      const nav = element.getBoundingClientRect();
      const range = element.querySelector('.dap-table-pagination__range')!.getBoundingClientRect();
      const controls = element.querySelector('.dap-table-pagination__controls')!.getBoundingClientRect();
      return { navLeft: nav.left, navRight: nav.right, rangeLeft: range.left, rangeRight: range.right,
        controlsLeft: controls.left, controlsRight: controls.right, viewportWidth: window.innerWidth };
    });
    expect(bounds.rangeLeft).toBeGreaterThanOrEqual(bounds.navLeft - 1);
    expect(bounds.controlsLeft).toBeGreaterThanOrEqual(bounds.navLeft - 1);
    expect(bounds.rangeRight).toBeLessThanOrEqual(bounds.navRight + 1);
    expect(bounds.controlsRight).toBeLessThanOrEqual(bounds.navRight + 1);
    expect(bounds.navRight).toBeLessThanOrEqual(bounds.viewportWidth + 1);
  }
});

test('manual code tables page through database results but export all matching rows without page limits', async ({ page }) => {
  const fixture = await installRemoteApiFixtures(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/code-table-maintenance');
  await expect(page.locator('.code-table-page .page-title')).toContainText('手工码表管理', { timeout: 20_000 });
  const pager = page.locator('.dap-table-pagination[aria-label="码值表管理分页"]');
  await expect(pager.locator('.dap-table-pagination__page-index')).toHaveText('1 / 2');
  await expect(page.locator('.code-table-page table.dt tbody tr')).toHaveCount(20);
  await expect(page.locator('.code-table-page .stat-card').first()).toContainText('23');
  const sidebar = page.locator('.sidebar');
  await expect(sidebar.getByRole('button', { name: /全部码表/ })).toContainText('23');
  await expect(sidebar.getByRole('button', { name: /全部状态/ })).toContainText('23');
  await expect(sidebar.getByRole('button', { name: /启用/ })).toContainText('12');
  await expect(sidebar.getByRole('button', { name: /禁用/ })).toContainText('11');
  await page.getByRole('button', { name: '下一页' }).click();
  await expect(pager.locator('.dap-table-pagination__page-index')).toHaveText('2 / 2');
  await expect(page.locator('.code-table-page table.dt tbody tr').filter({ hasText: 'PAGE_CODE_001' })).toBeVisible();
  expect(fixture.requests.some((url) => url.pathname === '/api/manual-code-tables/page' && url.searchParams.get('page') === '2' && url.searchParams.get('pageSize') === '20')).toBe(true);
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: '导出', exact: true }).click();
  await download;
  expect(fixture.exports).toHaveLength(1);
  expect(fixture.exports[0]?.searchParams.has('page')).toBe(false);
  expect(fixture.exports[0]?.searchParams.has('pageSize')).toBe(false);
});

test('code values are database-paged, searchable, detailed, and read-only without write permission', async ({ page }) => {
  const fixture = await installRemoteApiFixtures(page, { permissions: ['code_table:read', 'system:menu:read'] });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/code-table-maintenance');
  await expect(page.locator('.code-table-page .page-title')).toContainText('手工码表管理', { timeout: 20_000 });
  const tableRow = page.locator('.code-table-page table.dt tbody tr').filter({ hasText: 'PAGE_CODE_023' });
  await tableRow.getByRole('button', { name: '查看' }).click();

  await expect(page.getByRole('heading', { name: 'Pagination code table 23' })).toBeVisible();
  await expect(page.getByText('条目总数')).toBeVisible();
  await expect(page.getByText('25', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '新增条目' })).toHaveCount(0);
  const pager = page.locator('.dap-table-pagination[aria-label="码值条目分页"]');
  await expect(pager.locator('.dap-table-pagination__page-index')).toHaveText('1 / 2');
  await expect(page.locator('.code-table-list table.dt tbody tr')).toHaveCount(20);
  await page.getByRole('button', { name: '下一页' }).click();
  await expect(pager.locator('.dap-table-pagination__page-index')).toHaveText('2 / 2');
  await expect(page.locator('.code-table-list table.dt tbody tr')).toHaveCount(5);

  await page.getByLabel('搜索码值条目').fill('VALUE_025');
  await expect(page.locator('.code-table-list table.dt tbody tr')).toHaveCount(1);
  await expect(page.getByText('VALUE_025')).toBeVisible();
  expect(fixture.codeValuePageRequests.some((url) => url.searchParams.get('page') === '2')).toBe(true);
  expect(fixture.codeValuePageRequests.some((url) => url.searchParams.get('keyword') === 'VALUE_025')).toBe(true);

  await page.locator('.code-table-list table.dt tbody tr').getByRole('button', { name: '查看' }).click();
  await expect(page.getByRole('heading', { name: '码值条目详情' })).toBeVisible();
  await expect(page.getByRole('dialog').getByText('合成条目 25', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '编辑', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '删除码值条目' })).toHaveCount(0);
  expect(fixture.codeValueDetails).toContain('25');
});
