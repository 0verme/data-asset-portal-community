import assert from "node:assert/strict";
import test from "node:test";

import type { LineageEdge, LineageNode } from "../../api/lineage.ts";
import { toViewerGraph } from "./lineageAdapter.ts";
import { adjacentRelations, describeLineageNode, isDwfBoundary } from "./lineageNodePresentation.ts";
import { lineageUnavailableState } from "./lineageUnavailableState.ts";
import { formatLineageSnapshotTime } from "./lineageSnapshotTime.ts";
import { impactTableMetric } from "./lineageImpactPresentation.ts";
import { isRetailDemoScope, retailProgramDisplayName } from "./retailLineagePresentation.ts";

const table: LineageNode = {
  id: "table:analytics:orders",
  kind: "table",
  name: "ANALYTICS.ORDERS",
  displayName: "ANALYTICS.ORDERS",
  namespace: "analytics",
  schema: "analytics",
  attributes: { layer: "warehouse" },
};

test("qualified titles and redundant display names are presented once without changing node identity", () => {
  assert.deepEqual(describeLineageNode(table), {
    title: "ANALYTICS.ORDERS",
    subtitle: undefined,
    tableName: "ORDERS",
    namespace: undefined,
  });
  assert.equal(describeLineageNode({ ...table, displayName: " ORDERS " }).subtitle, undefined);
  const other = { ...table, id: "table:billing:orders", name: "ORDERS", schema: "billing", namespace: "billing", displayName: "订单" };
  const graph = toViewerGraph({ nodes: [table, other], edges: [] });
  assert.deepEqual(graph.nodes.map(({ id, label, subtitle }) => ({ id, label, subtitle })), [
    { id: table.id, label: "ORDERS", subtitle: table.name },
    { id: other.id, label: "订单", subtitle: "billing.ORDERS" },
  ]);
  assert.equal(table.displayName, "ANALYTICS.ORDERS");
  assert.deepEqual(graph.nodes[0]?.metadata?.["attributes"], table.attributes);
});

test("tasks without a business name retain a visible physical title at far zoom", () => {
  for (const displayName of [undefined, "BUILD_ORDERS"]) {
    const [node] = toViewerGraph({
      nodes: [{ id: "job:17", kind: "task", name: "BUILD_ORDERS", ...(displayName && { displayName }) }],
      edges: [],
    }).nodes;
    assert.equal(node?.label, "BUILD_ORDERS");
    assert.equal(node?.subtitle, undefined);
    assert.equal(node?.id, "job:17");
  }
});

test("retail job cards display the program name and retain the technical key for details and exports", () => {
  const key = "FIXTURE_BUILD_DWS_TRADE_SALES_STAT_1D";
  const programName = "全渠道销售日汇总";
  const job = {
    id: "task:retail:sales",
    kind: "task",
    name: key,
    displayName: key,
    attributes: { environment: "RETAIL_DEMO", sourceProfile: "retail-fixture", programKey: key, displayName: programName },
  };
  const unrelated = { ...job, id: "task:custom:sales", displayName: programName, attributes: {} };
  const withoutProgramName = {
    ...job, id: "task:retail:legacy", attributes: { ...job.attributes, displayName: " " },
  };
  const graph = toViewerGraph({ nodes: [job, unrelated, withoutProgramName], edges: [] });
  assert.deepEqual(graph.nodes.map(({ id, label, subtitle }) => [id, label, subtitle]), [
    [job.id, programName, undefined],
    [unrelated.id, programName, key],
    [withoutProgramName.id, key, undefined],
  ]);
  assert.equal(toViewerGraph({ nodes: [job], edges: [] }, "—", "en-US").nodes[0]?.label,
    "Publish daily omnichannel sales totals");
  assert.equal(describeLineageNode(job).title, key);
  assert.equal(describeLineageNode(job).subtitle, programName);
});

test("retail jobs sharing a business name show their respective layers", () => {
  const programName = "演示加工 · 会员活跃统计日表";
  const nodes = ["DWM", "DWS"].map(layer => ({
    id: layer,
    kind: "task",
    name: `FIXTURE_BUILD_${layer}_MEMBER_ACTIVITY_STAT_1D`,
    displayName: programName,
    attributes: { environment: "RETAIL_DEMO", sourceProfile: "retail-fixture", displayName: programName },
  }));
  assert.deepEqual(toViewerGraph({ nodes, edges: [] }).nodes.map(({ label, subtitle }) => [label, subtitle]), [
    [`DWM · ${programName}`, undefined],
    [`DWS · ${programName}`, undefined],
  ]);
});

test("retail audit names are bilingual without guessing unknown program names", () => {
  assert.equal(isRetailDemoScope("RETAIL_DEMO", "retail-fixture"), true);
  assert.equal(isRetailDemoScope("PROD", "retail-fixture"), false);
  assert.equal(retailProgramDisplayName("FIXTURE_AUDIT_DYNAMIC", "zh-CN"), "检查订单导出的动态目标");
  assert.equal(retailProgramDisplayName("FIXTURE_AUDIT_DYNAMIC", "en-US"), "Check a dynamic order export target");
  assert.equal(retailProgramDisplayName("constructor", "en-US"), undefined);
});

