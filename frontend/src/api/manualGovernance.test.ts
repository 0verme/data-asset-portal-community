import assert from "node:assert/strict";
import test from "node:test";
import { editionPage } from "./manualGovernance.ts";
import { registrationChoices } from "./mappingReferences.ts";
import { ReferencePageError } from "./referenceOptions.ts";

const signal = new AbortController().signal;
const live = { id: 0, status: "active", edition: "old" };
const page = { page: 1, pageSize: 1, hasMore: true, items: [live] };
const read = () => editionPage("8", 1, 20, true, signal);
const response = (value: unknown) => new Response(JSON.stringify(value), { headers: { "Content-Type": "application/json" } });

test("edition pages require complete paging metadata and unique signed keys", async t => {
  let fixture: unknown = page;
  t.mock.method(globalThis, "fetch", async () => response(fixture));
  assert.deepEqual(await read(), { items: [live], pageSize: 1, hasMore: true });
  for (fixture of [
    null, {}, { ...page, page: 2 }, { ...page, pageSize: null, hasMore: false },
    { ...page, pageSize: 21 }, { ...page, hasMore: "yes" }, { ...page, items: [] },
    { items: [], hasMore: false }, { items: [null] }, { items: [live, live] },
    { ...page, items: [{ ...live, id: "9223372036854775808" }] },
    { items: [{ ...live, edition: {} }] },
  ]) await assert.rejects(read, ReferencePageError);
});

test("legacy editions retain the full list for detail and only active choices", async t => {
  const rows = [live, { ...live, id: -1, status: "retired" },
    ...Array.from({ length: 25 }, (_, i) => ({ ...live, id: i + 1 }))];
  const calls = t.mock.method(globalThis, "fetch", async () => response({ items: rows }));
  const detail = await editionPage("8", 1, 20, false, signal);
  assert.deepEqual(detail, { items: rows, pageSize: 20, hasMore: false });
  assert.deepEqual(await read(), { items: rows.filter(item => item.status === "active"), pageSize: 20, hasMore: false });
  assert.equal(calls.mock.callCount(), 2);
});

test("a malformed bound registration cannot create a selectable identity", async t => {
  let fixture: unknown;
  t.mock.method(globalThis, "fetch", async () => response({ items: [fixture], total: 1 }));
  const choices = () => registrationChoices({ keyword: "", page: 1, pageSize: 20 }, signal);
  for (fixture of [null, {}, { tableId: "8/standards", version: 1, identity: { assetId: 2 } },
    { tableId: 8, version: 1, identity: null }, { tableId: 8, version: 0, identity: { assetId: 2 } },
  ]) await assert.rejects(choices, ReferencePageError);
  fixture = { tableId: "-9223372036854775808", version: 1, identity: { assetId: 2 } };
  assert.deepEqual((await choices()).items, [fixture]);
});
