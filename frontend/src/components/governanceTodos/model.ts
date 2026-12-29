import { normalizeApiError } from "../../api/errorNormalizer.ts";
import type {
  Todo, TodoAction, TodoAsset, TodoBatchInput, TodoInput, TodoPriority, TodoStatus,
} from "../../api/governanceTodos.ts";

export const views = ["all", "mine", "overdue", "review", "completed", "deleted"] as const;
export const statuses = ["pending", "in_progress", "review", "completed", "ignored"] as const;
export const priorities = ["urgent", "high", "medium", "low"] as const;
export const assetTypes = ["table", "indicator", "report", "api"] as const;
export const sorts = ["updatedAt", "createdAt", "dueDate", "priority", "title"] as const;

export interface TodoAccess {
  canEdit: boolean;
  canDelete: boolean;
  canBatch: boolean;
  canExport: boolean;
}

const transitions: Record<TodoStatus, TodoAction[]> = {
  pending: ["start", "ignore"],
  in_progress: ["submit", "ignore"],
  review: ["complete", "return", "ignore"],
  completed: ["reopen"],
  ignored: ["reopen"],
};

export function actionsFor(todo: Pick<Todo, "status" | "deleted">, access: TodoAccess): TodoAction[] {
  if (todo.deleted) return access.canDelete ? ["restore"] : [];
  const actions = access.canEdit ? [...transitions[todo.status]] : [];
  if (access.canDelete) actions.push("delete");
  return actions;
}

export function needsReason(action: TodoAction) {
  return ["return", "ignore", "reopen", "delete"].includes(action);
}

export function assetKey(asset: TodoAsset) {
  return `${asset.assetType}:${asset.assetId}`;
}

// The draft contains only editable fields. It is created from a fresh detail response, never a list row.
export type TodoDraft = Omit<TodoInput, "assets" | "reason"> & { assets: TodoAsset[]; reason: string };

export function initialDraft(todo?: Todo): TodoDraft {
  return {
    title: todo?.title ?? "",
    description: todo?.description ?? "",
    priority: todo?.priority ?? "medium",
    assignee: todo?.assignee ?? null,
    dueDate: todo?.dueDate ?? null,
    note: todo?.note ?? "",
    resolution: todo?.resolution ?? "",
    assets: todo?.assets ?? [],
    reason: "",
  };
}

export function editPayload(draft: TodoDraft): TodoInput {
  return {
    ...draft,
    title: draft.title.trim(),
    assets: draft.assets.map(({ assetType, assetId }) => ({ assetType, assetId })),
  };
}

export function batchPayload(
  selection: TodoBatchInput["items"],
  assignee: string | null | undefined,
  priority: TodoPriority | undefined,
  reason: string,
): TodoBatchInput | null {
  if (!selection.length || (assignee === undefined && !priority)) return null;
  return {
    items: selection.map(({ id, version }) => ({ id, version })),
    ...(assignee !== undefined ? { assignee } : {}),
    ...(priority ? { priority } : {}),
    reason,
  };
}

export type TodoProblem = "unavailable" | "conflict" | "invalid" | "failed";

export function todoProblem(error: unknown): TodoProblem {
  const { status } = normalizeApiError(error);
  if (status === 401 || status === 403 || status === 404) return "unavailable";
  if (status === 409) return "conflict";
  if (status === 422 || status === 400) return "invalid";
  return "failed";
}
