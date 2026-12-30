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

import { type CatalogId, isWideId, positiveCatalogId } from '../utils/catalogId.ts';
import { API_MODE } from "../config/apiMode.ts";
import { DWM_TABLES, type MockDwmTable, type TableField } from '../data/tables.ts';
import { DOMAIN_ORDER, LAYER_OPTIONS, type LayerOption } from '../config/assets.ts';
import { LONG_REQUEST_TIMEOUT } from '../config/request.ts';
import { normalizeAssetDataTypes, normalizeFieldList } from '../constants/dataTypes.ts';
import { getAssetLayerValue, normalizeAssetLayerFields } from '../utils/assetFilters.ts';
import { getAssetFieldCount } from '../utils/assetFieldCount.ts';
import { generateDDLByDialect, getDDLDialectLabel, normalizeDDLResponse, type DDLNormalizedResult } from '../utils/ddlDialect.ts';
import { requestRemote } from './http.ts';
import { parseCollectionResponse } from './collectionResponse.ts';
import { mockReferencePage, parseReferencePage, referenceText, ReferencePageError, type ReferencePage, type ReferenceQuery } from './referenceOptions.ts';

function clone<T>(value: T): T {
  try {
    return JSON.parse(JSON.stringify(value)) as T;
  } catch {
    return value;
  }
}

function buildLayerVariantName(name: string, layerCode: string): string {
  const nextPrefix = `${String(layerCode || '').trim().toLowerCase()}_`;
  if (/^[a-z]+_/.test(name)) {
    return name.replace(/^[a-z]+_/, nextPrefix);
  }
  return `${nextPrefix}${name}`;
}

export interface AssetTableField extends TableField {
  fieldId?: CatalogId | null | undefined;
  assetId?: CatalogId | null | undefined;
}

/**
 * Portal asset identity.
 *
 * ``assetId`` is the canonical read identity returned by the backend;
 * ``tableName`` is only a display / compatibility fallback for legacy URLs.
 */
export interface AssetIdentity {
  assetId?: CatalogId | null | undefined;
  tableName?: string | null | undefined;
}

function normalizeAssetIdentity(identity: AssetIdentity | string | null | undefined): AssetIdentity {
  if (typeof identity === 'string') return { tableName: identity };
  return identity || {};
}

function positiveInteger(value: unknown): number | null {
  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
}

/**
 * Canonical vs compatibility asset resource path, defined once for every
 * frontend caller. New code should always pass ``assetId`` when it is known.
 */
export function assetResourcePath(identity: AssetIdentity | string, suffix = ''): string {
  const resolved = normalizeAssetIdentity(identity);
  const hasAssetId = resolved.assetId !== null && resolved.assetId !== undefined && String(resolved.assetId).trim() !== '';
  if (hasAssetId) {
    const assetId = positiveCatalogId(resolved.assetId);
    if (assetId === null) throw new Error(`资产身份无效：assetId=${String(resolved.assetId)}`);
    return `/assets/${assetId}${suffix}`;
  }
  const tableName = String(resolved.tableName || '').trim();
  if (!tableName) throw new Error('资产身份缺失：需要 assetId 或 tableName。');
  return `/assets/tables/${encodeURIComponent(tableName)}${suffix}`;
}

export interface AssetTableItem {
  name: string;
  cn: string;
  domain: string;
  layer: string;
  owner: string;
  grain: string;
  cycle: string;
  desc: string;
  assetId?: CatalogId | null | undefined;
  tier?: string | undefined;
  schemaLayer?: string | undefined;
  dataLayer?: string | undefined;
  schema?: string | null | undefined;
  fields: AssetTableField[];
  fieldCount?: number | null | undefined;
  _fieldMatch?: string | null | undefined;
  [key: string]: unknown;
}

function createLayerVariants(tables: readonly MockDwmTable[], layerCode: string): AssetTableItem[] {
  return tables.map((table) => ({
    ...clone(table),
    name: buildLayerVariantName(table.name, layerCode),
    layer: layerCode,
    tier: layerCode,
    schemaLayer: layerCode,
    dataLayer: layerCode,
    fields: clone(table.fields) as AssetTableField[],
  }));
}

