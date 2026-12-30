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

import defaultMessages from "../i18n/locales/zh-CN/fieldMapping.json" with { type: "json" };
import { API_MODE } from "../config/apiMode.ts";
import { requestRemote } from './http.ts';
import { positiveCatalogId, type CatalogId } from '../utils/catalogId.ts';
import { LONG_REQUEST_TIMEOUT } from '../config/request.ts';
import { FIELD_MAPPING_ROWS, type FieldMappingRow } from '../data/fieldMappings.ts';
import {
  hasConfiguredFieldMappingValue,
  isCompleteFieldMappingTableConfig,
} from './fieldMappingModel.ts';

export const FIELD_MAPPING_PAGE_SIZE_OPTIONS: readonly number[] = [50, 100, 150] as const;
export const FIELD_MAPPING_DEFAULT_PAGE_SIZE = FIELD_MAPPING_PAGE_SIZE_OPTIONS[0] ?? 50;

export class FieldMappingResponseError extends Error {
  readonly code: keyof typeof defaultMessages.responseErrors;

  constructor(code: keyof typeof defaultMessages.responseErrors) {
    super(defaultMessages.responseErrors[code]);
    this.code = code;
  }
}

function clone<T>(value: T): T {
  try {
    return structuredClone(value);
  } catch {
    try {
      return JSON.parse(JSON.stringify(value)) as T;
    } catch {
      return value;
    }
  }
}

export function normalizeCollection(payload: unknown, fallbackKey?: string): unknown[] {
  if (Array.isArray(payload)) return payload;
  const record = payload as Record<string, unknown> | null | undefined;
  if (record && Array.isArray(record['items'])) return record['items'];
  if (record && fallbackKey && Array.isArray(record[fallbackKey])) return record[fallbackKey] as unknown[];
  throw new FieldMappingResponseError("list");
}

function normalizeDetail(payload: unknown): Record<string, unknown> {
  if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
    const record = payload as Record<string, unknown>;
    return record['data'] && typeof record['data'] === 'object' && !Array.isArray(record['data'])
      ? (record['data'] as Record<string, unknown>)
      : record;
  }
  throw new FieldMappingResponseError("detail");
}

export interface PagedFieldMappingResult<T> {
  items: T[];
  total: number;
  page: number;
  pageSize: number;
}

function normalizePaged<T>(payload: unknown): PagedFieldMappingResult<T> {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new FieldMappingResponseError("page");
  }
  const record = payload as Record<string, unknown>;
  return {
    items: normalizeCollection(payload, 'fields') as T[],
    total: Number(record['total'] || 0),
    page: Number(record['page'] || 1),
    pageSize: Number(record['pageSize'] || 0),
  };
}

function includesValue(value: unknown, query: string): boolean {
  return String(value || '').toLowerCase().includes(query);
}

function compareNullableText(left: unknown, right: unknown): number {
  const leftText = String(left || '').trim();
  const rightText = String(right || '').trim();
  const leftEmpty = leftText === '';
  const rightEmpty = rightText === '';

  if (leftEmpty !== rightEmpty) return leftEmpty ? 1 : -1;
  return leftText.localeCompare(rightText, 'zh-CN');
}

function compareNullableNumber(left: unknown, right: unknown): number {
  const leftMissing = left === null || left === undefined || left === '';
  const rightMissing = right === null || right === undefined || right === '';

  if (leftMissing !== rightMissing) return leftMissing ? 1 : -1;
  return Number(left) - Number(right);
}

type Resolver<T> = (left: T, right: T) => number;

function compareByOrder<T>(left: T, right: T, resolvers: readonly Resolver<T>[]): number {
  for (const resolver of resolvers) {
    const result = resolver(left, right);
    if (result !== 0) return result;
  }
  return 0;
}

export interface EnrichedFieldMappingRow {
  fieldPk?: CatalogId | null;
  tablePk?: string | number | null | undefined;
  sourceSystemId?: string | number | undefined;
  upstreamSystemId?: string | number | undefined;
  systemCode?: string | undefined;
  srcSystem?: string | undefined;
  srcTable?: string | undefined;
  srcTableCn?: string | undefined;
  loadMode?: string | undefined;
  srcField?: string | undefined;
  srcType?: string | undefined;
  srcComment?: string | undefined;
  targetLayer?: string | undefined;
  targetTable?: string | undefined;
  targetField?: string | undefined;
  mappingRule?: string | undefined;
  updatedAt?: string | undefined;
  fieldOrder?: number | null | undefined;
  columnId?: number | null | undefined;
  ordinalPosition?: number | null | undefined;
  sortOrder?: number | null | undefined;
  __mockIndex?: number | undefined;
  [key: string]: unknown;
}

