/// <reference types="vite/client" />
import { API_MODE } from "../config/apiMode.ts";
import { ManualCodeTableClientError } from './manualCodeTableClientError.ts';
import { requestRemote } from './http.ts';
import { parseCollectionResponse } from './collectionResponse.ts';
import { PARAM_DICT_CATEGORIES } from '../data/paramDicts.ts';
import { MANUAL_CODE_TABLES, type MockManualCodeTable } from '../data/manualCodeTables.ts';

let mockItems: MockManualCodeTable[] = structuredClone(MANUAL_CODE_TABLES as MockManualCodeTable[]);

const clone = <T>(value: T): T => structuredClone(value);
const nowText = (): string => new Date().toISOString().slice(0, 19).replace('T', ' ');

function detail<T>(payload: unknown): T {
  const record = payload as Record<string, unknown> | null | undefined;
  return (record?.['data'] ? record['data'] : payload) as T;
}

const MANUAL_CODE_TABLE_STATUS_VALUES: ReadonlySet<string> = new Set(['enabled', 'disabled']);

export interface ManualCodeTablePayload extends Omit<MockManualCodeTable, 'id' | 'updatedAt'> {
  id?: string | undefined;
  updatedAt?: string | undefined;
}

function normalizeManualCodeTablePayload(payload: ManualCodeTablePayload): ManualCodeTablePayload {
  const normalized = { ...clone(payload), status: String(payload?.status || 'enabled').trim().toLowerCase() };
  if (!MANUAL_CODE_TABLE_STATUS_VALUES.has(normalized.status)) {
    throw new ManualCodeTableClientError("client.tableStatus", '码值表状态仅支持启用或禁用');
  }
  return normalized;
}

function normalizeManualCodeTableStatus(status: unknown): string {
  const normalized = String(status || '').trim().toLowerCase();
  if (!MANUAL_CODE_TABLE_STATUS_VALUES.has(normalized)) {
    throw new ManualCodeTableClientError("client.tableStatus", '码值表状态仅支持启用或禁用');
  }
  return normalized;
}

export interface ManualCodeTableFilterParams {
  keyword?: string | undefined;
  style?: string | undefined;
  status?: string | undefined;
  [key: string]: unknown;
}

export interface ManualCodeTableFacets {
  styleTotal: number;
  styles: Record<string, number>;
  statusTotal: number;
  statuses: { enabled: number; disabled: number };
}

export interface ManualCodeTablePage {
  items: MockManualCodeTable[];
  total: number;
  page: number;
  pageSize: number;
  stats: { total: number; enabled: number; disabled: number; styleCount: number; bound?: number; legacy?: number; standards?: number };
  facets: ManualCodeTableFacets;
}

export interface ManualCodeValue {
  id: string;
  code: string;
  label: string;
  description: string;
  status: string;
  updatedAt: string;
}

export interface ManualCodeValuePayload {
  code: string;
  label: string;
  description: string;
  status: string;
}

export interface ManualCodeValuePage {
  items: ManualCodeValue[];
  total: number;
  page: number;
  pageSize: number;
  stats: { total: number };
}

export interface ManualCodeValueFilterParams {
  keyword?: string | undefined;
  status?: string | undefined;
}

const protectedMockCodes = new Set([
  ...PARAM_DICT_CATEGORIES.map((category) => category.code),
  'RAG_SEARCH_CONFIG', 'AI_LLM_QUOTA_CONFIG', 'SITE_BRANDING_CONFIG', 'HOME_RECOMMENDATION_GROUPS',
  'ORDER_STATUS', 'CHANNEL_CODE', 'MEMBER_LEVEL', 'PRODUCT_STATUS', 'RETURN_REASON', 'PAYMENT_METHOD',
  'DATA_LAYER', 'INDICATOR_STATUS', 'SYSTEM_TYPE', 'USER_STATUS',
]);

