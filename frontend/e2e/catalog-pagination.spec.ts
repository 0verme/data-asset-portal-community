import { expect, test, type Page, type Route } from '@playwright/test';
import { observeLocaleSwitch } from './fixtures/locale-switch';

const remote = process.env['VITE_API_MODE'] === 'remote';

type IndicatorFixture = {
  id: string;
  name: string;
  meaning: string;
  resultTableName: string;
  resultFieldName: string;
  sourceAssetId: number | null;
  sourceAssetName: string | null;
  sourceAssetQualifiedName: string | null;
  resultFieldId: number | null;
  aggregation: string;
  semanticState: string;
  dimension: string;
  caliber: string;
  caliberFormula: string;
  path: string;
  status: string;
  registrar: string;
  registeredAt: string;
};

type ReportFixture = {
  code: string;
  name: string;
  alias: string;
  type: string;
  status: string;
  ownerDept: string;
  ownerName: string;
  maintainerName: string;
  domain: string;
  purpose: string;
  relatedTables: { tableName: string; assetId: number }[];
  relatedIndicators: { indicatorId: string }[];
  updatedBy: string;
  updatedAt: string;
};

interface FixtureOptions {
  includeUnassignedDimension?: boolean;
  cap?: number;
  literalCodes?: boolean;
  failFirstIndicatorList?: boolean;
  reportCount?: number;
  holdIndicatorPage?: number;
  onList?: (route: Route, url: URL, payload: unknown) => Promise<void>;
}

function indicator(index: number): IndicatorFixture {
  const dimension = index > 20 ? 'custom' : 'prd';
  return {
    id: `PAG_IND_${String(index).padStart(2, '0')}`,
    name: index === 23 ? 'Needle indicator fixture' : `Pagination indicator ${String(index).padStart(2, '0')}`,
    meaning: 'Synthetic pagination acceptance fixture',
    resultTableName: 'fixture_table',
    resultFieldName: `fixture_field_${index}`,
    sourceAssetId: null,
    sourceAssetName: null,
    sourceAssetQualifiedName: null,
    resultFieldId: null,
    aggregation: index === 2 ? 'MAX' : 'SUM',
    caliberFormula: index === 2 ? 'MAX(price)' : 'SUM(price)',
    semanticState: 'candidate',
    dimension,
    caliber: 'Synthetic acceptance caliber',
    path: `${dimension.toUpperCase()} > Pagination fixture`,
    status: index % 2 ? 'enabled' : 'disabled',
    registrar: 'Pagination fixture',
    registeredAt: '2026-01-01',
  };
}

function report(index: number): ReportFixture {
  return {
    code: `PAG_RPT_${String(index).padStart(2, '0')}`,
    name: `Pagination report ${String(index).padStart(2, '0')}`,
    alias: `Fixture report ${index}`,
    type: index % 2 ? 'daily' : 'monthly',
    status: index % 2 ? 'enabled' : 'disabled',
    ownerDept: index % 2 ? 'Fixture department A' : 'Fixture department B',
    ownerName: 'Pagination fixture owner',
    maintainerName: 'Pagination fixture maintainer',
    domain: 'Synthetic domain',
    purpose: 'Synthetic pagination acceptance fixture',
    relatedTables: [{ tableName: 'fixture_table', assetId: 1 }],
    relatedIndicators: [{ indicatorId: 'PAG_IND_01' }],
    updatedBy: 'Pagination fixture',
    updatedAt: '2026-01-01 00:00:00',
  };
}

function countBy<T>(items: readonly T[], value: (item: T) => string, includeEmpty = false): Record<string, number> {
  const counts: Record<string, number> = Object.create(null);
  for (const item of items) {
    const key = value(item);
    if (key || includeEmpty) counts[key] = (counts[key] || 0) + 1;
  }
  return counts;
}

function pageItems<T extends Record<string, unknown>>(
  allItems: readonly T[],
  url: URL,
  filterKeys: readonly string[],
  sortFallback: string,
  cap = Infinity,
): { items: T[]; total: number; page: number; pageSize: number } {
  const keyword = (url.searchParams.get('keyword') || '').trim().toLowerCase();
  let matches = allItems.filter((item) => {
    for (const key of filterKeys) {
      const filter = url.searchParams.get(key);
      if (filter && String(item[key] || '') !== filter) return false;
    }
    if (!keyword) return true;
    return Object.values(item).some((value) => String(value || '').toLowerCase().includes(keyword));
  });
  const sortKey = url.searchParams.get('sortKey') || sortFallback;
  const direction = url.searchParams.get('sortDirection') === 'desc' ? -1 : 1;
  matches = matches.sort((left, right) =>
    String(left[sortKey] || '').localeCompare(String(right[sortKey] || '')) * direction ||
    String(left['id'] || left['code'] || '').localeCompare(String(right['id'] || right['code'] || '')),
  );
  const page = Math.max(1, Number(url.searchParams.get('page') || 1));
  const pageSize = Math.min(cap, Math.max(1, Number(url.searchParams.get('pageSize') || 20)));
  return {
    items: matches.slice((page - 1) * pageSize, page * pageSize),
    total: matches.length,
    page,
    pageSize,
  };
}

