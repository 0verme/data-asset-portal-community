import type { CatalogId } from "../utils/catalogId.ts";
import { requestRemote } from "./http.ts";
import { ReferencePageError } from "./referenceOptions.ts";

const base = "/manual-code-tables/registrations";
export const kinds = {
  STANDARD_REFERENCE: "标准参考",
  BUSINESS_CODE: "业务码表",
  HIERARCHY: "层级区划",
  MAPPING: "业务映射",
  OTHER_REFERENCE: "其他参考",
};
export const sources = {
  WAREHOUSE_MANAGED: "数仓维护",
  EXTERNAL: "外部维护",
  UPSTREAM: "上游维护",
  UNKNOWN: "待核实",
};
export interface PhysicalIdentity {
  assetId: CatalogId;
  sourceKey: string;
  assetType: string;
  externalId: string;
  catalog: string | null;
  database: string | null;
  schema: string;
  tableName: string;
  qualifiedName: string | null;
}
export interface Registration {
  tableId: CatalogId;
  tableCode: string;
  tableName: string;
  status: string;
  version: number;
  bindingState: "BOUND" | "UNAVAILABLE" | "UNBOUND";
  identity: PhysicalIdentity | null;
  governanceKind: keyof typeof kinds | null;
  maintenanceSourceKind: keyof typeof sources | null;
  purpose: string | null;
  maintenanceRef: string | null;
  maintainer: string | null;
}
export interface Edition {
  id: CatalogId;
  authority: string;
  standardCode: string;
  scheme: string;
  edition: string;
  evidenceRef?: string;
  effectiveFrom?: string;
  status: string;
}
export interface HistoryEntry {
  id: CatalogId;
  at: string;
  summary: string;
  author?: string;
  reason?: string;
  version: number | null;
}

export const registration = (id: string, signal: AbortSignal) =>
  requestRemote<{ data: Registration }>(base + "/" + id, { exactCatalogIds: true, signal });

export async function editionPage(
  id: string, page: number, pageSize: number, choices: boolean, signal: AbortSignal,
) {
  const result = await requestRemote<{ items: Edition[]; page?: number; pageSize?: number; hasMore?: boolean }>(
    base + "/" + id + "/standards",
    {
      signal,
      params: { page, pageSize, ...(choices && { status: "active", summary: true }) },
      exactCatalogIds: "withId",
    },
  );
  // Older servers ignore the parameters and return only the complete items array.
  // Never request subsequent pages from that response.
  const legacy = result?.page === undefined && result?.pageSize === undefined && result?.hasMore === undefined;
  const size = result?.pageSize ?? pageSize;
  if (!Array.isArray(result?.items) || (!legacy && (result.page !== page || result.pageSize === undefined ||
      !Number.isSafeInteger(size) || size < 1 || size > pageSize || typeof result.hasMore !== "boolean" ||
      result.items.length > size || (result.hasMore && result.items.length !== size)))) {
    throw new ReferencePageError();
  }
  const items = choices ? result.items.filter(row => row.status === "active") : result.items;
  return { items, pageSize: size, hasMore: result.hasMore ?? false };
}

export const history = (id: string, page: number, signal: AbortSignal) =>
  requestRemote<{ items: HistoryEntry[]; hasMore: boolean }>(base + "/" + id + "/history", {
    params: { page }, exactCatalogIds: "withId", signal,
  });
export const assetChoices = (q: string, page: number, signal: AbortSignal) =>
  requestRemote<{ items: PhysicalIdentity[]; hasMore: boolean }>(base + "/assets", {
    params: { q, page }, exactCatalogIds: true, signal,
  });

export function changeRegistration(
  path: string,
  method: string,
  body: object,
  version?: number,
  requestKey?: string,
) {
  return requestRemote<{ data: Registration }>(base + path, {
    method,
    body,
    exactCatalogIds: true,
    headers: {
      ...(version === undefined ? {} : { "If-Match": '"' + version + '"' }),
      ...(requestKey ? { "Idempotency-Key": requestKey } : {}),
    },
  });
}