function compareFieldRowsDefault(left: EnrichedFieldMappingRow, right: EnrichedFieldMappingRow): number {
  return compareByOrder(left, right, [
    (a, b) => compareNullableText(a.srcSystem, b.srcSystem),
    (a, b) => compareNullableText(a.srcTable, b.srcTable),
    (a, b) => compareNullableNumber(a.fieldOrder, b.fieldOrder),
    (a, b) => compareNullableText(a.srcField, b.srcField),
    (a, b) => compareNullableText(a.targetTable, b.targetTable),
    (a, b) => compareNullableText(a.targetField, b.targetField),
    (a, b) => compareNullableNumber(a.__mockIndex, b.__mockIndex),
  ]);
}

export interface FieldMappingTableSummary {
  __mockIndex: number;
  tablePk?: string | number | null | undefined;
  sourceSystemId: string | number;
  upstreamSystemId: string | number;
  systemCode: string;
  srcSystem: string;
  srcTable: string;
  srcTableCn: string;
  targetLayer: string;
  targetTable: string;
  loadMode: string;
  fieldCount: number;
  mappedCount: number;
  emptyCommentCount: number;
  emptyCommentRate: number;
  updatedAt: string;
}

function compareTableRowsDefault(
  left: { srcSystem?: unknown; srcTable?: unknown; targetTable?: unknown; __mockIndex?: unknown },
  right: { srcSystem?: unknown; srcTable?: unknown; targetTable?: unknown; __mockIndex?: unknown },
): number {
  return compareByOrder(left, right, [
    (a, b) => compareNullableText(a.srcSystem, b.srcSystem),
    (a, b) => compareNullableText(a.srcTable, b.srcTable),
    (a, b) => compareNullableText(a.targetTable, b.targetTable),
    (a, b) => compareNullableNumber(a.__mockIndex, b.__mockIndex),
  ]);
}

function compareFieldRowsBySort(
  left: EnrichedFieldMappingRow,
  right: EnrichedFieldMappingRow,
  sortKey: string,
  sortDirection: string,
): number {
  const direction = sortDirection === 'desc' ? -1 : 1;
  const primary = compareNullableText(left[sortKey], right[sortKey]) * direction;
  if (primary !== 0) return primary;
  return compareFieldRowsDefault(left, right);
}

function enrichRow(row: Partial<FieldMappingRow> & Record<string, unknown>): EnrichedFieldMappingRow {
  const rawSourceSystemId = row['sourceSystemId'] ?? row['upstreamSystemId'];
  const sourceSystemId = rawSourceSystemId !== undefined && rawSourceSystemId !== null ? rawSourceSystemId : '';
  const rawOrder = row['fieldOrder'] ?? row['columnId'] ?? row['ordinalPosition'] ?? row['sortOrder'];
  const fieldOrder = typeof rawOrder === 'number' ? rawOrder : null;
  return {
    ...row,
    fieldOrder,
    sourceSystemId: sourceSystemId as string | number,
    upstreamSystemId: (row['upstreamSystemId'] ?? sourceSystemId) as string | number,
  };
}

export interface FieldMappingQueryParams {
  sourceSystemPk?: string | undefined;
  keyword?: string | undefined;
  sourceSystemId?: string | number | undefined;
  upstreamSystemId?: string | number | undefined;
  tablePk?: string | number | undefined;
  srcSystem?: string | undefined;
  srcTable?: string | undefined;
  srcField?: string | undefined;
  emptyComment?: string | undefined;
  targetTable?: string | undefined;
  targetField?: string | undefined;
  sortKey?: string | undefined;
  sortDirection?: string | undefined;
  page?: number | string | undefined;
  pageSize?: number | string | undefined;
  limit?: number | string | undefined;
  [key: string]: unknown;
}

