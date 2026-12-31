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
import { getMockTableOwners } from './assets.ts';
import { mockReferencePage, parseReferencePage, ReferencePageError, type ReferenceQuery } from './referenceOptions.ts';
import { REPORTS, type MockReportItem } from '../data/reports.ts';

let mockReports: MockReportItem[] = clone(REPORTS as MockReportItem[]);

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

export function normalizeCollection(payload: unknown): MockReportItem[] {
  return parseCollectionResponse<MockReportItem>(payload, '报表列表');
}

function normalizeDetail(payload: unknown): MockReportItem {
  if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
    const record = payload as Record<string, unknown>;
    const detail = record['data'] && typeof record['data'] === 'object' ? record['data'] : payload;
    return clone(detail) as MockReportItem;
  }
  throw new Error('Invalid report payload');
}

function readStore(): MockReportItem[] {
  return clone(mockReports);
}

function writeStore(items: MockReportItem[]): void {
  mockReports = clone(items);
}

function ready(item: MockReportItem): boolean {
  return (item.relatedTables?.length ?? 0) > 0 || (item.relatedIndicators?.length ?? 0) > 0;
}

export function getMockReportReadinessCounts(): { numerator: number; denominator: number } {
  const enabled = readStore().filter((item) => item.status === 'enabled');
  const numerator = enabled.filter(ready).length;
  return { numerator, denominator: enabled.length };
}

function reportAlreadyExistsError(code: string): Error {
  const error = new Error(`Report already exists: ${code}`);
  return Object.assign(error, {
    status: 409,
    payload: {
      error: {
        code: 'REPORT_ALREADY_EXISTS',
        message: 'Report already exists',
      },
    },
  });
}

export interface ReportQueryParams {
  readiness?: 'incomplete' | undefined;
  type?: string | undefined;
  domain?: string | undefined;
  status?: string | undefined;
  ownerDept?: string | undefined;
  keyword?: string | undefined;
  page?: number | undefined;
  pageSize?: number | undefined;
  sortKey?: string | undefined;
  sortDirection?: string | undefined;
  [key: string]: unknown;
}

function filterReports(items: readonly MockReportItem[], params: ReportQueryParams = {}): MockReportItem[] {
  const keyword = String(params.keyword || '').trim().toLowerCase();
  return items.filter((item) => {
    if (params.readiness === 'incomplete' && (item.status !== 'enabled' || ready(item))) return false;
    if (params.type && item.type !== params.type) return false;
    if (params.domain && item.domain !== params.domain) return false;
    if (params.status && item.status !== params.status) return false;
    if (params.ownerDept && item.ownerDept !== params.ownerDept) return false;
    if (!keyword) return true;
    return [
      item.code,
      item.name,
      item.alias,
      item.ownerName,
      item.ownerDept,
      item.domain,
      item.purpose,
    ].some((value) => String(value || '').toLowerCase().includes(keyword));
  });
}

export async function getReportList(params: ReportQueryParams = {}): Promise<MockReportItem[]> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/reports', { params, exactCatalogIds: true });
    return normalizeCollection(payload);
  }
  return filterReports(readStore(), params);
}

// Only the Mock option builder needs these local columns. Remote dictionaries
// already include all historical type, period and department values.
export function getMockReportOptionRows() {
  return mockReports.map(({ type, statPeriod, freq, ownerDept, statCaliber, dateCaliber, dataDelay, dataTimeliness }) =>
    ({ type, statPeriod, freq, ownerDept, statCaliber, dateCaliber, dataDelay, dataTimeliness }));
}

function reportValueLoader(kind: 'people' | 'statCalibers' | 'dataDelays') {
  return async (query: ReferenceQuery, signal: AbortSignal) => {
    if (API_MODE === 'remote') {
      const data = await requestRemote('/reports/references/values', {
        params: { ...query, kind }, signal, suppressTimeoutPayloadLogging: true,
      });
      return parseReferencePage(data, query, value => {
        if (typeof value !== 'string' || !value.trim()) throw new ReferencePageError();
        return value;
      });
    }
    const values = kind === 'people'
      ? [...getMockTableOwners(), ...mockReports.flatMap(item => [item.ownerName, item.maintainerName])]
      : mockReports.map(item => kind === 'statCalibers'
        ? item.statCaliber || item.dateCaliberOther || item.dateCaliber || item.timeCaliber
        : item.dataDelay || item.dataTimelinessCustom || item.dataTimeliness);
    const distinct = new Set(values.map(value => value?.trim() || '').filter(Boolean));
    return mockReferencePage([...distinct].sort((a, b) => a.localeCompare(b, 'zh-CN')), query);
  };
}