const MOCK_TABLES: AssetTableItem[] = [
  ...DWM_TABLES.map((t) => ({ ...clone(t), fields: clone(t.fields) as AssetTableField[] })),
  ...LAYER_OPTIONS
    .filter((layer) => layer.code !== 'DWM')
    .flatMap((layer) => createLayerVariants(DWM_TABLES, layer.code)),
];

// Mock mode has no database-issued identity, so assign deterministic local
// IDs solely to exercise the same selector contract as remote mode.
const MOCK_ASSET_IDS = new Map<string, number>();
const MOCK_ASSET_ID_INDEX = new Map<number, string>();
let nextMockAssetId = 1;

function resetMockAssetIds(): void {
  MOCK_ASSET_IDS.clear();
  MOCK_ASSET_ID_INDEX.clear();
  nextMockAssetId = 1;
  for (const table of MOCK_TABLES) {
    MOCK_ASSET_IDS.set(table.name, nextMockAssetId);
    MOCK_ASSET_ID_INDEX.set(nextMockAssetId++, table.name);
  }
}

resetMockAssetIds();
const MOCK_FIELD_IDS = new Map<string, number>();
let nextMockFieldId = 1;
for (const table of MOCK_TABLES) {
  for (const field of table.fields) {
    MOCK_FIELD_IDS.set(`${table.name}:${field.name}`, nextMockFieldId++);
  }
}
const firstCustomFieldId = nextMockFieldId;

interface MockOverridesState {
  upserts: Record<string, AssetTableItem>;
  deletedNames: string[];
}

let mockOverrides: MockOverridesState = { upserts: {}, deletedNames: [] };

function readOverrides(): MockOverridesState {
  return {
    upserts:
      mockOverrides && typeof mockOverrides.upserts === 'object' && mockOverrides.upserts
        ? clone(mockOverrides.upserts)
        : {},
    deletedNames: Array.isArray(mockOverrides?.deletedNames) ? [...mockOverrides.deletedNames] : [],
  };
}

function writeOverrides(overrides: MockOverridesState): void {
  mockOverrides = {
    upserts: clone(overrides?.upserts || {}),
    deletedNames: Array.isArray(overrides?.deletedNames) ? [...overrides.deletedNames] : [],
  };
}

function applyOverrides(tables: AssetTableItem[]): AssetTableItem[] {
  // Return a read-only view. Full-table consumers already clone in normalizeTable.
  const { upserts, deletedNames } = mockOverrides;
  const deletedSet = new Set(deletedNames);
  const merged = tables
    .filter((table) => !deletedSet.has(table.name))
    .map((table) => upserts[table.name] || table);

  Object.values(upserts).forEach((table) => {
    if (!table || deletedSet.has(table.name)) return;
    if (merged.some((item) => item.name === table.name)) return;
    merged.unshift(table);
  });

  return merged;
}

function normalizeTable(table: unknown): AssetTableItem {
  const rawTable = clone(table) as Record<string, unknown>;
  const normalized = normalizeAssetLayerFields(normalizeAssetDataTypes(rawTable)) as AssetTableItem;
  if (!normalized || typeof normalized !== 'object') return normalized;

  const rawAssetId = normalized['assetId'] ?? normalized['asset_id'];
  const assetId = typeof rawAssetId === 'number' || isWideId(rawAssetId)
    ? rawAssetId
    : (API_MODE === 'mock' ? MOCK_ASSET_IDS.get(normalized.name) : null);

  const fields = (Array.isArray(normalized.fields) ? normalized.fields : []).map((f: unknown) => {
    const field = f as Record<string, unknown>;
    const rawFieldId = field['fieldId'] ?? field['field_id'];
    const fieldId = typeof rawFieldId === 'number' || isWideId(rawFieldId)
      ? rawFieldId
      : (API_MODE === 'mock' ? MOCK_FIELD_IDS.get(`${normalized.name}:${String(field['name'] || '')}`) : null);

    const rawFieldAssetId = field['assetId'] ?? field['asset_id'];
    const fieldAssetId = typeof rawFieldAssetId === 'number' || isWideId(rawFieldAssetId) ? rawFieldAssetId : (assetId || null);

    return {
      ...field,
      fieldId: fieldId || null,
      assetId: fieldAssetId,
    } as AssetTableField;
  });
  const fieldCount = getAssetFieldCount(normalized.fieldCount)
    ?? (API_MODE === 'mock' && Array.isArray(normalized.fields) ? fields.length : null);

  return {
    ...normalized,
    assetId: assetId || null,
    fieldCount,
    fields,
  };
}