const mockCodeValues: Record<string, ManualCodeValue[]> = {
  '1': ([
    ['PENDING', '待支付', '订单已创建待支付'],
    ['PAID', '已支付', '订单已支付待发货'],
    ['SHIPPED', '已发货', '订单已发货运输中'],
    ['COMPLETED', '已完成', '订单已签收完成'],
    ['CANCELED', '已取消', '订单已取消'],
    ['AFTER_SALE', '售后中', '订单处于售后流程'],
  ] as const).map(([code, label, description], index) => ({
    id: String(index + 1), code, label, description, status: 'enabled', updatedAt: '',
  })),
};
const MANUAL_CODE_VALUE_STATUS_VALUES: ReadonlySet<string> = new Set(['enabled', 'disabled']);
const MANUAL_CODE_VALUE_CODE_RE = /^[A-Za-z][A-Za-z0-9_]{0,63}$/;

function normalizeManualCodeValuePayload(payload: ManualCodeValuePayload): ManualCodeValuePayload {
  const normalized: ManualCodeValuePayload = {
    code: String(payload?.code || '').trim().toUpperCase(),
    label: String(payload?.label || '').trim(),
    description: String(payload?.description || '').trim(),
    status: String(payload?.status || 'enabled').trim().toLowerCase(),
  };
  if (!MANUAL_CODE_VALUE_CODE_RE.test(normalized.code)) throw new ManualCodeTableClientError("client.entryCode", '条目编码格式无效');
  if (!normalized.label) throw new ManualCodeTableClientError("validation.entryName", '条目名称不能为空');
  if (normalized.label.length > 128) throw new ManualCodeTableClientError("validation.entryNameLength", '条目名称不能超过 128 个字符');
  if (normalized.description.length > 512) throw new ManualCodeTableClientError("validation.entryDescriptionLength", '条目说明不能超过 512 个字符');
  if (!MANUAL_CODE_VALUE_STATUS_VALUES.has(normalized.status)) throw new ManualCodeTableClientError("client.entryStatus", '条目状态仅支持启用或禁用');
  return normalized;
}

function normalizeManualCodeValue(payload: unknown): ManualCodeValue {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) throw new ManualCodeTableClientError("client.entryResponse", '码值条目接口返回格式无效');
  const record = payload as Record<string, unknown>;
  const status = String(record['status'] || '').trim().toLowerCase();
  if (!MANUAL_CODE_VALUE_STATUS_VALUES.has(status)) throw new ManualCodeTableClientError("client.entryStatusResponse", '码值条目状态无效');
  const id = String(record['id'] || '').trim();
  const code = String(record['code'] || '').trim();
  const label = String(record['label'] || '').trim();
  if (!id || !code || !label) throw new ManualCodeTableClientError("client.missingFields", '码值条目接口缺少必要字段');
  return {
    id,
    code,
    label,
    description: String(record['description'] || '').trim(),
    status,
    updatedAt: String(record['updatedAt'] || '').trim(),
  };
}

function normalizeManualCodeValueDetail(payload: unknown): ManualCodeValue {
  const record = payload as Record<string, unknown> | null | undefined;
  return normalizeManualCodeValue(record?.['data'] || payload);
}

function requireMockTable(tableId: string): MockManualCodeTable {
  const item = mockItems.find((current) => current.id === String(tableId));
  if (!item) throw new ManualCodeTableClientError("client.missingTable", `码值表不存在：${tableId}`, tableId);
  return item;
}

function requireWritableMockCode(code: string): void {
  if (protectedMockCodes.has(code)) throw new ManualCodeTableClientError("client.protected", '门户参数、专属配置和历史共享码值仅供兼容读取');
}

function mockValuesForTable(tableId: string): ManualCodeValue[] {
  requireMockTable(tableId);
  return mockCodeValues[String(tableId)] || [];
}

export function normalizeCollection(payload: unknown): MockManualCodeTable[] {
  try {
    return parseCollectionResponse<MockManualCodeTable>(payload, '码值表列表');
  } catch (error) {
    if (!(error instanceof Error)) throw error;
    throw new ManualCodeTableClientError("client.collection", error.message);
  }
}

