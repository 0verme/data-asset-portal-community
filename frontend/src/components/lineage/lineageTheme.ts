import type { DomainLineageGraph } from "@lineage-viewer/domain-adapter";
import type { LineageNodeIcon, LineageViewerOptions } from "lineage-viewer";
import type { ResolvedTheme } from "../../appearance/preferences.ts";
import { lineageNodeKindKey } from "./lineageNodePresentation.ts";

type Label = ReturnType<typeof lineageNodeKindKey> | "impact.kind.api" | "canvasCurrent";
type Translate = (key: Label) => string;
type Paint = { icon: LineageNodeIcon } & Record<ResolvedTheme, [accent: string, wire: string]>;

// Viewer callbacks accept hex paint values. Keep the icon, ports and incoming
// wires keyed by the domain kind (several kinds share the same viewer type).
const paints = new Map<string, Paint>([
  ["table",     { icon: "table",  light: ["#307cdb", "#699ee1"], dark: ["#75b7ff", "#6ca8ec"] }],
  ["task",      { icon: "job",    light: ["#b8741b", "#d9963c"], dark: ["#ffba70", "#e0a259"] }],
  ["indicator", { icon: "metric", light: ["#7354db", "#8c77e6"], dark: ["#b09afb", "#a090f2"] }],
  ["report",    { icon: "report", light: ["#069e93", "#47b2a9"], dark: ["#50d2ba", "#43bca9"] }],
  ["push_job",  { icon: "send",   light: ["#da801b", "#e69a49"], dark: ["#ffc174", "#eda963"] }],
  ["api",       { icon: "api",    light: ["#137d9e", "#459cba"], dark: ["#6ad8f5", "#55bedb"] }],
]);

function kindLabel(kind: string, label: Translate) {
  return kind === "api" ? label("impact.kind.api") : label(lineageNodeKindKey(kind));
}

export function lineageLegend(graph: DomainLineageGraph, theme: ResolvedTheme, label: Translate) {
  const visible = new Set(graph.nodes.map(node => node.kind));
  return Array.from(paints)
    .filter(([kind]) => visible.has(kind))
    .map(([kind, paint]) => ({ kind, label: kindLabel(kind, label), color: paint[theme][0] }));
}

export function lineageTheme(
  graph: DomainLineageGraph,
  theme: ResolvedTheme,
  label: Translate,
  comparison: boolean,
): Pick<LineageViewerOptions, "nodeAlignment" | "portStyle" | "nodeRenderer" | "edgeStyle"> {
  const kinds = new Map(graph.nodes.map(({ id, kind }) => [id, kind]));
  return {
    nodeAlignment: "center",
    portStyle: "circle",
    nodeRenderer(node) {
      const kind = kinds.get(node.id) ?? "";
      const paint = paints.get(kind);
      const rawSchema = node.metadata?.["schema"];
      const schema = typeof rawSchema === "string" ? rawSchema.trim() : undefined;
      const layer = node.layer?.trim();
      const duplicate = schema?.toLowerCase() === layer?.toLowerCase();
      const context = [kindLabel(kind, label), !duplicate && schema, layer].filter(Boolean).join(" · ");
      return {
        context,
        ...(paint && { icon: paint.icon, accent: paint[theme][0] }),
        ...(node.id === graph.rootId && { emphasized: true, badge: label("canvasCurrent") }),
      };
    },
    // Reconciliation colors and dashes describe the evidence status, not the target.
    edgeStyle: comparison ? null : (edge) => {
      const kind = kinds.get(edge.target) ?? "";
      const paint = paints.get(kind);
      return paint && { color: paint[theme][1], width: 1.55, dashed: kind === "push_job" };
    },
  };
}