async function setupRemoteFixture(page: Page, options: FixtureOptions = {}) {
  let indicators = Array.from({ length: 23 }, (_, offset) => indicator(offset + 1));
  if (options.includeUnassignedDimension) {
    const unassigned = indicator(24);
    unassigned.dimension = '';
    unassigned.path = 'PRD > Legacy path';
    indicators.push(unassigned);
  }
  let reports = Array.from({ length: options.reportCount ?? 23 }, (_, offset) => report(offset + 1));
  if (options.literalCodes) {
    Object.assign(indicators[0]!, { id: 'dimensions', dimension: 'all' });
    Object.assign(reports[0]!, { code: 'options', type: 'all', ownerDept: '__proto__' });
  }
  const requests: URL[] = [];
  const details: URL[] = [];
  const directories: URL[] = [];
  const readiness: URL[] = [];
  const deletes: string[] = [];
  let indicatorListCalls = 0;
  let heldPage = false;
  let releaseHeldPage = () => {};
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
        permissions: ['indicator:read', 'indicator:write', 'report:read', 'report:write', 'system:menu:read'] } } });
      return;
    }
    if (path === '/api/public-catalog/config') {
      await route.fulfill({ json: { profile: 'internal', exportEnabled: false } });
      return;
    }
    if (path === '/api/portal/readiness') {
      readiness.push(url);
      return route.fulfill({ json: { data: { status: 'unavailable', definition: 'Synthetic metric' } } });
    }
    const dimensions = [
      { code: 'prd', label: 'Retail dimensions', count: 20 },
      { code: 'custom', label: 'Custom dimension', count: 3 },
    ];
    if (options.literalCodes) dimensions.push({ code: 'all', label: 'Literal all', count: 1 });
    if (options.includeUnassignedDimension) {
      dimensions.push({ code: '', label: '未标注维度', count: 1 });
    }
    if (path === '/api/indicators/dimensions') {
      directories.push(url);
      await route.fulfill({ json: { items: dimensions } });
      return;
    }
    if (path === '/api/indicators' && request.method() === 'GET') {
      requests.push(url);
      indicatorListCalls += 1;
      if (options.failFirstIndicatorList && indicatorListCalls === 1) {
        await route.fulfill({ status: 503, json: { error: { message: 'Synthetic indicator page unavailable' } } });
        return;
      }
      const dimensionUnassigned = url.searchParams.get('dimensionUnassigned') === 'true';
      const pageSource = dimensionUnassigned ? indicators.filter((item) => item.dimension === '') : indicators;
      const result = pageItems(
        pageSource as unknown as Record<string, unknown>[],
        url,
        dimensionUnassigned ? ['status'] : ['dimension', 'status'],
        'id', options.cap,
      );
      const payload = {
        ...result,
        // Also exercise the compatibility path with a server that ignores includeDimensions.
        ...(options.literalCodes && url.searchParams.get('includeDimensions') === 'true' ? { dimensions } : {}),
        items: result.items.map(({ id, name, meaning, dimension, caliber, caliberFormula, aggregation, path, status, registrar, registeredAt }) =>
          ({ id, name, meaning, dimension, caliber, caliberFormula, aggregation, path, status, registrar, registeredAt })),
        facets: { dimension: countBy(indicators, (item) => item.dimension, true), status: countBy(indicators, (item) => item.status) },
        stats: { indicatorCount: indicators.length },
      };
      if (options.holdIndicatorPage === result.page && url.searchParams.get('pageSize') === '10' && !url.searchParams.get('keyword')) {
        heldPage = true;
        await new Promise<void>((resolve) => { releaseHeldPage = resolve; });
      }
      if (options.onList) await options.onList(route, url, payload);
      else await route.fulfill({ json: payload });
      return;
    }
    if (path.startsWith('/api/indicators/')) {
      if (request.method() === 'GET') details.push(url);
      const id = path === '/api/indicators/dimensions/detail' ? 'dimensions' : decodeURIComponent(path.slice('/api/indicators/'.length));
      const item = indicators.find((candidate) => candidate.id === id);
      await route.fulfill({ status: item ? 200 : 404, json: item ? { data: item } : { error: { message: 'Fixture not found' } } });
      return;
    }
    if (path === '/api/reports' && request.method() === 'GET') {
      requests.push(url);
      const result = pageItems(reports as unknown as Record<string, unknown>[], url, ['type', 'domain', 'status', 'ownerDept'], 'code', options.cap);
      await route.fulfill({ json: {
        ...result,
        items: result.items.map(({ code, name, purpose, type, ownerDept, status }) => ({
          code, name, purpose, type, ownerDept, status,
          relatedTableCount: 1, relatedTableUnknownCount: 2, relatedTablesStatus: 'partial',
          relatedIndicatorCount: 1, relatedIndicatorUnknownCount: 0, relatedIndicatorsStatus: 'configured',
        })),
        facets: {
          type: countBy(reports, (item) => item.type),
          status: countBy(reports, (item) => item.status),
          ownerDept: countBy(reports, (item) => item.ownerDept),
        },
        stats: { reportCount: reports.length },
      } });
      return;
    }
    if (path === '/api/reports' && request.method() === 'DELETE') {
      await route.fulfill({ status: 405, json: { error: { message: 'Method not allowed' } } });
      return;
    }
    if (path.startsWith('/api/reports/')) {
      if (request.method() === 'GET') details.push(url);
      const code = path === '/api/reports/options/detail' ? 'options' : decodeURIComponent(path.slice('/api/reports/'.length));
      const item = reports.find((candidate) => candidate.code === code);
      if (request.method() === 'DELETE') {
        deletes.push(code);
        reports = reports.filter((candidate) => candidate.code !== code);
        await route.fulfill({ json: { message: 'Deleted synthetic fixture' } });
        return;
      }
      await route.fulfill({ status: item ? 200 : 404, json: item ? { data: item } : { error: { message: 'Fixture not found' } } });
      return;
    }
    await route.fulfill({ json: { items: [] } });
  });
  return {
    requests, details, directories, readiness,
    deletes,
    isHeldPage: () => heldPage,
    releaseHeldPage: () => releaseHeldPage(),
    currentReportCount: () => reports.length,
  };
}

async function choose(page: Page, label: string, option: string) {
  await page.getByRole('combobox', { name: label, exact: true }).click();
  await page.getByRole('option', { name: option, exact: true }).click();
}