function normalizeTableCollection(tables: unknown): AssetTableItem[] {
  return Array.isArray(tables) ? tables.map(normalizeTable) : [];
}

export interface AssetQueryParams {
  readiness?: 'incomplete' | undefined;
  layer?: string | undefined;
  domain?: string | undefined;
  keyword?: string | undefined;
  page?: number | string | undefined;
  pageSize?: number | string | undefined;
  summary?: boolean | undefined;
  [key: string]: unknown;
}

function getMockTables(params: AssetQueryParams = {}): AssetTableItem[] {
  const { layer, domain } = params;
  const normalizedLayer = typeof layer === 'string' ? layer.trim().toUpperCase() : '';

  return MOCK_TABLES.filter((table) => {
    const tableLayer = getAssetLayerValue(table as Record<string, unknown>);
    if (normalizedLayer && tableLayer !== normalizedLayer) return false;
    if (domain && table.domain !== domain) return false;
    return true;
  });
}

async function getMockAssetTables(params: AssetQueryParams = {}): Promise<AssetTableItem[]> {
  const rows = normalizeTableCollection(applyOverrides(clone(getMockTables(params))));
  return params.readiness === 'incomplete' ? rows.filter((item) => !ready(item)) : rows;
}

function ready(item: AssetTableItem): boolean {
  return Boolean(item.owner?.trim() && item.desc?.trim());
}

export function getMockAssetReadinessCounts(): { numerator: number; denominator: number } {
  const tables = normalizeTableCollection(applyOverrides(clone(getMockTables())));
  const numerator = tables.filter(ready).length;
  return { numerator, denominator: tables.length };
}

async function getMockAssetDetail(identity: AssetIdentity | string): Promise<AssetTableItem> {
  const resolved = normalizeAssetIdentity(identity);
  const assetId = positiveInteger(resolved.assetId);
  const tableName = assetId !== null ? MOCK_ASSET_ID_INDEX.get(assetId) || '' : String(resolved.tableName || '');
  const table = normalizeTableCollection(applyOverrides(clone(getMockTables()))).find((item) => item.name === tableName);
  if (!table) {
    throw new Error(`未找到数据表: ${assetId !== null ? `assetId=${assetId}` : tableName}`);
  }
  // Synthetic tables have no audit, lifecycle or source ledger. Unknown facts stay absent.
  const missing = [
    ...(!table.owner?.trim() ? ['MISSING_OWNER'] : []),
    ...(!table.desc?.trim() ? ['MISSING_DESCRIPTION'] : []),
  ];
  const count = table.fields.filter((field) => !field.cn?.trim()).length;
  if (count) missing.push('FIELD_DESCRIPTION_GAPS');
  return {
    ...table,
    assetRisks: missing.map((rule_code) => ({
      rule_code, severity: 'warning', risk_source: 'portal', asset_name: table.name,
      ...(rule_code === 'FIELD_DESCRIPTION_GAPS' ? { count } : {}),
    })),
  };
}

async function getMockAssetFields(identity: AssetIdentity | string): Promise<TableField[]> {
  const detail = await getMockAssetDetail(identity);
  return normalizeFieldList(clone(detail.fields)) as TableField[];
}

async function getMockAssetDDL(identity: AssetIdentity | string): Promise<DDLNormalizedResult> {
  const table = await getMockAssetDetail(identity);
  const ddlDialect = 'postgresql';
  return {
    ddl: generateDDLByDialect(table, ddlDialect),
    ddlDialect,
    ddlDialectLabel: getDDLDialectLabel(ddlDialect, { mock: true }),
  };
}

export interface DomainCountItem {
  name: string;
  count: number;
}

async function getMockDomains({ layer }: { layer?: string | undefined } = {}): Promise<DomainCountItem[]> {
  const counts = applyOverrides(getMockTables())
    .filter((table) => !layer || getAssetLayerValue(table as Record<string, unknown>) === layer)
    .reduce<Record<string, number>>((acc, table) => {
      acc[table.domain] = (acc[table.domain] || 0) + 1;
      return acc;
    }, {});

  return DOMAIN_ORDER.filter((name) => counts[name]).map((name) => ({
    name,
    count: counts[name] || 0,
  }));
}