export const getReportPeoplePage = reportValueLoader('people');
export const getReportCaliberPage = reportValueLoader('statCalibers');
export const getReportDelayPage = reportValueLoader('dataDelays');

export type ReportSummary = Pick<MockReportItem,
  'code' | 'name' | 'purpose' | 'type' | 'ownerDept' | 'status' | 'relatedTablesStatus' | 'relatedIndicatorsStatus'
> & {
  relatedTableCount: number;
  relatedIndicatorCount: number;
  relatedTableUnknownCount: number;
  relatedIndicatorUnknownCount: number;
};

function reportSummary(item: MockReportItem): ReportSummary {
  // Older servers can still return full rows. A zero count is authoritative.
  const { code, name, purpose, type, ownerDept, status, relatedTablesStatus, relatedIndicatorsStatus } = item;
  const count = (value: number | undefined, fallback = 0) =>
    Number.isSafeInteger(value) && Number(value) >= 0 ? Number(value) : fallback;
  return {
    code, name, purpose, type, ownerDept, status, relatedTablesStatus, relatedIndicatorsStatus,
    relatedTableCount: count(item.relatedTableCount, item.relatedTables?.length),
    relatedIndicatorCount: count(item.relatedIndicatorCount, item.relatedIndicators?.length),
    relatedTableUnknownCount: count(item.relatedTableUnknownCount),
    relatedIndicatorUnknownCount: count(item.relatedIndicatorUnknownCount),
  };
}

export interface ReportPageResult<T = MockReportItem> {
  items: T[];
  total: number;
  page: number;
  pageSize: number;
  facets: { type: Record<string, number>; status: Record<string, number>; ownerDept: Record<string, number> };
  stats: { reportCount: number };
}

export function normalizeReportPage(payload: unknown): ReportPageResult {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new Error('报表列表接口返回格式无效');
  }
  const record = payload as Record<string, unknown>;
  const facets = record['facets'];
  const stats = record['stats'];
  const validCounts = (value: unknown): value is Record<string, number> =>
    Boolean(value && typeof value === 'object' && !Array.isArray(value) &&
      Object.values(value as Record<string, unknown>).every((count) => Number.isSafeInteger(count) && Number(count) >= 0));
  if (!Array.isArray(record['items']) || !Number.isSafeInteger(record['total']) || Number(record['total']) < 0 ||
      !Number.isSafeInteger(record['page']) || Number(record['page']) < 1 ||
      !Number.isSafeInteger(record['pageSize']) || Number(record['pageSize']) < 1 ||
      !facets || typeof facets !== 'object' || !validCounts((facets as Record<string, unknown>)['type']) ||
      !validCounts((facets as Record<string, unknown>)['status']) ||
      !validCounts((facets as Record<string, unknown>)['ownerDept']) ||
      !stats || typeof stats !== 'object' || !Number.isSafeInteger((stats as Record<string, unknown>)['reportCount']) ||
      Number((stats as Record<string, unknown>)['reportCount']) < 0) {
    throw new Error('报表列表接口返回格式无效');
  }
  const items = normalizeCollection({ items: record['items'] });
  return {
    items,
    total: Number(record['total']),
    page: Number(record['page']),
    pageSize: Number(record['pageSize']),
    facets: facets as ReportPageResult['facets'],
    stats: stats as ReportPageResult['stats'],
  };
}

/** Explicit server-page API. The legacy list remains unpaged for full consumers. */
export async function getReportPage(params: ReportQueryParams = {}): Promise<ReportPageResult> {
  return readReportPage(params, false);
}

export async function getReportSummaryPage(
  params: ReportQueryParams, signal?: AbortSignal,
): Promise<ReportPageResult<ReportSummary>> {
  const result = await readReportPage(params, true, signal);
  return { ...result, items: result.items.map(reportSummary) };
}

async function readReportPage(
  params: ReportQueryParams, summary: boolean, signal?: AbortSignal,
): Promise<ReportPageResult> {
  const page = Math.max(1, Number.isSafeInteger(params.page) ? Number(params.page) : 1);
  const pageSize = Math.max(1, Number.isSafeInteger(params.pageSize) ? Number(params.pageSize) : 20);
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/reports', {
      params: { ...params, page, pageSize, summary: summary || undefined }, exactCatalogIds: true, signal,
    });
    return normalizeReportPage(payload);
  }
  const all = readStore();
  const items = filterReports(all, params);
  const columns: Record<string, keyof MockReportItem> = {
    code: 'code', name: 'name', type: 'type', status: 'status', ownerDept: 'ownerDept', updatedAt: 'updatedAt',
  };
  const key = columns[String(params.sortKey || '')] || 'code';
  const direction = params.sortDirection === 'desc' ? -1 : 1;
  items.sort((left, right) => String(left[key] || '').localeCompare(String(right[key] || '')) * direction || left.code.localeCompare(right.code));
  const facets: ReportPageResult['facets'] = {
    type: Object.create(null), status: Object.create(null), ownerDept: Object.create(null),
  };
  for (const item of all) {
    for (const [field, value] of [['type', item.type], ['status', item.status], ['ownerDept', item.ownerDept]] as const) {
      if (value) facets[field][value] = (facets[field][value] || 0) + 1;
    }
  }
  return {
    items: items.slice((page - 1) * pageSize, page * pageSize),
    total: items.length,
    page,
    pageSize,
    facets,
    stats: { reportCount: all.length },
  };
}

