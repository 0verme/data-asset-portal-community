/// <reference types="vite/client" />
// Copyright 2025 Jearhe
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

import { API_MODE } from "../config/apiMode.ts";
import { requestRemote } from './http.ts';
import { parseCollectionResponse } from './collectionResponse.ts';
import { LONG_REQUEST_TIMEOUT } from '../config/request.ts';
import { canonicalTimes, validateUnloadSchedule } from '../data/unloadSchedule.ts';
import { UPSTREAM_SYSTEMS, type MockUpstreamSystem } from '../data/upstreamSystems.ts';

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

let mockUpstreamSystems: MockUpstreamSystem[] = clone(UPSTREAM_SYSTEMS as MockUpstreamSystem[]);

function readStore(): MockUpstreamSystem[] {
  return clone(mockUpstreamSystems);
}

function writeStore(items: MockUpstreamSystem[]): void {
  mockUpstreamSystems = clone(items);
}

export function normalizeCollection<T>(payload: unknown): T[] {
  return parseCollectionResponse<T>(payload, '上游系统列表');
}

function normalizeDetail<T>(payload: unknown): T {
  if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
    const record = payload as Record<string, unknown>;
    return (record['data'] && typeof record['data'] === 'object' ? record['data'] : payload) as T;
  }
  throw new Error('Invalid upstream payload');
}

/**
 * Connection locator metadata is profile-dependent: `internal` returns it for
 * anonymous catalog reads, `strict` omits it. Render only when present.
 */
export type PublicUpstreamSystem = Omit<MockUpstreamSystem, 'host' | 'db' | 'schema'> & {
  host?: string | undefined;
  db?: string | undefined;
  schema?: string | undefined;
};

function toPublicSystem(system: MockUpstreamSystem): PublicUpstreamSystem {
  return { ...system };
}

export interface UpstreamQueryParams {
  keyword?: string | undefined;
  status?: string | undefined;
  dbType?: string | undefined;
  page?: number | undefined;
  pageSize?: number | undefined;
  sortKey?: string | undefined;
  sortDirection?: string | undefined;
  [key: string]: unknown;
}

export async function getUpstreamSystems(params: UpstreamQueryParams = {}): Promise<PublicUpstreamSystem[]> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/upstreams/systems', {
      params,
      exactCatalogIds: true,
      timeout: LONG_REQUEST_TIMEOUT,
    });
    return normalizeCollection<PublicUpstreamSystem>(payload);
  }
  const q = params.keyword?.trim().toLowerCase();
  return readStore()
    .filter((item) => {
      if (params.status && item.status !== params.status) return false;
      if (params.dbType && item.dbType !== params.dbType) return false;
      if (!q) return true;
      // Same keyword contract as the remote upstream list for the internal
      // profile: business metadata plus connection locators and configured schedule values.
      return [
        item.id,
        item.abbr,
        item.name,
        item.host,
        item.db,
        item.schema,
        item.owner,
        item.dept,
        item.desc,
        ...(item.unloadInterval
          ? [item.unloadInterval.minutes, item.unloadInterval.startTime, item.unloadInterval.endTime]
          : item.unloadTimes || []),
      ].some((value) => String(value || '').toLowerCase().includes(q));
    })
    .map(toPublicSystem);
}

export interface UpstreamSystemPage {
  items: PublicUpstreamSystem[];
  total: number;
  page: number;
  pageSize: number;
  facets: { status: Record<string, number>; dbType: Record<string, number>; dept: Record<string, number> };
  options: { dbTypes: string[]; depts: string[] };
  stats: { systemCount: number };
}

export async function getUpstreamSystemPage(params: UpstreamQueryParams = {}): Promise<UpstreamSystemPage> {
  const page = Math.max(1, params.page || 1);
  const pageSize = Math.max(1, params.pageSize || 20);
  if (API_MODE === 'remote') {
    // Deliberately separate from the full collection/options API above.
    const payload = await requestRemote('/upstreams/systems', {
      params: { ...params, page, pageSize }, exactCatalogIds: true, timeout: LONG_REQUEST_TIMEOUT,
    }) as UpstreamSystemPage;
    if (!payload || !Array.isArray(payload.items) || !Number.isFinite(payload.total) || !payload.facets || !payload.options || !payload.stats) {
      throw new Error('Invalid upstream page payload');
    }
    return payload;
  }
  const all = readStore();
  const matches = await getUpstreamSystems(params);
  const columns: Record<string, keyof PublicUpstreamSystem> = { id: 'id', abbr: 'abbr', name: 'name', dbType: 'dbType', status: 'status' };
  const key = columns[params.sortKey || ''] || 'abbr';
  const direction = params.sortDirection === 'desc' ? -1 : 1;
  matches.sort((left, right) => String(left[key] || '').localeCompare(String(right[key] || '')) * direction || left.id.localeCompare(right.id));
  const facets: UpstreamSystemPage['facets'] = { status: {}, dbType: {}, dept: {} };
  for (const item of all) {
    for (const field of ['status', 'dbType', 'dept'] as const) {
      const value = item[field];
      if (value) facets[field][value] = (facets[field][value] || 0) + 1;
    }
  }
  return {
    items: matches.slice((page - 1) * pageSize, page * pageSize), total: matches.length, page, pageSize, facets,
    options: { dbTypes: Object.keys(facets.dbType).sort(), depts: Object.keys(facets.dept).sort() },
    stats: { systemCount: all.length },
  };
}

