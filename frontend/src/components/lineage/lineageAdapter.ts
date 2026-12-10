import {
  toViewerGraph as adaptDomainGraph,
  type DomainLineageGraph,
} from "@lineage-viewer/domain-adapter";

import { resolveLineageNodeSchema } from "./lineageAssetNavigation.ts";
import { describeLineageNode, isRetailDemoTask } from "./lineageNodePresentation.ts";
import { retailProgramDisplayName } from "./retailLineagePresentation.ts";

export function toViewerGraph(
  graph: DomainLineageGraph,
  missing = "—",
  language = "zh-CN",
): ReturnType<typeof adaptDomainGraph> {
  const retailJobNames = new Map<string, number>();
  for (const node of graph.nodes) {
    if (!isRetailDemoTask(node)) continue;
    const { subtitle: programName } = describeLineageNode(node);
    if (programName) retailJobNames.set(programName, (retailJobNames.get(programName) ?? 0) + 1);
  }
  const result = adaptDomainGraph(graph, {
    nodeTypes: ({ kind }) => {
      switch (kind) {
        case "table": return "table";
        case "task": return "job";
        case "push_job": return "dataset";
        default: return undefined;
      }
    },
    nodeLabel: (node) => {
      const { subtitle, tableName, title } = describeLineageNode(node);
      if (isRetailDemoTask(node) && subtitle) {
        const label = retailProgramDisplayName(node.name, language, subtitle) ?? subtitle;
        if (label === subtitle && (retailJobNames.get(subtitle) ?? 0) > 1) {
          // The Viewer hides subtitles at far zoom, so qualify duplicate labels.
          const layer = /^FIXTURE_BUILD_(DWD|DWM|DWS)_/.exec(node.name)?.[1];
          if (layer) return `${layer} · ${label}`;
        }
        return label;
      }
      return subtitle || tableName || title || missing;
    },
    nodeSubtitle: (node) => {
      const { subtitle, tableName, title } = describeLineageNode(node);
      if (isRetailDemoTask(node) && subtitle) return undefined;
      return subtitle || title !== tableName ? title : undefined;
    },
    edgeLabel: (edge) => edge.kind,
    edgeTypes: (edge) =>
      edge.kind === "push_delivery" ? "dependency" : "lineage",
    maxLabelLength: null,
    maxSubtitleLength: null,
  });
  // The viewer renders card context from kind, explicit schema and layer.
  result.nodes.forEach((card, index) => {
    const source = graph.nodes[index]!;
    const layer = source.attributes?.["layer"];
    delete card.layer;
    if (source.kind === "table") {
      card.layer = typeof layer === "string" && layer.trim() ? layer : missing;
      card.metadata = { ...card.metadata, schema: resolveLineageNodeSchema(source) || missing };
    }
  });
  return result;
}
