import React from "react";
import { useTranslation } from "react-i18next";
import { lineageLevelLabel } from "./lineageLevelLabel.ts";
import { getAssetDetail } from "../../api/assets.ts";
import type { LineageEdge, LineageNode, LineageSubgraph } from "../../api/lineage.ts";
import { Button } from "../../ui/index.ts";
import { resolveLineageNodeSchema } from "./lineageAssetNavigation.ts";
import { describeLineageNode, lineageNodeKindKey } from "./lineageNodePresentation.ts";

function CatalogLink({ node, modules }: { node: LineageNode; modules: string[] }) {
  const { t } = useTranslation("lineage");
  const [tableLink, setTableLink] = React.useState("");
  const [status, setStatus] = React.useState<"catalogError" | "ambiguousBinding" | "noBinding" | null>(null);
  React.useEffect(() => {
    if (node.kind !== "table" || !modules.includes("dwm")) return;
    let active = true;
    const schema = resolveLineageNodeSchema(node);
    const { tableName } = describeLineageNode(node);
    const id = node.attributes?.["assetId"];
    if (!schema && typeof id !== "number") { setStatus("noBinding"); return; }
    getAssetDetail(typeof id === "number" ? { assetId: id } : tableName).then((asset) => {
      if (!active) return;
      if (asset.assetId && asset.name === tableName && (!schema || asset.schema === schema)) {
        setTableLink(`/data-warehouse/${encodeURIComponent(asset.name)}?assetId=${asset.assetId}`);
      } else setStatus("noBinding");
    }).catch((error: unknown) => {
      if (!active) return;
      const code = error && typeof error === "object" && "status" in error ? error.status : null;
      setStatus(code === 404 ? "noBinding" : code === 409 ? "ambiguousBinding" : "catalogError");
    });
    return () => { active = false; };
  }, [node, modules]);
  let href = modules.includes("dwm") ? tableLink : "";
  const { reportCode, indicatorId } = node.attributes || {};
  if (node.kind === "report" && modules.includes("report") && typeof reportCode === "string" && reportCode) href = "/report-assets/" + encodeURIComponent(reportCode);
  if (node.kind === "indicator" && modules.includes("indicator") && typeof indicatorId === "string" && indicatorId) href = "/indicator-maintenance/" + encodeURIComponent(indicatorId);
  return href ? <a className="lineage-catalog-link" href={href}>{t("openAsset")} ↗</a> : status ? <p role="status">{t(status)}</p> : null;
}

function RelationEvidence({ graph, edge, onSelect }: {
  graph: LineageSubgraph;
  edge: LineageEdge;
  onSelect: (id: string) => void;
}) {
  const { t } = useTranslation("lineage");
  return <dl className="lineage-relation" data-relation-id={edge.id}>
    {(["sourceId", "targetId"] as const).map(side => {
      const id = edge[side];
      const node = graph.nodes.find(candidate => candidate.id === id);
      return <React.Fragment key={side}>
        <dt>{t(side)}</dt>
        <dd>{node && <button type="button" className="lineage-endpoint" onClick={() => onSelect(id)}>
          {describeLineageNode(node).title}
        </button>}<code>{id}</code></dd>
      </React.Fragment>;
    })}
    <dt>{t("relationKind")}</dt><dd>{edge.kind}</dd>
    <dt>{t("evidenceType")}</dt><dd>{edge.evidence.type}</dd>
    <dt>{t("confidence")}</dt><dd>{lineageLevelLabel(edge.confidence, t)}</dd>
    {edge.viaJobs?.length ? <><dt>{t("program")}</dt><dd>{edge.viaJobs.join(", ")}</dd></> : null}
    {edge.programId && <><dt>{t("programId")}</dt><dd><code>{edge.programId}</code></dd></>}
    <dt>{t("summary")}</dt><dd>{edge.evidence.description || t("missing")}</dd>
    <dt>{t("stableId")}</dt><dd><code>{edge.id}</code></dd>
  </dl>;
}

interface InspectorProps {
  graph: LineageSubgraph;
  selected: LineageNode;
  edge: LineageEdge | undefined;
  onInspectEdge: (id: string) => void;
  related: LineageSubgraph["edges"];
  children: React.ReactNode;
  modules: string[];
  onClose: () => void;
  onSelect: (id: string) => void;
}

export function LineageInspector({ graph, selected, related, children, modules, edge, onInspectEdge, onClose, onSelect }: InspectorProps) {
  const { t } = useTranslation("lineage");
  const closeButton = React.useRef<HTMLButtonElement>(null);
  React.useEffect(() => { closeButton.current?.focus(); }, [edge?.id]);
  const label = describeLineageNode(selected);
  const layer = selected.attributes?.["layer"];
  return <aside id="lineage-inspector" className="lineage-detail" aria-label={t(edge ? "evidence" : "detail")} onKeyDown={event => {
    if (event.key === "Escape") { event.stopPropagation(); onClose(); }
  }}>
    <div className="lineage-card-head"><strong>{t(edge ? "evidence" : "detail")}</strong><Button size="sm" ref={closeButton} onClick={onClose}>{t("close")}</Button></div>
    <div className="lineage-detail-content">
      {edge ? <RelationEvidence graph={graph} edge={edge} onSelect={onSelect} /> : <>
        <label className="lineage-picker">{t("assetInGraph")}
          <select value={selected.id} onChange={event => onSelect(event.target.value)}>
            {graph.nodes.map(node => <option key={node.id} value={node.id}>{node.displayName} · {describeLineageNode(node).title}</option>)}
          </select>
        </label>
        <h2>{label.subtitle || t("missing")}</h2>
        <dl><dt>{t("assetType")}</dt><dd>{t(lineageNodeKindKey(selected.kind))}</dd>
          <dt>{t("physical")}</dt><dd className="mono">{label.title}</dd>
          {selected.kind === "table" && <><dt>{t("schemaLabel")}</dt><dd>{resolveLineageNodeSchema(selected) || t("missing")}</dd>
            <dt>{t("layer")}</dt><dd>{typeof layer === "string" && layer.trim() || t("missing")}</dd></>}
        </dl>
        <CatalogLink key={JSON.stringify([graph.snapshot.snapshotId, selected.id, selected.name, selected.schema, selected.attributes?.["assetId"]])} node={selected} modules={modules} />
        <h3>{t("evidence")} · {related.length}</h3>
        {related.map(edge => {
          const incoming = edge.targetId === selected.id;
          const peerId = incoming ? edge.sourceId : edge.targetId;
          const peer = graph.nodes.find(node => node.id === peerId);
          return <button type="button" className="lineage-evidence" key={edge.id} onClick={() => onInspectEdge(edge.id)}>
            <strong>{t(incoming ? "upstream" : "downstream")} · {peer?.displayName || peer?.name || peerId}</strong>
            <small>{[edge.kind, ...(edge.viaJobs || [])].join(" · ")}</small>
          </button>;
        })}
        {children}
      </>}
    </div>
  </aside>;
}