export async function getReportDetail(reportCode: string, signal?: AbortSignal): Promise<MockReportItem> {
  if (API_MODE === 'remote') {
    const suffix = reportCode === 'options' ? '/detail' : '';
    const payload = await requestRemote(`/reports/${encodeURIComponent(reportCode)}${suffix}`, { exactCatalogIds: true, signal });
    const item = normalizeDetail(payload);
    const references = (value: unknown, count = 0, unknown = 0) => Array.isArray(value) &&
      count + unknown <= value.length &&
      value.every(row => row && typeof row === 'object' && !Array.isArray(row));
    if ((item.code !== reportCode && item.code !== reportCode.trim().toUpperCase()) || typeof item.name !== 'string' ||
        !references(item.relatedTables, item.relatedTableCount, item.relatedTableUnknownCount) ||
        !references(item.relatedIndicators, item.relatedIndicatorCount, item.relatedIndicatorUnknownCount) ||
        item.relatedIndicators.some(ref => ref.sources !== undefined && !references(ref.sources, ref.sourceCount, ref.sourceUnknownCount))) {
      throw new Error('Invalid report payload');
    }
    return item;
  }
  const item = readStore().find((report) => report.code === reportCode);
  if (!item) throw new Error(`Report not found: ${reportCode}`);
  return clone(item);
}

export async function createReport(payload: MockReportItem): Promise<MockReportItem> {
  if (API_MODE === 'remote') {
    const response = await requestRemote('/reports', { method: 'POST', body: payload, exactCatalogIds: true });
    return normalizeDetail(response);
  }
  const items = readStore();
  if (items.some((item) => item.code === payload.code)) {
    throw reportAlreadyExistsError(payload.code);
  }
  const nextItem: MockReportItem = {
    ...clone(payload),
    updatedBy: 'system',
    updatedAt: new Date().toISOString().slice(0, 19).replace('T', ' '),
  };
  writeStore([nextItem, ...items]);
  return clone(nextItem);
}

export async function updateReport(reportCode: string, payload: MockReportItem): Promise<MockReportItem> {
  if (API_MODE === 'remote') {
    const response = await requestRemote(`/reports/${encodeURIComponent(reportCode)}`, {
      method: 'PUT',
      params: { exactCode: true },
      exactCatalogIds: true,
      body: payload,
    });
    return normalizeDetail(response);
  }
  const items = readStore();
  const current = items.find((item) => item.code === reportCode);
  if (!current) throw new Error(`Report not found: ${reportCode}`);
  if (payload.code !== reportCode && items.some((item) => item.code === payload.code)) {
    throw reportAlreadyExistsError(payload.code);
  }
  const nextItem: MockReportItem = {
    ...clone(payload),
    updatedBy: 'system',
    updatedAt: new Date().toISOString().slice(0, 19).replace('T', ' '),
  };
  writeStore([nextItem, ...items.filter((item) => item.code !== reportCode && item.code !== payload.code)]);
  return clone(nextItem);
}

export async function deleteReport(reportCode: string): Promise<void> {
  if (API_MODE === 'remote') {
    await requestRemote(`/reports/${encodeURIComponent(reportCode)}`, { method: 'DELETE', params: { exactCode: true } });
    return;
  }
  writeStore(readStore().filter((item) => item.code !== reportCode));
}

export interface RemoteReportOptions {
  reportTypes: string[];
  periods: string[];
  statCalibers: string[];
  dataDelays: string[];
  departments: string[];
}

export async function getReportOptions(): Promise<RemoteReportOptions> {
  const response = await requestRemote<{ options: RemoteReportOptions }>('/reports/options');
  if (!response || !response.options) throw new Error('报表字典响应无效');
  const options = response.options;
  for (const key of ['reportTypes', 'periods', 'statCalibers', 'dataDelays', 'departments'] as const) {
    if (!Array.isArray(options[key]) || !options[key].every((value) => typeof value === 'string')) {
      throw new Error('报表字典响应无效');
    }
  }
  return options;
}