export function getMockManualCodeTableReadinessCounts(): { numerator: number; denominator: number } {
  const enabled = mockItems.filter((item) => item.status === 'enabled');
  const numerator = enabled.filter(
    (item) => String(item.owner || '').trim() !== '' && String(item.remark || '').trim() !== '',
  ).length;
  return { numerator, denominator: enabled.length };
}

export async function exportManualCodeTablesCsv(
  filters: ManualCodeTableFilterParams = {},
  governance = false,
): Promise<string | null> {
  if (API_MODE !== 'remote') return null;
  const payload = await requestRemote<unknown>(governance ? '/manual-code-tables/registrations/export' : '/manual-code-tables/export', { params: filters });
  if (typeof payload !== 'string') throw new ManualCodeTableClientError("client.export", '码值表导出接口返回格式无效');
  return payload;
}

export async function getManualCodeTablePage(
  filters: ManualCodeTableFilterParams = {},
  page = 1,
  pageSize = 20,
  governance = false,
  signal?: AbortSignal,
): Promise<ManualCodeTablePage> {
  const normalizedPageSize = Math.max(1, Number(pageSize) || 20);
  const normalizedPage = Math.max(1, Number(page) || 1);
  if (API_MODE === 'remote') {
    const payload = await requestRemote<unknown>(governance ? '/manual-code-tables/registrations/page' : '/manual-code-tables/page', {
      exactCatalogIds: governance,
      params: { ...filters, page: normalizedPage, pageSize: normalizedPageSize }, signal,
    });
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) throw new ManualCodeTableClientError("client.page", '码值表分页接口返回格式无效');
    const record = payload as Record<string, unknown>;
    const stats = record['stats'];
    const facets = record['facets'];
    if (!Array.isArray(record['items']) || !Number.isSafeInteger(record['total']) || Number(record['total']) < 0 ||
      !Number.isSafeInteger(record['page']) || Number(record['page']) < 1 ||
      !Number.isSafeInteger(record['pageSize']) || Number(record['pageSize']) < 1 ||
      !stats || typeof stats !== 'object' || Array.isArray(stats) ||
      !facets || typeof facets !== 'object' || Array.isArray(facets)) throw new ManualCodeTableClientError("client.page", '码值表分页接口返回格式无效');
    const statRecord = stats as Record<string, unknown>;
    const facetRecord = facets as Record<string, unknown>;
    const statusCounts = facetRecord['statuses'];
    const styleCounts = facetRecord['styles'];
    const statKeys = ['total', 'enabled', 'disabled', 'styleCount'] as const;
    for (const key of statKeys) {
      if (!Number.isSafeInteger(statRecord[key]) || Number(statRecord[key]) < 0) throw new ManualCodeTableClientError("client.stats", '码值表统计接口返回格式无效');
    }
    if (!Number.isSafeInteger(facetRecord['styleTotal']) || Number(facetRecord['styleTotal']) < 0 ||
      !Number.isSafeInteger(facetRecord['statusTotal']) || Number(facetRecord['statusTotal']) < 0 ||
      !styleCounts || typeof styleCounts !== 'object' || Array.isArray(styleCounts) ||
      !statusCounts || typeof statusCounts !== 'object' || Array.isArray(statusCounts)) throw new ManualCodeTableClientError("client.facets", '码值表筛选统计返回格式无效');
    const styles: Record<string, number> = {};
    for (const [key, value] of Object.entries(styleCounts as Record<string, unknown>)) {
      if (!Number.isSafeInteger(value) || Number(value) < 0) throw new ManualCodeTableClientError("client.facets", '码值表筛选统计返回格式无效');
      styles[key] = Number(value);
    }
    const statusRecord = statusCounts as Record<string, unknown>;
    for (const key of ['enabled', 'disabled'] as const) {
      if (!Number.isSafeInteger(statusRecord[key]) || Number(statusRecord[key]) < 0) throw new ManualCodeTableClientError("client.facets", '码值表筛选统计返回格式无效');
    }
    return {
      items: normalizeCollection(record['items']).map(item => {
        if (!item || typeof item.id !== 'string' || !item.id.trim()) {
          throw new ManualCodeTableClientError("client.page", '码值表分页接口返回格式无效');
        }
        return item;
      }),
      total: Number(record['total']),
      page: Number(record['page']),
      pageSize: Number(record['pageSize']),
      stats: {
        total: Number(statRecord['total']),
        enabled: Number(statRecord['enabled']),
        disabled: Number(statRecord['disabled']),
        styleCount: Number(statRecord['styleCount']),
        ...(governance ? { bound: Number(statRecord['bound']), legacy: Number(statRecord['legacy']), standards: Number(statRecord['standards']) } : {}),
      },
      facets: {
        styleTotal: Number(facetRecord['styleTotal']),
        styles,
        statusTotal: Number(facetRecord['statusTotal']),
        statuses: { enabled: Number(statusRecord['enabled']), disabled: Number(statusRecord['disabled']) },
      },
    };
  }
  const all = await getManualCodeTables(filters);
  all.sort((left, right) => right.updatedAt.localeCompare(left.updatedAt) || left.tableCode.localeCompare(right.tableCode) || left.id.localeCompare(right.id));
  const lastPage = Math.max(1, Math.ceil(all.length / normalizedPageSize));
  const currentPage = Math.min(normalizedPage, lastPage);
  const keyword = String(filters.keyword || '').trim().toLowerCase();
  const queryItems = mockItems.filter((item) => !keyword ||
    [item.tableCode, item.tableName, item.owner, item.remark].some((value) => String(value || '').toLowerCase().includes(keyword)));
  const styleFacetItems = queryItems.filter((item) => !filters.status || item.status === filters.status);
  const statusFacetItems = queryItems.filter((item) => !filters.style || item.style === filters.style);
  const styleValues = [...new Set(['enum', 'dim', 'status', 'map', 'custom', ...mockItems.map((item) => item.style)])];
  return {
    items: all.slice((currentPage - 1) * normalizedPageSize, currentPage * normalizedPageSize),
    total: all.length,
    page: currentPage,
    pageSize: normalizedPageSize,
    stats: {
      total: mockItems.length,
      enabled: mockItems.filter((item) => item.status === 'enabled').length,
      disabled: mockItems.filter((item) => item.status === 'disabled').length,
      styleCount: new Set(mockItems.map((item) => item.style)).size,
    },
    facets: {
      styleTotal: styleFacetItems.length,
      styles: Object.fromEntries(styleValues.map((style) => [style, styleFacetItems.filter((item) => item.style === style).length])),
      statusTotal: statusFacetItems.length,
      statuses: {
        enabled: statusFacetItems.filter((item) => item.status === 'enabled').length,
        disabled: statusFacetItems.filter((item) => item.status === 'disabled').length,
      },
    },
  };
}

