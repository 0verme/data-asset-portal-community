import assert from "node:assert/strict";
import test from "node:test";

import {
  applyTodoAction, batchUpdateTodos, createTodo, getTodo, getTodoAssets, getTodoAssignees, getTodoHistory,
  exportTodos, getHealthReport, getHealthReports, getTodos, updateTodo,
} from "../mock/governanceTodos.ts";
import { deleteReport } from "./report.ts";
import { createUser, deleteUser, updateUser } from "./systemUsers.ts";
import {
  getHealthReport as getRemoteReport, getHealthReports as getRemoteReports,
  getTodo as getRemoteTodo, getTodos as getRemoteTodos, type TodoInput,
} from "./governanceTodos.ts";
import { editPayload, initialDraft } from "../components/governanceTodos/model.ts";
import { healthDestination, todoAssetTarget } from "../routing/todoAssetTarget.ts";

const draft: TodoInput = {
  title: "Check scope", description: "Synthetic", assets: [], assignee: null,
  priority: "medium", dueDate: "2001-01-01", note: "", resolution: "",
};

function mockSession(role: string) {
  Object.defineProperty(globalThis, "window", {
    configurable: true,
    value: { localStorage: { getItem: () => JSON.stringify({ role, user: role }) } },
  });
}

test("mock to-dos retain versions and processing history, filter by view and hide deleted links", async (t) => {
  const original = Object.getOwnPropertyDescriptor(globalThis, "window");
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "window", original);
    else Reflect.deleteProperty(globalThis, "window");
  });
  await assert.rejects(getTodos({}), { status: 403 });
  mockSession("admin");
  const { items, counts } = await getTodos({ pageSize: 2, sort: "priority" });
  assert.equal(items.length, 2);
  assert.equal(items[0]?.priority, "urgent");
  assert.ok(counts.all > 2 && counts.mine && counts.review && counts.completed && counts.overdue);
  assert.deepEqual((await getTodoAssignees("admin", 1, 10)).items, [{ user: "admin", name: "演示系统管理员" }]);
  assert.equal((await getTodoAssignees("service_demo", 1, 10)).total, 0);

  const task = await createTodo(draft);
  assert.equal(task.overdue, true);
  const { items: reports } = await getTodoAssets("report", "RPT_STORE_WEEKLY", 1, 8);
  const { items: metrics } = await getTodoAssets("indicator", "ORD00002", 1, 8);
  const linked = await updateTodo(task.id, { ...draft, version: task.version, assets: [...reports, ...metrics] });
  assert.equal(linked.assets.length, 2);
  assert.equal((await getTodos({ q: "check scope", assetType: "indicator", unassigned: true })).total, 1);
  await assert.rejects(updateTodo(task.id, { ...draft, version: task.version }), { status: 409 });

  const username = "__unassigned__";
  await createUser({ username, displayName: "Demo", role: "maintainer" });
  const assigned = await createTodo({ ...draft, title: "New scope", assignee: username });
  assert.deepEqual((await getTodos({ assignee: username })).items, [assigned]);
  assert.equal((await getTodos({ q: "New scope", unassigned: true })).total, 0);

  const renamed = { username: "renamed", displayName: "Demo", role: "maintainer" };
  await updateUser(username, renamed);
  assert.equal((await getTodo(assigned.id)).assignee, renamed.username);
  await deleteUser(renamed.username);
  await createUser(renamed);
  assert.equal((await getTodo(assigned.id)).assignee, null);
  assert.deepEqual((await getTodoHistory(assigned.id, 1, 10)).items.map((event) => event.version), [3, 2, 1]);

  const second = await createTodo({ ...draft, title: "=synthetic" });
  await assert.rejects(batchUpdateTodos({ items: [second, task], priority: "urgent" }), { status: 409 });
  assert.equal((await getTodo(second.id)).priority, draft.priority);
  await batchUpdateTodos({ items: [second, linked], priority: "urgent", assignee: "admin" });
  assert.equal((await getTodos({ view: "mine", q: "=synthetic" })).total, 1);
  assert.match(await exportTodos({ q: "=synthetic" }), /'=synthetic/);
  let current = await getTodo(task.id);
  await assert.rejects(applyTodoAction(task.id, { version: current.version, action: "complete", reason: "" }), { status: 409 });
  for (const action of ["start", "submit", "return", "submit", "complete", "reopen", "ignore", "delete"] as const) {
    current = await applyTodoAction(task.id, { version: current.version, action, reason: "verified" });
    if (action === "complete" || action === "ignore") assert.equal(current.overdue, false);
  }
  assert.equal((await getTodos({ q: task.title })).total, 0);
  assert.equal((await getTodos({ view: "deleted" })).total, 1);

  mockSession("maintainer");
  assert.equal((await getTodos({})).counts.deleted, 0);
  await assert.rejects(getTodo(task.id), { status: 404 });
  await assert.rejects(getTodos({ view: "deleted" }), { status: 403 });
  await assert.rejects(exportTodos({}), { status: 403 });
  await assert.rejects(batchUpdateTodos({ items: [second], priority: "low" }), { status: 403 });

  mockSession("admin");
  current = await applyTodoAction(task.id, { version: current.version, action: "restore", reason: "" });
  assert.equal(current.status, "ignored");
  const events = await getTodoHistory(task.id, 1, 3);
  assert.equal(events.total, current.version);
  assert.deepEqual(events.items.map((entry) => entry.action), ["restore", "delete", "ignore"]);
  await updateTodo(task.id, { ...draft, version: current.version });
  await deleteReport("RPT_STORE_WEEKLY");
  await assert.rejects(getTodoHistory(task.id, 1, 3), { status: 404 });
  assert.equal((await getTodos({ q: task.title })).total, 0);
  assert.ok(!(await exportTodos({})).includes(task.title));
});