for (const module of ['indicator', 'report'] as const) {
  test(`${module} remote paging uses server totals, stable filters and shared page-size controls`, async ({ page }) => {
    test.skip(!remote, 'Exercises the HTTP API mode; fixtures only isolate the remote contract.');
    const fixture = await setupRemoteFixture(page);
    const switchLocale = await observeLocaleSwitch(page, true);
    const route = module === 'indicator' ? '/indicator-maintenance?view=list' : '/report-assets?view=list';
    const pagerName = module === 'indicator' ? '指标维护分页' : '报表分页';
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(route);
    await expect(page.locator('table.dt tbody tr')).toHaveCount(20, { timeout: 20_000 });
    const pager = page.getByRole('navigation', { name: pagerName, exact: true });
    await expect(pager).toContainText('1 / 2');
    await expect(pager).toContainText('共 23 条');
    if (module === 'indicator') {
      await expect(page.locator('.side-item').filter({ hasText: 'Custom dimension' }).locator('.count')).toHaveText('3');
    }
    await pager.getByRole('button', { name: '下一页' }).click();
    await expect(page.locator('table.dt tbody tr')).toHaveCount(3);
    const lastId = module === 'indicator' ? 'PAG_IND_23' : 'PAG_RPT_23';
    await expect(page.locator('table.dt tbody')).toContainText(lastId);
    const beforeSwitch = await page.locator('table.dt tbody tr td:first-child').allTextContents();
    await switchLocale('en-US', async () => {
      const next = page.getByRole('button', { name: 'Next', exact: true });
      await expect(next).toBeDisabled();
      await expect(page.locator('table.dt tbody tr')).toHaveCount(3);
      expect(await page.locator('table.dt tbody tr td:first-child').allTextContents()).toEqual(beforeSwitch);
    });
    await switchLocale('zh-CN', async () => {
      await expect(pager).toContainText('2 / 2');
      await expect(page.locator('table.dt tbody')).toContainText(lastId);
    });
    if (module === 'indicator') {
      await page.locator('.side-item').filter({ hasText: 'Custom dimension' }).click();
      await expect(page.locator('table.dt tbody tr')).toHaveCount(3);
      await expect(pager).toContainText('1 / 1');
      await expect(pager).toContainText('共 3 条');
      await page.locator('.side-item').filter({ hasText: '全部指标' }).click();
      await expect(page.locator('table.dt tbody tr')).toHaveCount(20);
      await expect(pager).toContainText('1 / 2');
    } else {
      await page.locator('.side-item').filter({ hasText: 'daily' }).click();
      await expect(page.locator('table.dt tbody tr')).toHaveCount(12);
      await expect(pager).toContainText('1 / 1');
      await page.locator('.side-item').filter({ hasText: '全部报表类型' }).click();
      await expect(page.locator('table.dt tbody tr')).toHaveCount(20);
      await expect(pager).toContainText('1 / 2');
    }
    await choose(page, '每页条数', '10');
    await expect(page.locator('table.dt tbody tr')).toHaveCount(10);
    await expect(pager).toContainText('1 / 3');
    if (module === 'indicator') {
      await choose(page, '指标排序', '标识降序');
      await expect(page.locator('table.dt tbody tr').first()).toContainText('PAG_IND_23');
      await page.locator('.search-input').fill('Needle indicator fixture');
      await expect(page.locator('table.dt tbody tr')).toHaveCount(1);
      await expect(pager).toContainText('共 1 条');
    } else {
      await choose(page, '报表排序', '编码降序');
      await expect(page.locator('table.dt tbody tr').first()).toContainText('PAG_RPT_23');
      await page.locator('.search-input').fill('no-such-report-fixture');
      await expect(page.locator('table.dt tbody tr')).toHaveCount(0);
      await expect(pager).toContainText('共 0 条');
    }
    expect(fixture.requests.map(url => url.searchParams.get('page'))).toEqual(['1', '2', '1', '1', '1', '1', '1']);
    expect(fixture.requests.every(url => url.searchParams.get('summary') === 'true')).toBe(true);
    expect(fixture.directories).toHaveLength(module === 'indicator' ? 1 : 0);
    if (module === 'indicator') {
      expect(fixture.requests.filter(url => url.searchParams.has('includeDimensions'))).toHaveLength(1);
    }
    expect(fixture.readiness.map(url => url.searchParams.get('module'))).toEqual([module]);
    expect(fixture.details).toHaveLength(0);
    expect(fixture.requests.every((url) => url.searchParams.has('page') && url.searchParams.has('pageSize'))).toBe(true);
  });
}

test('indicator remote paging retains the explicit unassigned-dimension filter', async ({ page }) => {
  test.skip(!remote, 'Exercises the HTTP API mode; fixtures only isolate the remote contract.');
  const fixture = await setupRemoteFixture(page, { includeUnassignedDimension: true });
  await page.goto('/indicator-maintenance?view=list&readiness=incomplete');
  await expect(page.locator('table.dt tbody tr')).toHaveCount(20, { timeout: 20_000 });
  const pager = page.getByRole('navigation', { name: '指标维护分页', exact: true });
  await expect(pager).toContainText('共 24 条');
  const unassigned = page.locator('.side-item').filter({ hasText: '未标注维度' });
  await expect(unassigned.locator('.count')).toHaveText('1');
  await unassigned.click();
  await expect(page.locator('table.dt tbody tr')).toHaveCount(1);
  await expect(page.locator('table.dt tbody')).toContainText('PAG_IND_24');
  await expect(pager).toContainText('1 / 1');
  await expect(pager).toContainText('共 1 条');
  const filteredRequest = fixture.requests.at(-1);
  expect(filteredRequest?.searchParams.get('dimensionUnassigned')).toBe('true');
  expect(filteredRequest?.searchParams.has('dimension')).toBe(false);
  expect(filteredRequest?.searchParams.get('readiness')).toBe('incomplete');
  await expect(page.locator('table.dt tbody tr')).toContainText('未标注维度');
  expect(new URL(page.url()).searchParams.get('dimension')).toBe('');
});

