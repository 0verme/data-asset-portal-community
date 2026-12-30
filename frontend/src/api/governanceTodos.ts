import { z } from "zod";
import { downloadCsvContent } from "../utils/csv.ts";
import { requestRemote, type RemoteRequestOptions } from "./http.ts";

// Keep the demo store out of Remote builds. Plain Node contract tests exercise the wire client.
const loadMock = typeof import.meta.env !== "undefined" && import.meta.env.VITE_API_MODE === "mock"
  ? () => import("../mock/governanceTodos.ts")
  : null;

const asset = z.object({
  assetType: z.enum(["table", "indicator", "report", "api"]),
  assetId: z.string().min(1),
  name: z.string(),
}).refine(({ assetType, assetId }) => assetType !== "table"
  || (/^[1-9]\d*$/.test(assetId) && Number.isSafeInteger(Number(assetId))));

const count = z.number().int().nonnegative();
const recordId = z.string().regex(/^[a-z0-9-]{1,36}$/);
const todoStatus = z.enum(["pending", "in_progress", "review", "completed", "ignored"]);
const moduleCode = z.enum(["dwm", "indicator", "report", "apiAsset", "upstream", "mapping", "root", "push", "codeTable", "lineage"]);
const healthAsset = z.object({
  bindingId: z.string().min(1), module: moduleCode, assetId: z.string().min(1), name: z.string(),
}).refine(({ module, assetId }) => (module !== "dwm" && module !== "lineage" && module !== "mapping")
  || (/^[1-9]\d*$/.test(assetId) && Number.isSafeInteger(Number(assetId))));
const healthReport = z.object({
  id: recordId, catalogId: z.string(), source: z.enum(["ai", "system"]), title: z.string(), summary: z.string(),
  checkedAt: z.string(), policyRevision: count, severity: z.enum(["error", "warning", "unknown", "none"]),
  issueCount: count, checkedCount: count,
});
const reportDetail = healthReport.extend({
  coverage: z.array(z.object({
    module: moduleCode, status: z.enum(["checked", "partial", "unknown", "unauthorized", "not_checked"]),
    checked: count.nullable(), affected: count.nullable(), issues: count.nullable(), excluded: count.nullable(),
    unknown: count.nullable(), sampled: count,
  })),
  findings: z.array(z.object({
    position: count, asset: healthAsset, ruleCode: z.string().nullable(), severity: z.enum(["error", "warning"]).nullable(),
    count, missingFields: z.array(z.string()), evidenceKind: z.string(),
    impact: z.object({
      coverage: z.enum(["unknown", "within_visible_boundary", "bounded", "unauthorized"]),
      downstreamCount: count.nullable(), truncated: z.boolean(), snapshotId: z.string().nullable(),
    }),
    recommendation: z.string(), todo: z.object({ id: recordId, status: todoStatus, deleted: z.boolean() }).nullable(),
  })),
});

const todo = z.object({
  id: recordId,
  version: z.number().int().positive(),
  title: z.string(),
  description: z.string(),
  priority: z.enum(["low", "medium", "high", "urgent"]),
  assignee: z.string().nullable(),
  dueDate: z.string().nullable(),
  note: z.string(),
  resolution: z.string(),
  status: todoStatus,
  source: z.enum(["manual", "system", "ai"]),
  deleted: z.boolean(),
  overdue: z.boolean(),
  createdBy: z.string(),
  updatedBy: z.string(),
  createdAt: z.string(),
  updatedAt: z.string(),
  assets: z.array(asset),
  health: z.object({
    asset: healthAsset, reportId: recordId.nullable(), ruleCode: z.string(), lastSeenAt: z.string(),
  }).nullish(),
});

const counts = z.object({
  all: count, mine: count, overdue: count, review: count, completed: count, deleted: count,
});
const assignee = z.object({ user: z.string(), name: z.string() });
const historyEntry = z.object({
  version: z.number().int().positive(),
  actor: z.string(),
  action: z.enum(["create", "update", "batch", "start", "submit", "return", "complete", "ignore", "reopen", "delete", "restore"]),
  reason: z.string(),
  createdAt: z.string(),
  changes: z.record(z.string(), z.object({ before: z.string().nullable(), after: z.string().nullable() })),
});
const pageOf = <T extends z.ZodType>(item: T) => z.object({
  items: z.array(item), total: count, page: count.positive(), pageSize: count.positive(),
});
const todoList = pageOf(todo).extend({ counts });
const detail = z.object({ data: todo });

export type Todo = z.infer<typeof todo>;
export type TodoAsset = z.infer<typeof asset>;
export type TodoAssetType = TodoAsset["assetType"];
export type TodoPriority = Todo["priority"];
export type TodoStatus = Todo["status"];
export type TodoView = keyof z.infer<typeof counts>;
export type TodoHistory = z.infer<typeof historyEntry>;
export type TodoAction = Exclude<TodoHistory["action"], "create" | "update" | "batch">;
export type TodoAssignee = z.infer<typeof assignee>;
export type TodoList = z.infer<typeof todoList>;
export type HealthAsset = z.infer<typeof healthAsset>;
export type HealthReport = z.infer<typeof healthReport>;
export type HealthReportDetail = z.infer<typeof reportDetail>;
export interface ReportQuery {
  q?: string;
  todoId?: string;
  bindingId?: string;
  page?: number;
  pageSize?: number;
}
export interface TodoPage<T> {
  items: T[];
  total: number;
  page: number;
  pageSize: number;
}

