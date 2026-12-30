// The Mock catalog and its edits live in this tab only. Never persist form text in browser storage.
import { getInitialAuth, hasPermission } from "../auth.ts";
import { API_MODE } from "../config/apiMode.ts";
import { getApiAssets } from "../api/apiAssets.ts";
import { getAssetTables } from "../api/assets.ts";
import { getIndicatorList } from "../api/indicator.ts";
import { getReportList } from "../api/report.ts";
import { getRoles } from "../api/systemRoles.ts";
import { getUsers, registerMockAssigneeSync } from "../api/systemUsers.ts";
import { actionsFor, assetKey, needsReason, priorities, views } from "../components/governanceTodos/model.ts";
import { serializeCsvRows } from "../utils/csv.ts";
import type {
  HealthAsset, HealthReport, HealthReportDetail, ReportQuery,
  Todo, TodoActionInput, TodoAsset, TodoAssetType, TodoBatchInput, TodoHistory, TodoInput,
  TodoList, TodoPage, TodoQuery, TodoStatus, TodoView,
} from "../api/governanceTodos.ts";

const records = new Map<string, Todo>();
const histories = new Map<string, TodoHistory[]>();
const references = new Map<string, Set<string>>();

function fail(status: number): never {
  throw Object.assign(new Error("Governance to-do unavailable"), { status });
}

function identity(permission = "read") {
  const auth = getInitialAuth();
  if (API_MODE !== "mock" || !auth.user || !hasPermission(auth, "governance_todo:read")
    || !hasPermission(auth, "governance_todo:" + permission)) fail(403);
  return { user: auth.user, canDelete: hasPermission(auth, "governance_todo:delete:write") };
}

// These are the existing in-memory demo adapters, including edits made in other modules.
async function catalog() {
  identity();
  const [tables, metrics, reports, apis] = await Promise.all([
    getAssetTables(), getIndicatorList(), getReportList(), getApiAssets(),
  ]);
  const items: TodoAsset[] = [
    ...tables.filter((row) => row.assetId).map((row) => ({ assetType: "table" as const, assetId: String(row.assetId), name: row.name })),
    ...metrics.map((row) => ({ assetType: "indicator" as const, assetId: row.id, name: row.name })),
    ...reports.map((row) => ({ assetType: "report" as const, assetId: row.code, name: row.name })),
    ...apis.map((row) => ({ assetType: "api" as const, assetId: row.code, name: row.name })),
  ];
  return new Map(items.map((item) => [assetKey(item), item]));
}

function paginate<T>(rows: T[], page = 1, pageSize = 20): TodoPage<T> {
  const items = structuredClone(rows.slice((page - 1) * pageSize, page * pageSize));
  return { items, page, pageSize, total: rows.length };
}

export async function getTodoAssets(type: TodoAssetType, q: string, page: number, pageSize: number) {
  const items = [...(await catalog()).values()].filter((item) =>
    item.assetType === type && [item.assetId, item.name].some((s) => s.toLowerCase().includes(q.trim().toLowerCase())));
  return paginate(items, page, pageSize);
}

async function assignees() {
  identity();
  const [roles, users] = await Promise.all([getRoles(), getUsers()]);
  const eligible = new Set(roles.filter((role) => role.enabled === "enabled"
    && role.permissionCodes.includes("governance_todo:read")).map((role) => role.roleCode));
  return users.filter((row) => row.status === "enabled" && eligible.has(row.role))
    .map(({ username, displayName }) => ({ user: username, name: displayName }));
}

export async function getTodoAssignees(q: string, page: number, pageSize: number) {
  const users = (await assignees()).filter(({ user, name }) =>
    [user, name].some((s) => s.toLowerCase().includes(q.trim().toLowerCase())));
  return paginate(users, page, pageSize);
}