test("only complete snapshot evidence turns a zero into a verified result", () => {
  assert.equal(impactTableMetric(0, "snapshot", true, 3), 0);
  assert.equal(impactTableMetric(0, "snapshot", false, 1), "unknown");
  assert.equal(impactTableMetric(0, "local", false, 3), "unknown");
  assert.equal(impactTableMetric(2, "local", false, 3), 2);
  assert.equal(impactTableMetric(null, "unverified", false, 3), "unverified");
  assert.equal(impactTableMetric(null, "unverified", false, 0), "notApplicable");
});

test("full names and meaningful subtitles remain available to the viewer, with no inferred schema", () => {
  const name = "long_identifier_".repeat(8);
  const displayName = "较长的中文业务名称".repeat(6);
  const legacy = { ...table, name, displayName, schema: undefined };
  const graph = toViewerGraph({ nodes: [legacy], edges: [] });
  const node = graph.nodes[0];
  assert.equal(describeLineageNode(legacy).namespace, "analytics");
  assert.equal(node?.metadata?.["fullLabel"], displayName);
  assert.equal(node?.metadata?.["fullSubtitle"], name);
  assert.equal(node?.label, displayName);
  assert.equal(node?.subtitle, name);
});

test("other asset kinds retain their identity without inheriting a viewer type", () => {
  const graph = toViewerGraph({
    nodes: ["indicator", "report", "constructor"].map((kind) => ({ ...table, id: kind, kind })),
    edges: [],
  });
  assert.deepEqual(graph.nodes.map((node) => [node.id, node.type, node.metadata?.["kind"]]), [
    ["indicator", undefined, "indicator"],
    ["report", undefined, "report"],
    ["constructor", undefined, "constructor"],
  ]);
});

test("lineage snapshot times retain UTC, offsets and unspecified timezone semantics", () => {
  assert.deepEqual(formatLineageSnapshotTime("2026-07-20T02:00:00Z"), { text: "2026-07-20 02:00:00 UTC", hasOffset: true });
  assert.deepEqual(formatLineageSnapshotTime("2026-07-20T10:00:00.123+08:00"), { text: "2026-07-20 10:00:00 +08:00", hasOffset: true });
  assert.deepEqual(formatLineageSnapshotTime("2026-07-20 10:00:00"), { text: "2026-07-20 10:00:00", hasOffset: false });
  for (const input of [null, undefined, "", "invalid", "2026-02-30T01:00:00Z", "2026-07-20T24:00:00Z", "2026-07-20T03:00:00+09:99"]) {
    assert.equal(formatLineageSnapshotTime(input), null);
  }
});

test("loading, empty and unavailable snapshots remain distinct", () => {
  assert.equal(lineageUnavailableState(true, null), "loading");
  assert.equal(lineageUnavailableState(false, null, "no_active_snapshot"), "noActiveSnapshot");
  assert.equal(lineageUnavailableState(false, null, "empty_snapshot"), "emptySnapshot");
  assert.equal(lineageUnavailableState(false, "503", "empty_snapshot"), "error");
  assert.equal(lineageUnavailableState(false, ""), "error");
});

test("adjacency counts distinct peers per direction without projecting jobs or dropping parallel facts", () => {
  function edge(id: string, sourceId: string, targetId: string): LineageEdge {
    return { id, sourceId, targetId, kind: "table_to_task", generatedAt: "", confidence: "unknown",
      evidence: { type: "fixture", description: "" } };
  }
  const groups = adjacentRelations([
    edge("first", "a", "job"), edge("parallel", "a", "job"), edge("reverse", "job", "a"),
    edge("loop", "a", "a"), edge("other", "job", "b"), edge("unrelated", "x", "y"),
  ], "a");
  assert.deepEqual([...groups.downstream.keys()], ["job"]);
  assert.deepEqual(groups.downstream.get("job")?.map(item => item.id), ["first", "parallel"]);
  assert.deepEqual([...groups.upstream.keys()], ["job"]);
  assert.deepEqual(groups.self.get("a")?.map(item => item.id), ["loop"]);
});

test("DWF upstream stops follow the service rule, independent of schema grouping", () => {
  assert.equal(isDwfBoundary({ ...table, name: "dws_dwf.ORDERS" }), true);
  assert.equal(isDwfBoundary({ ...table, namespace: "DWF" }), true);
  assert.equal(isDwfBoundary({ ...table, attributes: { dwfBoundary: true } }), true);
  assert.equal(isDwfBoundary({ ...table, kind: "task", namespace: "dwf" }), false);
  assert.equal(isDwfBoundary({ ...table, schema: "dwf", attributes: { dwfBoundary: "false" } }), false);
});