export async function getManualCodeTables(filters: ManualCodeTableFilterParams = {}): Promise<MockManualCodeTable[]> {
  if (API_MODE === 'remote') {
    const payload = await requestRemote<unknown>('/manual-code-tables', { params: filters });
    return normalizeCollection(payload);
  }
  const keyword = String(filters.keyword || '').trim().toLowerCase();
  return clone(
    mockItems.filter((item) => {
      if (filters.style && item.style !== filters.style) return false;
      if (filters.status && item.status !== filters.status) return false;
      if (!keyword) return true;
      return [item.tableCode, item.tableName, item.owner, item.remark].some((value) =>
        String(value || '').toLowerCase().includes(keyword),
      );
    }),
  );
}

export async function createManualCodeTable(payload: ManualCodeTablePayload): Promise<MockManualCodeTable> {
  const normalizedPayload = normalizeManualCodeTablePayload(payload);
  if (API_MODE === 'remote') {
    return detail<MockManualCodeTable>(
      await requestRemote('/manual-code-tables', { method: 'POST', body: normalizedPayload }),
    );
  }
  if (mockItems.some((item) => item.tableCode === normalizedPayload.tableCode)) {
    throw new ManualCodeTableClientError("client.duplicateTable", `码表编码已存在：${normalizedPayload.tableCode}`, normalizedPayload.tableCode);
  }
  requireWritableMockCode(normalizedPayload.tableCode);
  const id = String(Math.max(0, ...mockItems.map((item) => Number(item.id) || 0)) + 1);
  const item: MockManualCodeTable = {
    id,
    tableCode: normalizedPayload.tableCode,
    tableName: normalizedPayload.tableName,
    style: normalizedPayload.style,
    owner: normalizedPayload.owner,
    status: normalizedPayload.status,
    remark: normalizedPayload.remark,
    updatedAt: nowText(),
  };
  mockItems.unshift(item);
  return clone(item);
}

