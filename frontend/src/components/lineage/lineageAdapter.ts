import {
  toViewerGraph as adaptDomainGraph,
  type DomainLineageGraph,
} from "@lineage-viewer/domain-adapter";

import { resolveLineageNodeSchema } from "./lineageAssetNavigation.ts";
import { describeLineageNode, retailTaskLabels } from "./lineageNodePresentation.ts";

export function toViewerGraph(
  graph: DomainLineageGraph,
  missing = "—",
  language = "zh-CN",
): ReturnType<typeof adaptDomainGraph> {
  const retailJobNames = retailTaskLabels(graph.nodes, language);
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
      return retailJobNames.get(node.id) || subtitle || tableName || title || missing;
    },
    nodeSubtitle: (node) => {
      const { subtitle, tableName, title } = describeLineageNode(node);
      if (retailJobNames.has(node.id)) return undefined;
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