export function filterFieldMappingRows(
  rows: readonly EnrichedFieldMappingRow[],
  params: FieldMappingQueryParams = {},
): EnrichedFieldMappingRow[] {
  const keyword = String(params.keyword || '').trim().toLowerCase();
  const sourceSystemId = mockMappingSourceKey(params);
  const tablePk = String(params.tablePk ?? '').trim();
  const srcSystem = String(params.srcSystem || '').trim();
  const srcTable = String(params.srcTable || '').trim().toLowerCase();
  const srcField = String(params.srcField || '').trim().toLowerCase();
  const emptyComment = String(params.emptyComment || '').trim();
  const targetTable = String(params.targetTable || '').trim().toLowerCase();
  const targetField = String(params.targetField || '').trim().toLowerCase();

  return rows.filter((row) => {
    if (sourceSystemId !== undefined && String(row.sourceSystemId ?? row.upstreamSystemId) !== sourceSystemId) return false;
    if (tablePk && String(row.tablePk ?? '') !== tablePk) return false;
    if (srcSystem && row.srcSystem !== srcSystem) return false;
    if (srcTable && !includesValue(row.srcTable, srcTable)) return false;
    if (srcField && !includesValue(row.srcField, srcField)) return false;
    if (targetTable && !includesValue(row.targetTable, targetTable)) return false;
    if (targetField && !includesValue(row.targetField, targetField)) return false;
    if (emptyComment === 'yes' && String(row.srcComment || '').trim()) return false;
    if (emptyComment === 'no' && !String(row.srcComment || '').trim()) return false;
    if (!keyword) return true;
    return [
      row.srcSystem,
      row.srcTable,
      row.srcTableCn,
      row.srcField,
      row.srcType,
      row.srcComment,
      row.targetTable,
      row.targetField,
      row.mappingRule,
    ].some((value) => includesValue(value, keyword));
  });
}

export function fieldMappingTableIdentityKey(
  row: Pick<EnrichedFieldMappingRow, "sourceSystemId" | "upstreamSystemId" | "srcTable" | "targetLayer" | "targetTable" | "loadMode">,
): string {
  const rawSourceSystemId = row.sourceSystemId ?? row.upstreamSystemId;
  const normalize = (value: unknown) => String(value ?? "").trim().toLowerCase();
  return JSON.stringify([
    String(rawSourceSystemId ?? ""),
    normalize(row.srcTable),
    normalize(row.targetLayer) || "dwf",
    normalize(row.targetTable),
    normalize(row.loadMode),
  ]);
}

export function summarizeTables(rows: readonly EnrichedFieldMappingRow[]): FieldMappingTableSummary[] {
  const groups = new Map<string, Omit<FieldMappingTableSummary, 'emptyCommentRate'>>();

  rows.forEach((row) => {
    const rawSourceSystemId = row.sourceSystemId ?? row.upstreamSystemId;
    const sourceSystemId = rawSourceSystemId !== undefined && rawSourceSystemId !== null ? rawSourceSystemId : '';
    const key = row.tablePk !== undefined && row.tablePk !== null
      ? `pk:${row.tablePk}`
      : fieldMappingTableIdentityKey(row);
    const current = groups.get(key) || {
      __mockIndex: row.__mockIndex ?? 0,
      tablePk: row.tablePk,
      sourceSystemId,
      upstreamSystemId: row.upstreamSystemId ?? sourceSystemId,
      systemCode: String(row.systemCode || ''),
      srcSystem: String(row.srcSystem || ''),
      srcTable: String(row.srcTable || ''),
      srcTableCn: String(row.srcTableCn || ''),
      targetLayer: String(row.targetLayer || ''),
      targetTable: String(row.targetTable || ''),
      loadMode: String(row.loadMode || ''),
      fieldCount: 0,
      mappedCount: 0,
      emptyCommentCount: 0,
      updatedAt: String(row.updatedAt || ''),
    };
    current.fieldCount += 1;
    if (hasConfiguredFieldMappingValue(row.targetField)) current.mappedCount += 1;
    if (!String(row.srcComment || '').trim()) current.emptyCommentCount += 1;
    if (String(row.updatedAt || '') > current.updatedAt) current.updatedAt = String(row.updatedAt || '');
    groups.set(key, current);
  });

  return [...groups.values()]
    .map((item) => ({
      ...item,
      emptyCommentRate: item.fieldCount ? Math.round((item.emptyCommentCount / item.fieldCount) * 100) : 0,
    }))
    .sort(compareTableRowsDefault);
}

export interface FieldMappingStats {
  sourceSystemCount: number;
  sourceTableCount: number;
  fieldCount: number;
  mappedFieldCount: number;
  unmappedFieldCount: number;
  configuredTableCount: number;
  incompleteTableCount: number;
  emptyCommentCount: number;
  coverage: number | null;
  tableConfigCoverage: number | null;
}