export async function getUpstreamSystem(systemId: string): Promise<PublicUpstreamSystem> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote(`/upstreams/systems/${encodeURIComponent(systemId)}`, { exactCatalogIds: true });
    return normalizeDetail<PublicUpstreamSystem>(payload);
  }
  const item = readStore().find((system) => system.id === systemId);
  if (!item) throw new Error(`System not found: ${systemId}`);
  return toPublicSystem(item);
}

export async function getUpstreamSystemAdminDetail(systemId: string): Promise<MockUpstreamSystem> {
  if (API_MODE === 'remote') {
    return normalizeDetail<MockUpstreamSystem>(
      await requestRemote(`/upstreams/systems/${encodeURIComponent(systemId)}/admin-detail`, { exactCatalogIds: true }),
    );
  }
  const item = readStore().find((system) => system.id === systemId);
  if (!item) throw new Error(`System not found: ${systemId}`);
  return clone(item);
}

export async function saveUpstreamSystem(system: MockUpstreamSystem, oldId?: string): Promise<MockUpstreamSystem> {
  if (API_MODE === 'remote') {
    const payload = oldId
      ? await requestRemote(`/upstreams/systems/${encodeURIComponent(oldId)}`, { method: 'PUT', body: system, exactCatalogIds: true })
      : await requestRemote('/upstreams/systems', { method: 'POST', body: system, exactCatalogIds: true });
    return normalizeDetail<MockUpstreamSystem>(payload);
  }

  const items = readStore();
  // An older client may echo an empty fixed-time list from an interval response.
  // Only an explicit null can switch that system back to fixed times.
  const current = oldId ? items.find(item => item.id === oldId) : undefined;
  if (items.some(item => item.id === system.id && item.id !== oldId)) {
    throw Object.assign(new Error('Upstream system already exists'), {
      status: 409, payload: { error: { code: 'UPSTREAM_SYSTEM_ALREADY_EXISTS' } },
    });
  }
  const unloadInterval = system.unloadInterval === undefined ? current?.unloadInterval ?? null : system.unloadInterval;
  const issues = validateUnloadSchedule(system.unloadTimes, unloadInterval);
  if (issues.length) {
    throw Object.assign(new Error('Invalid unload schedule'), {
      status: 422,
      payload: { error: { code: 'UPSTREAM_VALIDATION_FAILED',
        details: issues.map(({ field, message }) => ({ field, message: message.key })),
      } },
    });
  }
  const saved = { ...system, unloadInterval, unloadTimes: unloadInterval ? [] : canonicalTimes(system.unloadTimes) };
  const next = items.filter((item) => item.id !== oldId);
  next.unshift(saved);
  writeStore(next);
  return clone(saved);
}

export async function patchUpstreamStatus(
  systemId: string,
  status: string,
): Promise<MockUpstreamSystem | undefined> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote(`/upstreams/systems/${encodeURIComponent(systemId)}/status`, {
      method: 'PATCH',
      exactCatalogIds: true,
      body: { status },
    });
    return normalizeDetail<MockUpstreamSystem>(payload);
  }
  const items = readStore().map((item) => (item.id === systemId ? { ...item, status } : item));
  writeStore(items);
  return clone(items.find((item) => item.id === systemId));
}

export async function deleteUpstreamSystem(systemId: string): Promise<void> {
  if (API_MODE === 'remote') {
    await requestRemote(`/upstreams/systems/${encodeURIComponent(systemId)}`, { method: 'DELETE' });
    return;
  }
  writeStore(readStore().filter((item) => item.id !== systemId));
}

export async function resetUpstreamOverrides(): Promise<void> {
  mockUpstreamSystems = clone(UPSTREAM_SYSTEMS as MockUpstreamSystem[]);
}
