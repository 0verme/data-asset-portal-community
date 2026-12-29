import assert from "node:assert/strict";
import test from "node:test";
import type { Todo } from "../../api/governanceTodos.ts";
import {
  actionsFor, assetKey, batchPayload, editPayload, initialDraft, needsReason, statuses, todoProblem,
} from "./model.ts";

const read = { canEdit: false, canDelete: false, canBatch: false, canExport: true };
const edit = { ...read, canEdit: true };
const remove = { ...read, canDelete: true };

test("review is the only route to completion, deletion and restoration use their own grant", () => {
  const workflow = {
    pending: ["start", "ignore"],
    in_progress: ["submit", "ignore"],
    review: ["complete", "return", "ignore"],
    ignored: ["reopen"],
    completed: ["reopen"],
  };
  for (const status of statuses) {
    const active = { status, deleted: false };
    const deleted = { status, deleted: true };
    assert.deepEqual(actionsFor(active, read), []);
    assert.deepEqual(actionsFor(active, edit), workflow[status]);
    assert.deepEqual(actionsFor(active, remove), ["delete"]);
    assert.deepEqual(actionsFor(deleted, edit), []);
    assert.deepEqual(actionsFor(deleted, { ...edit, canDelete: true }), ["restore"]);
  }
  assert.deepEqual(actionsFor({ status: "review", deleted: false }, { ...edit, canDelete: true })
    .filter(needsReason), ["return", "ignore", "delete"]);
  assert.ok(needsReason("reopen"));
  assert.ok(!needsReason("restore"));
});

test("edit keeps existing processing text and only sends stable typed asset identifiers", () => {
  const draft = initialDraft();
  assert.equal(draft.assignee, null);
  assert.equal(draft.dueDate, null);
  assert.deepEqual(draft.assets, []);
  const todo: Todo = {
    ...draft, id: "item-1", version: 4, title: "  Compare two records   ", source: "manual",
    createdBy: "demo", updatedBy: "admin", createdAt: "", updatedAt: "",
    status: "review", deleted: false, overdue: false,
    resolution: "Scope checked", note: "Amounts include refunds",
    assets: [
      { assetType: "table", assetId: "9", name: "sales" },
      { assetType: "report", assetId: "9", name: "sales" },
    ],
  };
  const next = initialDraft(todo);
  assert.notEqual(assetKey(todo.assets[0]!), assetKey(todo.assets[1]!));
  const payload = editPayload({ ...next, assignee: "demo" });
  assert.deepEqual(payload, {
    title: "Compare two records", priority: "medium", assignee: "demo", dueDate: null, description: "",
    note: todo.note, resolution: todo.resolution, reason: "",
    assets: [{ assetType: "table", assetId: "9" }, { assetType: "report", assetId: "9" }],
  });
  assert.equal(todo.assignee, null);
});

test("bulk selection preserves each version and distinguishes keeping an assignee from clearing one", () => {
  const rows = [{ id: "a", version: 9, assignee: "demo" }, { id: "b", version: 2, assignee: null }];
  const items = [{ id: "a", version: 9 }, { id: "b", version: 2 }];
  assert.equal(batchPayload(rows, undefined, undefined, ""), null);
  assert.equal(batchPayload([], "demo", "high", ""), null);
  assert.deepEqual(batchPayload(rows, undefined, "urgent", ""), { items, priority: "urgent", reason: "" });
  assert.deepEqual(batchPayload(rows, null, undefined, ""), { items, assignee: null, reason: "" });
  assert.deepEqual(batchPayload(rows, "demo", "high", "check"), {
    items, priority: "high", assignee: "demo", reason: "check",
  });
});

test("the UI invalidates unavailable records but distinguishes version conflicts without reflecting response data", () => {
  for (const status of [401, 403, 404]) {
    assert.equal(todoProblem({ status, payload: { error: { message: "restricted" } } }), "unavailable");
  }
  assert.equal(todoProblem({ status: 409 }), "conflict");
  assert.equal(todoProblem({ status: 422 }), "invalid");
  assert.equal(todoProblem(new Error("restricted")), "failed");
});