function readStatsCount(detail: Record<string, unknown>, key: keyof FieldMappingStats): number {
  const value = detail[key];
  if (typeof value !== 'number' || !Number.isInteger(value) || value < 0) {
    throw new FieldMappingResponseError(key);
  }
  return value;
}

function readStatsCoverage(
  detail: Record<string, unknown>,
  key: keyof FieldMappingStats,
  numerator: number,
  denominator: number,
): number | null {
  const value = detail[key];
  if (denominator === 0 && value === null) return null;
  const percentage = denominator > 0 ? (numerator / denominator) * 100 : null;
  let expected: number | null = null;
  if (percentage !== null) {
    const lower = Math.floor(percentage);
    expected = percentage - lower === 0.5
      ? lower % 2 === 0 ? lower : lower + 1
      : Math.round(percentage);
  }
  if (value === expected) {
    return expected;
  }
  throw new FieldMappingResponseError(key);
}

export function normalizeFieldMappingStats(payload: unknown): FieldMappingStats {
  const detail = normalizeDetail(payload);
  const sourceSystemCount = readStatsCount(detail, 'sourceSystemCount');
  const sourceTableCount = readStatsCount(detail, 'sourceTableCount');
  const fieldCount = readStatsCount(detail, 'fieldCount');
  const mappedFieldCount = readStatsCount(detail, 'mappedFieldCount');
  const unmappedFieldCount = readStatsCount(detail, 'unmappedFieldCount');
  const configuredTableCount = readStatsCount(detail, 'configuredTableCount');
  const incompleteTableCount = readStatsCount(detail, 'incompleteTableCount');
  const emptyCommentCount = readStatsCount(detail, 'emptyCommentCount');
  if (mappedFieldCount + unmappedFieldCount !== fieldCount) {
    throw new FieldMappingResponseError("mappedCounts");
  }
  if (configuredTableCount + incompleteTableCount !== sourceTableCount) {
    throw new FieldMappingResponseError("configCounts");
  }
  return {
    sourceSystemCount,
    sourceTableCount,
    fieldCount,
    mappedFieldCount,
    unmappedFieldCount,
    configuredTableCount,
    incompleteTableCount,
    emptyCommentCount,
    coverage: readStatsCoverage(detail, 'coverage', mappedFieldCount, fieldCount),
    tableConfigCoverage: readStatsCoverage(
      detail,
      'tableConfigCoverage',
      configuredTableCount,
      sourceTableCount,
    ),
  };
}

function buildStats(rows: readonly EnrichedFieldMappingRow[]): FieldMappingStats {
  const tables = summarizeTables(rows);
  const mappedFields = rows.filter((row) => hasConfiguredFieldMappingValue(row.targetField)).length;
  const configuredTables = tables.filter(isCompleteFieldMappingTableConfig).length;
  return {
    sourceSystemCount: new Set(
      rows
        .map((row) => row.sourceSystemId ?? row.upstreamSystemId)
        .filter((value) => value !== undefined && value !== null && value !== ''),
    ).size,
    sourceTableCount: tables.length,
    fieldCount: rows.length,
    mappedFieldCount: mappedFields,
    unmappedFieldCount: rows.length - mappedFields,
    configuredTableCount: configuredTables,
    incompleteTableCount: tables.length - configuredTables,
    emptyCommentCount: rows.filter((row) => !String(row.srcComment || '').trim()).length,
    coverage: rows.length ? Math.round((mappedFields / rows.length) * 100) : null,
    tableConfigCoverage: tables.length ? Math.round((configuredTables / tables.length) * 100) : null,
  };
}

function getMockRows(params: FieldMappingQueryParams = {}): EnrichedFieldMappingRow[] {
  const sortKey = String(params.sortKey || '').trim();
  const sortDirection = String(params.sortDirection || '').trim().toLowerCase() === 'desc' ? 'desc' : 'asc';
  const rows = filterFieldMappingRows(
    clone(FIELD_MAPPING_ROWS).map((row, index) => enrichRow({ ...row, __mockIndex: index })),
    params,
  );

  rows.sort((left, right) => {
    if (sortKey) return compareFieldRowsBySort(left, right, sortKey, sortDirection);
    return compareFieldRowsDefault(left, right);
  });
  return rows;
}

