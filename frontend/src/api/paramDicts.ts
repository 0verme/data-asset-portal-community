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
import commonCodes from "../data/commonCodes.ts";
import { requestRemote } from './http.ts';
import { parseCollectionResponse } from './collectionResponse.ts';
import {
  normalizeSystemManagementPage,
  sliceSystemManagementPage,
  systemManagementPageUrl,
  type SystemManagementPage,
  type SystemManagementPageQuery,
} from './systemManagementPagination.ts';
import {
  PARAM_DICT_CATEGORIES,
  PARAM_DICT_ITEMS,
  type ParamDictCategory,
  type ParamDictItem,
} from '../data/paramDicts.ts';

let mockCategories: ParamDictCategory[] = clone(PARAM_DICT_CATEGORIES as ParamDictCategory[]);
let mockItems: ParamDictItem[] = clone(PARAM_DICT_ITEMS as ParamDictItem[]);

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function readCategories(): ParamDictCategory[] {
  return clone(mockCategories);
}

function writeCategories(categories: ParamDictCategory[]): void {
  mockCategories = clone(categories);
  syncMockOptions();
}

function readItems(): ParamDictItem[] {
  return clone(mockItems);
}

function writeItems(items: ParamDictItem[]): void {
  mockItems = clone(items);
  syncMockOptions();
}

function syncMockOptions(): void {
  commonCodes.categories = mockCategories.filter((category) => category.configured).map((category) => ({
    code: category.code,
    name: category.name,
    desc: category.desc,
    active: category.status === "enabled",
    items: mockItems.filter((item) => item.categoryCode === category.code).map((item, index) => ({
      code: item.code, name: item.name, value: item.value, desc: item.desc,
      order: (index + 1) * 10, active: item.status === "enabled",
    })),
  }));
}

function writableCategory(code: string): ParamDictCategory {
  const category = mockCategories.find((row) => row.code === code);
  if (!category) throw new Error("该分类不属于可维护的门户参数");
  if (category.readOnlyReason) throw new Error(category.readOnlyReason);
  return category;
}

function validateMockParam(payload: ParamDictPayload): ParamDictCategory {
  const category = writableCategory(payload.categoryCode);
  if (category.code === "SYSTEM_STATUS" && !["enabled", "disabled"].includes(payload.value ?? "")) {
    throw new Error("SYSTEM_STATUS 仅接受 enabled 或 disabled");
  }
  return category;
}

export function normalizeCollection<T>(payload: unknown): T[] {
  return parseCollectionResponse<T>(payload, '参数字典列表');
}

function normalizeDetail<T>(payload: unknown): T {
  if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
    const record = payload as Record<string, unknown>;
    return (record['data'] && typeof record['data'] === 'object' ? record['data'] : payload) as T;
  }
  throw new Error('Invalid parameter dictionary payload');
}

function nowText(): string {
  return new Date().toISOString().slice(0, 19).replace('T', ' ');
}

function nextDictId(items: readonly ParamDictItem[]): string {
  const maxId = items.reduce((maxValue, item) => {
    const value = Number(item.id.match(/^DICT(\d+)$/)?.[1]) || 0;
    return Math.max(maxValue, value);
  }, 0);
  return `DICT${String(maxId + 1).padStart(3, '0')}`;
}

export interface ParamDictCategoryWithCount extends ParamDictCategory {
  count: number;
}

export interface ParamDictItemWithCategoryName extends ParamDictItem {
  categoryName?: string | undefined;
}

export interface ParamDictPayload {
  categoryCode: string;
  code: string;
  name: string;
  value?: string | undefined;
  desc?: string | undefined;
  status?: string | undefined;
  id?: string | undefined;
  updatedAt?: string | undefined;
  [key: string]: unknown;
}

export async function getParamDictCategories(): Promise<ParamDictCategoryWithCount[]> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/system/param-dicts/categories', { params: { portalOnly: 'true' } });
    return normalizeCollection<ParamDictCategoryWithCount>(payload);
  }

  const categories = readCategories();
  const items = readItems();
  return categories.map((category) => ({
    ...category,
    count: items.filter((item) => item.categoryCode === category.code).length,
  }));
}

export async function getParamDicts(categoryCode?: string): Promise<ParamDictItemWithCategoryName[]> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/system/param-dicts', {
      params: { categoryCode: categoryCode || '', portalOnly: 'true' },
    });
    return normalizeCollection<ParamDictItemWithCategoryName>(payload);
  }

  const categories = readCategories();
  const categoryMap = new Map<string, ParamDictCategory>(categories.map((item) => [item.code, item]));
  return readItems()
    .filter((item) => (!categoryCode ? true : item.categoryCode === categoryCode))
    .map((item) => ({
      ...item,
      categoryName: categoryMap.get(item.categoryCode)?.name || item.categoryCode,
    }));
}

