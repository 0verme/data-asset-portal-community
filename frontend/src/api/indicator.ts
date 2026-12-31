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
import { isWideId, positiveCatalogId } from '../utils/catalogId.ts';
import { requestRemote } from './http.ts';
import { parseCollectionResponse } from './collectionResponse.ts';
import { mockReferencePage, parseReferencePage, referenceText, type ReferencePage, type ReferenceQuery } from './referenceOptions.ts';
import {
  INDICATOR_DIMENSIONS,
  INDICATORS,
  type IndicatorSource,
  type MockIndicatorItem,
} from '../data/indicators.ts';
import {
  type IndicatorDimensionCatalogEntry,
  normalizeIndicatorDimensionCode,
  resolveIndicatorDimension,
} from '../data/indicatorDimensions.ts';
import { INDICATOR_PATH_OPTIONS } from '../data/indicatorPathOptions.ts';

let mockIndicators: MockIndicatorItem[] = clone(INDICATORS);

function clone<T>(value: T): T {
  try {
    return JSON.parse(JSON.stringify(value)) as T;
  } catch {
    return value;
  }
}

export function normalizeCollection(payload: unknown): unknown[] {
  return parseCollectionResponse<unknown>(payload, '指标集合');
}

function normalizeDetail(payload: unknown): MockIndicatorItem {
  if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
    const record = payload as Record<string, unknown>;
    const detail = record['data'] && typeof record['data'] === 'object' ? record['data'] : payload;
    return normalizeIndicator(detail);
  }
  throw new Error('Invalid indicator payload');
}

function firstPresent(item: Record<string, unknown> | null | undefined, keys: readonly string[], fallback = ''): string {
  for (const key of keys) {
    const value = item?.[key];
    if (value !== undefined && value !== null && String(value).trim() !== '') {
      return String(value);
    }
  }
  return fallback;
}

function firstPresentNullable(
  item: Record<string, unknown> | null | undefined,
  keys: readonly string[],
  fallback: string | null = null,
): string | null {
  for (const key of keys) {
    const value = item?.[key];
    if (value !== undefined && value !== null && String(value).trim() !== '') {
      return String(value);
    }
  }
  return fallback;
}

function referenceId(...values: unknown[]) {
  const raw = values.find(value => value != null && (typeof value !== 'string' || value.trim() !== ''));
  if (raw == null) return null;
  // SQLite imports and early schemas can expose signed placeholders. Keep
  // their exact value for display and repair. They are never selectable IDs.
  if (typeof raw === 'number' && Number.isSafeInteger(raw) && raw <= 0) return raw;
  if (typeof raw === 'string' && /^(?:0|-[1-9]\d{0,18})$/.test(raw) && BigInt(raw) >= -(2n ** 63n)) {
    return isWideId(raw) ? raw : Number(raw);
  }
  const id = positiveCatalogId(raw);
  if (id == null) throw new Error('Invalid indicator item');
  return id;
}