test('indicator remote paging retries a failed page request and does not leave a false empty state', async ({ page }) => {
  test.skip(!remote, 'Exercises the HTTP API mode; fixtures only isolate the remote contract.');
  const fixture = await setupRemoteFixture(page, { failFirstIndicatorList: true });
  // Activate the list on the identity change so the initial layout effects
  // run on mount, even on runners where authentication usually resolves first.
  const catalogLoaded = page.waitForEvent('requestfinished', request =>
    new URL(request.url()).pathname === '/api/public-catalog/config');
  await page.route('**/api/auth/me', async (route) => {
    await catalogLoaded;
    await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
    await route.fallback();
  });
  const switchLocale = await observeLocaleSwitch(page, true);
  await page.goto('/indicator-maintenance?view=list');
  await expect(page.getByRole('heading', { name: '指标维护加载失败' })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText('Synthetic indicator page unavailable')).toBeVisible();
  await switchLocale('en-US', async () => {
    await expect(page.getByRole('heading', { name: /load.*(metric|indicator)|(metric|indicator).*load/i })).toBeVisible();
    await expect(page.getByText('Synthetic indicator page unavailable', { exact: true })).toBeVisible();
  });
  await switchLocale('zh-CN', async () => {
    await expect(page.getByRole('heading', { name: '指标维护加载失败' })).toBeVisible();
  });
  const pageRequests = () => fixture.requests.filter(({ pathname }) => pathname === '/api/indicators');
  expect(pageRequests()).toHaveLength(1);
  await page.getByRole('button', { name: '重新加载' }).click();
  await expect(page.locator('table.dt tbody tr')).toHaveCount(20, { timeout: 20_000 });
  expect(pageRequests()).toHaveLength(2);
  expect(pageRequests()[1]?.href).toBe(pageRequests()[0]?.href);
});

test('report detail error returns focus to the same row action after a manual retry', async ({ page }) => {
  test.skip(!remote, 'Exercises the remote detail request.');
  await setupRemoteFixture(page);
  let requests = 0;
  await page.route('**/api/reports/PAG_RPT_02', (route) => {
    requests += 1;
    if (requests === 1) return route.fulfill({ status: 503, json: { error: { message: 'Service unavailable' } } });
    return route.fallback();
  });
  await page.goto('/report-assets?view=list');
  const row = page.locator('table.dt tbody tr').filter({ hasText: 'PAG_RPT_02' });
  const opener = row.locator('.row-actions').getByRole('button', { name: '查看', exact: true });
  await opener.focus();
  await page.keyboard.press('Enter');
  const retry = page.getByRole('button', { name: '重新加载' });
  await expect(retry).toBeVisible();
  await expect(row).toHaveCount(0);
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(requests).toBe(1);
  await retry.focus();
  await page.keyboard.press('Enter');
  const drawer = page.getByRole('dialog', { name: '报表详情' });
  await expect(drawer).toContainText('PAG_RPT_02');
  await expect(drawer.locator('.indicator-detail-head button')).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(opener).toBeFocused();
  expect(requests).toBe(2);
});

test('indicator detail error returns focus to the same summary after going back from a denial', async ({ page }) => {
  test.skip(!remote, 'Exercises the remote detail request.');
  await setupRemoteFixture(page);
  let requests = 0;
  await page.route('**/api/indicators/PAG_IND_03', (route) => {
    requests += 1;
    return route.fulfill({ status: 403, json: { error: { message: 'Access denied' } } });
  });
  await page.goto('/indicator-maintenance?view=list');
  const row = page.locator('table.dt tbody tr').filter({ hasText: 'PAG_IND_03' });
  const opener = row.locator('.indicator-summary-btn');
  await opener.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('button', { name: '重新加载' })).toBeVisible();
  await expect(page).toHaveURL(/\/indicator-maintenance\/PAG_IND_03/);
  await expect(row).toHaveCount(0);
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.goBack();
  await expect(opener).toBeFocused();
  expect(requests).toBe(1);
});

test('report remote pagination clamps to the new last page after deleting its last row', async ({ page }) => {
  test.skip(!remote, 'Exercises the HTTP API mode; fixtures only isolate the remote contract.');
  const fixture = await setupRemoteFixture(page, { reportCount: 21 });
  await page.goto('/report-assets?view=list');
  await expect(page.locator('table.dt tbody tr')).toHaveCount(20, { timeout: 20_000 });
  const pager = page.getByRole('navigation', { name: '报表分页', exact: true });
  await choose(page, '每页条数', '10');
  await expect(page.locator('table.dt tbody tr')).toHaveCount(10);
  await expect(pager).toContainText('1 / 3');
  await pager.getByRole('button', { name: '下一页' }).click();
  await expect(pager).toContainText('2 / 3');
  await pager.getByRole('button', { name: '下一页' }).click();
  await expect(page.locator('table.dt tbody tr')).toHaveCount(1);
  await page.getByRole('button', { name: 'PAG_RPT_21' }).click();
  const drawer = page.getByRole('dialog', { name: '报表详情' });
  await expect(drawer).toBeVisible();
  await drawer.getByRole('button', { name: '删除' }).click();
  const confirmation = page.getByRole('alertdialog');
  await confirmation.getByRole('textbox').fill('PAG_RPT_21');
  await confirmation.getByRole('button', { name: '确认删除' }).click();
  await expect(pager).toContainText('2 / 2');
  await expect(page.locator('table.dt tbody tr')).toHaveCount(10);
  await expect(page.locator('table.dt tbody')).not.toContainText('PAG_RPT_21');
  expect(fixture.deletes).toEqual(['PAG_RPT_21']);
  expect(fixture.currentReportCount()).toBe(20);
  await expect.poll(() => fixture.readiness.length).toBe(2);
  expect(fixture.requests.map(url => url.searchParams.get('page'))).toEqual(['1', '1', '2', '3', '3', '2']);
});

