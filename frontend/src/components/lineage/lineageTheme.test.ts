import assert from "node:assert/strict";
import test from "node:test";
import type { DomainLineageGraph } from "@lineage-viewer/domain-adapter";
import { toViewerGraph } from "./lineageAdapter.ts";
import { lineageLegend, lineageTheme } from "./lineageTheme.ts";

const graph: DomainLineageGraph = {
  rootId: "sales",
  nodes: [
    { id: "sales", name: "SALES", displayName: "Sales", kind: "table", attributes: { schema: "analytics", layer: "DWS" } },
    ...["task", "indicator", "report", "push_job", "api", "constructor"].map(kind => ({ id: kind, name: kind, kind })),
  ],
  edges: [
    { id: "reference", sourceId: "sales", targetId: "report", kind: "report_reference" },
    { id: "delivery", sourceId: "sales", targetId: "push_job", kind: "push_delivery", evidence: { reference: "job" } },
  ],
};

test("card styling keeps domain identity, explicit schema, layer and persistent root emphasis", () => {
  const { nodes } = toViewerGraph(graph);
  const { nodeRenderer, nodeAlignment, portStyle } = lineageTheme(graph, "light", key => key, false);
  assert.equal(nodeAlignment, "center");
  assert.equal(portStyle, "circle");
  assert.ok(nodeRenderer);
  const cards = nodes.map(nodeRenderer);
  assert.deepEqual(cards.map(card => card?.icon), ["table", "job", "metric", "report", "send", "api", undefined]);
  assert.equal(cards[0]?.context, "kind.table · analytics · DWS");
  assert.equal(cards[0]?.badge, "canvasCurrent");
  assert.deepEqual(cards.filter(card => card?.emphasized), [cards[0]]);
  assert.equal(cards.at(-1)?.context, "kind.other");
  assert.equal(nodes[0]?.label, "Sales");
  assert.equal(nodes[0]?.subtitle, "analytics.SALES");
});

test("target wires follow the active theme without replacing reconciliation styles or edge evidence", () => {
  const { edges } = toViewerGraph(graph);
  const light = lineageTheme(graph, "light", key => key, false);
  const dark = lineageTheme(graph, "dark", key => key, false);
  assert.ok(light.edgeStyle && dark.edgeStyle);
  const [report, delivery] = edges.map(light.edgeStyle);
  assert.ok(report?.color && delivery?.color);
  assert.notEqual(report.color, delivery.color);
  assert.equal(report.dashed, false);
  assert.equal(delivery.dashed, true);
  assert.notEqual(dark.edgeStyle(edges[1]!)?.color, delivery.color);
  assert.equal(lineageTheme(graph, "light", key => key, true).edgeStyle, null);
  assert.equal(edges[1]?.id, "delivery");
  assert.deepEqual(edges[1]?.metadata?.["evidence"], { reference: "job" });
});

test("legend lists visible kinds once and equivalent schema and layer share one heading value", () => {
  const visible = {
    nodes: [
      { id: "root", kind: "table", name: "orders", attributes: { schema: "dwm", layer: "DWM" } },
      { id: "upstream", kind: "table", name: "items" },
      { id: "metric", kind: "indicator", name: "sales" },
    ],
    edges: [],
  };
  const { nodeRenderer } = lineageTheme(visible, "light", key => key, false);
  const root = toViewerGraph(visible).nodes[0]!;
  assert.equal(nodeRenderer?.(root)?.context, "kind.table · DWM");
  assert.equal(root.metadata?.["schema"], "dwm");
  assert.deepEqual(lineageLegend(visible, "light", key => key).map(item => item.kind), ["table", "indicator"]);
});
