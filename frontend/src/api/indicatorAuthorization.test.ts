import assert from "node:assert/strict";
import test from "node:test";
import { canConfirmAuthorization, canRevokeAuthorization, parseIndicatorAuthorization, parseIndicatorUsers } from "./indicatorAuthorization.ts";

const data = {
  status: "pending", preview: "a".repeat(64), serviceUrl: "https://search.example.invalid", catalogId: "test",
  users: [], purposes: [], metrics: [{ code: "A", name: "Metric A", attributes: ["code", "name", "formula"] }],
  tables: [{ name: "FIELD_SOURCE", fields: ["quantity"] }],
};

test("a reviewed preview is required to confirm a specific audience", () => {
  assert.equal(canConfirmAuthorization(parseIndicatorAuthorization({ data })), true);
  for (const change of [
    { status: "unconfigured" }, { status: "unavailable" }, { status: "review_required" },
    { metrics: [] }, { preview: undefined }, { catalogId: undefined }, { serviceUrl: undefined },
  ]) {
    assert.equal(canConfirmAuthorization(parseIndicatorAuthorization({ data: { ...data, ...change } })), false);
  }
  for (const change of [
    { serviceUrl: "https://user:pass@example.invalid" }, { serviceUrl: "https://example.invalid/?key=secret" },
    { status: "published" }, { users: ["reader-a"] }, { purposes: ["both"] }, { status: "approved" },
    { metrics: [{ code: "A", name: "Metric A", attributes: ["code", "name", "unknown"] }] },
  ]) assert.throws(() => parseIndicatorAuthorization({ data: { ...data, ...change } }));
});

test("a publication cannot enable a purpose outside the saved decision", () => {
  const published = { ...data, status: "published", users: ["reader-a"], purposes: ["ask"], indexGeneration: "generation" };
  const availability = { ask: true, development: false };
  assert.deepEqual(parseIndicatorAuthorization({ data: { ...published, availability } }).availability, availability);
  assert.throws(() => parseIndicatorAuthorization({ data: { ...published, availability: { ask: true, development: true } } }));
  assert.throws(() => parseIndicatorAuthorization({ data: { ...published, indexGeneration: undefined } }));
  assert.throws(() => parseIndicatorAuthorization({ data: { ...published, status: "authorized" } }));
});

test("only distinct explicit account lines can be submitted", () => {
  assert.deepEqual(parseIndicatorUsers("reader-a\r\n  reader-b \n"), ["reader-a", "reader-b"]);
  for (const invalid of ["", "    ", "a\na", "a".repeat(129), Array.from({ length: 33 }, (_, i) => i).join("\n")]) {
    assert.equal(parseIndicatorUsers(invalid), null);
  }
});

test("a retained decision can only be revoked when its source cannot be verified", () => {
  const retained = { status: "unavailable", preview: data.preview, users: ["qa"], purposes: ["development"],
    metrics: [], tables: [] };
  const parsed = parseIndicatorAuthorization({ data: retained });
  assert.equal(canConfirmAuthorization(parsed), false);
  assert.equal(canRevokeAuthorization(parsed), true);
  for (const change of [
    { preview: undefined }, { users: [], purposes: [] }, { status: "review_required" }, { metrics: data.metrics },
  ]) assert.equal(canRevokeAuthorization(parseIndicatorAuthorization({ data: { ...retained, ...change } })), false);
});

test("a complete multi-page metric grant and its publication must agree", () => {
  const metrics = Array.from({ length: 103 }, (_, n) => ({ ...data.metrics[0], code: String(n) }));
  const published = { ...data, status: "published", users: ["reader-a"], purposes: ["ask"], metrics,
    entityCount: metrics.length, chunkCount: 128, publishedAt: "2026-12-11T12:00:00+00:00", indexGeneration: "g",
    accountListed: true, purposeStatus: { ask: "configured", development: "unauthorized" },
    availability: { ask: true, development: false } };
  assert.equal(parseIndicatorAuthorization({ data: published }).metrics.length, metrics.length);
  for (const change of [{ entityCount: 16 }, { chunkCount: 3 }, { publishedAt: "invalid" }, { accountListed: false },
    { purposeStatus: { ask: "disabled", development: "unauthorized" } },
    { metrics: Array.from({ length: 257 }, () => data.metrics[0]), entityCount: 257, chunkCount: 257 }]) {
    assert.throws(() => parseIndicatorAuthorization({ data: { ...published, ...change } }));
  }
});
