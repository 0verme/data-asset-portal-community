import defaults from "../../../config/portal-recommendation-defaults.json" with { type: "json" };
import { getInitialAuth } from "../auth.ts";
import { hasPermission } from "../auth/permissions.ts";
import type { AdminPortalRecommendationItem as Item, AdminPortalRecommendationPayload as Input } from "../api/hotKeywords.ts";
import {
  defaultRecommendationGroups, HOT_SEARCH_CATEGORIES, RECOMMENDATION_TYPES,
  recommendationType, type RecommendationGroupSettings, type RecommendationType,
} from "../config/portalSearch.ts";
import type { MockOperationLogItem } from "../data/operationLogs.ts";

const storageKey = "dap-mock-recommendations:v1";
type DemoState = { items: Item[]; groups: RecommendationGroupSettings[]; logs: MockOperationLogItem[] };

function addMissing(items: Item[], scope: RecommendationType | "all") {
  let id = Math.max(0, ...items.map(item => item.id));
  for (const type of RECOMMENDATION_TYPES) {
    if (scope !== "all" && scope !== type) continue;
    const category = type === "hot_keyword" ? "all" : type;
    defaults[type].forEach((keyword, index) => {
      if (items.some(item => item.category === category && item.keyword === keyword)) return;
      items.push({ id: ++id, keyword, category, itemType: type, sortOrder: (index + 1) * 10,
        enabled: "Y", status: "enabled", createdAt: "", updatedAt: "" });
    });
  }
}

function read(): DemoState {
  const stored = sessionStorage.getItem(storageKey);
  if (stored) {
    const state = JSON.parse(stored) as DemoState;
    return { ...state, groups: state.groups ?? defaultRecommendationGroups() };
  }
  const items: Item[] = [];
  addMissing(items, "all");
  return { items, groups: defaultRecommendationGroups(), logs: [] };
}

function requireAccess(write = false) {
  const auth = getInitialAuth();
  if (!hasPermission(auth, write ? "system:param:write" : "system:param:read")) {
    throw Object.assign(new Error("Permission denied"), { status: 403 });
  }
  return auth;
}

function persist(state: DemoState, operation: string, object: string, method: string, path = "") {
  const auth = requireAccess(true);
  const now = new Date().toISOString();
  state.logs.unshift({
    id: Math.max(Date.now(), (state.logs[0]?.id ?? 0) + 1),
    userId: auth.user ?? "", userName: auth.name ?? "", deptName: "", moduleName: "首页推荐配置",
    operationType: operation, operationObject: object, operationDesc: operation + " " + object,
    requestMethod: method, requestUrl: "/system/search-hot-keywords" + path, requestParams: "",
    resultStatus: "success", errorMessage: "", ipAddress: "", userAgent: "Static Mock",
    costTimeMs: 0, remark: "", createdAt: now,
  });
  sessionStorage.setItem(storageKey, JSON.stringify(state));
}

function sorted(items: Item[]) {
  return items.sort((a, b) => a.sortOrder - b.sortOrder || a.id - b.id);
}

function existing(items: Item[], id: number) {
  const item = items.find(row => row.id === id);
  if (!item) throw Object.assign(new Error("Recommendation not found"), { status: 404 });
  return item;
}

export function listAdmin() {
  requireAccess();
  return sorted(read().items);
}

function listPublic() {
  return sorted(read().items.filter(item => item.enabled === "Y" && item.itemType !== "indicator_development")).map(({ id, keyword, category, sortOrder }) => (
    { id, keyword, category, sortOrder }
  ));
}

export function getPublicRecommendations() {
  return { items: listPublic(), groups: read().groups };
}

export function listAdminGroups() {
  requireAccess();
  return read().groups;
}

export function saveGroups(groups: RecommendationGroupSettings[]) {
  const state = read();
  state.groups = [...groups].sort((left, right) => left.sortOrder - right.sortOrder);
  persist(state, "编辑", "HOME_RECOMMENDATION_GROUPS", "PUT", "/groups");
  return state.groups;
}

export function listAudit(seed: readonly MockOperationLogItem[] = []) {
  const auth = getInitialAuth();
  const all = hasPermission(auth, "operation_log:all:read");
  if (!all && !hasPermission(auth, "operation_log:read")) return [];
  const logs = [...read().logs, ...seed];
  return all ? logs : logs.filter(row => row.userId === auth.user);
}

export function save(input: Input, id?: number) {
  const state = read();
  const category = input.category.trim() || "all";
  const keyword = input.keyword.replace(/\r\n?|\n/g, " ").trim();
  const itemType = recommendationType(category);
  if (!keyword || Array.from(keyword).length > 255 || (itemType === "hot_keyword" && !HOT_SEARCH_CATEGORIES.some(value => value === category))
    || !Number.isInteger(input.sortOrder) || input.sortOrder < -9999 || input.sortOrder > 99999) {
    throw Object.assign(new Error("Invalid recommendation"), { status: 422 });
  }
  if (state.items.some(item => item.id !== id && item.category === category && item.keyword === keyword)) {
    throw Object.assign(new Error("Duplicate recommendation"), { status: 409 });
  }
  const current = id === undefined ? undefined : existing(state.items, id);
  const now = new Date().toISOString();
  const updated: Item = { ...input, category, keyword, itemType, id: current?.id ?? Math.max(0, ...state.items.map(item => item.id)) + 1,
    enabled: input.status === "enabled" ? "Y" : "N", createdAt: current?.createdAt ?? now, updatedAt: now };
  if (current) Object.assign(current, updated);
  else state.items.push(updated);
  persist(state, current ? "编辑" : "新增", keyword, current ? "PUT" : "POST");
  return updated;
}

export function setStatus(id: number, status: Item["status"]) {
  const state = read();
  const item = existing(state.items, id);
  item.status = status;
  item.enabled = status === "enabled" ? "Y" : "N";
  item.updatedAt = new Date().toISOString();
  persist(state, status === "enabled" ? "启用" : "禁用", item.keyword, "PATCH");
  return item;
}

export function remove(id: number) {
  const state = read();
  const item = existing(state.items, id);
  state.items = state.items.filter(row => row.id !== id);
  persist(state, "删除", item.keyword, "DELETE");
}

export function restore(scope: "all" | RecommendationType) {
  const state = read();
  addMissing(state.items, scope);
  state.groups = defaultRecommendationGroups();
  persist(state, "恢复默认", scope, "POST");
  return sorted(state.items);
}