export interface LayerCountItem extends LayerOption {
  count: number;
}

async function getMockLayers({ domain }: { domain?: string | undefined } = {}): Promise<LayerCountItem[]> {
  const counts = applyOverrides(getMockTables())
    .filter((table) => !domain || table.domain === domain)
    .reduce<Record<string, number>>((acc, table) => {
      const layer = getAssetLayerValue(table as Record<string, unknown>);
      if (!layer) return acc;
      acc[layer] = (acc[layer] || 0) + 1;
      return acc;
    }, {});

  return LAYER_OPTIONS.map((layer) => ({
    ...layer,
    count: counts[layer.code] || 0,
  }));
}

export function normalizeCollection<T = Record<string, unknown>>(payload: unknown): T[] {
  return parseCollectionResponse<T>(payload, '数据资产列表');
}

function normalizeDetail(payload: unknown): Record<string, unknown> {
  if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
    const record = payload as Record<string, unknown>;
    return (record['data'] && typeof record['data'] === 'object' && !Array.isArray(record['data'])
      ? (record['data'] as Record<string, unknown>)
      : record);
  }

  throw new Error('接口返回的表详情格式不正确。');
}

export async function getAssetTables(params: AssetQueryParams = {}): Promise<AssetTableItem[]> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/assets/tables', { params, exactCatalogIds: true });
    return normalizeTableCollection(normalizeCollection(payload));
  }

  return getMockAssetTables(params);
}

export function getMockTableOwners(): string[] {
  return applyOverrides(MOCK_TABLES).map(table => table.owner);
}

export interface TableOption<Id extends CatalogId = number> {
  assetId: Id;
  tableName: string;
  tableCn: string;
  domain: string;
  layer: string;
  schemaName: string;
  qualifiedName: string;
}

function tableChoice<Id extends CatalogId>(raw: unknown, valid: (id: unknown) => id is Id): TableOption<Id> {
  const row = raw as Partial<TableOption<Id>> | null;
  if (!row || !valid(row.assetId) ||
      typeof row.tableName !== 'string' || !row.tableName.trim()) throw new ReferencePageError();
  return {
    assetId: row.assetId, tableName: row.tableName, tableCn: referenceText(row.tableCn),
    domain: referenceText(row.domain), layer: referenceText(row.layer),
    schemaName: referenceText(row.schemaName), qualifiedName: referenceText(row.qualifiedName),
  };
}

function tableOption(raw: unknown): TableOption {
  return tableChoice(raw, isPositiveSafeInteger);
}

function mockTableOption(row: AssetTableItem): TableOption {
  return tableOption({
    assetId: row.assetId ?? MOCK_ASSET_IDS.get(row.name), tableName: row.name, tableCn: row.cn,
    layer: getAssetLayerValue(row), domain: row.domain, schemaName: row.schema, qualifiedName: row['qualifiedName'],
  });
}

function uniquePage<T>(page: ReferencePage<T>, key: (row: T) => CatalogId): ReferencePage<T> {
  if (new Set(page.items.map(key)).size !== page.items.length) throw new ReferencePageError();
  return page;
}

async function remoteTablePage<Id extends CatalogId>(
  query: ReferenceQuery, signal: AbortSignal | undefined, valid: (id: unknown) => id is Id,
): Promise<ReferencePage<TableOption<Id>>> {
  const data = await requestRemote('/assets/references/tables', {
    params: { ...query }, signal, suppressTimeoutPayloadLogging: true, exactCatalogIds: true,
  });
  return uniquePage(parseReferencePage(data, query, row => tableChoice(row, valid)), row => row.assetId);
}

export async function getTableReferencePage(query: ReferenceQuery, signal?: AbortSignal): Promise<ReferencePage<TableOption>> {
  if (API_MODE === 'remote') return remoteTablePage(query, signal, isPositiveSafeInteger);
  const options = applyOverrides(MOCK_TABLES).map(mockTableOption);
  options.sort((a, b) => a.tableName.localeCompare(b.tableName) || a.assetId - b.assetId);
  return mockReferencePage(options, query);
}