test("governance links use the active detail route keys, including numeric table identities", () => {
  const name = "sales.orders";
  assert.deepEqual(todoAssetTarget({ assetType: "table", assetId: "282", name }),
    { module: "dwm", assetId: 282, assetName: name });
  assert.deepEqual(todoAssetTarget({ assetType: "indicator", assetId: "M", name }),
    { module: "indicator", indicatorRoute: { page: "view", id: "M" } });
  assert.deepEqual(todoAssetTarget({ assetType: "report", assetId: "R/1", name }),
    { module: "report", reportRoute: { page: "view", code: "R/1" } });
  assert.deepEqual(todoAssetTarget({ assetType: "api", assetId: "A", name }),
    { module: "apiAsset", apiAssetRoute: { page: "view", code: "A" } });
  const checked = { assetId: "282", name, bindingId: "binding" };
  assert.deepEqual(todoAssetTarget(healthDestination({ ...checked, module: "mapping" })!),
    { module: "mapping", mappingRoute: { tab: "table", sourceSystemId: "", sourceTable: "", dwfTable: "", tablePk: "282" } });
  for (const module of ["dwm", "lineage", "indicator", "report", "apiAsset"] as const) {
    const target = healthDestination({ ...checked, module });
    assert.equal(todoAssetTarget(target!).module, module === "lineage" ? "dwm" : module);
  }
  for (const module of ["upstream", "push", "root", "codeTable"] as const) {
    assert.equal(healthDestination({ ...checked, module }), null);
  }
});

test("report histories require both grants and preserve source, evidence and fixed links across edits", async (t) => {
  const original = Object.getOwnPropertyDescriptor(globalThis, "window");
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "window", original);
    else Reflect.deleteProperty(globalThis, "window");
  });
  mockSession("admin");
  const page = await getHealthReports({ page: 2, pageSize: 1, q: "warehouse" });
  assert.equal(page.total, 2);
  assert.equal(page.items[0]?.source, "system");
  const report = await getHealthReport(page.items[0]!.id);
  const finding = report.findings[0]!;
  const before = await getTodo(finding.todo!.id);
  const payload = editPayload(initialDraft(before));
  assert.ok(!("health" in payload || "source" in payload));
  await assert.rejects(updateTodo(before.id, { ...payload, version: before.version, assets: [] }), { status: 422 });
  const after = await updateTodo(before.id, { ...payload, version: before.version, note: "Confirmed", priority: "high" });
  assert.deepEqual(after.health, before.health);
  assert.equal(after.source, "ai");
  assert.equal((await getHealthReports({ todoId: before.id })).total, 2);
  assert.equal((await getHealthReports({ bindingId: finding.asset.bindingId })).total, 2);
  assert.equal((await getHealthReports({ bindingId: "unrelated" })).total, 0);

  for (const permission of ["governance_todo:read", "metadata:read"]) {
    Object.defineProperty(globalThis, "window", {
      configurable: true,
      value: { localStorage: { getItem: () => JSON.stringify({ user: "qa", permissions: [permission] }) } },
    });
    await assert.rejects(getHealthReports({}), { status: 403 });
    await assert.rejects(getHealthReport(report.id), { status: 403 });
    await assert.rejects(getTodo(before.id), { status: permission === "metadata:read" ? 403 : 404 });
  }
});