function normalizeIndicator(item: unknown): MockIndicatorItem {
  if (!item || typeof item !== 'object') {
    throw new Error('Invalid indicator item');
  }
  const record = item as Record<string, unknown>;
  const path = firstPresent(record, ['path', 'path_desc', 'indicator_path', 'metric_path', 'path_name'], '');
  const dimensionKey = ['dimension', 'dimension_code', 'dimensionCode'].find(key => Object.hasOwn(record, key));
  const dimension = dimensionKey ? normalizeIndicatorDimensionCode(record[dimensionKey]) : resolveIndicatorDimension(path, '');
  const resultTableName = firstPresent(
    record,
    ['resultTableName', 'result_table_name', 'resultTable', 'result_table'],
    '',
  );
  const resultFieldName = firstPresent(
    record,
    ['resultFieldName', 'result_field_name', 'resultField', 'result_field'],
    '',
  );
  const sourceAssetId = referenceId(record['sourceAssetId'], record['source_asset_id']);
  const resultFieldId = referenceId(record['resultFieldId'], record['result_field_id']);
  const aggregation = firstPresentNullable(record, ['aggregation', 'aggregationCode', 'aggregation_code'], null);
  const semanticState = firstPresent(record, ['semanticState', 'semantic_state', 'certificationStatus'], 'candidate');
  const sources: IndicatorSource[] = Array.isArray(record['sources'])
    ? record['sources'].flatMap((value) => {
      if (!value || typeof value !== 'object' || Array.isArray(value)) return [];
      const source = value as Record<string, unknown>;
      const assetId = referenceId(source['assetId'], source['sourceAssetId'], source['asset_id'], source['source_asset_id']);
      const fieldId = referenceId(
        source['fieldId'], source['sourceFieldId'], source['resultFieldId'],
        source['field_id'], source['source_field_id'], source['result_field_id'],
      );
      const resolved = source['availability'] === 'available' && positiveCatalogId(assetId) &&
        (fieldId == null || positiveCatalogId(fieldId));
      return [{
        relationId: positiveCatalogId(source['relationId'] ?? source['relation_id']),
        assetId,
        fieldId,
        tableName: firstPresent(source, ['tableName', 'table_name'], ''),
        schemaName: firstPresent(source, ['schemaName', 'schema_name'], ''),
        qualifiedName: firstPresent(source, ['qualifiedName', 'qualified_name'], ''),
        fieldName: firstPresent(source, ['fieldName', 'field_name'], ''),
        fieldCn: firstPresent(source, ['fieldCn', 'field_cn_name'], ''),
        availability: resolved ? 'available' as const : 'unknown' as const,
      }];
    })
    : [];
  // Complete source rows take precedence over stale legacy counts, especially
  // after signed placeholders have been marked as unknown.
  const active = sources.filter(source => source.availability === 'available').length;
  const unknown = sources.length - active;
  const status = active ? (unknown ? 'partial' : 'configured') : 'unknown';

  return {
    id: String(record['id'] || ''),
    name: String(record['name'] || ''),
    meaning: String(record['meaning'] || ''),
    resultTableName,
    resultFieldName,
    sourceAssetId,
    sourceAssetName: firstPresentNullable(record, ['sourceAssetName', 'source_asset_name'], null),
    sourceAssetQualifiedName: firstPresentNullable(record, ['sourceAssetQualifiedName', 'source_asset_qualified_name'], null),
    resultFieldId,
    sources,
    sourceRelationsStatus: sources.length ? status
      : firstPresent(record, ['sourceRelationsStatus'], 'unconfigured') as NonNullable<MockIndicatorItem['sourceRelationsStatus']>,
    sourceCount: sources.length ? active : Number.isSafeInteger(record['sourceCount']) ? Number(record['sourceCount']) : 0,
    sourceUnknownCount: sources.length ? unknown : Number.isSafeInteger(record['sourceUnknownCount']) ? Number(record['sourceUnknownCount']) : 0,
    aggregation,
    semanticState,
    dimension,
    caliber: String(record['caliber'] || ''),
    caliberFormula: firstPresent(record, ['caliberFormula', 'caliber_formula'], ''),
    caliberSql: firstPresent(record, ['caliberSql', 'caliber_sql'], ''),
    path,
    registrar: String(record['registrar'] || ''),
    registeredAt: String(record['registeredAt'] || ''),
    status: String(record['status'] || 'published'),
  };
}

export interface IndicatorQueryParams {
  includeDimensions?: boolean | undefined;
  readiness?: 'incomplete' | undefined;
  keyword?: string | undefined;
  dimension?: string | undefined;
  dimensionUnassigned?: boolean | undefined;
  status?: string | undefined;
  page?: number | undefined;
  pageSize?: number | undefined;
  sortKey?: string | undefined;
  sortDirection?: string | undefined;
  [key: string]: unknown;
}

function filterIndicators(items: readonly MockIndicatorItem[], params: IndicatorQueryParams = {}): MockIndicatorItem[] {
  const keyword = String(params.keyword || '').trim().toLowerCase();
  const dimension = normalizeIndicatorDimensionCode(params.dimension);
  return items.filter((item) => {
    if (params.readiness === 'incomplete' && (item.status !== 'enabled' || ready(item))) return false;
    if (params.dimensionUnassigned === true) {
      if (item.dimension !== '') return false;
    } else if (params.dimension && (!dimension || item.dimension !== dimension)) {
      return false;
    }
    if (params.status && params.status !== 'all' && item.status !== params.status) return false;
    if (!keyword) return true;
    return [
      item.id,
      item.name,
      item.meaning,
      item.resultTableName,
      item.resultFieldName,
      item.caliber,
      item.caliberFormula,
      item.caliberSql,
      ...(item.sources || []).flatMap((source) => [source.tableName, source.qualifiedName, source.fieldName, source.fieldCn]),
      item.path,
      item.registrar,
    ].some((value) => String(value || '').toLowerCase().includes(keyword));
  });
}