export async function getExactTableReferencePage(
  query: ReferenceQuery, signal?: AbortSignal,
): Promise<ReferencePage<TableOption<CatalogId>>> {
  if (API_MODE === 'mock') return getTableReferencePage(query, signal);
  const valid = (id: unknown): id is CatalogId => id != null && positiveCatalogId(id) === id;
  return remoteTablePage(query, signal, valid);
}

export interface FieldOption {
  assetId: number;
  fieldId: number;
  name: string;
  cn: string;
}

function fieldOption(raw: unknown): FieldOption {
  const row = raw as Partial<FieldOption> | null;
  if (!row || !isPositiveSafeInteger(row.assetId) || !isPositiveSafeInteger(row.fieldId) ||
      typeof row.name !== 'string' || !row.name.trim()) throw new ReferencePageError();
  return { assetId: row.assetId, fieldId: row.fieldId, name: row.name, cn: referenceText(row.cn) };
}

// Read only the requested Mock parents and return label projections, never field bodies.
function mockFields(assetIds: Set<number>, fieldIds?: Set<number>): FieldOption[] {
  return applyOverrides(MOCK_TABLES).flatMap(table => {
    const assetId = table.assetId ?? MOCK_ASSET_IDS.get(table.name);
    if (!isPositiveSafeInteger(assetId) || !assetIds.has(assetId)) return [];
    return table.fields.flatMap(field => {
      const fieldId = field.fieldId ?? MOCK_FIELD_IDS.get(`${table.name}:${field.name}`);
      if (!isPositiveSafeInteger(fieldId) || (fieldIds && !fieldIds.has(fieldId))) return [];
      return [fieldOption({ assetId, fieldId, name: field.name, cn: field.cn })];
    });
  });
}

export async function getFieldReferencePage(assetId: number, query: ReferenceQuery, signal?: AbortSignal) {
  if (!isPositiveSafeInteger(assetId)) throw new ReferencePageError();
  if (API_MODE === 'mock') return mockReferencePage(mockFields(new Set([assetId])), query);
  const data = await requestRemote('/assets/references/fields', {
    params: { ...query, assetId }, signal, suppressTimeoutPayloadLogging: true,
  });
  const page = parseReferencePage(data, query, fieldOption);
  if (page.items.some(field => field.assetId !== assetId)) throw new ReferencePageError();
  return uniquePage(page, row => row.fieldId);
}

interface CatalogIdentity {
  assetId: number;
  name: string;
  schema: string;
}

export interface AssetCatalog extends CatalogIdentity {
  fieldCount: number;
}

export interface CatalogColumn extends FieldOption {
  type?: string;
  description?: string;
  nullable?: boolean;
  pk?: boolean;
  part?: boolean;
}

function catalogIdentity(raw: unknown): CatalogIdentity {
  const row = raw as Partial<CatalogIdentity> | null;
  if (!row || !isPositiveSafeInteger(row.assetId) || typeof row.name !== "string" || !row.name.trim()) {
    throw new ReferencePageError();
  }
  return { assetId: row.assetId, name: row.name, schema: referenceText(row.schema) };
}

export function catalogComment(field: CatalogColumn) {
  const title = field.cn !== field.name && field.cn;
  return [title, field.description !== title && field.description].filter(Boolean).join(" · ");
}

export async function getAssetCatalog(identity: AssetIdentity | string, signal?: AbortSignal): Promise<AssetCatalog> {
  if (API_MODE === "mock") {
    const table = await getMockAssetDetail(identity);
    const fields = table.fields.filter(f => f.assetId === table.assetId && f.name.trim());
    return { ...catalogIdentity(table), fieldCount: fields.length };
  }
  const data = await requestRemote<AssetCatalog>(assetResourcePath(identity, "/catalog"), {
    signal, suppressTimeoutPayloadLogging: true,
  });
  const parent = catalogIdentity(data);
  if (!Number.isSafeInteger(data.fieldCount) || data.fieldCount < 0) throw new ReferencePageError();
  return { ...parent, fieldCount: data.fieldCount };
}