export async function updateManualCodeTable(
  id: string,
  payload: ManualCodeTablePayload,
): Promise<MockManualCodeTable> {
  const normalizedPayload = normalizeManualCodeTablePayload(payload);
  if (API_MODE === 'remote') {
    const saved = detail<MockManualCodeTable>(
      await requestRemote(`/manual-code-tables/${encodeURIComponent(id)}`, {
        method: 'PUT',
        body: normalizedPayload,
      }),
    );
    if (saved.id !== id) throw new ManualCodeTableClientError("client.page", '码值表分页接口返回格式无效');
    return saved;
  }
  if (mockItems.some((item) => item.id !== id && item.tableCode === normalizedPayload.tableCode)) {
    throw new ManualCodeTableClientError("client.duplicateTable", `码表编码已存在：${normalizedPayload.tableCode}`, normalizedPayload.tableCode);
  }
  const current = mockItems.find((item) => item.id === id);
  if (!current) throw new ManualCodeTableClientError("client.missingRegistration", `码表不存在：${id}`, id);
  if (current.tableCode !== normalizedPayload.tableCode) {
    requireWritableMockCode(current.tableCode);
    requireWritableMockCode(normalizedPayload.tableCode);
    if (mockValuesForTable(id).length) throw new ManualCodeTableClientError("client.tableHasEntries", '该码值表已有条目，不能修改表编码');
  }
  const item: MockManualCodeTable = {
    ...current,
    ...normalizedPayload,
    id: current.id,
    updatedAt: nowText(),
  };
  mockItems = mockItems.map((row) => (row.id === id ? item : row));
  return clone(item);
}

export async function updateManualCodeTableStatus(id: string, status: unknown): Promise<MockManualCodeTable> {
  const normalizedStatus = normalizeManualCodeTableStatus(status);
  if (API_MODE === 'remote') {
    const saved = detail<MockManualCodeTable>(
      await requestRemote(`/manual-code-tables/${encodeURIComponent(id)}/status`, {
        method: 'PATCH',
        body: { status: normalizedStatus },
      }),
    );
    if (saved.id !== id) throw new ManualCodeTableClientError("client.page", '码值表分页接口返回格式无效');
    return saved;
  }
  const current = mockItems.find((item) => item.id === id);
  if (!current) throw new ManualCodeTableClientError("client.missingRegistration", `码表不存在：${id}`, id);
  const item: MockManualCodeTable = { ...current, status: normalizedStatus, updatedAt: nowText() };
  mockItems = mockItems.map((row) => (row.id === id ? item : row));
  return clone(item);
}

export async function deleteManualCodeTable(id: string): Promise<void> {
  if (API_MODE === 'remote') {
    await requestRemote(`/manual-code-tables/${encodeURIComponent(id)}`, { method: 'DELETE' });
    return;
  }
  requireWritableMockCode(requireMockTable(id).tableCode);
  if (mockValuesForTable(id).length) throw new ManualCodeTableClientError("client.deleteEntriesFirst", '请先处理该表的码值条目，再删除码值表');
  mockItems = mockItems.filter((item) => item.id !== id);
}