function day(offset = 0) {
  const date = new Date();
  date.setDate(date.getDate() + offset);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

function withOverdue(todo: Todo): Todo {
  return { ...todo, overdue: !todo.deleted && todo.status !== "completed" && todo.status !== "ignored"
    && Boolean(todo.dueDate && todo.dueDate < day()) };
}

function record(todo: Todo, action: TodoHistory["action"], reason = "") {
  const { id, version, updatedBy: actor, updatedAt: createdAt } = todo;
  const old = records.get(id);
  const changes: TodoHistory["changes"] = {};
  const links = references.get(id) ?? new Set<string>();
  todo.assets.forEach((asset) => links.add(assetKey(asset)));
  references.set(id, links);
  for (const key of ["title", "description", "priority", "assignee", "dueDate", "note", "resolution", "assets", "status", "deleted"] as const) {
    const value = (row?: Todo) => key === "assets" ? row?.assets.map(assetKey).join(",") : row?.[key];
    const before = value(old);
    const after = value(todo);
    if (before !== after) changes[key] = { before: before == null ? null : String(before), after: after == null ? null : String(after) };
  }
  histories.set(id, [{ version, actor, createdAt, action, reason, changes }, ...(histories.get(id) ?? [])]);
  records.set(id, todo);
  return structuredClone(withOverdue(todo));
}

const result: Record<Exclude<TodoActionInput["action"], "delete" | "restore">, TodoStatus> = {
  start: "in_progress", submit: "review", return: "in_progress", complete: "completed", ignore: "ignored", reopen: "pending",
};

function seed(assets: Map<string, TodoAsset>, users: { id: string; username: string }[]) {
  const owner = (id: string) => users.find((user) => user.id === id)?.username ?? null;
  const samples: [string, string[], Todo["priority"], string | null, number | null, ("start" | "submit" | "complete")[]][] = [
    ["确认门店月报的业务联系人", [], "medium", null, null, []],
    ["核对销售额与净销售额的退款统计范围", ["indicator:ORD00001", "indicator:ORD00002"], "urgent", owner("USR001"), -2, ["start"]],
    ["复核库存日报与库存查询接口的更新时间", ["report:RPT_INVENTORY_DAILY", "api:STOCK_QUERY"], "high", owner("USR001"), 2, ["start", "submit"]],
    ["补充商品明细表的字段说明", ["table:1"], "low", owner("USR002"), 5, []],
    ["确认会员增长月报的统计周期", ["report:RPT_MEMBER_MONTHLY"], "medium", owner("USR003"), -5, ["start", "submit", "complete"]],
  ];
  samples.forEach(([title, keys, priority, assignee, days, actions], index) => {
    const date = new Date(Date.now() - (10 - index) * 86400000).toISOString();
    if (keys.some((key) => !assets.has(key))) return;
    let row = record({
      id: "demo-" + index, version: 1, title, description: "", note: "", resolution: "", priority,
      source: "manual", assignee, status: "pending", overdue: false, deleted: false,
      createdBy: "admin", updatedBy: "admin", createdAt: date, updatedAt: date,
      dueDate: days === null ? null : day(days), assets: keys.map((key) => assets.get(key)!),
    }, "create");
    for (const action of actions) {
      row = record({ ...row, version: row.version + 1, status: result[action],
        updatedAt: new Date(Date.parse(row.updatedAt) + 3600000).toISOString(),
        ...(action === "submit" ? { resolution: "已与维护人员核对，信息一致。" } : {}),
      }, action);
    }
  });
  const table = assets.get("table:1");
  const latest = demoReports[0];
  if (table && latest) {
    const { checkedAt } = latest;
    record({
      id: "demo-health", version: 1, title: "MISSING_OWNER · " + table.name, description: "", note: "", resolution: "",
      source: "ai", priority: "medium", assignee: null, status: "pending", deleted: false, overdue: false,
      createdBy: "ai", updatedBy: "ai", createdAt: checkedAt, updatedAt: checkedAt, dueDate: null, assets: [table],
      health: { asset: checkedAsset(table), reportId: latest.id, ruleCode: "MISSING_OWNER", lastSeenAt: checkedAt },
    }, "create");
  }
}

const demoReports = (["ai", "system"] as const).map((source, index): HealthReport => ({
  id: "demo-report-" + index, catalogId: "demo", source, title: index ? "Warehouse baseline" : "Warehouse review",
  summary: "One warehouse table has no owner. Other modules were not checked.",
  checkedAt: new Date(Date.now() - (14 + index) * 86400000).toISOString(), policyRevision: 1,
  severity: "warning", checkedCount: 1, issueCount: 1,
}));

function checkedAsset(table: TodoAsset): HealthAsset {
  return { module: "dwm", bindingId: "demo-table", assetId: table.assetId, name: table.name };
}

async function reportContext() {
  identity();
  if (!hasPermission(getInitialAuth(), "metadata:read")) fail(403);
  const { assets, rows } = await visible();
  const table = assets.get("table:1");
  return { asset: table && checkedAsset(table), todo: rows.find(item => item.id === "demo-health") };
}

export async function getHealthReports({ q = "", todoId, bindingId, page, pageSize }: ReportQuery) {
  const { asset, todo } = await reportContext();
  return paginate(demoReports.filter(row => asset && (!todoId || todoId === todo?.id)
    && (!bindingId || bindingId === asset.bindingId)
    && [row.title, row.summary].some(value => value.toLowerCase().includes(q.trim().toLowerCase()))), page, pageSize);
}

export async function getHealthReport(id: string): Promise<HealthReportDetail> {
  const { asset, todo } = await reportContext();
  const row = demoReports.find(item => item.id === id);
  if (!row || !asset) fail(404);
  return {
    ...row,
    coverage: [
      { module: "dwm", status: "checked", checked: 1, affected: 1, issues: 1, sampled: 1, excluded: 0, unknown: 0 },
      { module: "lineage", status: "not_checked", checked: null, affected: null, issues: null, sampled: 0, excluded: null, unknown: null },
    ],
    findings: [{
      position: 1, asset, ruleCode: "MISSING_OWNER", severity: "warning", count: 1, evidenceKind: "catalog_record",
      missingFields: ["owner_name"], recommendation: "Confirm the owner with the warehouse team.",
      impact: { coverage: "bounded", downstreamCount: 2, truncated: true, snapshotId: "demo-snapshot" },
      todo: todo ? { id: todo.id, status: todo.status, deleted: todo.deleted } : null,
    }],
  };
}

async function visible() {
  const { canDelete } = identity();
  const canReadReports = hasPermission(getInitialAuth(), "metadata:read");
  const [assets, users] = await Promise.all([catalog(), records.size ? [] : getUsers()]);
  if (!records.size) seed(assets, users);
  const rows = [...records.values()]
    .filter((todo) => (!todo.deleted || canDelete) && (!todo.health || canReadReports)
      && [...references.get(todo.id)!].every((key) => assets.has(key)))
    .map((todo) => withOverdue({ ...todo, assets: todo.assets.map((a) => assets.get(assetKey(a))!) }));
  return { assets, rows };
}

function byId(rows: Todo[], id: string, version?: number) {
  const row = rows.find((item) => item.id === id);
  if (!row) fail(404);
  // visible() returns a snapshot. Another mutation can commit before our
  // continuation runs. Check the live version after the final await. Each
  // writer checks all its targets before recording any, then commits synchronously.
  if (version !== undefined && (row.version !== version || records.get(id)?.version !== version)) fail(409);
  return row;
}

export async function getTodo(id: string) {
  return structuredClone(byId((await visible()).rows, id));
}

export async function getTodoHistory(id: string, page: number, pageSize: number) {
  await getTodo(id);
  return paginate(histories.get(id) ?? [], page, pageSize);
}

export async function getTodos(query: TodoQuery): Promise<TodoList> {
  const { user } = identity(query.view === "deleted" ? "delete:write" : "read");
  const { view = "all", sort = "updatedAt", order = "desc", q = "" } = query;
  const filtered = (await visible()).rows.filter((row) =>
    (!query.priority || row.priority === query.priority)
    && (!query.status || row.status === query.status)
    && (!query.assignee || row.assignee === query.assignee)
    && (!query.unassigned || row.assignee === null)
    && (!query.assetType || row.assets.some((item) => item.assetType === query.assetType))
    && [row.title, row.description, row.note, row.resolution].some((s) => s.toLowerCase().includes(q.trim().toLowerCase())));
  const matches = (item: Todo, tab: TodoView) => item.deleted ? tab === "deleted"
    : tab === "all" || (tab === "mine" && item.assignee === user)
      || (tab === "overdue" && item.overdue) || item.status === tab;
  const counts = { all: 0, mine: 0, overdue: 0, review: 0, completed: 0, deleted: 0 };
  for (const tab of views) counts[tab] = filtered.filter((item) => matches(item, tab)).length;
  const sorted = filtered.filter((item) => matches(item, view)).sort((a, b) => {
    if (sort === "dueDate" && (!a.dueDate || !b.dueDate)) return Number(!a.dueDate) - Number(!b.dueDate);
    const cmp = sort === "priority" ? priorities.indexOf(b.priority) - priorities.indexOf(a.priority)
      : String(a[sort]).localeCompare(String(b[sort]));
    return (order === "asc" ? cmp : -cmp) || b.id.localeCompare(a.id);
  });
  return { ...paginate(sorted, query.page, query.pageSize), counts };
}

function changed(row: Todo, user: string) {
  return { ...row, version: row.version + 1, updatedAt: new Date().toISOString(), updatedBy: user };
}

registerMockAssigneeSync((username, replacement) => {
  const actor = getInitialAuth().user ?? "system";
  for (const row of records.values()) {
    if (row.assignee === username) {
      record({ ...changed(row, actor), assignee: replacement }, "update", replacement ? "负责人账号更名" : "负责人账号已删除");
    }
  }
});

async function validateAssignment(user?: string | null) {
  if (user && !(await assignees()).some((item) => item.user === user)) fail(422);
}

async function save(input: TodoInput, target?: Pick<Todo, "id" | "version">) {
  const { user } = identity("write");
  if (!target || records.get(target.id)?.assignee !== input.assignee) await validateAssignment(input.assignee);
  const { rows, assets } = await visible();
  const previous = target && byId(rows, target.id, target.version);
  if (previous?.deleted) fail(409);
  if (!input.title.trim() || input.assets.length > 30) fail(422);
  const linked = input.assets.map(({ assetType, assetId }) => assets.get(assetType + ":" + assetId) ?? fail(422));
  if (new Set(linked).size !== linked.length) fail(422);
  if (previous?.health && (linked.length !== previous.assets.length ||
    linked.some((item, index) => item !== previous.assets[index]))) fail(422);
  const now = new Date().toISOString();
  return record({
    id: previous?.id ?? crypto.randomUUID(), version: (previous?.version ?? 0) + 1,
    source: previous?.source ?? "manual", health: previous?.health, status: previous?.status ?? "pending", deleted: false, overdue: false,
    createdAt: previous?.createdAt ?? now, createdBy: previous?.createdBy ?? user, updatedBy: user, updatedAt: now,
    title: input.title.trim(), description: input.description, note: input.note, resolution: input.resolution,
    priority: input.priority, assignee: input.assignee, dueDate: input.dueDate, assets: linked,
  }, previous ? "update" : "create", input.reason);
}

export function createTodo(input: TodoInput) {
  return save(input);
}

export function updateTodo(id: string, input: TodoInput & { version: number }) {
  return save(input, { id, version: input.version });
}

export async function applyTodoAction(id: string, input: TodoActionInput) {
  const { action, reason, version, note, resolution } = input;
  const deletion = action === "delete" || action === "restore";
  const { user, canDelete } = identity(deletion ? "delete:write" : "write");
  const item = byId((await visible()).rows, id, version);
  if (!actionsFor(item, { canEdit: !deletion, canDelete, canBatch: false, canExport: false }).includes(action)) fail(409);
  if (needsReason(action) && !reason.trim()) fail(422);
  const row = changed(item, user);
  if (deletion) row.deleted = action === "delete";
  else {
    row.status = result[action];
    row.note = note ?? row.note;
    row.resolution = resolution ?? row.resolution;
  }
  return record(row, action, reason);
}

export async function batchUpdateTodos(input: TodoBatchInput) {
  const { user } = identity("batch:write");
  identity("write");
  if (!input.items.length || input.items.length > 100 || new Set(input.items.map((i) => i.id)).size !== input.items.length
    || (input.assignee === undefined && !input.priority)) fail(422);
  await validateAssignment(input.assignee);
  const { rows } = await visible();
  const targets = input.items.map(({ id, version }) => byId(rows, id, version));
  if (targets.some((item) => item.deleted)) fail(409);
  for (const target of targets) {
    const row = changed(target, user);
    if (input.assignee !== undefined) row.assignee = input.assignee;
    if (input.priority) row.priority = input.priority;
    record(row, "batch", input.reason);
  }
  return { updated: targets.length };
}

export async function exportTodos(query: TodoQuery) {
  identity("export:read");
  const { items, total } = await getTodos({ ...query, page: 1, pageSize: 2000 });
  if (total > 2000) fail(422);
  const keys = ["id", "title", "description", "priority", "assignee", "dueDate", "note", "resolution",
    "status", "source", "createdBy", "createdAt", "updatedBy", "updatedAt", "deleted", "overdue", "assets"] as const;
  return serializeCsvRows([keys, ...items.map((item) => keys.map((key) =>
    key === "assets" ? item.assets.map(assetKey).join(",") : item[key]))]);
}