export async function getAssetFieldPage(
  assetId: number, view: "lineage" | "manual" | "mapping", query: ReferenceQuery, signal?: AbortSignal,
): Promise<CatalogIdentity & ReferencePage<CatalogColumn>> {
  if (!isPositiveSafeInteger(assetId)) throw new ReferencePageError();
  const column = (value: unknown): CatalogColumn => {
    const row = value as Partial<CatalogColumn> | null;
    if (!row || row.assetId !== assetId || !isPositiveSafeInteger(row.fieldId) || typeof row.name !== "string") {
      throw new ReferencePageError();
    }
    // Registered historical fields can have a blank label. Their ID remains selectable.
    const base = { assetId, fieldId: row.fieldId, name: row.name, cn: referenceText(row.cn) };
    if (view === "mapping") return base;
    if (typeof row.type !== "string") throw new ReferencePageError();
    if (view === "lineage") {
      if (!row.name.trim()) throw new ReferencePageError();
      return { ...base, type: row.type, description: referenceText(row.description) };
    }
    const { pk, part, nullable } = row;
    if (typeof pk !== "boolean" || typeof part !== "boolean" || typeof nullable !== "boolean") throw new ReferencePageError();
    return { ...base, type: row.type, pk, part, nullable };
  };
  if (API_MODE === "mock") {
    const table = await getMockAssetDetail({ assetId });
    const keyword = query.keyword.trim().toLowerCase();
    const matches = table.fields.filter(f => f.assetId === assetId && (view !== "lineage" || f.name.trim()))
      .map(f => column({ ...f, nullable: !!f.nullable, pk: !!f.pk, part: !!f.part }))
      .filter(f => [f.name, f.type ?? "", view === "lineage" ? catalogComment(f) : f.cn]
        .some(text => text.toLowerCase().includes(keyword)));
    return { ...catalogIdentity(table), ...mockReferencePage(matches, { ...query, keyword: "" }) };
  }
  const data = await requestRemote(assetResourcePath({ assetId }, "/catalog"), {
    params: { ...query, view }, signal, suppressTimeoutPayloadLogging: true,
  });
  const parent = catalogIdentity(data);
  if (parent.assetId !== assetId) throw new ReferencePageError();
  return { ...parent, ...uniquePage(parseReferencePage(data, query, column), row => row.fieldId) };
}

export const MAX_REFERENCE_IDS = 100;

async function resolveSelection<T>(
  kind: 'tables' | 'fields', ids: Set<number>, parse: (raw: unknown) => T, key: (row: T) => number,
  signal: AbortSignal,
): Promise<T[]> {
  if (ids.size > MAX_REFERENCE_IDS || ![...ids].every(isPositiveSafeInteger)) throw new ReferencePageError();
  const params = new URLSearchParams();
  for (const id of ids) params.append('ids', String(id));
  const data = await requestRemote(`/assets/references/${kind}?${params}`, { signal, suppressTimeoutPayloadLogging: true });
  const query = { page: 1, pageSize: ids.size, keyword: '' };
  const page = uniquePage(parseReferencePage(data, query, parse), key);
  if (page.pageSize !== ids.size || page.total !== page.items.length ||
      page.items.some(row => !ids.has(key(row)))) throw new ReferencePageError();
  return page.items;
}

export async function getSelectedTables(ids: number[], signal: AbortSignal): Promise<TableOption[]> {
  const selected = new Set(ids);
  if (!selected.size) return [];
  if (API_MODE === 'remote') return resolveSelection('tables', selected, tableOption, row => row.assetId, signal);
  return applyOverrides(MOCK_TABLES).filter(row => {
    const id = row.assetId ?? MOCK_ASSET_IDS.get(row.name);
    return isPositiveSafeInteger(id) && selected.has(id);
  }).map(mockTableOption);
}

export async function getSelectedFields(ids: Pick<FieldOption, 'assetId' | 'fieldId'>[], signal: AbortSignal): Promise<FieldOption[]> {
  const selected = new Set(ids.map(row => row.fieldId));
  if (!selected.size) return [];
  const items = API_MODE === 'remote'
    ? await resolveSelection('fields', selected, fieldOption, row => row.fieldId, signal)
    : mockFields(new Set(ids.map(row => row.assetId)), selected);
  const pairs = new Set(ids.map(row => `${row.assetId}:${row.fieldId}`));
  if (items.some(row => !pairs.has(`${row.assetId}:${row.fieldId}`))) throw new ReferencePageError();
  return items;
}

export interface AssetTablePageResult {
  items: AssetTableItem[];
  page: number;
  pageSize: number;
  total: number;
}

function isPositiveSafeInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0;
}