export async function getManualCodeValuePage(
  tableId: string,
  filters: ManualCodeValueFilterParams = {},
  page = 1,
  pageSize = 20,
  signal?: AbortSignal,
): Promise<ManualCodeValuePage> {
  const normalizedPage = Math.max(1, Number(page) || 1);
  const normalizedPageSize = Math.max(1, Number(pageSize) || 20);
  if (API_MODE === 'remote') {
    const payload = await requestRemote<unknown>(`/manual-code-tables/${encodeURIComponent(tableId)}/items/page`, {
      params: { ...filters, page: normalizedPage, pageSize: normalizedPageSize }, signal,
    });
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) throw new ManualCodeTableClientError("client.entryPage", '码值条目分页接口返回格式无效');
    const record = payload as Record<string, unknown>;
    const stats = record['stats'];
    if (!Array.isArray(record['items']) || !Number.isSafeInteger(record['total']) || Number(record['total']) < 0 ||
      !Number.isSafeInteger(record['page']) || Number(record['page']) < 1 ||
      !Number.isSafeInteger(record['pageSize']) || Number(record['pageSize']) < 1 ||
      !stats || typeof stats !== 'object' || Array.isArray(stats) ||
      !Number.isSafeInteger((stats as Record<string, unknown>)['total']) || Number((stats as Record<string, unknown>)['total']) < 0) {
      throw new ManualCodeTableClientError("client.entryPage", '码值条目分页接口返回格式无效');
    }
    return {
      items: record['items'].map(normalizeManualCodeValue),
      total: Number(record['total']),
      page: Number(record['page']),
      pageSize: Number(record['pageSize']),
      stats: { total: Number((stats as Record<string, unknown>)['total']) },
    };
  }
  const all = mockValuesForTable(tableId);
  const keyword = String(filters.keyword || '').trim().toLowerCase();
  const filtered = all.filter((item) => {
    if (filters.status && item.status !== filters.status) return false;
    if (!keyword) return true;
    return [item.code, item.label, item.description].some((value) => value.toLowerCase().includes(keyword));
  }).sort((left, right) => left.code.localeCompare(right.code) || left.id.localeCompare(right.id));
  const lastPage = Math.max(1, Math.ceil(filtered.length / normalizedPageSize));
  const currentPage = Math.min(normalizedPage, lastPage);
  return {
    items: clone(filtered.slice((currentPage - 1) * normalizedPageSize, currentPage * normalizedPageSize)),
    total: filtered.length,
    page: currentPage,
    pageSize: normalizedPageSize,
    stats: { total: all.length },
  };
}

export async function getManualCodeValue(tableId: string, itemId: string, signal?: AbortSignal): Promise<ManualCodeValue> {
  if (API_MODE === 'remote') {
    const item = normalizeManualCodeValueDetail(await requestRemote(
      `/manual-code-tables/${encodeURIComponent(tableId)}/items/${encodeURIComponent(itemId)}`,
      { signal },
    ));
    if (item.id !== itemId) throw new ManualCodeTableClientError("client.entryResponse", '码值条目接口返回格式无效');
    return item;
  }
  const item = mockValuesForTable(tableId).find((current) => current.id === itemId);
  if (!item) throw new ManualCodeTableClientError("client.missingEntry", `码值条目不存在：${itemId}`, itemId);
  return clone(item);
}