test('isolated SQLite-backed remote API pages and deletes real catalog rows', async ({ page }, testInfo) => {
  test.skip(!remote || process.env['DAP_CATALOG_LIVE_API_E2E'] !== '1', 'Requires the issue-owned local SQLite FastAPI fixture.');
  test.skip(testInfo.project.name !== 'chromium', 'This test mutates its isolated SQLite fixture.');
  await page.addInitScript(() => {
    localStorage.setItem('dap_auth', JSON.stringify({ role: 'admin', user: 'dap498_live_api_fixture', name: 'DAP 498 isolated fixture' }));
    localStorage.setItem('dap-theme', 'light');
  });
  await page.route(/^https?:\/\/[^/]+\/api(?:\/|$)/, async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/auth/me') {
      await route.fulfill({ json: { data: { role: 'admin', user: 'dap498_live_api_fixture', name: 'DAP 498 isolated fixture',
        permissions: ['indicator:read', 'indicator:write', 'report:read', 'report:write', 'system:menu:read'] } } });
      return;
    }
    if (path === '/api/public-catalog/config') {
      await route.fulfill({ json: { profile: 'internal', exportEnabled: false } });
      return;
    }
    if (path === '/api/indicators' || path.startsWith('/api/indicators/') ||
        path === '/api/reports' || path.startsWith('/api/reports/')) {
      await route.continue();
      return;
    }
    await route.fulfill({ json: { items: [] } });
  });

  await page.goto('/indicator-maintenance?view=list');
  const indicatorPager = page.getByRole('navigation', { name: '指标维护分页', exact: true });
  await expect(page.locator('table.dt tbody tr')).toHaveCount(20, { timeout: 20_000 });
  await expect(indicatorPager).toContainText('1 / 2');
  await expect(indicatorPager).toContainText('共 23 条');
  await indicatorPager.getByRole('button', { name: '下一页' }).click();
  await expect(page.locator('table.dt tbody tr')).toHaveCount(3);
  await expect(page.locator('table.dt tbody')).toContainText('DAP498LIVE_IND_23');

  await page.goto('/report-assets?view=list');
  const reportPager = page.getByRole('navigation', { name: '报表分页', exact: true });
  await expect(page.locator('table.dt tbody tr')).toHaveCount(20, { timeout: 20_000 });
  await expect(reportPager).toContainText('1 / 2');
  await expect(reportPager).toContainText('共 21 条');
  await choose(page, '每页条数', '10');
  await expect(page.locator('table.dt tbody tr')).toHaveCount(10);
  await reportPager.getByRole('button', { name: '下一页' }).click();
  await expect(reportPager).toContainText('2 / 3');
  await reportPager.getByRole('button', { name: '下一页' }).click();
  await expect(page.locator('table.dt tbody tr')).toHaveCount(1);
  await page.getByRole('button', { name: 'DAP498LIVE_RPT_21' }).click();
  const drawer = page.getByRole('dialog', { name: '报表详情' });
  await expect(drawer).toBeVisible();
  await drawer.getByRole('button', { name: '删除' }).click();
  const confirmation = page.getByRole('alertdialog');
  await confirmation.getByRole('textbox').fill('DAP498LIVE_RPT_21');
  await confirmation.getByRole('button', { name: '确认删除' }).click();
  await expect(reportPager).toContainText('2 / 2');
  await expect(page.locator('table.dt tbody tr')).toHaveCount(10);
  await expect(page.locator('table.dt tbody')).not.toContainText('DAP498LIVE_RPT_21');
});

test('indicator late page responses cannot overwrite a newer search result', async ({ page }) => {
  test.skip(!remote, 'Exercises the HTTP API mode; fixtures only isolate the remote contract.');
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  // Simulate a transport which already committed a response when cancelled.
  // This exercises the late-result guard even when the browser normally aborts.
  await page.addInitScript(() => {
    const send = window.fetch.bind(window);
    window.fetch = (input, init) => {
      const url = new URL(input instanceof Request ? input.url : String(input), location.href);
      return send(input, url.pathname === '/api/indicators' && url.searchParams.get('page') === '2'
        ? { ...init, signal: null } : init);
    };
  });
  let held = false;
  const fixture = await setupRemoteFixture(page, { holdIndicatorPage: 2, onList: async (route, url, payload) => {
    if (url.searchParams.get('page') === '2' && url.searchParams.get('pageSize') === '10' && !url.searchParams.get('keyword')) {
      held = true;
      await gate;
    }
    if (!page.isClosed()) await route.fulfill({ json: payload });
  } });
  try {
    await page.goto('/indicator-maintenance?view=list');
    await expect(page.locator('table.dt tbody tr')).toHaveCount(20, { timeout: 20_000 });
    await choose(page, '每页条数', '10');
    await expect(page.locator('table.dt tbody tr')).toHaveCount(10);
    const pager = page.getByRole('navigation', { name: '指标维护分页', exact: true });
    await pager.getByRole('button', { name: '下一页' }).click();
    await expect.poll(() => held || fixture.isHeldPage()).toBe(true);
    const lateResponse = page.waitForResponse((response) => {
      const url = new URL(response.url());
      return url.pathname === '/api/indicators' && url.searchParams.get('page') === '2' && url.searchParams.get('pageSize') === '10';
    });
    await page.getByRole('textbox', { name: '全局搜索' }).fill('Needle indicator fixture');
    await expect(page.locator('table.dt tbody tr')).toHaveCount(1);
    await expect(page.locator('table.dt tbody')).toContainText('PAG_IND_23');
    await expect(pager).toContainText('1 / 1');
    release();
    fixture.releaseHeldPage();
    await lateResponse;
    await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
    await expect(pager).toContainText('1 / 1');
    await expect(page.locator('table.dt tbody tr')).toHaveCount(1);
    await expect(page.locator('table.dt tbody')).toContainText('PAG_IND_23');
  } finally {
    release();
    fixture.releaseHeldPage();
  }
});

test('report references open a stored indicator named new without starting a draft', async ({ page }) => {
  test.skip(!remote, 'Remote catalog detail navigation.');
  await setupRemoteFixture(page);
  const code = 'PAG_RPT_03';
  const full = { ...report(3), relatedIndicators: [{ indicatorId: 'new' }] };
  await page.route(url => url.pathname === '/api/reports/' + code, route => route.fulfill({ json: { data: full } }));
  await page.route(url => url.pathname === '/api/indicators/new', route => route.fulfill({
    json: { data: { ...indicator(1), id: 'new', sources: [] } },
  }));
  await page.goto('/report-assets/' + code);
  const link = page.getByRole('dialog').locator('a[href^="/indicator-maintenance/"]');
  await expect(link).toHaveAttribute('href', '/indicator-maintenance/%6Eew');
  await page.goto(await link.evaluate(el => (el as HTMLAnchorElement).href));
  await expect(page.getByRole('dialog')).toContainText(indicator(1).name);
  await expect(page).toHaveURL(/\/indicator-maintenance\/%6Eew/);
});