function readStore(): MockIndicatorItem[] {
  return clone(mockIndicators);
}

function writeStore(items: MockIndicatorItem[]): void {
  mockIndicators = clone(items);
}

function normalizeIndicatorPathNode(item: unknown): unknown {
  if (item === null || typeof item !== 'object' || Array.isArray(item)) return item;
  const record = clone(item as Record<string, unknown>);
  const dimension = firstPresent(record, ['dimension', 'dimensionCode', 'dimension_code']);
  const children = Array.isArray(record['children'])
    ? record['children'].map(normalizeIndicatorPathNode)
    : undefined;
  return {
    ...record,
    ...(dimension ? { dimension } : {}),
    ...(children ? { children } : {}),
  };
}

export function normalizeIndicatorPathTree(payload: unknown): unknown[] {
  const items = parseCollectionResponse<unknown>(payload, '指标路径树');
  return clone(items).map(normalizeIndicatorPathNode);
}

export async function getIndicatorList(params: IndicatorQueryParams = {}): Promise<MockIndicatorItem[]> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/indicators', { params, exactCatalogIds: true });
    return normalizeCollection(payload).map(normalizeIndicator);
  }
  return filterIndicators(readStore().map(normalizeIndicator), params);
}

export interface IndicatorOption {
  indicatorId: string;
  indicatorName: string;
  path: string;
  dimension: string;
}

function indicatorOption(raw: unknown): IndicatorOption {
  const row = raw as Partial<IndicatorOption> | null;
  if (!row || typeof row.indicatorId !== 'string' || !row.indicatorId.trim()) throw new Error('Invalid indicator item');
  return {
    indicatorId: row.indicatorId, indicatorName: referenceText(row.indicatorName),
    path: referenceText(row.path), dimension: referenceText(row.dimension),
  };
}

export async function getIndicatorReferencePage(
  query: ReferenceQuery, signal?: AbortSignal,
): Promise<ReferencePage<IndicatorOption>> {
  if (API_MODE === 'remote') {
    const data = await requestRemote('/indicators/references/items', { params: { ...query }, signal });
    return parseReferencePage(data, query, indicatorOption);
  }
  const options = mockIndicators.map(row => indicatorOption({
    indicatorId: row.id, indicatorName: row.name, path: row.path, dimension: row.dimension,
  }));
  options.sort((a, b) => a.indicatorId.localeCompare(b.indicatorId));
  return mockReferencePage(options, query);
}

function normalizeDimensionCatalog(payload: unknown): IndicatorDimensionCatalogEntry[] {
  return normalizeCollection(payload).map((item) => {
    const record = (item ?? {}) as Record<string, unknown>;
    const code = String(
      record['code'] ?? record['dimension'] ?? record['dimensionCode'] ?? record['dimension_code'] ?? '',
    )
      .trim()
      .toLowerCase();
    return {
      code,
      label: firstPresent(record, ['label', 'name', 'title'], ''),
      count: Number(record['count'] ?? record['total'] ?? 0) || 0,
    };
  });
}

/**
 * Read the configured indicator dimension directory. The remote directory is
 * data-driven; the mock-only fallback keeps the Community demo dimensions.
 */
export async function getIndicatorDimensions(signal?: AbortSignal): Promise<IndicatorDimensionCatalogEntry[]> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/indicators/dimensions', { signal });
    return normalizeDimensionCatalog(payload);
  }
  const items = readStore().map(normalizeIndicator);
  return INDICATOR_DIMENSIONS.filter((item) => item.value !== 'all').map((item) => ({
    code: item.value,
    label: item.label,
    count: items.filter((indicator) => indicator.dimension === item.value).length,
  }));
}

export type IndicatorSummary = Pick<MockIndicatorItem,
  'id' | 'name' | 'meaning' | 'dimension' | 'caliber' | 'caliberFormula' | 'aggregation' |
  'path' | 'status' | 'registrar' | 'registeredAt'
>;

