import type { LineageNode } from "../../api/lineage.ts";
import { resolveLineageNodeSchema } from "./lineageAssetNavigation.ts";
import { isRetailDemoScope, retailProgramDisplayName } from "./retailLineagePresentation.ts";

type NodeLabelMetadata = Pick<LineageNode, "kind" | "name" | "schema"> & {
  attributes?: LineageNode["attributes"] | undefined;
  namespace?: string | undefined;
  displayName?: string | undefined;
};

export function isRetailDemoTask({ kind, attributes }: NodeLabelMetadata) {
  return kind === "task"
    && isRetailDemoScope(attributes?.["environment"], attributes?.["sourceProfile"]);
}

export function describeLineageNode(node: NodeLabelMetadata) {
  const name = node.name.trim();
  const schema = resolveLineageNodeSchema(node);
  const tableName = schema && name.toLowerCase().startsWith(`${schema.toLowerCase()}.`)
    ? name.slice(schema.length + 1)
    : name;
  const title = schema && !name.includes(".") ? `${schema}.${name}` : name;
  const programName = isRetailDemoTask(node) ? node.attributes?.["displayName"] : undefined;
  const displayName = (typeof programName === "string" && programName.trim()) || node.displayName?.trim();
  const subtitle = displayName && ![name, title, tableName].includes(displayName)
    ? displayName
    : undefined;
  const namespace = node.namespace?.trim();
  const showNamespace = namespace && !title.toLowerCase().startsWith(`${namespace.toLowerCase()}.`);

  return { title, subtitle, tableName, namespace: showNamespace ? namespace : undefined };
}

export function retailTaskLabel(node: NodeLabelMetadata, language: string) {
  if (!isRetailDemoTask(node)) return undefined;
  const name = describeLineageNode(node).subtitle;
  return name ? retailProgramDisplayName(node.name, language, name) : undefined;
}

export function retailTaskLabels(nodes: readonly (NodeLabelMetadata & { id: string })[], language: string) {
  const labels = new Map<string, string>();
  const counts = new Map<string, number>();
  for (const node of nodes) {
    const label = retailTaskLabel(node, language);
    if (!label) continue;
    labels.set(node.id, label);
    counts.set(label, (counts.get(label) ?? 0) + 1);
  }
  for (const node of nodes) {
    const label = labels.get(node.id);
    if (!label || (counts.get(label) ?? 0) < 2) continue;
    const layer = /^FIXTURE_BUILD_(DWD|DWM|DWS)_/.exec(node.name)?.[1];
    if (layer) labels.set(node.id, `${layer} · ${label}`);
  }
  return labels;
}

export function lineageNodeKindKey(kind: string) {
  switch (kind) {
    case "table": return "kind.table";
    case "task": return "kind.task";
    case "push_job": return "kind.pushJob";
    case "indicator": return "kind.indicator";
    case "report": return "kind.report";
    default: return "kind.other";
  }
}
