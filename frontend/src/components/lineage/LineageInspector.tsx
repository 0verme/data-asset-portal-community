import React from "react";
import { useTranslation } from "react-i18next";
import { lineageLevelLabel } from "./lineageLevelLabel.ts";
import { LineageCatalog } from "./LineageCatalog.tsx";
import { LineageSnapshotTime } from "./LineageSnapshotTime.tsx";
import type { LineageEdge, LineageNode, LineageSubgraph } from "../../api/lineage.ts";
import { Button } from "../../ui/index.ts";
import { resolveLineageNodeSchema } from "./lineageAssetNavigation.ts";
import { adjacentRelations, describeLineageNode, isDwfBoundary, lineageNodeKindKey, relationLabel, retailTaskLabels } from "./lineageNodePresentation.ts";

function RelationEvidence({ graph, edge, onSelect }: {
  graph: LineageSubgraph;
  edge: LineageEdge;
  onSelect: (id: string) => void;
}) {
  const { t } = useTranslation("lineage");
  const kind = relationLabel(edge.kind);
  return <dl className="lineage-relation" data-relation-id={edge.id}>
    {(["sourceId", "targetId"] as const).map(side => {
      const id = edge[side];
      const node = graph.nodes.find(candidate => candidate.id === id);
      return <React.Fragment key={side}>
        <dt>{t(side)}</dt>
        <dd>{node && <span>{describeLineageNode(node).subtitle}</span>}{node && <button type="button" className="lineage-endpoint" onClick={() => onSelect(id)}>
          {describeLineageNode(node).title}
        </button>}<code>{id}</code></dd>
      </React.Fragment>;
    })}
    <dt>{t("summary")}</dt><dd>{edge.evidence.description || t("missing")}</dd>
    <dt>{t("relationKind")}</dt><dd>{kind && t(kind)}<code>{edge.kind}</code></dd>
    <dt>{t("evidenceType")}</dt><dd>{edge.evidence.type}</dd>
    <dt>{t("confidence")}</dt><dd>{lineageLevelLabel(edge.confidence, t)}</dd>
    {edge.viaJobs?.length ? <><dt>{t("program")}</dt><dd>{edge.viaJobs.join(", ")}</dd></> : null}
    {edge.programId && <><dt>{t("programId")}</dt><dd><code>{edge.programId}</code></dd></>}
    <dt>{t("stableId")}</dt><dd><code>{edge.id}</code></dd>
  </dl>;
}

interface InspectorProps {
  graph: LineageSubgraph;
  selected: LineageNode;
  edge: LineageEdge | undefined;
  onInspectEdge: (id: string) => void;
  children: React.ReactNode;
  modules: string[];
  onBack: () => void;
  onClose: () => void;
  onSelect: (id: string) => void;
}

function DirectRelations({ graph, selected, onSelect, onInspectEdge }: Pick<InspectorProps, "graph" | "selected" | "onSelect"> & {
  onInspectEdge: (id: string, trigger: HTMLButtonElement) => void;
}) {
  const { t, i18n } = useTranslation("lineage");
  const nodes = new Map(graph.nodes.map(node => [node.id, node]));
  const jobs = retailTaskLabels(graph.nodes, i18n.resolvedLanguage ?? "zh-CN");
  const groups = adjacentRelations(graph.edges, selected.id);
  const empty = !groups.upstream.size && !groups.downstream.size && !groups.self.size;

  return <section className="lineage-neighbors">
    <h3>{t("explore.neighbors")}</h3>
    <p>{t(graph.businessFactStatus === "unverified" ? "businessFactsUnverified"
      : graph.truncated ? "explore.partial" : empty ? "explore.noEdges"
        : graph.view === "detail" ? "explore.topology" : "explore.scope")}</p>
    {(["upstream", "downstream", "self"] as const).map(direction => {
      const peers = groups[direction];
      if (!peers.size) return null;
      return <div key={direction} className="lineage-peer-group">
        <h4>{t(direction === "self" ? "explore.self" : direction)} · {peers.size}</h4>
        {Array.from(peers, ([id, edges]) => {
          const peer = nodes.get(id);
          const label = peer && describeLineageNode(peer);
          const title = jobs.get(id) || label?.subtitle || label?.title || id;
          return <div className="lineage-peer" key={id}>
            {direction !== "self" && <button type="button" className="lineage-peer-name" disabled={!peer}
              onClick={() => onSelect(id)}>
              <strong>{title}</strong>
              {label && title !== label.title && !jobs.has(id) && <span className="mono">{label.title}</span>}
            </button>}
            {edges.map((edge, index) => {
              const key = relationLabel(edge.kind);
              const program = edge.viaJobs?.join(", ") || edge.programId;
              const proof = t("explore.proof") + (edges.length > 1 ? " " + (index + 1) : "");
              const relation = key ? t(key) : edge.kind;
              return <button type="button" className="lineage-evidence" key={edge.id}
                aria-label={[t(direction === "self" ? "explore.self" : direction), label?.title || title, relation, program, proof].filter(Boolean).join(" · ")}
                onClick={event => onInspectEdge(edge.id, event.currentTarget)}>
                <span>{relation}{program && " · " + program}</span>
                <strong>{proof}</strong>
              </button>;
            })}
          </div>;
        })}
      </div>;
    })}
  </section>;
}