function indicatorSummary(item: MockIndicatorItem): IndicatorSummary {
  const { id, name, meaning, dimension, caliber, caliberFormula, aggregation, path, status, registrar, registeredAt } = item;
  return {
    id, name, meaning, dimension, caliber, caliberFormula: caliberFormula ?? '', aggregation: aggregation ?? null,
    path, status, registrar, registeredAt,
  };
}

export interface IndicatorPageResult<T = MockIndicatorItem> {
  dimensions?: IndicatorDimensionCatalogEntry[];
  items: T[];
  total: number;
  page: number;
  pageSize: number;
  facets: { dimension: Record<string, number>; status: Record<string, number> };
  stats: { indicatorCount: number };
}

export function normalizeIndicatorPage(payload: unknown): IndicatorPageResult {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new Error('指标分页接口返回格式无效');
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
      !facets || typeof facets !== 'object' || !validCounts((facets as Record<string, unknown>)['dimension']) ||
      !validCounts((facets as Record<string, unknown>)['status']) ||
      !stats || typeof stats !== 'object' || !Number.isSafeInteger((stats as Record<string, unknown>)['indicatorCount']) ||
      Number((stats as Record<string, unknown>)['indicatorCount']) < 0) {
    throw new Error('指标分页接口返回格式无效');
  }
  return {
    items: (record['items'] as unknown[]).map(normalizeIndicator),
    ...(record['dimensions'] === undefined ? {} : { dimensions: normalizeDimensionCatalog({ items: record['dimensions'] }) }),
    total: Number(record['total']),
    page: Number(record['page']),
    pageSize: Number(record['pageSize']),
    facets: facets as IndicatorPageResult['facets'],
    stats: stats as IndicatorPageResult['stats'],
  };
}

/** Explicit list pages; getIndicatorList intentionally remains a full options API. */
export async function getIndicatorPage(params: IndicatorQueryParams = {}): Promise<IndicatorPageResult> {
  return readIndicatorPage(params, false);
}

export async function getIndicatorSummaryPage(
  params: IndicatorQueryParams, signal?: AbortSignal,
): Promise<IndicatorPageResult<IndicatorSummary>> {
  const result = await readIndicatorPage(params, true, signal);
  return { ...result, items: result.items.map(indicatorSummary) };
}

async function readIndicatorPage(
  params: IndicatorQueryParams, summary: boolean, signal?: AbortSignal,
): Promise<IndicatorPageResult> {
  const page = Math.max(1, Number.isSafeInteger(params.page) ? Number(params.page) : 1);
  const pageSize = Math.max(1, Number.isSafeInteger(params.pageSize) ? Number(params.pageSize) : 20);
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/indicators', {
      params: { ...params, page, pageSize, summary: summary || undefined }, exactCatalogIds: true, signal,
    });
    return normalizeIndicatorPage(payload);
  }
  const all = readStore().map(normalizeIndicator);
  const matches = filterIndicators(all, params);
  const columns: Record<string, keyof MockIndicatorItem> = {
    id: 'id', name: 'name', dimension: 'dimension', status: 'status', registeredAt: 'registeredAt',
  };
  const key = columns[String(params.sortKey || '')] || 'id';
  const direction = params.sortDirection === 'desc' ? -1 : 1;
  matches.sort((left, right) => String(left[key] || '').localeCompare(String(right[key] || '')) * direction || left.id.localeCompare(right.id));
  const facets: IndicatorPageResult['facets'] = { dimension: Object.create(null), status: Object.create(null) };
  for (const item of all) {
    facets.dimension[item.dimension] = (facets.dimension[item.dimension] || 0) + 1;
    if (item.status) facets.status[item.status] = (facets.status[item.status] || 0) + 1;
  }
  return {
    items: matches.slice((page - 1) * pageSize, page * pageSize),
    total: matches.length,
    page,
    pageSize,
    facets,
    stats: { indicatorCount: all.length },
  };
}

