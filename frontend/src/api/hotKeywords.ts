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

import { VITE_API_MODE } from '../config/apiMode.ts';
import { requestRemote } from './http.ts';
import {
  defaultRecommendationGroups,
  RECOMMENDATION_TYPES,
  recommendationType,
  type RecommendationGroupSettings,
  type RecommendationType,
  type PortalHotKeyword,
} from '../config/portalSearch.ts';

export interface AdminPortalRecommendationItem {
  id: number;
  keyword: string;
  category: string;
  itemType: RecommendationType;
  sortOrder: number;
  enabled: 'Y' | 'N';
  status: 'enabled' | 'disabled';
  createdAt: string;
  updatedAt: string;
}

export interface AdminPortalRecommendationPayload {
  keyword: string;
  category: string;
  sortOrder: number;
  status: 'enabled' | 'disabled';
}

function parseAdminRecommendationItem(row: Record<string, unknown>): AdminPortalRecommendationItem {
  const category = String(row['category'] || 'all').trim() || 'all';
  const rawEnabled = String(row['enabled'] ?? (row['status'] === 'disabled' ? 'N' : 'Y')).trim().toUpperCase();
  const enabled: 'Y' | 'N' = rawEnabled === 'N' ? 'N' : 'Y';
  return {
    id: Number(row['id']),
    keyword: String(row['keyword'] || '').trim(),
    category,
    itemType: recommendationType(category),
    sortOrder: Number.isFinite(Number(row['sortOrder'])) ? Number(row['sortOrder']) : 0,
    enabled,
    status: enabled === 'Y' ? 'enabled' : 'disabled',
    createdAt: typeof row['createdAt'] === 'string' ? row['createdAt'] : '',
    updatedAt: typeof row['updatedAt'] === 'string' ? row['updatedAt'] : '',
  };
}

function parsePublicItems(payload: { items?: unknown }): PortalHotKeyword[] {
  const rows = payload && Array.isArray(payload.items) ? payload.items : [];
  return rows
    .filter((row): row is Record<string, unknown> => Boolean(row && typeof row === 'object'))
    .filter((row) => Number.isInteger(row['id']) && String(row['keyword'] || '').trim().length > 0)
    .map((row) => ({
      id: Number(row['id']),
      keyword: String(row['keyword']).trim(),
      category: String(row['category'] || 'all'),
      sortOrder: Number.isFinite(Number(row['sortOrder'])) ? Number(row['sortOrder']) : 0,
    }));
}

function parseGroups(value: unknown): RecommendationGroupSettings[] {
  const types = new Set(RECOMMENDATION_TYPES);
  const ranks = new Set<number>();
  if (!Array.isArray(value) || value.length !== types.size) throw new Error('Invalid recommendation groups');
  const groups = value.map((candidate: unknown) => {
    const row = candidate as Partial<RecommendationGroupSettings> | null;
    if (!row || !row.itemType || !types.delete(row.itemType) || typeof row.visible !== 'boolean'
      || typeof row.sortOrder !== 'number' || !Number.isInteger(row.sortOrder)
      || row.sortOrder < 0 || row.sortOrder > 99999 || ranks.has(row.sortOrder)) {
      throw new Error('Invalid recommendation group settings');
    }
    ranks.add(row.sortOrder);
    return { itemType: row.itemType, sortOrder: row.sortOrder, visible: row.visible };
  });
  return groups.sort((left, right) => left.sortOrder - right.sortOrder);
}

/** Legacy consumers still read the original item-only response. */
export async function getHotKeywords(includeDevelopment = false): Promise<PortalHotKeyword[]> {
  if (VITE_API_MODE === 'mock') return (await import('../mock/portalRecommendations.ts')).listPublic();
  return parsePublicItems(await requestRemote<{ items?: unknown }>('/search/hot-keywords', {
    params: includeDevelopment ? { includeDevelopment: true } : undefined,
    suppressUnauthorizedEvent: true,
  }));
}

export async function getPortalRecommendations(includeDevelopment: boolean) {
  if (VITE_API_MODE === 'mock') {
    return (await import('../mock/portalRecommendations.ts')).getPublicRecommendations();
  }
  const payload = await requestRemote<{ items?: unknown; groups?: unknown }>('/search/hot-keywords', {
    params: { includeGroups: true, ...(includeDevelopment ? { includeDevelopment: true } : {}) },
    suppressUnauthorizedEvent: true,
  });
  return {
    items: parsePublicItems(payload),
    // Older servers provide the item list without group settings.
    groups: payload?.groups === undefined ? defaultRecommendationGroups() : parseGroups(payload.groups),
  };
}

