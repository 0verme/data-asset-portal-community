import assert from "node:assert/strict";
import test from "node:test";

import { resolveInitialView } from "./lineageInitialView.ts";

const bootstrap = {
  mode: "persistent", status: "ready", snapshotId: "s1", snapshotName: "A", snapshotAt: "",
  defaultRootId: "root", nodeCount: 301, edgeCount: 805,
};
const displayed = { bootstrap, bootstrapVersion: "a" };
const graph = {
  rootId: "next", view: "table", nodes: [], edges: [], truncated: false,
  snapshot: { snapshotId: "s1", generatedAt: "", generator: { name: "", version: "" } },
};
const partial = { graph, bootstrapUnchanged: true, bootstrapVersion: "a", noticeCode: null } as const;

test("root changes keep complete metadata only for the exact displayed version", () => {
  const result = resolveInitialView(partial, "next", displayed);
  assert.equal(result.bootstrap, bootstrap);
  assert.equal(result.graph, graph);
  assert.throws(() => resolveInitialView(partial, "next", null));
  assert.throws(() => resolveInitialView(partial, "other", displayed));
  assert.throws(() => resolveInitialView(partial, "next", { ...displayed, bootstrapVersion: "b" }));
  for (const changed of [{ status: "empty_snapshot" }, { snapshotId: "s2" }]) {
    assert.throws(() => resolveInitialView(partial, "next", { ...displayed, bootstrap: { ...bootstrap, ...changed } }));
  }
});

test("full, legacy and empty responses supersede a displayed publication", () => {
  const old = { ...bootstrap, nodeCount: 10 };
  const legacy = { bootstrap: old, graph, noticeCode: null };
  const updated = { ...legacy, bootstrapVersion: "b" };
  const empty = { bootstrap: { ...old, status: "no_active_snapshot" }, graph: null, noticeCode: null };
  for (const response of [legacy, updated, empty]) {
    assert.equal(resolveInitialView(response, "next", displayed), response);
  }
});
