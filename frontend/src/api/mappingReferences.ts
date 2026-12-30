import type { CatalogId } from "../utils/catalogId.ts";
import { requestRemote } from "./http.ts";
import type { Registration } from "./manualGovernance.ts";

export const roles = { AUX_LOOKUP: "辅助查找", ADDITIONAL_INPUT: "其他输入", PRIMARY_INPUT: "主输入" };
export const states = {
  ACTIVE: "已登记",
  UNBOUND: "登记已解绑",
  REVOKED: "已撤销",
  UNAVAILABLE: "辅助对象不可用",
  REVIEW: "映射需复核",
};
interface Mapping {
  tablePk: CatalogId;
  sourceTable: string;
  sourceField: string;
  targetTable: string | null;
  targetField: string | null;
  rule: string;
}
export interface Reference {
  id: string;
  fieldPk: CatalogId;
  mapping: Mapping;
  mappingAvailable: boolean;
  assetId: CatalogId;
  assetName: string | null;
  assetAvailable: boolean;
  fieldId: CatalogId | null;
  fieldName: string | null;
  schema: string | null;
  sourceKey: string | null;
  sourceRole: keyof typeof roles;
  status: keyof typeof states;
  joinCondition: string;
  processingNote: string;
  standardVersionId: CatalogId | null;
  edition: string | null;
  editionStatus: string | null;
}
export interface ReferencePage {
  items: Reference[];
  hasMore: boolean;
}
export interface ForwardPage extends ReferencePage {
  mapping: Mapping;
  mappingRevision: string;
}
const registrations = "/manual-code-tables/registrations";
const forward = (field: CatalogId) => "/field-mappings/fields/" + field + "/references";

export const getReferences = (field: CatalogId, page: number) =>
  requestRemote<ForwardPage>(forward(field), { params: { page }, exactCatalogIds: true });
export const reverseReferences = (table: string, page: number) =>
  requestRemote<ReferencePage>(registrations + "/" + table + "/mapping-references", {
    params: { page }, exactCatalogIds: true,
  });
export const lineageLinks = (table: string) =>
  requestRemote<{
    items: { rootId: string; snapshotId: string; program: string; target: string; factId: string }[];
    hasMore?: boolean;
  }>(registrations + "/" + table + "/lineage-links");
export const registrationChoices = (q: string, page: number) =>
  requestRemote<{ items: Registration[]; total: number }>(registrations, {
    exactCatalogIds: true,
    params: { q, page, pageSize: 20, bindingState: "BOUND", status: "enabled" },
  });
export const putReference = (field: CatalogId, id: string, body: object) =>
  requestRemote(forward(field) + "/" + id, { method: "PUT", body });
export const revokeReference = (field: CatalogId, id: string) =>
  requestRemote(forward(field) + "/" + id, { method: "DELETE" });
