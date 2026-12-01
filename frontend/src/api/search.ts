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

import { requestRemote } from './http.ts';
import { LONG_REQUEST_TIMEOUT } from '../config/request.ts';
import { getMenus } from './menus.ts';
import { SEARCH_SCOPE_TO_MODULE } from '../config/portalSearch.ts';
import { DWM_TABLES, type MockDwmTable } from '../data/tables.ts';
import { WORD_ROOTS, type MockWordRoot } from '../data/roots.ts';
import { UPSTREAM_SYSTEMS, type MockUpstreamSystem } from '../data/upstreamSystems.ts';
import { INDICATORS, type MockIndicatorItem } from '../data/indicators.ts';
import { PUSH_SYSTEMS, type PushSystemItem, type PushJobItem } from '../data/pushSystems.ts';
import { REPORTS, type MockReportItem } from '../data/reports.ts';
import { API_ASSETS, type MockApiAsset } from '../data/apiAssets.ts';
import { MANUAL_CODE_TABLES, type MockManualCodeTable } from '../data/manualCodeTables.ts';

const API_MODE = (
  typeof import.meta !== 'undefined' && import.meta.env?.['VITE_API_MODE']
    ? String(import.meta.env['VITE_API_MODE'])
    : 'mock'
).trim().toLowerCase();

const SCOPE_ALL = 'all';
const SCOPE_ALIASES: Record<string, string> = { metric: 'indicator', push: 'downstream', apiAsset: 'api' };
const DEFAULT_LIMIT = 5;
const REMOTE_SEARCH_TIMEOUT_MS = LONG_REQUEST_TIMEOUT;
const RAG_RECOMMENDATIONS_TIMEOUT_MS = 12_000;

/** Matched-field entries per asset are capped, mirroring the remote provider. */
const ASSET_FIELD_MATCH_LIMIT = 3;
const ASSET_FIELD_MATCH_LABEL = '字段';

export interface MatchedFieldItem {
  label: string;
  value: string;
}

export interface SearchResultItem {
  id: string;
  title: string;
  subtitle: string;
  meta: string;
  module: string;
  ref: unknown;
  type: string;
  category: string;
  /** Canonical asset identity when the entity is an asset-backed result. */
  assetId?: number | null;
  fieldId?: number | null;
  matchedFields: MatchedFieldItem[];
}

export interface SearchResultGroup {
  type: string;
  label: string;
  module: string;
  /** Exact matched total for this group (not the number of returned items). */
  count: number;
  /** True when ``count`` exceeds ``items.length``, i.e. the group is truncated. */
  hasMore: boolean;
  items: SearchResultItem[];
}

export interface SearchResult {
  partial?: boolean;
  failedGroups?: string[];
  query: string;
  scope: string;
  groups: SearchResultGroup[];
  /** Sum of the per-group matched totals. */
  total: number;
  /** Compatibility alias for ``total``; still returned by the remote API. */
  estimatedTotal?: number;
  /** True when at least one group is truncated. */
  hasMore?: boolean;
  /** Original query when results were produced via synonym/alias expansion. */
  expandedFrom?: string;
  /** Synonym/alias terms that produced hits when exact matching returned zero results. */
  expandedTerms?: string[];
}

export type RagRecommendationStatus = 'disabled' | 'available' | 'degraded' | 'unavailable';

export interface RagRelatedTable {
  assetId: number;
  name: string;
  displayName: string;
  description: string;
  domain: string;
  layer: string;
}

export interface RagRecommendation {
  /** Owning DAP table identity for both table and field recommendations. */
  assetId: number;
  fieldId?: number | null;
  assetType: 'table' | 'field';
  name: string;
  displayName: string;
  description: string;
  domain: string;
  layer: string;
  relatedTable?: RagRelatedTable | null;
  /** Human-readable evidence only; retrieval scores are never presented as accuracy. */
  evidence: string[];
}

export type RagRecommendationReason =
  | 'disabled'
  | 'empty_query'
  | 'index_not_ready'
  | 'model_mismatch'
  | 'timeout'
  | 'visibility_unavailable'
  | 'service_unavailable'
  | 'service_unauthorized'
  | 'service_auth_not_configured'
  | 'invalid_response'
  | 'busy';