export async function getParamDictPage(
  categoryCode: string,
  query: SystemManagementPageQuery,
): Promise<SystemManagementPage<ParamDictItemWithCategoryName>> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote(
      systemManagementPageUrl('/system/param-dicts/page', query, { categoryCode, portalOnly: 'true' }),
    );
    return normalizeSystemManagementPage<ParamDictItemWithCategoryName>(payload, '参数字典列表');
  }
  const normalizedQuery = String(query.keyword || '').trim().toLowerCase();
  const filtered = (await getParamDicts(categoryCode)).filter((item) =>
    !normalizedQuery || [item.categoryCode, item.categoryName, item.code, item.name, item.value, item.desc]
      .some((value) => String(value || '').toLowerCase().includes(normalizedQuery)),
  );
  return sliceSystemManagementPage(filtered, query.page, query.pageSize);
}

export async function createParamDict(payload: ParamDictPayload): Promise<ParamDictItem> {
  if (API_MODE === 'remote') {
    const response = await requestRemote('/system/param-dicts', { method: 'POST', body: payload });
    return normalizeDetail<ParamDictItem>(response);
  }

  const category = validateMockParam(payload);
  const items = readItems();
  if (items.some((item) => item.categoryCode === payload.categoryCode && item.code === payload.code)) {
    throw new Error(`Parameter already exists: ${payload.categoryCode}/${payload.code}`);
  }
  const nextItem: ParamDictItem = {
    id: nextDictId(items),
    categoryCode: payload.categoryCode,
    code: payload.code,
    name: payload.name,
    value: payload.value ?? payload.name,
    desc: payload.desc ?? '',
    status: payload.status ?? 'enabled',
    updatedAt: nowText(),
  };
  if (!category.configured) {
    writeCategories(readCategories().map((row) => row.code === category.code
      ? { ...row, configured: true, status: "enabled" }
      : row));
  }
  writeItems([...items, nextItem]);
  return clone(nextItem);
}

export async function updateParamDict(dictId: string, payload: ParamDictPayload): Promise<ParamDictItem> {
  if (API_MODE === 'remote') {
    const response = await requestRemote(`/system/param-dicts/${encodeURIComponent(dictId)}`, {
      method: 'PUT',
      body: payload,
    });
    return normalizeDetail<ParamDictItem>(response);
  }

  const items = readItems();
  const current = items.find((item) => item.id === dictId);
  if (!current) throw new Error(`Parameter not found: ${dictId}`);
  writableCategory(current.categoryCode);
  if (!validateMockParam(payload).configured) throw new Error("请先初始化目标分类");
  if (
    items.some(
      (item) => item.id !== dictId && item.categoryCode === payload.categoryCode && item.code === payload.code,
    )
  ) {
    throw new Error(`Parameter already exists: ${payload.categoryCode}/${payload.code}`);
  }
  const nextItem: ParamDictItem = {
    ...current,
    ...clone(payload),
    id: current.id,
    value: payload.value ?? current.value,
    desc: payload.desc ?? current.desc,
    status: payload.status ?? current.status,
    updatedAt: nowText(),
  };
  writeItems(items.map((item) => (item.id === dictId ? nextItem : item)));
  return clone(nextItem);
}

export async function updateParamDictStatus(dictId: string, status: string): Promise<ParamDictItem> {
  if (API_MODE === 'remote') {
    const response = await requestRemote(`/system/param-dicts/${encodeURIComponent(dictId)}/status`, {
      method: 'PATCH',
      body: { status },
    });
    return normalizeDetail<ParamDictItem>(response);
  }

  const items = readItems();
  const current = items.find((item) => item.id === dictId);
  if (!current) throw new Error(`Parameter not found: ${dictId}`);
  writableCategory(current.categoryCode);
  const nextItem: ParamDictItem = {
    ...current,
    status,
    updatedAt: nowText(),
  };
  writeItems(items.map((item) => (item.id === dictId ? nextItem : item)));
  return clone(nextItem);
}

export async function deleteParamDict(dictId: string): Promise<void> {
  if (API_MODE === 'remote') {
    await requestRemote(`/system/param-dicts/${encodeURIComponent(dictId)}`, { method: 'DELETE' });
    return;
  }
  const current = mockItems.find((item) => item.id === dictId);
  if (!current) throw new Error(`Parameter not found: ${dictId}`);
  writableCategory(current.categoryCode);
  writeItems(readItems().filter((item) => item.id !== dictId));
}

export async function updateParamDictCategoryStatus(
  categoryCode: string,
  status: string,
): Promise<ParamDictCategory> {
  if (API_MODE === 'remote') {
    const response = await requestRemote(`/system/param-dicts/categories/${encodeURIComponent(categoryCode)}/status`, {
      method: 'PATCH',
      body: { status },
    });
    return normalizeDetail<ParamDictCategory>(response);
  }

  const categories = readCategories();
  const current = writableCategory(categoryCode);
  if (!current.configured) throw new Error("请先初始化分类");
  const nextCategory: ParamDictCategory = { ...current, status };
  writeCategories(categories.map((item) => (item.code === categoryCode ? nextCategory : item)));
  return clone(nextCategory);
}
