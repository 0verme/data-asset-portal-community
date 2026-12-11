import React from "react";
import { useTranslation } from "react-i18next";
import { lineageLevelLabel } from "./lineageLevelLabel.ts";
import { consumerKinds, type ImpactAsset, type ImpactResult, type ImpactStep } from "../../api/lineageImpact.ts";
import { Button, TablePagination } from "../../ui/index.ts";
import { LineageCanvas } from "./LineageCanvas.tsx";
import { LineageSnapshotTime } from "./LineageSnapshotTime.tsx";
import { useLineageImpact } from "./useLineageImpact.ts";
import { impactTableMetric } from "./lineageImpactPresentation.ts";
import "./lineageImpact.css";

function physicalName(asset: ImpactAsset) {
  return asset.schema && !asset.name.startsWith(asset.schema + ".") ? asset.schema + "." + asset.name : asset.name;
}

function ImpactResults({ data, depth }: { data: ImpactResult; depth: number }) {
  const { t } = useTranslation("lineage");
  const [view, setView] = React.useState<"list" | "graph" | "path">("list");
  const [kind, setKind] = React.useState("");
  const [layer, setLayer] = React.useState("");
  const [distance, setDistance] = React.useState("");
  const [page, setPage] = React.useState(1);
  const [pageSize, setPageSize] = React.useState(10);
  const [selectedId, select] = React.useState("");
  const assets = React.useMemo(() => new Map(data.assets.map(a => [a.id, a])), [data.assets]);
  const steps = React.useMemo(() => new Map(data.paths.map(step => [step.target, step])), [data.paths]);
  const items = data.items.map(id => assets.get(id)!).filter(a =>
    (!kind || a.kind === kind) && (!layer || (a.layer || "unknown") === layer) &&
    (!distance || (a.kind === "table" && (distance === "direct" ? a.distance === 1 : a.distance > 1))));
  const currentPage = Math.min(page, Math.max(1, Math.ceil(items.length / pageSize)));
  const active = assets.get(selectedId);
  const path = React.useMemo(() => {
    const result: ImpactStep[] = [];
    let step = steps.get(selectedId);
    while (step && result.length < data.assets.length) { result.unshift(step); step = steps.get(step.source); }
    return result;
  }, [steps, selectedId, data.assets.length]);
  const graph = React.useMemo(() => {
    const ids = new Set([data.root.id, ...path.map(s => s.target)]);
    return { rootId: data.root.id,
      nodes: data.assets.filter(a => view !== "path" || ids.has(a.id)).map(a => ({
        id: a.id, kind: a.kind === "push" ? "push_job" : a.kind, name: a.name, displayName: a.title,
        attributes: { layer: a.layer, schema: a.schema },
      })),
      edges: (view === "path" ? path : data.paths).map(s => ({
        id: s.target, sourceId: s.source, targetId: s.target, kind: s.evidence[0]?.kind || "",
      })),
    };
  }, [data, view, path]);
  const filters: { label: "type" | "layer" | "distance"; value: string; set: (v: string) => void; options: string[][] }[] = [
    { label: "type", value: kind, set: setKind, options: (["table", ...consumerKinds] as const).map(k => [k, t(`impact.kind.${k}`)]) },
    { label: "layer", value: layer, set: setLayer, options: Object.keys(data.summary.layers).map(k => [k || "unknown", k || t("missing")]) },
    { label: "distance", value: distance, set: setDistance, options: (["direct", "indirect"] as const).map(k => [k, t(`impact.${k}`)]) },
  ];
  const edgeSelection = { direction: "downstream" as const, inspectedEdgeId: selectedId || null, onInspectEdge: select };
  const pick = (a: ImpactAsset) => { select(a.id); };
  return <>
    <div className="impact-summary" aria-label={t("impact.summary")}>
      {(["direct", "indirect", "maxDepth"] as const).map(key => {
        const value = impactTableMetric(data.summary[key], data.coverage, data.tableCountsComplete, depth);
        return <div key={key}><span>{t(`impact.${key}`)}</span><strong>{typeof value === "number" ? value : t(`impact.${value}Short`)}</strong></div>;
      })}
      {consumerKinds.map(key => {
        const c = data.summary.consumers[key];
        return <div key={key}><span>{t(`impact.kind.${key}`)}</span><strong>{c.count ?? "—"}</strong>
          <small>{t(`impact.status.${c.status}`)}</small></div>;
      })}
    </div>
    <p className="impact-scope" role="status">{t(`impact.coverage.${data.coverage}`)}{" "}
      {depth === 0 && !data.tableCountsComplete && t("impact.rootOnly")} {data.truncated && t("impact.truncated", { reasons: data.reasons.map(r => t(`impact.reason.${r}`)).join(" / ") })}{" "}
      {data.visibility.restricted && t("impact.restricted")}
      {data.tableCountsComplete && data.summary.direct === 0 && <b> {t("impact.noDownstream")}</b>}
    </p>
    <div className="impact-body">
      <section className="impact-inventory">
        <div className="impact-toolbar"><h3>{t("impact.assets")}</h3>
          <Button size="sm" aria-pressed={view === "list"} onClick={() => setView("list")}>{t("showList")}</Button>
          <Button size="sm" aria-pressed={view === "graph"} onClick={() => setView("graph")}>{t("showGraph")}</Button>
        </div>
        {view === "list" ? <>
          <div className="impact-filters">{filters.map(f => <label key={f.label}>{t(`impact.${f.label}`)}
            <select value={f.value} onChange={e => { f.set(e.target.value); setPage(1); select(""); }}>
              <option value="">{t("impact.all")}</option>{f.options.map(([value, label]) =>
                <option key={value} value={value}>{label}</option>)}
            </select></label>)}</div>
          {items.length ? <ul className="impact-list">{items.slice((currentPage - 1) * pageSize, currentPage * pageSize).map(a =>
            <li key={a.id}><button type="button" aria-pressed={a.id === selectedId} onClick={() => pick(a)}>
              <span className="impact-kind">{t(`impact.kind.${a.kind}`)}</span><span><b>{a.title}</b>{a.title !== physicalName(a) && <small>{physicalName(a)}</small>}</span>
              <span>{a.layer ? a.layer + " · " : ""}{t("impact.hops", { count: a.distance })}</span></button></li>)}</ul>
            : <p className="impact-empty">{t(kind || layer || distance ? "impact.noMatch" : "impact.noRows")}</p>}
          {items.length > 0 && <TablePagination page={currentPage} pageSize={pageSize} total={items.length} onPageChange={setPage}
            onPageSizeChange={n => { setPageSize(n); setPage(1); }} />}
        </> : <div className="impact-graph">
          {view === "path" && <b>{t("impact.selectedPath")}</b>}
          <LineageCanvas mode={view === "path" ? "impact-path" : "impact"} truncated={data.truncated} {...edgeSelection} graph={graph} selectedNodeId={selectedId || data.root.id} focusRequest={null}
            onFocusRequestHandled={() => {}} onSelect={id => select(id)} />
        </div>}
      </section>
      <aside className="impact-witness"><h3>{t("impact.evidence")}</h3>
        {!active ? <p>{t("impact.select")}</p> : <>
          <h4>{active.title}</h4>
          {active.title !== physicalName(active) && <p className="mono">{physicalName(active)}</p>}
          {path.length > 0 && <><Button size="sm" onClick={() => setView("path")}>{t("impact.locate")}</Button>
            <ol className="impact-path"><li>{data.root.title}</li>{path.map(s => <li key={s.target}>
              <strong>{assets.get(s.target)?.title}</strong>
              {s.evidence.map(ref => <details key={ref.kind + ref.id}><summary>{t(`impact.relation.${ref.kind}`)}</summary>
                {ref.program && <p>{t("impact.program")} · {ref.program}</p>}
                {ref.confidence && <p>{t("impact.confidence")} · {lineageLevelLabel(ref.confidence, t)}</p>}
                <code>{ref.id}</code>{ref.programId && <code>{ref.programId}</code>}
              </details>)}</li>)}</ol></>}
          {active.detail ? <a className="lineage-catalog-link" href={active.detail}>{t("openAsset")} ↗</a> : <p>{t("noBinding")}</p>}
        </>}
      </aside>
    </div>
    <details className="impact-metadata"><summary>{t("impact.scope")}</summary>
      <p>{data.snapshot.id} · <LineageSnapshotTime value={data.snapshot.generatedAt} /></p>
      <p>{[data.snapshot.scope.environment, data.snapshot.scope.sourceProfile, data.visibility.profile].filter(Boolean).join(" / ")}</p>
      <p>{t("impact.catalogAt")} · <LineageSnapshotTime value={data.catalogObservedAt} /></p></details>
  </>;
}