export interface RagRecommendationsResponse {
  query: string;
  status: RagRecommendationStatus;
  recommendations: RagRecommendation[];
  count: number;
  elapsedMs: number;
  reasonCode?: RagRecommendationReason | null;
}

export function disabledRagRecommendations(query: string): RagRecommendationsResponse {
  return {
    query: String(query || '').trim(),
    status: 'disabled',
    recommendations: [],
    count: 0,
    elapsedMs: 0,
    reasonCode: 'disabled',
  };
}

const RAG_RECOMMENDATION_STATUSES = new Set<string>([
  'disabled',
  'available',
  'degraded',
  'unavailable',
]);
const RAG_RECOMMENDATION_REASONS = new Set<string>([
  'disabled',
  'empty_query',
  'index_not_ready',
  'model_mismatch',
  'timeout',
  'visibility_unavailable',
  'service_unavailable',
  'service_unauthorized',
  'service_auth_not_configured',
  'invalid_response',
  'busy',
]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isRelatedTable(value: unknown): value is RagRelatedTable {
  return isRecord(value)
    && Number.isInteger(value['assetId'])
    && Number(value['assetId']) > 0
    && ['name', 'displayName', 'description', 'domain', 'layer'].every(
      (key) => typeof value[key] === 'string',
    );
}

function isRecommendation(value: unknown): value is RagRecommendation {
  if (!isRecord(value)) return false;
  const assetId = value['assetId'];
  const fieldId = value['fieldId'];
  const relatedTable = value['relatedTable'];
  const isField = value['assetType'] === 'field';
  if (
    !Number.isInteger(assetId)
    || Number(assetId) <= 0
    || (value['assetType'] !== 'table' && !isField)
    || !['name', 'displayName', 'description', 'domain', 'layer'].every(
      (key) => typeof value[key] === 'string',
    )
    || !Array.isArray(value['evidence'])
    || !value['evidence'].every((item) => typeof item === 'string')
    || (fieldId !== undefined && fieldId !== null && (!Number.isInteger(fieldId) || Number(fieldId) <= 0))
    || (relatedTable !== undefined && relatedTable !== null && !isRelatedTable(relatedTable))
  ) {
    return false;
  }
  if (isField) {
    return Number.isInteger(fieldId)
      && Number(fieldId) > 0
      && isRelatedTable(relatedTable)
      && relatedTable.assetId === assetId;
  }
  return fieldId === undefined || fieldId === null;
}

export function parseRagRecommendationsResponse(
  value: unknown,
  expectedQuery: string,
): RagRecommendationsResponse {
  if (!isRecord(value)) throw new Error('Invalid RAG recommendations response.');
  const recommendations = value['recommendations'];
  const status = value['status'];
  const reasonCode = value['reasonCode'];
  if (
    value['query'] !== expectedQuery
    || typeof status !== 'string'
    || !RAG_RECOMMENDATION_STATUSES.has(status)
    || !Array.isArray(recommendations)
    || recommendations.length > 20
    || !recommendations.every(isRecommendation)
    || !Number.isInteger(value['count'])
    || Number(value['count']) !== recommendations.length
    || typeof value['elapsedMs'] !== 'number'
    || !Number.isFinite(value['elapsedMs'])
    || value['elapsedMs'] < 0
    || (reasonCode !== undefined && reasonCode !== null
      && (typeof reasonCode !== 'string' || !RAG_RECOMMENDATION_REASONS.has(reasonCode)))
    || ((status === 'disabled' || status === 'unavailable') && recommendations.length > 0)
    || (status === 'disabled' && reasonCode !== 'disabled')
    || (status === 'degraded' && reasonCode == null)
  ) {
    throw new Error('Invalid RAG recommendations response.');
  }
  return value as unknown as RagRecommendationsResponse;
}

export async function getRagRecommendations(query: string): Promise<RagRecommendationsResponse> {
  const keyword = String(query || '').trim();
  if (API_MODE === 'remote') {
    const response = await requestRemote<unknown>('/search/recommendations', {
      params: { q: keyword },
      timeout: RAG_RECOMMENDATIONS_TIMEOUT_MS,
      suppressUnauthorizedEvent: true,
    });
    return parseRagRecommendationsResponse(response, keyword);
  }
  // The mock app has no RAG capability. Do not invent sample AI output.
  return disabledRagRecommendations(keyword);
}

export async function unifiedSearch(
  query: string,
  scope = SCOPE_ALL,
  limit = DEFAULT_LIMIT,
): Promise<SearchResult> {
  const keyword = String(query || '').trim();
  const normalizedScope = SCOPE_ALIASES[scope] || scope || SCOPE_ALL;

  if (API_MODE === 'remote') {
    return requestRemote<SearchResult>('/search', {
      params: { q: keyword, scope: normalizedScope, limit },
      timeout: REMOTE_SEARCH_TIMEOUT_MS,
    });
  }
  return mockSearch(keyword, normalizedScope, limit);
}

function makeItem(
  type: string,
  category: string,
  module: string,
  id: string,
  title: string,
  subtitle: string,
  meta: string,
  ref: unknown,
  matchedFields: MatchedFieldItem[] = [],
): SearchResultItem {
  return { id, title, subtitle, meta, module, ref, type, category, matchedFields };
}

function toSearchString(value: unknown): string {
  return String(value ?? '').toLowerCase();
}

interface EntityField<T> {
  label: string;
  getValue: (row: T) => unknown;
}

function findFirstMatch<T>(row: T, fields: readonly EntityField<T>[], needle: string): MatchedFieldItem | null {
  for (const field of fields) {
    const value = String(field.getValue(row) ?? '');
    if (value.toLowerCase().includes(needle)) {
      return { label: field.label, value };
    }
  }
  return null;
}

interface SearchEntity {
  type: string;
  label: string;
  module: string;
  search: (needle: string, limit: number) => { count: number; items: SearchResultItem[] };
}

function createSearchEntity<T>(
  type: string,
  label: string,
  module: string,
  source: () => readonly T[],
  fields: readonly EntityField<T>[],
  map: (row: T, matchedFields: MatchedFieldItem[]) => SearchResultItem,
): SearchEntity {
  return {
    type,
    label,
    module,
    search(needle: string, limit: number) {
      const matched = source().flatMap((row) => {
        const firstMatch = findFirstMatch(row, fields, needle);
        return firstMatch ? [{ row, matchedFields: [firstMatch] }] : [];
      });
      return {
        count: matched.length,
        items: matched.slice(0, limit).map(({ row, matchedFields }) => map(row, matchedFields)),
      };
    },
  };
}

interface FieldSearchRow {
  name: string;
  cn: string;
  table: string;
  tableCn: string;
  owner: string;
}

interface PushJobSearchRow extends PushJobItem {
  system?: PushSystemItem | undefined;
}

const ASSET_TABLE_FIELDS: readonly EntityField<MockDwmTable>[] = [
  { label: '资产表', getValue: (row) => row.name },
  { label: '资产中文名', getValue: (row) => row.cn },
  { label: '主题域', getValue: (row) => row.domain },
  { label: 'Schema', getValue: (row) => row.schema },
  { label: '分层', getValue: (row) => row.layer },
  { label: '负责人', getValue: (row) => row.owner },
  { label: '描述', getValue: (row) => row.desc },
  { label: '粒度', getValue: (row) => row.grain },
  { label: '周期', getValue: (row) => row.cycle },
];

function mapAssetItem(
  row: MockDwmTable,
  matchedFields: MatchedFieldItem[],
): SearchResultItem {
  return makeItem(
    'asset',
    '资产',
    'dwm',
    row.name,
    row.name || '',
    row.cn || '',
    [row.domain, row.layer, row.schema, row.owner, row.grain, row.desc].filter(Boolean).join(' / '),
    row.name,
    matchedFields,
  );
}

/**
 * Active asset fields recall the owning asset, mirroring the backend
 * `p_asset_field` field match (name / Chinese name). The asset itself is only
 * returned once, no matter how many of its fields match.
 */
function matchAssetFields(row: MockDwmTable, needle: string): MatchedFieldItem[] {
  const matches: MatchedFieldItem[] = [];
  for (const field of row.fields || []) {
    const name = String(field.name || '');
    const cn = String(field.cn || '');
    if (!name.toLowerCase().includes(needle) && !cn.toLowerCase().includes(needle)) continue;
    matches.push({ label: ASSET_FIELD_MATCH_LABEL, value: `${name} ${cn}`.trim() });
    if (matches.length >= ASSET_FIELD_MATCH_LIMIT) break;
  }
  return matches;
}

const assetSearchEntity: SearchEntity = {
  type: 'asset',
  label: '资产',
  module: 'dwm',
  search(needle: string, limit: number) {
    const matched = DWM_TABLES.flatMap((row) => {
      const tableMatch = findFirstMatch(row, ASSET_TABLE_FIELDS, needle);
      const fieldMatches = matchAssetFields(row, needle);
      if (!tableMatch && fieldMatches.length === 0) return [];
      return [{
        row,
        matchedFields: tableMatch ? [tableMatch, ...fieldMatches] : fieldMatches,
      }];
    });
    return {
      count: matched.length,
      items: matched
        .slice(0, limit)
        .map(({ row, matchedFields }) => mapAssetItem(row, matchedFields)),
    };
  },
};

const MOCK_ENTITIES: readonly SearchEntity[] = [
  assetSearchEntity,
  createSearchEntity<MockUpstreamSystem>(
    'system',
    '系统',
    'upstream',
    () => UPSTREAM_SYSTEMS,
    [
      { label: '系统简称', getValue: (row) => row.abbr },
      { label: '系统名称', getValue: (row) => row.name },
      { label: '系统编码', getValue: (row) => row.id },
      { label: '负责人', getValue: (row) => row.owner },
      { label: '归属部门', getValue: (row) => row.dept },
      { label: '系统描述', getValue: (row) => row.desc },
      { label: '主机', getValue: (row) => row.host },
      { label: '数据库', getValue: (row) => row.db },
      { label: 'Schema', getValue: (row) => row.schema },
    ],
    (row, matchedFields) =>
      makeItem(
        'system',
        '系统',
        'upstream',
        row.id,
        row.abbr || row.name || '',
        row.name || '',
        row.owner || '',
        row.id,
        matchedFields,
      ),
  ),
  createSearchEntity<FieldSearchRow>(
    'field',
    '字段',
    'mapping',
    () =>
      DWM_TABLES.flatMap((table) =>
        (table.fields || []).map((field) => ({
          name: field.name,
          cn: field.cn,
          table: table.name,
          tableCn: table.cn,
          owner: table.owner,
        })),
      ),
    [
      { label: '源字段', getValue: (row) => row.name },
      { label: '字段注释', getValue: (row) => row.cn },
      { label: '源表', getValue: (row) => row.table },
      { label: '源表中文名', getValue: (row) => row.tableCn },
      { label: '负责人', getValue: (row) => row.owner },
    ],
    (row, matchedFields) =>
      makeItem(
        'field',
        '字段',
        'mapping',
        `${row.table}.${row.name}`,
        row.name || '',
        row.cn || '',
        row.table || '',
        row.table,
        matchedFields,
      ),
  ),
  createSearchEntity<MockWordRoot>(
    'root',
    '词根',
    'root',
    () => WORD_ROOTS,
    [
      { label: '词根缩写', getValue: (row) => row.abbr },
      { label: '英文名', getValue: (row) => row.en },
      { label: '中文名', getValue: (row) => row.cn },
      { label: '分类', getValue: (row) => row.cat },
      { label: '说明', getValue: (row) => row.desc },
    ],
    (row, matchedFields) =>
      makeItem(
        'root',
        '词根',
        'root',
        row.abbr,
        row.abbr || '',
        row.cn || row.en || '',
        row.cat || '',
        row.abbr,
        matchedFields,
      ),
  ),
  createSearchEntity<MockIndicatorItem>(
    'indicator',
    '指标',
    'indicator',
    () => INDICATORS,
    [
      { label: '指标ID', getValue: (row) => row.id },
      { label: '指标名称', getValue: (row) => row.name },
      { label: '业务含义', getValue: (row) => row.meaning },
      { label: '结果表', getValue: (row) => row.resultTableName },
      { label: '结果字段', getValue: (row) => row.resultFieldName },
      { label: '口径', getValue: (row) => row.caliber },
      { label: '路径', getValue: (row) => row.path },
      { label: '维护人', getValue: (row) => row.registrar },
    ],
    (row, matchedFields) =>
      makeItem(
        'indicator',
        '指标',
        'indicator',
        row.id,
        row.id || '',
        row.name || '',
        row.meaning || '',
        row.id,
        matchedFields,
      ),
  ),
  createSearchEntity<PushJobSearchRow>(
    'downstream',
    '下游推送',
    'push',
    () =>
      PUSH_SYSTEMS.flatMap((system) =>
        (system.jobs || []).map((job) => ({ ...job, system } as PushJobSearchRow)),
      ),
    [
      { label: '系统编码', getValue: (row) => row.system?.id },
      { label: '系统简称', getValue: (row) => row.system?.abbr },
      { label: '系统名称', getValue: (row) => row.system?.name },
      { label: '主机', getValue: (row) => row.system?.host },
      { label: '联系人', getValue: (row) => row.system?.downstreamContact },
      { label: '作业名称', getValue: (row) => row.cn },
      { label: '作业编码', getValue: (row) => row.id },
      { label: '源路径', getValue: (row) => row.sourcePath },
      { label: '源文件名', getValue: (row) => row.sourceFileName },
      { label: '目标路径', getValue: (row) => row.targetPath },
      { label: '目标文件名', getValue: (row) => row.targetFileName },
      { label: '负责人', getValue: (row) => row.system?.dataDeveloperContact },
      { label: '作业描述', getValue: (row) => row.desc },
    ],
    (row, matchedFields) =>
      makeItem(
        'downstream',
        '下游推送',
        'push',
        `${row.system?.id || ''}.${row.id}`,
        row.cn || row.id || '',
        row.system?.name || row.system?.id || '',
        [row.sourceFileName, row.targetFileName, row.targetPath || row.sourcePath].filter(Boolean).join(' / '),
        { systemId: row.system?.id, jobId: row.id },
        matchedFields,
      ),
  ),
  createSearchEntity<MockReportItem>(
    'report',
    '报表',
    'report',
    () => REPORTS,
    [
      { label: '报表编码', getValue: (row) => row.code },
      { label: '报表名称', getValue: (row) => row.name },
      { label: '报表别名', getValue: (row) => row.alias },
      { label: '报表类型', getValue: (row) => row.type },
      { label: '主题域', getValue: (row) => row.domain },
      { label: '用途', getValue: (row) => row.purpose },
      { label: '归属部门', getValue: (row) => row.ownerDept },
      { label: '负责人', getValue: (row) => row.ownerName },
      { label: '维护人', getValue: (row) => row.maintainerName },
    ],
    (row, matchedFields) =>
      makeItem(
        'report',
        '报表',
        'report',
        row.code,
        row.code || '',
        row.name || row.alias || '',
        [row.type, row.ownerDept, row.ownerName].filter(Boolean).join(' / '),
        row.code,
        matchedFields,
      ),
  ),
  createSearchEntity<MockApiAsset>(
    'api',
    'API',
    'apiAsset',
    () => API_ASSETS,
    [
      { label: 'API编码', getValue: (row) => row.code },
      { label: 'API名称', getValue: (row) => row.name },
      { label: '路径', getValue: (row) => row.path },
      { label: '方法', getValue: (row) => row.method },
      { label: '描述', getValue: (row) => row.description },
      { label: '归属部门', getValue: (row) => row.ownerDept },
      { label: '负责人', getValue: (row) => row.ownerName },
      { label: '维护人', getValue: (row) => row.maintainerName },
    ],
    (row, matchedFields) =>
      makeItem(
        'api',
        'API',
        'apiAsset',
        row.code,
        row.code || '',
        row.name || '',
        [row.method, row.path, row.ownerName].filter(Boolean).join(' / '),
        row.code,
        matchedFields,
      ),
  ),
  createSearchEntity<MockManualCodeTable>(
    'codeTable',
    '码值表',
    'codeTable',
    () => MANUAL_CODE_TABLES,
    [
      { label: '表编码', getValue: (row) => row.tableCode },
      { label: '表名称', getValue: (row) => row.tableName },
      { label: '样式', getValue: (row) => row.style },
      { label: '负责人', getValue: (row) => row.owner },
      { label: '说明', getValue: (row) => row.remark },
    ],
    (row, matchedFields) =>
      makeItem(
        'codeTable',
        '码值表',
        'codeTable',
        row.tableCode,
        row.tableCode || '',
        row.tableName || '',
        [row.style, row.owner].filter(Boolean).join(' / '),
        row.tableCode,
        matchedFields,
      ),
  ),
];

async function getEnabledMenuCodes(): Promise<Set<string>> {
  const menus = await getMenus();
  return new Set(
    (Array.isArray(menus) ? menus : [])
      .filter((item) => item?.status !== 'disabled')
      .map((item) => String(item.code || '').trim())
      .filter(Boolean),
  );
}

async function mockSearch(keyword: string, scope: string, limit: number): Promise<SearchResult> {
  if (!keyword) {
    return { query: '', scope, groups: [], total: 0 };
  }

  const enabledMenuCodes = await getEnabledMenuCodes();
  return buildMockSearchResult(keyword, scope, limit, enabledMenuCodes);
}

const MOCK_SEARCH_SYNONYM_GROUPS: ReadonlyArray<{ kind: 'synonym' | 'alias'; terms: readonly string[] }> = [
  { kind: 'synonym', terms: ['用户', '会员', '客户', '顾客', 'member', 'customer', 'user'] },
  { kind: 'alias', terms: ['gmv', '销售额', '销售总额', '成交额', 'gross_sales_amount', 'sales_amount'] },
  { kind: 'alias', terms: ['aov', '客单价', '平均客单价', 'avg_order_amount'] },
  { kind: 'alias', terms: ['cvr', '转化率', '活动转化率', 'conversion_rate'] },
  { kind: 'alias', terms: ['sku', 'spu', '商品', '货品', 'product'] },
  { kind: 'synonym', terms: ['库存', '存货', '可售库存', 'stock', 'inventory'] },
  { kind: 'synonym', terms: ['订单', '交易单', 'order', 'trade'] },
  { kind: 'synonym', terms: ['门店', '店铺', '商铺', 'store', 'pos'] },
  { kind: 'synonym', terms: ['履约', '物流', '配送', '包裹', 'fulfillment', 'delivery', 'package'] },
  { kind: 'synonym', terms: ['售后', '退货', '退款', 'return', 'refund', 'service'] },
  { kind: 'synonym', terms: ['营销', '活动', '促销', '优惠券', 'marketing', 'campaign'] },
];

function expandMockQuery(raw: string): { kind: 'synonym' | 'alias'; label: string; terms: string[] } | null {
  const lowered = toSearchString(raw);
  if (!lowered) return null;
  let kind: 'synonym' | 'alias' | null = null;
  const seen = new Set<string>([lowered]);
  const terms: string[] = [];
  for (const group of MOCK_SEARCH_SYNONYM_GROUPS) {
    if (!group.terms.some((term) => term.toLowerCase() === lowered)) continue;
    if (!kind) kind = group.kind;
    for (const term of group.terms) {
      const key = term.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      terms.push(term);
      if (terms.length >= 6) break;
    }
    if (terms.length >= 6) break;
  }
  if (!terms.length) return null;
  const resolvedKind = kind || 'synonym';
  return {
    kind: resolvedKind,
    label: resolvedKind === 'alias' ? '别名扩展' : '同义词扩展',
    terms,
  };
}

/**
 * Pure mock search used by the API mode and by contract tests. It mirrors the
 * remote group contract: ``count`` is the matched total, ``items`` is the
 * current page, and ``hasMore`` reports truncation.
 */
export function buildMockSearchResult(
  keyword: string,
  scope: string,
  limit: number,
  enabledMenuCodes: ReadonlySet<string>,
): SearchResult {
  if (!keyword) {
    return { query: '', scope, groups: [], total: 0 };
  }

  const needle = toSearchString(keyword);
  const safeLimit = Math.min(Math.max(Number(limit) || DEFAULT_LIMIT, 1), 50);
  const entities = (
    scope === SCOPE_ALL ? MOCK_ENTITIES : MOCK_ENTITIES.filter((entity) => entity.type === scope)
  ).filter((entity) => {
    const moduleKey = SEARCH_SCOPE_TO_MODULE[entity.type as keyof typeof SEARCH_SCOPE_TO_MODULE] || entity.module;
    return enabledMenuCodes.has(moduleKey);
  });

  const groups: SearchResultGroup[] = entities.map((entity) => {
    const { count, items } = entity.search(needle, safeLimit);
    return {
      type: entity.type,
      label: entity.label,
      module: entity.module,
      count,
      hasMore: count > items.length,
      items,
    };
  });

  let visibleGroups = scope === SCOPE_ALL ? groups.filter((group) => group.count > 0) : groups;
  let total = visibleGroups.reduce((sum, group) => sum + group.count, 0);
  let expandedFrom: string | undefined;
  let expandedTerms: string[] | undefined;

  if (total === 0) {
    const expansion = expandMockQuery(keyword);
    if (expansion) {
      const mergedByType = new Map<string, { group: SearchResultGroup; seen: Set<string> }>();
      for (const entity of entities) {
        mergedByType.set(entity.type, {
          group: {
            type: entity.type,
            label: entity.label,
            module: entity.module,
            count: 0,
            hasMore: false,
            items: [],
          },
          seen: new Set<string>(),
        });
      }
      const usedTerms: string[] = [];
      for (const term of expansion.terms) {
        let termHit = false;
        for (const entity of entities) {
          const { count, items } = entity.search(toSearchString(term), safeLimit);
          if (count <= 0) continue;
          termHit = true;
          const bucket = mergedByType.get(entity.type);
          if (!bucket) continue;
          for (const item of items) {
            const key = `${item.type}:${item.id}`;
            if (bucket.seen.has(key)) continue;
            bucket.seen.add(key);
            if (bucket.group.items.length < safeLimit) {
              bucket.group.items.push({
                ...item,
                matchedFields: [
                  { label: expansion.label, value: `${keyword} → ${term}` },
                  ...(item.matchedFields || []),
                ],
              });
            } else {
              bucket.group.hasMore = true;
            }
          }
          if (count > items.length) bucket.group.hasMore = true;
          bucket.group.count = Math.max(
            bucket.seen.size,
            bucket.group.count + Math.max(0, count - items.length),
          );
        }
        if (termHit && !usedTerms.includes(term)) usedTerms.push(term);
      }
      const expandedAllGroups = entities.map((entity) => {
        const g = mergedByType.get(entity.type)!.group;
        return { ...g, hasMore: g.hasMore || g.count > g.items.length };
      });
      const expandedVisible = scope === SCOPE_ALL
        ? expandedAllGroups.filter((group) => group.count > 0)
        : expandedAllGroups;
      const expandedTotal = expandedVisible.reduce((sum, group) => sum + group.count, 0);
      if (expandedTotal > 0) {
        visibleGroups = expandedVisible;
        total = expandedTotal;
        expandedFrom = keyword;
        expandedTerms = usedTerms;
      }
    }
  }

  const hasMore = visibleGroups.some((group) => group.hasMore);

  return {
    query: keyword,
    scope,
    groups: visibleGroups,
    total,
    estimatedTotal: total,
    hasMore,
    ...(expandedFrom && expandedTerms ? { expandedFrom, expandedTerms } : {}),
  };
}