export function LineageInspector({ graph, selected, children, modules, edge, onInspectEdge, onClose, onBack, onSelect }: InspectorProps) {
  const { t, i18n } = useTranslation("lineage");
  const closeButton = React.useRef<HTMLButtonElement>(null);
  const content = React.useRef<HTMLDivElement>(null);
  const [visited, setVisited] = React.useState<string | null>(edge ? null : selected.id);
  const returnButton = React.useRef<HTMLButtonElement | null>(null);
  const picker = React.useRef<HTMLSelectElement>(null);
  React.useEffect(() => {
    if (!edge) {
      setVisited(selected.id);
      if (returnButton.current?.isConnected) {
        returnButton.current.focus();
        returnButton.current = null;
        return;
      }
      if (content.current) content.current.scrollTop = 0;
    }
    if (document.activeElement !== picker.current) {
      const close = closeButton.current;
      if (window.matchMedia("(max-width: 1100px)").matches) {
        close?.focus({ preventScroll: true });
        close?.closest("aside")?.scrollIntoView({ block: "start" });
      } else close?.focus();
    }
  }, [edge, selected.id]);
  const jobs = retailTaskLabels(graph.nodes, i18n.resolvedLanguage ?? "zh-CN");
  const label = describeLineageNode(selected);
  const layer = selected.attributes?.["layer"];
  return <aside id="lineage-inspector" className="lineage-detail" aria-label={t(edge ? "evidence" : "detail")} onKeyDown={event => {
    if (event.key === "Escape") { event.stopPropagation(); onClose(); }
  }}>
    <div className="lineage-card-head"><strong>{t(edge ? "evidence" : "detail")}</strong><Button size="sm" ref={closeButton} onClick={onClose}>{t("close")}</Button></div>
    {edge && <div className="lineage-detail-content" key={edge.id}>
        <Button size="sm" className="lineage-back" onClick={onBack}>{t("explore.back")}</Button>
        <RelationEvidence graph={graph} edge={edge} onSelect={onSelect} />
    </div>}
    {/* Keep the field search and scroll position only for an already inspected endpoint. */}
    {(!edge || visited === selected.id) && <div className="lineage-detail-content" ref={content} hidden={!!edge}>
        <label className="lineage-picker">{t("assetInGraph")}
          <select ref={picker} value={selected.id} onChange={event => onSelect(event.target.value)}>
            {graph.nodes.map(node => {
              const option = describeLineageNode(node);
              return <option key={node.id} value={node.id}>{[jobs.get(node.id) || option.subtitle, option.title].filter(Boolean).join(" · ")}</option>;
            })}
          </select>
        </label>
        <h2>{jobs.get(selected.id) || label.subtitle || label.title}</h2>
        <dl><dt>{t("assetType")}</dt><dd>{t(lineageNodeKindKey(selected.kind))}{selected.id === graph.rootId && <em>{t("explore.root")}</em>}</dd>
          <dt>{t("physical")}</dt><dd className="mono">{label.title}</dd>
          {selected.kind === "table" && <><dt>{t("schemaLabel")}</dt><dd>{resolveLineageNodeSchema(selected) || t("missing")}</dd>
            <dt>{t("layer")}</dt><dd>{typeof layer === "string" && layer.trim() || t("missing")}</dd></>}
        </dl>
        <div className="lineage-node-actions">{children}</div>
        <LineageCatalog key={graph.snapshot.snapshotId} node={selected} modules={modules} />
        <DirectRelations graph={graph} selected={selected} onSelect={onSelect} onInspectEdge={(id, trigger) => {
          returnButton.current = trigger;
          onInspectEdge(id);
        }} />
        <details className="lineage-tech"><summary>{t("technical")}</summary>
          <dl>
            <dt>{t("stableId")}</dt><dd className="mono">{selected.id}</dd>
            {label.namespace && <><dt>{t("namespace")}</dt><dd>{label.namespace}</dd></>}
            {selected.kind === "table" && <><dt>{t("dwf")}</dt><dd>{t(isDwfBoundary(selected) ? "yes" : "no")}</dd></>}
            <dt>{t("snapshotTime")}</dt><dd><LineageSnapshotTime value={graph.snapshot.generatedAt} /></dd>
          </dl>
        </details>
    </div>}
  </aside>;
}