test('indicator references cannot turn rounded numbers into links to adjacent catalog rows', async ({ page }) => {
  test.skip(!remote, 'Exercises the remote detail request.');
  await setupRemoteFixture(page);
  const data = { ...indicator(3), sources: [
    { assetId: 7, fieldId: 11, tableName: 'orders', fieldName: 'price', availability: 'available' },
    { assetId: 7, fieldId: 'wide', tableName: 'orders', fieldName: 'counted', availability: 'available' },
    { assetId: 'wide', tableName: 'sales', availability: 'available' },
  ] };
  await page.route('**/api/indicators/PAG_IND_03', route => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify({ data }).replaceAll('"wide"', '9007199254740993'),
  }));
  await page.goto('/indicator-maintenance/PAG_IND_03');
  const drawer = page.getByRole('dialog');
  await expect(drawer.locator('a[href="/data-warehouse/orders?assetId=7&fieldId=11"]')).toHaveCount(1);
  await expect(drawer).toContainText('counted');
  await expect(drawer).toContainText('sales');
  await expect(drawer.locator('a[href="/data-warehouse/orders?assetId=7&fieldId=9007199254740993"]')).toHaveCount(1);
  await expect(drawer.locator('a[href="/data-warehouse/sales?assetId=9007199254740993"]')).toHaveCount(1);
  await expect(drawer.locator('a[href*="9007199254740992"]')).toHaveCount(0);
});

for (const metric of [true, false]) {
  const api = metric ? 'indicators' : 'reports';
  const list = metric ? '/indicator-maintenance' : '/report-assets';
  const reserved = metric ? 'dimensions' : 'options';

  test(`${api} accept one capped summary per action and isolate literal facet codes`, async ({ page }) => {
    test.skip(!remote, 'Remote summary and routing contract.');
    const fixture = await setupRemoteFixture(page, { literalCodes: true, cap: 7 });
    await page.goto(list + '?view=list&readiness=incomplete');
    const rows = page.locator('table.dt tbody tr');
    await expect(rows).toHaveCount(7);
    expect(fixture.requests).toHaveLength(1);
    if (metric) {
      const comparison = page.locator('.metric-compare');
      await comparison.locator('summary').click();
      await comparison.locator('.mc-filter [aria-pressed]').click();
      const different = comparison.locator('.mc-row');
      await expect(different).toHaveCount(2);
      await expect(different.first()).toContainText('SUM(price)');
      await expect(different.first()).toContainText('MAX(price)');
      await expect(different.last()).toContainText('MAX');
    } else {
      await expect(rows.first()).toContainText('1（另有 2 未知）');
    }
    await page.getByRole('button', { name: '下一页', exact: true }).click();
    await expect(rows.first()).toContainText(metric ? 'PAG_IND_08' : 'PAG_RPT_08');
    const filter = page.locator('.sidebar .side-item').filter({ hasText: metric ? /Literal all/ : /^all\s*1$/i });
    await filter.click();
    await expect(rows).toHaveCount(1);
    await expect(rows).toContainText(reserved);
    await expect(filter).toHaveAttribute('aria-pressed', 'true');
    const name = metric ? 'dimension' : 'type';
    expect(new URL(page.url()).searchParams.get(name)).toBe('all');
    expect(fixture.requests.map(url => url.searchParams.get('page'))).toEqual(['1', '2', '1']);
    expect(fixture.requests.map(url => url.searchParams.get('pageSize'))).toEqual(['20', '7', '7']);
    expect(fixture.requests.at(-1)?.searchParams.get(name)).toBe('all');
    expect(fixture.requests.every(({ searchParams }) =>
      searchParams.get('summary') === 'true' && searchParams.get('readiness') === 'incomplete')).toBe(true);
    expect(fixture.details).toHaveLength(0);
    if (metric) {
      await expect(page.locator('.sidebar .side-item').filter({ hasText: '全部指标' })).toHaveAttribute('aria-pressed', 'false');
      await rows.locator('.indicator-summary-btn').click();
    } else {
      await page.locator('.sidebar .side-item').filter({ hasText: '__proto__' }).click();
      await expect.poll(() => fixture.requests.at(-1)?.searchParams.get('ownerDept')).toBe('__proto__');
      await rows.locator('.row-actions').getByRole('button', { name: '查看', exact: true }).click();
    }
    await expect(page.getByRole('dialog')).toContainText(reserved);
    expect(fixture.details.map(url => url.pathname)).toEqual([`/api/${api}/${reserved}/detail`]);
    expect(fixture.directories).toHaveLength(0);
    if (metric) {
      expect(fixture.requests.map(url => url.searchParams.get('includeDimensions'))).toEqual(['true', null, null]);
    }
    expect(fixture.readiness).toHaveLength(1);
  });

  test(`${api} discard prior detail during reopen and reject wrong or partial editor data`, async ({ page }) => {
    test.skip(!remote, 'Remote detail contract.');
    const fixture = await setupRemoteFixture(page);
    const code = metric ? 'PAG_IND_03' : 'PAG_RPT_03';
    const full = metric ? { ...indicator(3), sources: [] } : report(3);
    let calls = 0;
    let release!: () => void;
    const gate = new Promise<void>(resolve => { release = resolve; });
    await page.route('**/api/' + api + '/' + code, async route => {
      const call = ++calls;
      if (call === 2) await gate;
      const data = call === 2 ? { ...full, [metric ? 'id' : 'code']: 'WRONG' }
        : call === 3 ? { [metric ? 'id' : 'code']: code, status: 'enabled' }
        : call === 4 ? { ...full, [metric ? 'sources' : 'relatedTables']: [null] }
        : call === 5 ? metric ? { ...full, sources: [], sourceCount: 1 }
          : { ...full, relatedIndicators: [{ indicatorId: 'I', sources: [null] }] }
        : call === 6 ? metric ? { ...full, sources: [{ tableName: 'a' }], sourceCount: 1, sourceUnknownCount: 1 }
          : { ...full, relatedTableCount: 2 }
        : full;
      await route.fulfill({ json: { data: { ...data, name: call === 1 ? 'Prior detail' : call === 7 ? 'Fresh detail' : 'Invalid detail' } } });
    });
    try {
      await page.goto(list + '?view=list');
      const row = page.locator('table.dt tbody tr').filter({ hasText: code });
      const open = metric ? row.locator('.indicator-summary-btn')
        : row.locator('.row-actions').getByRole('button', { name: '查看', exact: true });
      await open.click();
      const drawer = page.getByRole('dialog');
      await expect(drawer).toContainText('Prior detail');
      await page.keyboard.press('Escape');
      await expect(drawer).toHaveCount(0);
      await open.click();
      await expect.poll(() => calls).toBe(2);
      await expect(page.locator('body')).not.toContainText('Prior detail');
      await expect(drawer).toHaveCount(0);
      release();
      for (const call of [2, 3, 4, 5, 6]) {
        const retry = page.getByRole('button', { name: '重新加载' });
        await expect.poll(() => calls).toBe(call);
        await expect(retry).toBeVisible();
        await expect(page.locator('body')).not.toContainText('Invalid detail');
        await expect(page.getByText(metric ? '指标详情格式无效' : '报表详情接口返回格式无效', { exact: true })).toBeVisible();
        await expect(drawer).toHaveCount(0);
        await retry.click();
      }
      await expect(drawer).toContainText('Fresh detail');
      expect(calls).toBe(7);
      expect(fixture.requests).toHaveLength(1);
    } finally {
      release();
    }
  });
}