export function getFieldMappingMockExportRows(
  view: 'field',
  params?: FieldMappingQueryParams,
): EnrichedFieldMappingRow[];
export function getFieldMappingMockExportRows(
  view: 'table',
  params?: FieldMappingQueryParams,
): FieldMappingTableSummary[];
export function getFieldMappingMockExportRows(
  view: 'field' | 'table',
  params?: FieldMappingQueryParams,
): Array<EnrichedFieldMappingRow | FieldMappingTableSummary>;
export function getFieldMappingMockExportRows(
  view: 'field' | 'table',
  params: FieldMappingQueryParams = {},
): Array<EnrichedFieldMappingRow | FieldMappingTableSummary> {
  if (API_MODE === 'remote') return [];
  const rows = getMockRows(params);
  return view === 'field' ? rows : summarizeTables(rows);
}

export interface FieldMappingSourceSystemOption {
  id: string | number;
  sourceSystemId: string | number;
  name: string;
  systemCode: string | null;
}

function isSourceId(value: unknown): value is string | number {
  if (value === 0 || value === '0') return true;
  if (typeof value === 'number') return Number.isSafeInteger(value);
  if (typeof value === 'string' && /^-[1-9]\d{0,18}$/.test(value)) {
    return value.length < 20 || value.slice(1) <= '9223372036854775808';
  }
  const id = positiveCatalogId(value);
  return id !== null && String(id) === String(value);
}

export function decimalMappingSource(source: string, explicitPk = false): string | null {
  // Legacy technical identifiers are resolved on the server. Decimal keys can
  // be zero-padded in the URL and must never be compared as floating point.
  const negative = explicitPk && source.startsWith('-');
  const raw = negative ? source.slice(1) : source;
  if (!/^\p{Decimal_Number}+$/u.test(raw)) return null;
  const decimal = raw.replace(/[^\d]/gu, digit => {
    // Decimal digits come in contiguous sets of ten, sometimes adjacent.
    const code = digit.codePointAt(0)!;
    let start = code;
    while (/\p{Decimal_Number}/u.test(String.fromCodePoint(start - 1))) start--;
    return String((code - start) % 10);
  });
  const key = decimal.replace(/^0+(?=\d)/, '');
  return negative && key !== '0' ? '-' + key : key;
}

export function matchesMappingSource(source: string, id: unknown, explicitPk = false): boolean {
  const key = decimalMappingSource(source, explicitPk);
  return key === null ? !explicitPk : key === String(id);
}

function mockMappingSourceKey(params: FieldMappingQueryParams): string | null | undefined {
  const explicit = params.sourceSystemPk?.trim();
  if (explicit) return decimalMappingSource(explicit, true);
  const source = String(params.sourceSystemId ?? '').trim() || String(params.upstreamSystemId ?? '').trim();
  // Demo sources have only numeric PKs. An unresolved alias must match no rows.
  return source ? decimalMappingSource(source) : undefined;
}

function validSourceOption(item: unknown): item is FieldMappingSourceSystemOption {
  if (!item || typeof item !== 'object') return false;
  const option = item as Partial<FieldMappingSourceSystemOption>;
  return isSourceId(option.id) && isSourceId(option.sourceSystemId)
    && String(option.id) === String(option.sourceSystemId) && typeof option.name === 'string'
    && (option.systemCode === null || typeof option.systemCode === 'string');
}