export interface TodoQuery {
  view?: TodoView;
  q?: string;
  status?: TodoStatus | "";
  priority?: TodoPriority | "";
  assignee?: string;
  unassigned?: boolean;
  assetType?: TodoAssetType | "";
  sort?: "updatedAt" | "createdAt" | "dueDate" | "priority" | "title";
  order?: "asc" | "desc";
  page?: number;
  pageSize?: number;
}

export type TodoInput = Pick<Todo, "title" | "description" | "priority" | "assignee" | "dueDate" | "note" | "resolution"> & {
  assets: Pick<TodoAsset, "assetType" | "assetId">[];
  reason?: string;
};

export interface TodoActionInput {
  version: number;
  action: TodoAction;
  reason: string;
  note?: string;
  resolution?: string;
}

export interface TodoBatchInput {
  items: Pick<Todo, "id" | "version">[];
  assignee?: string | null;
  priority?: TodoPriority;
  reason?: string;
}

// A private response must never join an in-flight GET from another session.
function request(path: string, options: RemoteRequestOptions = {}) {
  return requestRemote("/governance-todos" + path, {
    ...options,
    signal: options.signal ?? new AbortController().signal,
    cache: "no-store",
    suppressTimeoutPayloadLogging: true,
  });
}

export async function getTodos(query: TodoQuery, signal?: AbortSignal): Promise<TodoList> {
  if (loadMock) return (await loadMock()).getTodos(query);
  return todoList.parse(await request("", { params: { ...query }, signal }));
}

export async function getHealthReports(query: ReportQuery, signal?: AbortSignal): Promise<TodoPage<HealthReport>> {
  if (loadMock) return (await loadMock()).getHealthReports(query);
  return pageOf(healthReport).parse(await request("/reports", { params: { ...query }, signal }));
}

export async function getHealthReport(id: string, signal?: AbortSignal): Promise<HealthReportDetail> {
  if (loadMock) return (await loadMock()).getHealthReport(id);
  const { data } = z.object({ data: reportDetail }).parse(await request("/reports/" + recordId.parse(id), { signal }));
  if (data.id !== id) throw new Error("Unexpected health report identity");
  return data;
}

export async function getTodo(id: string, signal?: AbortSignal): Promise<Todo> {
  if (loadMock) return (await loadMock()).getTodo(id);
  const { data } = detail.parse(await request("/" + encodeURIComponent(id), { signal }));
  if (data.id !== id) throw new Error("Unexpected governance to-do identity");
  return data;
}

export async function getTodoHistory(id: string, page: number, pageSize: number, signal?: AbortSignal): Promise<TodoPage<TodoHistory>> {
  if (loadMock) return (await loadMock()).getTodoHistory(id, page, pageSize);
  return pageOf(historyEntry).parse(await request("/" + encodeURIComponent(id) + "/history", { params: { page, pageSize }, signal }));
}

export async function getTodoAssets(assetType: TodoAssetType, q: string, page: number, pageSize: number, signal?: AbortSignal): Promise<TodoPage<TodoAsset>> {
  if (loadMock) return (await loadMock()).getTodoAssets(assetType, q, page, pageSize);
  return pageOf(asset).parse(await request("/assets", { params: { assetType, q, page, pageSize }, signal }));
}

export async function getTodoAssignees(q: string, page: number, pageSize: number, signal?: AbortSignal): Promise<TodoPage<TodoAssignee>> {
  if (loadMock) return (await loadMock()).getTodoAssignees(q, page, pageSize);
  return pageOf(assignee).parse(await request("/assignees", { params: { q, page, pageSize }, signal }));
}

export async function createTodo(input: TodoInput): Promise<Todo> {
  if (loadMock) return (await loadMock()).createTodo(input);
  return detail.parse(await request("", { method: "POST", body: input })).data;
}

export async function updateTodo(id: string, input: TodoInput & { version: number }): Promise<Todo> {
  if (loadMock) return (await loadMock()).updateTodo(id, input);
  return detail.parse(await request("/" + encodeURIComponent(id), { method: "PUT", body: input })).data;
}

export async function applyTodoAction(id: string, input: TodoActionInput): Promise<Todo> {
  if (loadMock) return (await loadMock()).applyTodoAction(id, input);
  return detail.parse(await request("/" + encodeURIComponent(id) + "/actions", { method: "POST", body: input })).data;
}

export async function batchUpdateTodos(input: TodoBatchInput): Promise<{ updated: number }> {
  if (loadMock) return (await loadMock()).batchUpdateTodos(input);
  return z.object({ updated: count }).parse(await request("/batch", { method: "POST", body: input }));
}

export async function exportTodos(query: TodoQuery, signal?: AbortSignal): Promise<void> {
  const { page: _page, pageSize: _size, ...params } = query;
  const csv = loadMock
    ? await (await loadMock()).exportTodos(params)
    : await request("/export", { params, signal });
  signal?.throwIfAborted();
  if (typeof csv !== "string" || !csv) throw new Error("Invalid governance CSV");
  downloadCsvContent("governance-todos.csv", csv.startsWith("\uFEFF") ? csv : "\uFEFF" + csv);
}