async function editorOptions(page: Page) {
  await page.route('**/api/indicator-path/tree*', route => route.fulfill({ json: [{ label: 'PRD', value: 'PRD' }] }));
  await page.route('**/api/assets/domains*', route => route.fulfill({ json: { items: [{ name: 'Synthetic domain' }] } }));
  await page.route('**/api/reports/options', route => route.fulfill({ json: { options: {
    reportTypes: ['daily'], periods: ['P7'], statCalibers: ['Weekly'], dataDelays: ['T+0'], departments: ['Fixture department A'],
  } } }));
  await page.route(/\/api\/(assets|reports|indicators)\/references\//, route =>
    route.fulfill({ json: { items: [], page: 1, pageSize: 20, total: 0 } }));
}

for (const metric of [true, false]) {
  const prefix = metric ? '/indicator-maintenance' : '/report-assets';
  const api = metric ? '/api/indicators/' : '/api/reports/';
  const code = metric ? 'PAG_IND_01' : 'PAG_RPT_01';
  const other = code.replace('01', '02');
  test(code + ' edits the stored identifier and refreshes a reopened read-only view', async ({ page }) => {
    test.skip(!remote, 'Remote detail and exact write contract.');
    await setupRemoteFixture(page);
    await editorOptions(page);
    const reserved = metric ? 'dimensions' : 'options';
    const data = metric
      ? { ...indicator(1), id: reserved, sources: [], resultTableName: '', resultFieldName: '' }
      : { ...report(1), code: reserved, relatedTables: [], relatedIndicators: [], statPeriod: 'P7', statCaliber: 'Weekly', dataDelay: 'T+0' };
    let release!: () => void;
    const gate = new Promise<void>(resolve => { release = resolve; });
    let reads = 0;
    await page.route(url => url.pathname === api + reserved + '/detail', route => {
      reads++;
      return route.fulfill({ json: { data } });
    });
    await page.route(url => url.pathname === api + reserved, async route => {
      if (route.request().method() !== 'PUT') return route.fallback();
      await gate;
      data.name = 'New saved name';
      return route.fulfill({ json: { data } });
    });
    try {
      await page.goto(prefix + '/' + reserved + '/edit');
      const request = page.waitForRequest(r => r.method() === 'PUT');
      await page.getByRole('button', { name: '保存修改', exact: true }).click();
      const write = await request;
      expect(new URL(write.url()).pathname).toBe(api + reserved);
      expect(write.postDataJSON()[metric ? 'id' : 'code']).toBe(reserved);
      if (!metric) expect(new URL(write.url()).searchParams.get('exactCode')).toBe('true');
      await page.evaluate(url => {
        history.pushState(null, '', url);
        window.dispatchEvent(new PopStateEvent('popstate'));
      }, prefix + '/' + reserved);
      const drawer = page.getByRole('dialog');
      await expect(drawer).toContainText(data.name);
      expect(reads).toBe(2);
      release();
      await expect(drawer).toContainText('New saved name');
      expect(reads).toBe(3);
    } finally {
      release();
    }
  });

  test(code + ' saves canonical detail identifiers reached from lower-case aliases', async ({ page }) => {
    test.skip(!remote, 'Remote canonical spelling.');
    await setupRemoteFixture(page);
    await editorOptions(page);
    const data = metric
      ? { ...indicator(1), sources: [], resultTableName: '', resultFieldName: '' }
      : { ...report(1), relatedTables: [], relatedIndicators: [], statPeriod: 'P7', statCaliber: 'Weekly', dataDelay: 'T+0' };
    await page.route(url => url.pathname === api + code.toLowerCase(), route => route.fulfill({ json: { data } }));
    await page.goto(prefix + '/' + code.toLowerCase() + '/edit');
    const request = page.waitForRequest(r => r.method() === 'PUT');
    await page.getByRole('button', { name: '保存修改', exact: true }).click();
    const write = await request;
    expect(new URL(write.url()).pathname).toBe(api + code);
    expect(write.postDataJSON()[metric ? 'id' : 'code']).toBe(code);
    if (!metric) expect(new URL(write.url()).searchParams.get('exactCode')).toBe('true');
    await expect(page.locator('table.dt tbody tr').first()).toBeVisible();
  });

  for (const success of [true, false]) {
    test(`${code} late ${success ? 'save' : 'validation failure'} leaves the next editor untouched`, async ({ page }) => {
      test.skip(!remote, 'Remote editor contract.');
      const fixture = await setupRemoteFixture(page);
      const data = metric
        ? { ...indicator(1), dimension: 'MEM', path: 'PRD', sources: [], resultTableName: '', resultFieldName: '' }
        : { ...report(1), relatedTables: [], relatedIndicators: [], statPeriod: 'P7', statCaliber: 'Weekly', dataDelay: 'T+0' };
      await editorOptions(page);
      let release!: () => void;
      const hold = new Promise<void>(resolve => { release = resolve; });
      const writes: Record<string, string>[] = [];
      await page.route(url => url.pathname === api + code, async route => {
        if (route.request().method() === 'GET') return route.fulfill({ json: { data } });
        expect(route.request().method()).toBe('PUT');
        writes.push(route.request().postDataJSON());
        await hold;
        return route.fulfill(success ? { json: { data } } : { status: 422, json: { error: {
          code: metric ? 'INDICATOR_VALIDATION_FAILED' : 'REPORT_VALIDATION_FAILED',
          message: 'Save A failed', details: [{ field: 'name', message: 'A specific issue' }],
        } } });
      });
      await page.route('**' + api + other, route => route.fulfill({ json: { data: {
        ...data, [metric ? 'id' : 'code']: other, name: 'Second draft',
      } } }));
      try {
        await page.goto(prefix + '/' + code + '/edit');
        const save = page.getByRole('button', { name: '保存修改', exact: true });
        await save.click();
        await expect.poll(() => writes.length).toBe(1);
        if (metric) expect(writes[0]?.['dimension']).toBe('mem');
        await page.evaluate(destination => {
          history.pushState(null, '', destination);
          window.dispatchEvent(new PopStateEvent('popstate'));
        }, prefix + '/' + other + '/edit');
        await page.locator('input[value="Second draft"]').fill('Unsaved B');
        await expect(save).toBeEnabled();
        const response = page.waitForResponse(r => r.request().method() === 'PUT');
        release();
        await response;
        if (success) await expect.poll(() => fixture.requests.length).toBe(2);
        await page.evaluate(() => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
        expect(new URL(page.url()).pathname).toBe(prefix + '/' + other + '/edit');
        await expect(page.locator('input[value="Unsaved B"]')).toBeVisible();
        await expect(page.locator('[aria-invalid=true]')).toHaveCount(0);
        await expect(page.getByRole('alert')).toHaveCount(0);
        await expect(save).toBeEnabled();
        expect(fixture.requests).toHaveLength(success ? 2 : 1);
        await expect.poll(() => fixture.readiness.length).toBe(success ? 2 : 1);
        expect(writes).toHaveLength(1);
      } finally {
        release();
      }
    });
  }
}

test('report canonical URL deletion recovers when two consecutive pages disappear', async ({ page }) => {
  test.skip(!remote, 'Remote detail and page recovery contract.');
  const fixture = await setupRemoteFixture(page, { reportCount: 41 });
  let removed = false;
  const pages: string[] = [];
  await page.route('**/api/reports/pag_rpt_41', route => route.fulfill({ json: { data: report(41) } }));
  await page.route(url => url.pathname === '/api/reports/PAG_RPT_41', route => {
    removed = route.request().method() === 'DELETE';
    if (removed) expect(new URL(route.request().url()).searchParams.get('exactCode')).toBe('true');
    return route.fallback();
  });
  await page.route('**/api/reports?*', route => {
    if (!removed) return route.fallback();
    const index = Number(new URL(route.request().url()).searchParams.get('page'));
    pages.push(String(index));
    const total = index === 3 ? 40 : 20;
    const items = index === 1 ? Array.from({ length: 20 }, (_, i) => report(i + 1)) : [];
    return route.fulfill({ json: { items, total, page: index, pageSize: 20, stats: { reportCount: total },
      facets: { status: {}, type: {}, ownerDept: {} } } });
  });
  await page.goto('/report-assets?view=list');
  const pager = page.getByRole('navigation', { name: '报表分页' });
  for (const n of [2, 3]) {
    await pager.getByRole('button', { name: '下一页' }).click();
    await expect(pager).toContainText(n + ' / 3');
  }
  await expect(page.locator('table.dt tbody tr')).toHaveCount(1);
  await page.evaluate(() => {
    history.pushState(null, '', '/report-assets/pag_rpt_41?view=list');
    window.dispatchEvent(new PopStateEvent('popstate'));
  });
  const drawer = page.getByRole('dialog', { name: '报表详情' });
  await expect(drawer).toContainText('PAG_RPT_41');
  await drawer.getByRole('button', { name: '删除' }).click();
  const confirm = page.getByRole('alertdialog');
  await confirm.getByRole('textbox').fill('PAG_RPT_41');
  await confirm.getByRole('button', { name: '确认删除' }).click();
  await expect(page.locator('table.dt tbody tr')).toHaveCount(20);
  await expect(drawer).toHaveCount(0);
  expect(new URL(page.url()).pathname).toBe('/report-assets');
  await expect(pager).toContainText('1 / 1');
  expect(pages).toEqual(['3', '2', '1']);
  expect(fixture.deletes).toEqual(['PAG_RPT_41']);
});

test('indicator failed delete stays visible in its editor without refreshing the list or metrics', async ({ page }) => {
  test.skip(!remote, 'Remote write error contract.');
  const fixture = await setupRemoteFixture(page);
  const id = 'PAG_IND_01';
  await page.route('**/api/indicators/' + id, route => route.request().method() === 'DELETE'
    ? route.fulfill({ status: 409, json: { error: { code: 'INDICATOR_IN_USE', message: 'Protected by report' } } })
    : route.fallback());
  await page.goto('/indicator-maintenance/' + id + '/edit');
  await page.getByRole('button', { name: '删除指标', exact: true }).click();
  const confirm = page.getByRole('alertdialog');
  await confirm.getByRole('textbox').fill(id);
  await confirm.getByRole('button', { name: '确认删除' }).click();
  await expect(page.getByText('Protected by report', { exact: true })).toBeVisible();
  await expect(page.getByLabel('指标中文名', { exact: true })).toHaveValue(indicator(1).name);
  expect(fixture.requests).toHaveLength(1);
  expect(fixture.readiness).toHaveLength(1);
});
