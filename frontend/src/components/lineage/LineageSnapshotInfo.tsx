import { useState } from "react";
import { useTranslation } from "react-i18next";
import type { LineageBootstrap, LineageSubgraph } from "../../api/lineage.ts";
import { Button } from "../../ui/index.ts";
import { FormModal } from "../common/index.ts";
import { Icon } from "../ui.tsx";
import { LineageSnapshotTime } from "./LineageSnapshotTime.tsx";

export function LineageSnapshotInfo({ bootstrap, graph }: {
  bootstrap: LineageBootstrap | null;
  graph: LineageSubgraph;
}) {
  const { t } = useTranslation("lineage");
  const [open, setOpen] = useState(false);
  const { snapshotId, generatedAt } = graph.snapshot;
  // A refresh can happen between the bootstrap and subgraph reads. Only
  // attribute whole-snapshot totals to a graph with the same snapshot ID.
  const summary = bootstrap?.snapshotId === snapshotId ? bootstrap : null;
  return <>
    <Button type="button" size="sm" variant="tertiary" className="page-sub lineage-snapshot-trigger"
      aria-label={t("sidebar.snapshotInfo")} aria-haspopup="dialog" onClick={() => setOpen(true)}>
      <Icon name="clock" size={13} />
      <span>{t("snapshotDescription", { id: snapshotId })}</span>
      <Icon name="chevron" size={12} />
    </Button>
    {open && <FormModal open icon="clock" title={t("sidebar.snapshotInfo")} onClose={() => setOpen(false)}
      showSubmit={false} cancelText={t("action.close", { ns: "common" })}>
      <dl className="lineage-snapshot-facts">
        <dt>{t("sidebar.snapshotId")}</dt><dd className="mono">{snapshotId}</dd>
        {summary && <><dt>{t("sidebar.snapshotName")}</dt><dd>{summary.snapshotName || "—"}</dd></>}
        <dt>{t("snapshotTime")}</dt><dd><LineageSnapshotTime value={generatedAt} /></dd>
        {summary && <>
          <dt>{t("sidebar.nodeCount")}</dt><dd>{summary.nodeCount}</dd>
          <dt>{t("sidebar.edgeCount")}</dt><dd>{summary.edgeCount}</dd>
        </>}
      </dl>
      <p className="lineage-snapshot-scope">{t("graphCount", { nodes: graph.nodes.length, edges: graph.edges.length })}</p>
      {graph.truncated && <p>{t("truncated")}</p>}
    </FormModal>}
  </>;
}