export async function getAdminRecommendationGroups(): Promise<RecommendationGroupSettings[]> {
  if (VITE_API_MODE === 'mock') return (await import('../mock/portalRecommendations.ts')).listAdminGroups();
  const payload = await requestRemote<{ groups?: unknown }>('/system/search-hot-keywords/groups');
  return parseGroups(payload?.groups);
}

export async function saveAdminRecommendationGroups(groups: RecommendationGroupSettings[]): Promise<RecommendationGroupSettings[]> {
  if (VITE_API_MODE === 'mock') return (await import('../mock/portalRecommendations.ts')).saveGroups(groups);
  const payload = await requestRemote<{ groups?: unknown }>('/system/search-hot-keywords/groups', {
    method: 'PUT',
    body: { groups },
  });
  return parseGroups(payload?.groups);
}

export async function getAdminPortalRecommendations(): Promise<AdminPortalRecommendationItem[]> {
  if (VITE_API_MODE === 'mock') return (await import('../mock/portalRecommendations.ts')).listAdmin();
  const payload = await requestRemote<{ items?: unknown }>('/system/search-hot-keywords');
  const rows = payload && Array.isArray(payload.items) ? payload.items : [];
  return rows
    .filter((row): row is Record<string, unknown> => Boolean(row && typeof row === 'object'))
    .filter((row) => Number.isInteger(Number(row['id'])) && String(row['keyword'] || '').trim().length > 0)
    .map(parseAdminRecommendationItem);
}

export async function createAdminPortalRecommendation(
  input: AdminPortalRecommendationPayload,
): Promise<AdminPortalRecommendationItem> {
  if (VITE_API_MODE === 'mock') return (await import('../mock/portalRecommendations.ts')).save(input);
  const payload = await requestRemote<{ data?: unknown }>('/system/search-hot-keywords', {
    method: 'POST',
    body: {
      keyword: input.keyword,
      category: input.category,
      sortOrder: input.sortOrder,
      status: input.status,
    },
  });
  if (!payload || typeof payload.data !== 'object' || !payload.data) {
    throw new Error('创建推荐项响应格式无效');
  }
  return parseAdminRecommendationItem(payload.data as Record<string, unknown>);
}

export async function updateAdminPortalRecommendation(
  id: number,
  input: AdminPortalRecommendationPayload,
): Promise<AdminPortalRecommendationItem> {
  if (VITE_API_MODE === 'mock') return (await import('../mock/portalRecommendations.ts')).save(input, id);
  const payload = await requestRemote<{ data?: unknown }>(`/system/search-hot-keywords/${id}`, {
    method: 'PUT',
    body: {
      keyword: input.keyword,
      category: input.category,
      sortOrder: input.sortOrder,
      status: input.status,
    },
  });
  if (!payload || typeof payload.data !== 'object' || !payload.data) {
    throw new Error('更新推荐项响应格式无效');
  }
  return parseAdminRecommendationItem(payload.data as Record<string, unknown>);
}

export async function updateAdminPortalRecommendationStatus(
  id: number,
  status: 'enabled' | 'disabled',
): Promise<AdminPortalRecommendationItem> {
  if (VITE_API_MODE === 'mock') return (await import('../mock/portalRecommendations.ts')).setStatus(id, status);
  const payload = await requestRemote<{ data?: unknown }>(`/system/search-hot-keywords/${id}/status`, {
    method: 'PATCH',
    body: { status },
  });
  if (!payload || typeof payload.data !== 'object' || !payload.data) {
    throw new Error('更新推荐项状态响应格式无效');
  }
  return parseAdminRecommendationItem(payload.data as Record<string, unknown>);
}

export async function deleteAdminPortalRecommendation(id: number): Promise<void> {
  if (VITE_API_MODE === 'mock') return (await import('../mock/portalRecommendations.ts')).remove(id);
  await requestRemote<unknown>(`/system/search-hot-keywords/${id}`, {
    method: 'DELETE',
  });
}

export async function restoreAdminPortalRecommendationDefaults(
  scope: 'all' | RecommendationType = 'all',
): Promise<AdminPortalRecommendationItem[]> {
  if (VITE_API_MODE === 'mock') return (await import('../mock/portalRecommendations.ts')).restore(scope);
  const payload = await requestRemote<{ items?: unknown }>('/system/search-hot-keywords/restore-defaults', {
    method: 'POST',
    body: { scope },
  });
  const rows = payload && Array.isArray(payload.items) ? payload.items : [];
  return rows
    .filter((row): row is Record<string, unknown> => Boolean(row && typeof row === 'object'))
    .filter((row) => Number.isInteger(Number(row['id'])) && String(row['keyword'] || '').trim().length > 0)
    .map(parseAdminRecommendationItem);
}
