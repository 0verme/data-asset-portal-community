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

import { API_MODE, VITE_API_MODE } from "../config/apiMode.ts";
import { requestRemote } from './http.ts';
import { LONG_REQUEST_TIMEOUT } from '../config/request.ts';
import {
  OPERATION_LOGS, OPERATION_LOG_SUMMARY_KEYS, type OperationLogItem, type OperationLogSummary,
} from '../data/operationLogs.ts';

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

export interface OperationLogListResult<T extends OperationLogSummary = OperationLogItem> {
  items: T[];
  total: number;
  page?: number | undefined;
  pageSize?: number | undefined;
}

function normalizeList(payload: unknown): OperationLogListResult<OperationLogSummary> {
  if (Array.isArray(payload)) return { items: payload as OperationLogSummary[], total: payload.length };
  const record = payload as Record<string, unknown> | null | undefined;
  if (record && Array.isArray(record['items'])) {
    const items = record['items'] as OperationLogSummary[];
    const total = Number(record['total'] ?? items.length);
    const page = Number(record['page']);
    const pageSize = Number(record['pageSize']);
    return {
      items,
      total,
      ...(Number.isSafeInteger(page) && page > 0 ? { page } : {}),
      ...(Number.isSafeInteger(pageSize) && pageSize > 0 ? { pageSize } : {}),
    };
  }
  return { items: [], total: 0 };
}

function normalizeDetail(payload: unknown): OperationLogItem {
  if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
    const record = payload as Record<string, unknown>;
    return (record['data'] && typeof record['data'] === 'object' ? record['data'] : payload) as OperationLogItem;
  }
  throw new Error('Invalid operation log payload');
}

export interface OperationLogFilterParams {
  keyword?: string | undefined;
  summary?: boolean | undefined;
  module?: string | undefined;
  operationType?: string | undefined;
  result?: string | undefined;
  startTime?: string | undefined;
  endTime?: string | undefined;
  page?: number | string | undefined;
  pageSize?: number | string | undefined;
  [key: string]: unknown;
}

// Mock audit entries use both wall-clock SQL strings and ISO timestamps.
// Compare the displayed time without local timezone conversion or millisecond rounding.
function logTime(value: string): string {
  const time = /^(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2})(?::(\d{2})(?:\.(\d{1,6}))?)?)?(?:Z|[+-]\d{2}:\d{2})?$/.exec(value.trim());
  if (!time) return value;
  const [, date, minute = "00:00", second = "00", fraction = ""] = time;
  return date + " " + minute + ":" + second + "." + fraction.padEnd(6, "0");
}

function compareLogs(left: OperationLogItem, right: OperationLogItem): number {
  const a = logTime(left.createdAt);
  const b = logTime(right.createdAt);
  if (a !== b) return a > b ? -1 : 1;
  const leftId = BigInt(left.id);
  const rightId = BigInt(right.id);
  return leftId === rightId ? 0 : leftId > rightId ? -1 : 1;
}

function summaryOf(log: OperationLogItem): OperationLogSummary {
  return Object.fromEntries(OPERATION_LOG_SUMMARY_KEYS.map(key => [key, log[key]])) as OperationLogSummary;
}

function matchesFilter(log: OperationLogItem, filter: OperationLogFilterParams): boolean {
  const keyword = (filter.keyword || '').trim().toLowerCase();
  if (filter.module && log.moduleName !== filter.module) return false;
  if (filter.operationType && log.operationType !== filter.operationType) return false;
  if (filter.result && filter.result !== 'all' && log.resultStatus !== filter.result) return false;
  if (filter.startTime && logTime(log.createdAt) < logTime(filter.startTime)) return false;
  if (filter.endTime && logTime(log.createdAt) > logTime(filter.endTime)) return false;
  if (keyword) {
    const hit = [log.userName, log.moduleName, log.operationObject, log.operationDesc].some((value) =>
      String(value || '').toLowerCase().includes(keyword),
    );
    if (!hit) return false;
  }
  return true;
}

async function mockLogs() {
  if (VITE_API_MODE !== "mock") return OPERATION_LOGS;
  const { listAudit } = await import("../mock/portalRecommendations.ts");
  return listAudit(OPERATION_LOGS);
}

/**
 * 获取操作日志列表。
 */
export function getOperationLogList(
  filter?: OperationLogFilterParams & { summary?: false | undefined },
): Promise<OperationLogListResult>;
export function getOperationLogList(
  filter: OperationLogFilterParams,
): Promise<OperationLogListResult<OperationLogSummary>>;
export async function getOperationLogList(
  filter: OperationLogFilterParams = {},
): Promise<OperationLogListResult<OperationLogSummary>> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/operation-logs', {
      exactCatalogIds: 'withId',
      params: {
        keyword: filter.keyword,
        module: filter.module,
        operationType: filter.operationType,
        result: filter.result && filter.result !== 'all' ? filter.result : undefined,
        startTime: filter.startTime,
        endTime: filter.endTime,
        page: filter.page,
        pageSize: filter.pageSize,
        summary: filter.summary,
      },
    });
    return normalizeList(payload);
  }

  const all = (await mockLogs())
    .filter((log) => matchesFilter(log, filter))
    .sort(compareLogs);
  const total = all.length;
  const page = Number(filter.page) > 0 ? Number(filter.page) : 1;
  const pageSize = Number(filter.pageSize) > 0 ? Number(filter.pageSize) : total || 1;
  const start = (page - 1) * pageSize;
  const rows = all.slice(start, start + pageSize);
  const items = filter.summary ? rows.map(summaryOf) : clone(rows);
  return { items, total, page, pageSize };
}

/**
 * 获取单条操作日志详情。
 */
export async function getOperationLogDetail(id: number | string): Promise<OperationLogItem> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote(`/operation-logs/${encodeURIComponent(id)}`, { exactCatalogIds: 'withId' });
    return normalizeDetail(payload);
  }

  const log = (await mockLogs()).find((item) => String(item.id) === String(id));
  if (!log) throw new Error(`Operation log not found: ${id}`);
  return clone(log);
}

/**
 * 导出操作日志（预留）。
 */
export async function exportOperationLog(filter: OperationLogFilterParams = {}): Promise<unknown> {
  if (API_MODE === 'remote') {
    return requestRemote('/operation-logs/export', {
      params: {
        keyword: filter.keyword,
        module: filter.module,
        operationType: filter.operationType,
        result: filter.result && filter.result !== 'all' ? filter.result : undefined,
        startTime: filter.startTime,
        endTime: filter.endTime,
      },
      timeout: LONG_REQUEST_TIMEOUT,
    });
  }
  // Mock 模式下暂不实现真实导出
  return Promise.resolve({ success: true, message: 'Mock 模式：导出请求已收到。' });
}