export async function createManualCodeValue(tableId: string, payload: ManualCodeValuePayload): Promise<ManualCodeValue> {
  const normalized = normalizeManualCodeValuePayload(payload);
  if (API_MODE === 'remote') {
    return normalizeManualCodeValueDetail(await requestRemote(
      `/manual-code-tables/${encodeURIComponent(tableId)}/items`,
      { method: 'POST', body: normalized },
    ));
  }
  requireWritableMockCode(requireMockTable(tableId).tableCode);
  const all = mockValuesForTable(tableId);
  if (all.some((item) => item.code === normalized.code)) throw new ManualCodeTableClientError("client.duplicateEntry", `码值条目已存在：${normalized.code}`, normalized.code);
  const id = String(Math.max(0, ...Object.values(mockCodeValues).flat().map((item) => Number(item.id) || 0)) + 1);
  const item: ManualCodeValue = { ...normalized, id, updatedAt: nowText() };
  mockCodeValues[String(tableId)] = [...all, item];
  return clone(item);
}

export async function updateManualCodeValue(
  tableId: string,
  itemId: string,
  payload: ManualCodeValuePayload,
): Promise<ManualCodeValue> {
  const normalized = normalizeManualCodeValuePayload(payload);
  if (API_MODE === 'remote') {
    const saved = normalizeManualCodeValueDetail(await requestRemote(
      `/manual-code-tables/${encodeURIComponent(tableId)}/items/${encodeURIComponent(itemId)}`,
      { method: 'PUT', body: normalized },
    ));
    if (saved.id !== itemId) throw new ManualCodeTableClientError("client.entryResponse", '码值条目接口返回格式无效');
    return saved;
  }
  requireWritableMockCode(requireMockTable(tableId).tableCode);
  const all = mockValuesForTable(tableId);
  if (all.some((item) => item.id !== itemId && item.code === normalized.code)) throw new ManualCodeTableClientError("client.duplicateEntry", `码值条目已存在：${normalized.code}`, normalized.code);
  const current = all.find((item) => item.id === itemId);
  if (!current) throw new ManualCodeTableClientError("client.missingEntry", `码值条目不存在：${itemId}`, itemId);
  const updated: ManualCodeValue = { ...normalized, id: current.id, updatedAt: nowText() };
  mockCodeValues[String(tableId)] = all.map((item) => item.id === itemId ? updated : item);
  return clone(updated);
}

export async function updateManualCodeValueStatus(tableId: string, itemId: string, status: unknown): Promise<ManualCodeValue> {
  const normalizedStatus = String(status || '').trim().toLowerCase();
  if (!MANUAL_CODE_VALUE_STATUS_VALUES.has(normalizedStatus)) throw new ManualCodeTableClientError("client.entryStatus", '码值条目状态仅支持启用或禁用');
  if (API_MODE === 'remote') {
    const saved = normalizeManualCodeValueDetail(await requestRemote(
      `/manual-code-tables/${encodeURIComponent(tableId)}/items/${encodeURIComponent(itemId)}/status`,
      { method: 'PATCH', body: { status: normalizedStatus } },
    ));
    if (saved.id !== itemId) throw new ManualCodeTableClientError("client.entryResponse", '码值条目接口返回格式无效');
    return saved;
  }
  requireWritableMockCode(requireMockTable(tableId).tableCode);
  const all = mockValuesForTable(tableId);
  const current = all.find((item) => item.id === itemId);
  if (!current) throw new ManualCodeTableClientError("client.missingEntry", `码值条目不存在：${itemId}`, itemId);
  const updated = { ...current, status: normalizedStatus, updatedAt: nowText() };
  mockCodeValues[String(tableId)] = all.map((item) => item.id === itemId ? updated : item);
  return clone(updated);
}

export async function deleteManualCodeValue(tableId: string, itemId: string): Promise<void> {
  if (API_MODE === 'remote') {
    await requestRemote(`/manual-code-tables/${encodeURIComponent(tableId)}/items/${encodeURIComponent(itemId)}`, { method: 'DELETE' });
    return;
  }
  requireWritableMockCode(requireMockTable(tableId).tableCode);
  const all = mockValuesForTable(tableId);
  if (!all.some((item) => item.id === itemId)) throw new ManualCodeTableClientError("client.missingEntry", `码值条目不存在：${itemId}`, itemId);
  mockCodeValues[String(tableId)] = all.filter((item) => item.id !== itemId);
}