export async function getIndicatorDetail(indicatorId: string, signal?: AbortSignal): Promise<MockIndicatorItem> {
  if (API_MODE === 'remote') {
    const suffix = indicatorId === 'dimensions' ? '/detail' : '';
    const payload = await requestRemote<unknown>(`/indicators/${encodeURIComponent(indicatorId)}${suffix}`, { exactCatalogIds: true, signal });
    const raw = payload && typeof payload === 'object' && 'data' in payload ? payload.data : payload;
    const item = raw as Record<string, unknown> | null;
    // Before sources[] the detail carried a single table/field pair. Never
    // normalize a partial page row or a broken collection into an empty editor.
    const sources = item?.['sources'];
    const legacy = item && !Object.hasOwn(item, 'sources') &&
      ['resultTableName', 'result_table_name', 'resultTable', 'result_table', 'sourceAssetId', 'source_asset_id']
        .some(key => Object.hasOwn(item, key)) && !item['sourceCount'] && !item['sourceUnknownCount'];
    if (!item || (item['id'] !== indicatorId && item['id'] !== indicatorId.trim().toUpperCase()) || typeof item['name'] !== 'string' ||
        (!legacy && (!Array.isArray(sources) || sources.some(row => !row || typeof row !== 'object' || Array.isArray(row)) ||
          Number(item['sourceCount'] ?? 0) + Number(item['sourceUnknownCount'] ?? 0) > sources.length))) {
      throw new Error('Invalid indicator payload');
    }
    return normalizeIndicator(item);
  }
  const item = readStore().find((indicator) => indicator.id === indicatorId);
  if (!item) throw new Error(`Indicator not found: ${indicatorId}`);
  return normalizeIndicator(clone(item));
}

export async function getIndicatorPathTree(params: Record<string, unknown> = {}): Promise<unknown[]> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/indicator-path/tree', { params });
    return normalizeIndicatorPathTree(payload);
  }
  return clone(INDICATOR_PATH_OPTIONS) as unknown[];
}

export async function createIndicator(payload: MockIndicatorItem): Promise<MockIndicatorItem> {
  if (API_MODE === 'remote') {
    const response = await requestRemote('/indicators', { method: 'POST', body: payload, exactCatalogIds: true });
    return normalizeDetail(response);
  }
  const items = readStore();
  if (items.some((item) => item.id === payload.id)) {
    throw new Error(`Indicator already exists: ${payload.id}`);
  }
  items.unshift(clone(payload));
  writeStore(items);
  return normalizeIndicator(clone(payload));
}

export async function updateIndicator(indicatorId: string, payload: MockIndicatorItem): Promise<MockIndicatorItem> {
  if (API_MODE === 'remote') {
    const response = await requestRemote(`/indicators/${encodeURIComponent(indicatorId)}`, {
      method: 'PUT', exactCatalogIds: true,
      body: payload,
    });
    return normalizeDetail(response);
  }
  const items = readStore();
  const current = items.find((item) => item.id === indicatorId);
  if (!current) throw new Error(`Indicator not found: ${indicatorId}`);
  if (payload.id !== indicatorId && items.some((item) => item.id === payload.id)) {
    throw new Error(`Indicator already exists: ${payload.id}`);
  }
  writeStore([clone(payload), ...items.filter((item) => item.id !== indicatorId && item.id !== payload.id)]);
  return normalizeIndicator(clone(payload));
}

export async function deleteIndicator(indicatorId: string): Promise<void> {
  if (API_MODE === 'remote') {
    await requestRemote(`/indicators/${encodeURIComponent(indicatorId)}`, { method: 'DELETE' });
    return;
  }
  writeStore(readStore().filter((item) => item.id !== indicatorId));
}

export async function updateIndicatorStatus(indicatorId: string, status: string): Promise<MockIndicatorItem> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote(`/indicators/${encodeURIComponent(indicatorId)}/status`, {
      method: 'PATCH', exactCatalogIds: true,
      body: { status },
    });
    return normalizeDetail(payload);
  }
  const item = readStore().find((indicator) => indicator.id === indicatorId);
  if (!item) throw new Error(`Indicator not found: ${indicatorId}`);
  const next = { ...item, status };
  writeStore(readStore().map((current) => (current.id === indicatorId ? next : current)));
  return clone(next);
}

function ready(item: MockIndicatorItem): boolean {
  return String(item.caliber || '').trim() !== '' &&
    (item.sourceAssetId != null || String(item.resultTableName || '').trim() !== '' || (item.sources?.length ?? 0) > 0);
}

export function getMockIndicatorReadinessCounts(): { numerator: number; denominator: number } {
  const enabled = mockIndicators.map(normalizeIndicator).filter((item) => item.status === 'enabled');
  const numerator = enabled.filter(ready).length;
  return { numerator, denominator: enabled.length };
}