export async function getFieldMappingSourceSystems(
  params: { page: number; pageSize: number; keyword?: string; sourceSystemId?: string; sourceSystemPk?: string },
  signal?: AbortSignal,
): Promise<PagedFieldMappingResult<FieldMappingSourceSystemOption>> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/field-mappings/source-systems', {
      params: { ...params, view: 'options' }, signal, exactCatalogIds: 'withId',
    });
    const { items, total, page, pageSize } = (payload ?? {}) as Partial<PagedFieldMappingResult<unknown>>;
    if (page !== params.page || typeof pageSize !== 'number' || !Number.isSafeInteger(pageSize)
        || pageSize <= 0 || pageSize !== Math.min(params.pageSize, 200) || typeof total !== 'number' || !Number.isSafeInteger(total)
        || total < 0 || !Array.isArray(items) || items.length !== Math.min(pageSize, Math.max(0, total - (page - 1) * pageSize))
        || !items.every(validSourceOption) || new Set(items.map(row => String(row.id))).size !== items.length) {
      throw new FieldMappingResponseError('page');
    }
    const target = params.sourceSystemPk || params.sourceSystemId;
    if (target && (total > 1
        || items.some(item => !matchesMappingSource(target, item.sourceSystemId, !!params.sourceSystemPk)))) {
      throw new FieldMappingResponseError('page');
    }
    return { items, total, page, pageSize };
  }

  const { page, pageSize } = params;
  const sourceSystemId = mockMappingSourceKey(params);
  const keyword = params.keyword?.trim().toLowerCase();
  const sources = new Map<string, FieldMappingSourceSystemOption>();
  for (const row of FIELD_MAPPING_ROWS) {
    const id = row.sourceSystemId ?? row.upstreamSystemId;
    if (id == null || sources.has(String(id))) continue;
    if (sourceSystemId !== undefined && String(id) !== sourceSystemId) continue;
    const name = row.srcSystem;
    const systemCode = row.systemCode || '';
    if (keyword && !(name.trim() + ' ' + systemCode.trim()).toLowerCase().includes(keyword)) continue;
    sources.set(String(id), { id, sourceSystemId: id, name, systemCode });
  }
  const options = [...sources.values()].sort((left, right) => left.name.localeCompare(right.name, 'zh-CN')
    || (left.systemCode || '').localeCompare(right.systemCode || '', 'zh-CN')
    || String(left.id).localeCompare(String(right.id), 'en', { numeric: true }));
  return { items: options.slice((page - 1) * pageSize, page * pageSize), page, pageSize, total: options.length };
}

export async function getFieldMappingStats(
  params: FieldMappingQueryParams = {},
  includeReadiness = false,
): Promise<FieldMappingStats & { readiness?: unknown }> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/field-mappings/stats', {
      params: includeReadiness ? { ...params, includeReadiness: 1 } : params,
      timeout: LONG_REQUEST_TIMEOUT,
    });
    const stats = normalizeFieldMappingStats(payload);
    return includeReadiness && payload && typeof payload === 'object' && 'readiness' in payload
      ? { ...stats, readiness: payload.readiness }
      : stats;
  }
  return buildStats(getMockRows(params));
}

export function getMockFieldMappingReadinessCounts(): { numerator: number; denominator: number } {
  const stats = buildStats(getMockRows({}));
  return { numerator: stats.mappedFieldCount, denominator: stats.fieldCount };
}

export async function getFieldMappings(
  params: FieldMappingQueryParams = {},
): Promise<PagedFieldMappingResult<EnrichedFieldMappingRow>> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/field-mappings/fields', {
      params,
      exactCatalogIds: true,
      timeout: LONG_REQUEST_TIMEOUT,
    });
    return normalizePaged<EnrichedFieldMappingRow>(payload);
  }
  const page = Math.max(1, Number(params.page || 1));
  const pageSize = Math.max(1, Number(params.pageSize || params.limit || FIELD_MAPPING_DEFAULT_PAGE_SIZE));
  const rows = getMockRows(params);
  const start = (page - 1) * pageSize;
  return {
    items: rows.slice(start, start + pageSize),
    total: rows.length,
    page,
    pageSize,
  };
}

export async function exportFieldMappingCsv(
  view: "field" | "table",
  params: FieldMappingQueryParams = {},
): Promise<string | null> {
  if (API_MODE !== "remote") return null;
  const payload = await requestRemote<unknown>("/field-mappings/export", {
    params: { ...params, view },
    timeout: LONG_REQUEST_TIMEOUT,
  });
  if (typeof payload !== "string") {
    throw new FieldMappingResponseError("export");
  }
  return payload;
}

export async function getFieldMappingTables(
  params: FieldMappingQueryParams = {},
): Promise<PagedFieldMappingResult<FieldMappingTableSummary>> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/field-mappings/tables', {
      params,
      exactCatalogIds: true,
      timeout: LONG_REQUEST_TIMEOUT,
    });
    return normalizePaged<FieldMappingTableSummary>(payload);
  }
  const page = Math.max(1, Number(params.page || 1));
  const pageSize = Math.max(1, Number(params.pageSize || params.limit || FIELD_MAPPING_DEFAULT_PAGE_SIZE));
  const rows = summarizeTables(getMockRows(params));
  const start = (page - 1) * pageSize;
  return {
    items: rows.slice(start, start + pageSize),
    total: rows.length,
    page,
    pageSize,
  };
}
