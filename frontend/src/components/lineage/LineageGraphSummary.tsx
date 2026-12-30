import { useTranslation } from "react-i18next";
import type { LineageSubgraph } from "../../api/lineage.ts";
import type { LineageRoute } from "../../routing/types.ts";
import { Button } from "../../ui/index.ts";
import { Icon } from "../ui.tsx";
import { describeLineageNode } from "./lineageNodePresentation.ts";

interface SummaryProps {
  graph: LineageSubgraph;
  source: string;
  applied: Pick<LineageRoute, "view" | "direction" | "depth">;
  changed: boolean;
  pending: boolean;
  onReset: () => void;
}

export function LineageGraphSummary({ graph, source, applied, changed, pending, onReset }: SummaryProps) {
  const { t } = useTranslation("lineage");
  const root = graph.nodes.find(node => node.id === graph.rootId);
  const label = root && describeLineageNode(root);
  const physical = label?.title || graph.rootId;
  const view = t(`viewType.${applied.view}`);
  return <>
    <span className="lineage-root">
      <span className="lineage-root-identity" title={t("graphHeading", { source, root: physical, view })}>
        <span className="lineage-root-icon" aria-hidden="true"><Icon name={root?.kind === "task" ? "code" : "table"} size={18} /></span>
        <span>
          <strong>{label?.subtitle || physical}</strong>
          <span className="lineage-root-view">{view}</span>
          <small>{label?.subtitle && <span className="mono">{physical} · </span>}{source}</small>
        </span>
      </span>
      {changed && <span className="lineage-filter-state">
        <small className="lineage-applied" role="status">{t("explore.applied", { direction: t(`directionType.${applied.direction}`), depth: applied.depth })}</small>
        <Button size="sm" disabled={pending} onClick={onReset}>{t("workspace.reset")}</Button>
      </span>}
    </span>
    <span className="tag tag-info">{t("graphCount", { nodes: graph.nodes.length, edges: graph.edges.length })}</span>
  </>;
}