export function normalizeAssetTablePage(
  payload: unknown,
  requestedPage: number,
  requestedPageSize: number,
): AssetTablePageResult {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new Error('资产分页接口返回格式无效');
  }
  const record = payload as Record<string, unknown>;
  const rawTotal = record['total'];
  if (typeof rawTotal !== 'number' || !Number.isSafeInteger(rawTotal) || rawTotal < 0) {
    throw new Error('资产分页接口返回格式无效：total 必须是非负整数');
  }
  const page = record['page'] === undefined ? requestedPage : record['page'];
  const pageSize = record['pageSize'] === undefined ? requestedPageSize : record['pageSize'];
  if (!isPositiveSafeInteger(page) || !isPositiveSafeInteger(pageSize)) {
    throw new Error('资产分页接口返回格式无效：page 和 pageSize 必须是正整数');
  }
  return {
    items: normalizeTableCollection(normalizeCollection<unknown>(payload)),
    page,
    pageSize,
    total: rawTotal,
  };
}

export async function getAssetTablePage(params: AssetQueryParams = {}): Promise<AssetTablePageResult> {
  const page = Math.max(1, Number(params.page) || 1);
  const pageSize = Math.max(1, Number(params.pageSize) || 20);
  if (API_MODE === 'remote') {
    const payload = await requestRemote<Record<string, unknown>>('/assets/tables', {
      params: { ...params, page, pageSize, summary: true }, exactCatalogIds: true,
    });
    return normalizeAssetTablePage(payload, page, pageSize);
  }

  const keyword = String(params.keyword || '').trim().toLowerCase();
  const mockTables = await getMockAssetTables(params);
  const matches: AssetTableItem[] = [];
  for (const table of mockTables) {
    if (!keyword) {
      matches.push({ ...table, _fieldMatch: null });
      continue;
    }
    // Same asset match contract as the remote list (and portal unified search):
    // table metadata plus active field name / Chinese name.
    const nameHit = [
      table.name,
      table.cn,
      table.owner,
      table.schema,
      table.layer,
      table.grain,
      table.cycle,
      table.desc,
      table.domain,
    ].some((value) => String(value || '').toLowerCase().includes(keyword));
    const fieldHit = table.fields.find((field) =>
      [field.name, field.cn].some((value) => String(value || '').toLowerCase().includes(keyword)),
    );
    if (nameHit || fieldHit) {
      matches.push({ ...table, _fieldMatch: fieldHit ? `${fieldHit.name} ${fieldHit.cn}`.trim() : null });
    }
  }

  const start = (page - 1) * pageSize;
  return {
    items: matches.slice(start, start + pageSize).map((table) => ({
      ...table,
      fieldCount: table.fields.length,
      fields: [],
    })),
    page,
    pageSize,
    total: matches.length,
  };
}

export async function getAssetDetail(identity: AssetIdentity | string, signal?: AbortSignal): Promise<AssetTableItem> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote(assetResourcePath(identity), { signal, exactCatalogIds: true });
    return normalizeTable(normalizeDetail(payload));
  }

  return getMockAssetDetail(identity);
}

export async function getAssetFields(identity: AssetIdentity | string): Promise<TableField[]> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote(assetResourcePath(identity, '/fields'));
    return normalizeFieldList(normalizeCollection(payload)) as TableField[];
  }

  return getMockAssetFields(identity);
}

export async function getAssetDDL(identity: AssetIdentity | string, signal?: AbortSignal): Promise<DDLNormalizedResult> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote(assetResourcePath(identity, '/ddl'), {
      signal,
      timeout: LONG_REQUEST_TIMEOUT,
    });
    return normalizeDDLResponse(payload);
  }

  return getMockAssetDDL(identity);
}

export async function getDomains(params: { layer?: string | undefined } = {}): Promise<DomainCountItem[]> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/assets/domains', { params });
    return normalizeCollection<DomainCountItem>(payload);
  }

  return getMockDomains(params);
}

export async function getLayers(params: { domain?: string | undefined } = {}): Promise<LayerCountItem[]> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote('/assets/layers', { params });
    return normalizeCollection<LayerCountItem>(payload);
  }

  return getMockLayers(params);
}