test("private report pages validate the report, preserve coverage gaps and never invent an inaccessible latest report", async (t) => {
  const original = globalThis.fetch;
  t.after(() => { globalThis.fetch = original; });
  const row = {
    id: "report-1", catalogId: "demo", source: "ai", title: "Review", summary: "Scope", checkedAt: "2026-01-01",
    policyRevision: 1, severity: "unknown", issueCount: 1, checkedCount: 1,
  };
  const query = { q: "a & b", page: 2, pageSize: 10, todoId: "todo-1", bindingId: "binding" };
  let requests = 0;
  globalThis.fetch = async (url, init) => {
    assert.equal(String(url), "/api/governance-todos/reports?q=a+%26+b&page=2&pageSize=10&todoId=todo-1&bindingId=binding");
    assert.equal(init?.cache, "no-store");
    assert.equal(init?.credentials, "include");
    requests++;
    return Response.json({ items: [row], total: 11, page: 2, pageSize: 10 });
  };
  const [page] = await Promise.all([getRemoteReports(query), getRemoteReports(query)]);
  assert.equal(requests, 2);
  assert.deepEqual(page.items, [row]);
  const asset = { module: "upstream", bindingId: "binding", name: "Store", assetId: "7" };
  const coverage = [{
    module: "lineage", status: "not_checked", sampled: 0, checked: null, issues: null,
    excluded: null, affected: null, unknown: null,
  }];
  const finding = {
    asset, ruleCode: "MISSING_OWNER", recommendation: "<b>check</b>", severity: "warning", position: 1, count: 1,
    missingFields: ["owner_name"], evidenceKind: "catalog_record", todo: null,
    impact: { coverage: "unknown", truncated: true, downstreamCount: null, snapshotId: null },
  };
  const report = { ...row, coverage, findings: [finding] };
  globalThis.fetch = async () => Response.json({ data: report });
  assert.deepEqual(await getRemoteReport(row.id), report);
  await assert.rejects(getRemoteReport("report-2"), /identity/);
  await assert.rejects(getRemoteReport(".."), { name: "ZodError" });
  globalThis.fetch = async () => Response.json({ data: {
    ...report, findings: [{ ...finding, asset: { ...asset, module: "lineage", assetId: "9007199254740994" } }],
  } });
  await assert.rejects(getRemoteReport(row.id), { name: "ZodError" });
  const health = { asset, ruleCode: "MISSING_OWNER", reportId: null, lastSeenAt: row.checkedAt };
  globalThis.fetch = async () => Response.json({ data: {
    ...draft, health, id: "todo-1", version: 2, source: "ai", status: "pending", deleted: false, overdue: true,
    createdAt: "2026-01-01", updatedAt: "2026-01-02", createdBy: "ai", updatedBy: "admin",
  } });
  assert.deepEqual((await getRemoteTodo("todo-1")).health, health);
});

test("the remote to-do client keeps private reads separate and rejects malformed or mismatched records", async (t) => {
  const original = globalThis.fetch;
  t.after(() => { globalThis.fetch = original; });
  const row = {
    ...draft, id: "remote-1", version: 2, source: "manual", status: "pending", deleted: false, overdue: true,
    createdAt: "2026-01-01", updatedAt: "2026-01-02", createdBy: "admin", updatedBy: "admin",
  };
  const counts = { all: 1, mine: 0, overdue: 1, review: 0, completed: 0, deleted: 0 };
  const query = { q: "a & b", page: 1, pageSize: 20 };
  let requests = 0;
  globalThis.fetch = async (url, init) => {
    assert.equal(String(url), "/api/governance-todos?q=a+%26+b&page=1&pageSize=20");
    assert.equal(init?.cache, "no-store");
    assert.equal(init?.credentials, "include");
    requests++;
    return Response.json({ items: [row], total: 1, page: 1, pageSize: 20, counts });
  };
  const [page] = await Promise.all([getRemoteTodos(query), getRemoteTodos(query)]);
  assert.equal(requests, 2);
  assert.deepEqual(page.items, [row]);

  globalThis.fetch = async () => Response.json({ data: row });
  await assert.rejects(getRemoteTodo("other"), /identity/);
  globalThis.fetch = async () => Response.json({ items: [], total: 0 });
  await assert.rejects(getRemoteTodos(query), { name: "ZodError" });
  globalThis.fetch = async () => Response.json({ error: { message: "denied" } }, { status: 403 });
  await assert.rejects(getRemoteTodos(query), { status: 403 });
});

test("concurrent edits, transitions and overlapping batches can commit each version only once", async (t) => {
  const original = Object.getOwnPropertyDescriptor(globalThis, "window");
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "window", original);
    else Reflect.deleteProperty(globalThis, "window");
  });
  mockSession("admin");

  async function race(first: Promise<unknown>, second: Promise<unknown>) {
    const settled = await Promise.allSettled([first, second]);
    assert.equal(settled.filter((x) => x.status === "fulfilled").length, 1);
    assert.equal(settled.find((x) => x.status === "rejected")?.reason.status, 409);
  }
  const edited = await createTodo(draft);
  await race(
    updateTodo(edited.id, { ...draft, note: "first", version: 1 }),
    updateTodo(edited.id, { ...draft, note: "second", version: 1 }),
  );
  const transitioned = await createTodo(draft);
  await race(
    applyTodoAction(transitioned.id, { version: 1, action: "start", reason: "" }),
    applyTodoAction(transitioned.id, { version: 1, action: "ignore", reason: "duplicate" }),
  );
  const [left, shared, right] = await Promise.all([createTodo(draft), createTodo(draft), createTodo(draft)]);
  await race(
    batchUpdateTodos({ items: [left, shared], priority: "low" }),
    batchUpdateTodos({ items: [right, shared], priority: "urgent" }),
  );
  for (const item of [edited, transitioned, shared]) {
    const history = await getTodoHistory(item.id, 1, 10);
    assert.deepEqual(history.items.map((entry) => entry.version), [2, 1]);
  }
  const priority = (await getTodo(shared.id)).priority;
  const [winner, loser] = priority === "low" ? [left, right] : [right, left];
  assert.equal((await getTodo(winner.id)).priority, priority);
  assert.deepEqual(await getTodo(loser.id), loser);
});
