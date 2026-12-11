import assert from 'node:assert/strict';
import test from 'node:test';

import { getPortalRecommendations } from './hotKeywords.ts';
import { defaultRecommendationGroups } from '../config/portalSearch.ts';

const originalFetch = globalThis.fetch;

test('hot keywords are read from the API wire envelope without extra fields', async () => {
  let requestUrl = '';
  let requestInit: RequestInit | undefined;
  globalThis.fetch = (async (input, init) => {
    requestUrl = String(input);
    requestInit = init;
    return new Response(JSON.stringify({
      items: [{ id: 7, keyword: 'RISK_BLACKLIST_${yyyyMMdd}.txt', category: 'asset', sortOrder: 10, enabled: 'Y' }],
    }), { status: 200, headers: { 'content-type': 'application/json' } });
  }) as typeof fetch;

  try {
    const { items, groups } = await getPortalRecommendations(false);
    assert.deepEqual(groups, defaultRecommendationGroups());
    assert.deepEqual(items, [{
      id: 7,
      keyword: 'RISK_BLACKLIST_${yyyyMMdd}.txt',
      category: 'asset',
      sortOrder: 10,
    }]);
    const url = new URL(requestUrl, 'http://localhost');
    assert.equal(url.pathname, '/api/search/hot-keywords');
    assert.equal(url.searchParams.get('includeGroups'), 'true');
    assert.equal(url.searchParams.has('includeDevelopment'), false);
    assert.equal(requestInit?.credentials, 'include');
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('an empty API result remains empty and request errors are surfaced to the caller', async () => {
  globalThis.fetch = (async () => new Response(JSON.stringify({ items: [] }), {
    status: 200,
    headers: { 'content-type': 'application/json' },
  })) as typeof fetch;
  try {
    assert.deepEqual((await getPortalRecommendations(false)).items, []);
  } finally {
    globalThis.fetch = originalFetch;
  }

  globalThis.fetch = (async () => new Response(JSON.stringify({ error: { message: 'unavailable' } }), {
    status: 503,
    headers: { 'content-type': 'application/json' },
  })) as typeof fetch;
  try {
    await assert.rejects(getPortalRecommendations(false), /unavailable/);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