export async function saveAssetTable(table: unknown, identity: AssetIdentity | string = {}): Promise<AssetTableItem> {
  const normalizedTable = normalizeTable(table);
  const resolved = normalizeAssetIdentity(identity);
  if (API_MODE === 'remote') {
    const hasAssetId = resolved.assetId !== null && resolved.assetId !== undefined && String(resolved.assetId).trim() !== '';
    if (hasAssetId || String(resolved.tableName || '').trim()) {
      const payload = await requestRemote(assetResourcePath(resolved), {
        method: 'PUT',
        body: normalizedTable, exactCatalogIds: true,
        timeout: LONG_REQUEST_TIMEOUT,
      });
      return normalizeTable(normalizeDetail(payload));
    }

    const payload = await requestRemote('/assets/tables', {
      method: 'POST',
      body: normalizedTable, exactCatalogIds: true,
      timeout: LONG_REQUEST_TIMEOUT,
    });
    return normalizeTable(normalizeDetail(payload));
  }

  const names = normalizedTable.fields.map(field => field.name.trim().toLowerCase());
  if (new Set(names).size !== names.length) throw new Error('同一张表内字段名必须唯一（不区分大小写）');

  const assetId = positiveInteger(resolved.assetId);
  const oldName = assetId !== null
    ? MOCK_ASSET_ID_INDEX.get(assetId) || ''
    : String(resolved.tableName || '').trim();
  const overrides = readOverrides();
  const nextUpserts = { ...overrides.upserts };
  const nextDeleted = new Set(overrides.deletedNames);

  if (oldName && oldName !== normalizedTable.name) {
    delete nextUpserts[oldName];
    nextDeleted.add(oldName);
  }

  // Newly created Mock tables need the same stable identity as seeded tables.
  const id = assetId ?? MOCK_ASSET_IDS.get(oldName) ?? MOCK_ASSET_IDS.get(normalizedTable.name) ?? nextMockAssetId++;
  if (oldName && oldName !== normalizedTable.name) MOCK_ASSET_IDS.delete(oldName);
  MOCK_ASSET_IDS.set(normalizedTable.name, id);
  MOCK_ASSET_ID_INDEX.set(id, normalizedTable.name);
  normalizedTable.assetId = id;
  // TableEditor submits editable columns without IDs. Match the previous active
  // fields of this asset by name, including when the table itself was renamed.
  const current = oldName ? applyOverrides(MOCK_TABLES).find(row => row.name === oldName) : undefined;
  const previousIds = new Map(current?.fields.map(field => [
    field.name.trim().toLowerCase(), field.fieldId ?? MOCK_FIELD_IDS.get(`${oldName}:${field.name}`),
  ]));
  for (const field of normalizedTable.fields) {
    field.assetId = id;
    field.fieldId = previousIds.get(field.name.trim().toLowerCase()) ?? nextMockFieldId++;
  }
  nextUpserts[normalizedTable.name] = normalizedTable;
  nextDeleted.delete(normalizedTable.name);

  writeOverrides({
    upserts: nextUpserts,
    deletedNames: [...nextDeleted],
  });

  return normalizeTable(normalizedTable);
}

export async function deleteAssetTable(identity: AssetIdentity | string): Promise<void> {
  const resolved = normalizeAssetIdentity(identity);
  if (API_MODE === 'remote') {
    await requestRemote(assetResourcePath(resolved), {
      method: 'DELETE',
    });
    return;
  }

  const assetId = positiveInteger(resolved.assetId);
  const tableName = assetId !== null
    ? MOCK_ASSET_ID_INDEX.get(assetId) || ''
    : String(resolved.tableName || '').trim();
  const overrides = readOverrides();
  const nextUpserts = { ...overrides.upserts };
  delete nextUpserts[tableName];

  const nextDeleted = new Set(overrides.deletedNames);
  nextDeleted.add(tableName);
  const id = MOCK_ASSET_IDS.get(tableName);
  if (id !== undefined) {
    MOCK_ASSET_IDS.delete(tableName);
    MOCK_ASSET_ID_INDEX.delete(id);
  }

  writeOverrides({
    upserts: nextUpserts,
    deletedNames: [...nextDeleted],
  });
}

export async function resetAssetOverrides(): Promise<void> {
  resetMockAssetIds();
  nextMockFieldId = firstCustomFieldId;
  mockOverrides = { upserts: {}, deletedNames: [] };
}
