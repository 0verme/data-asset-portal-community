import assert from "node:assert/strict";
import test from "node:test";
import { changePassword, passwordProblem } from "./changePassword.ts";
import { getNotifications, readNotifications } from "./notifications.ts";
import { getNotifications as mockPage, readNotifications as mockRead } from "../mock/notifications.ts";

const query = { page: 1, pageSize: 20, unreadOnly: false };
const owner = "account + ②";
const task = { id: "a1", kind: "todo", version: 2, title: "Review", updatedAt: "2026-01-01", read: false };
const data = { items: [task], total: 1, page: 1, pageSize: 20, unread: 1 };

test("private badge requests do not share a response across accounts; writes send only the selected identity", async t => {
  const calls: string[] = [];
  t.mock.method(globalThis, "fetch", async (path: string, options: RequestInit) => {
    const user = new Headers(options.headers).get("X-DAP-Account");
    calls.push(String(user));
    assert.equal(options.cache, "no-store");
    if (options.method === "POST") {
      assert.equal(path, "/api/account/notifications/read");
      assert.deepEqual(JSON.parse(String(options.body)), { id: task.id, version: task.version });
      return Response.json({ unread: 0 });
    }
    assert.equal(path, "/api/account/notifications?page=1&pageSize=20&unreadOnly=false");
    return Response.json(data);
  });
  const results = await Promise.all([owner, "reader"].map(user => getNotifications(query, undefined, true, user)));
  assert.equal(results[0]?.items[0]?.id, task.id);
  assert.deepEqual(calls, [encodeURIComponent(owner), "reader"]);
  const read = await readNotifications({ id: task.id, version: task.version }, new AbortController().signal, true, owner);
  assert.equal(read.unread, 0);
  assert.equal(calls[2], encodeURIComponent(owner));
});

test("malformed, mismatched or mixed read/unread notification pages do not populate the inbox", async t => {
  let response: unknown;
  t.mock.method(globalThis, "fetch", async () => Response.json(response));
  response = data;
  await assert.rejects(getNotifications(query, undefined, false, owner));
  for (response of [
    { ...data, unread: -1 }, { ...data, page: 2 }, { ...data, total: 0 },
    { ...data, items: [{ ...task, read: true }] }, { ...data, items: [{ ...task, kind: "unknown" }] },
  ]) {
    await assert.rejects(getNotifications({ ...query, unreadOnly: true }, undefined, true, owner));
  }
});

test("password changes retain input whitespace, carry the identity guard and never echo arbitrary server messages", async t => {
  const current = " " + crypto.randomUUID();
  const next = crypto.randomUUID() + " ";
  t.mock.method(globalThis, "fetch", async (path: string, options: RequestInit) => {
    assert.equal(path, "/api/auth/change-password");
    assert.equal(options.method, "POST");
    assert.equal(new Headers(options.headers).get("X-DAP-Account"), encodeURIComponent(owner));
    assert.deepEqual(JSON.parse(String(options.body)), { currentPassword: current, newPassword: next });
    return Response.json({ message: "ok" });
  });
  await changePassword(current, next, new AbortController().signal, owner);
  assert.equal(passwordProblem({ payload: { error: { code: "CURRENT_PASSWORD_INCORRECT" } } }), "incorrect");
  assert.equal(passwordProblem({ payload: { error: { code: "PASSWORD_CHANGE_CONFLICT" } } }), "conflict");
  assert.equal(passwordProblem({ payload: { error: { message: next } } }), "failure");
});

test("mock read markers survive reload, stay bound to a task version and never persist its title", async t => {
  const original = Object.getOwnPropertyDescriptor(globalThis, "window");
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "window", original);
    else Reflect.deleteProperty(globalThis, "window");
  });
  const memory = new Map([["dap_auth", JSON.stringify({ role: "admin", user: "admin" })]]);
  const localStorage = {
    getItem: (key: string) => memory.get(key) ?? null,
    setItem: (key: string, value: string) => memory.set(key, value),
  };
  Object.defineProperty(globalThis, "window", { configurable: true, value: { localStorage } });
  const initial = await mockPage(query, undefined, true, "admin");
  const item = initial.items[0]!;
  assert.ok(initial.unread > 0 && item.id);
  assert.equal((await mockPage(query, undefined, false, "admin")).total, 0);
  await assert.rejects(mockPage(query, undefined, true, "other"));
  const { signal } = new AbortController();
  await assert.rejects(mockRead({ id: item.id, version: item.version + 1 }, signal, true, "admin"));
  await mockRead({ id: item.id, version: item.version }, signal, true, "admin");
  assert.equal((await mockPage(query, undefined, true, "admin")).unread, initial.unread - 1);
  assert.equal([...memory.values()].join("").includes(item.title), false);
  await mockRead({ all: true }, signal, true, "admin");
  assert.equal((await mockPage({ ...query, unreadOnly: true }, undefined, true, "admin")).items.length, 0);
});