export function LineageImpactPanel({ rootId, title, snapshot, onBack, onReload }: {
  rootId: string; title: string; snapshot: string; onBack: () => void; onReload: () => void;
}) {
  const { t } = useTranslation("lineage");
  const [depth, setDepth] = React.useState(3);
  const [budget, setBudget] = React.useState(100);
  const [attempt, retry] = React.useReducer(n => n + 1, 0);
  const state = useLineageImpact(rootId, snapshot, depth, budget, attempt);
  return <section className="impact-panel" aria-label={t("impact.title")}>
    <div className="impact-header"><div><h2>{t("impact.title")}</h2><p>{state?.result?.root.title || title}</p></div>
      <div className="impact-controls">
        <label>{t("impact.depth")}<select value={depth} onChange={e => setDepth(Number(e.target.value))}>
          {[0, 1, 2, 3, 4, 5].map(n => <option key={n}>{n}</option>)}</select></label>
        <label>{t("impact.budget")}<select value={budget} onChange={e => setBudget(Number(e.target.value))}>
          {[10, 50, 100, 300].map(n => <option key={n}>{n}</option>)}</select></label>
        <Button size="sm" onClick={onBack}>{t("impact.back")}</Button>
      </div></div>
    {!state ? <p role="status">{t("loading")}</p> : state.error ? <div role="alert"><p>{t(`impact.error.${state.error}`)}</p>
      <Button size="sm" onClick={state.error === "changed" || state.error === "missingRoot" ? onReload : retry}>{t("refresh")}</Button>
    </div> : state.result && <ImpactResults data={state.result} depth={depth} />}
  </section>;
}
