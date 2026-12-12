import React from "react";
import { useTranslation } from "react-i18next";

import {
  findLineageNodes,
  supportsRemoteReconciliation,
  getLineageInitialView,
  type LineageBootstrap,
  type LineageNode,
  type LineageSubgraph,
} from "../api/lineage.ts";
import type { LineageRoute } from "../routing/types.ts";
import { ActionErrorBanner, EmptyState, ErrorState, LoadingState } from "./common/index.ts";
import LineageCoveragePanel from "./lineage/LineageCoveragePanel.tsx";
import { LineageAuditPanel } from "./lineage/LineageAuditPanel.tsx";
import { ReconciliationPanel } from "./lineage/ReconciliationPanel.tsx";
import { resolveLineageNodeSchema } from "./lineage/lineageAssetNavigation.ts";
import { LineageImpactPanel } from "./lineage/LineageImpactPanel.tsx";
import { LineageCanvas } from "./lineage/LineageCanvas.tsx";
import { LineageSnapshotTime } from "./lineage/LineageSnapshotTime.tsx";
import { LineageInspector } from "./lineage/LineageInspector.tsx";
import { lineageUnavailableState } from "./lineage/lineageUnavailableState.ts";
import { describeLineageNode, lineageNodeKindKey, retailTaskLabels } from "./lineage/lineageNodePresentation.ts";
import {
  lineageSearchQueryForCandidate,
  resolveLineageSearchMatches,
} from "./lineage/lineageSearch.ts";
import { Icon } from "./ui.tsx";
import { Button, Input, Select } from "../ui/index.ts";

const MAX_NODES = 100;
type LineageDirection = LineageRoute["direction"];
type LineageView = LineageRoute["view"];

interface PendingLineageFilters {
  direction: LineageDirection;
  depth: number;
  view: LineageView;
}

interface LineageDiagnostic {
  code?: string | undefined;
  message?: string | undefined;
}

function routeKey({ rootId, direction, depth, view, initialEntry }: LineageRoute): string {
  return initialEntry ? "initial" : `${rootId}|${direction}|${depth}|${view}`;
}

function routeFilters({ direction, depth, view }: LineageRoute): PendingLineageFilters {
  return { direction, depth, view };
}

function isAbortError(error: unknown): boolean {
  return error instanceof Error && error.name === "AbortError";
}

function getErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message) return error.message;
  if (error && typeof error === "object" && "message" in error && typeof error.message === "string") return error.message;
  return fallback;
}

function diagnosticValue(value: unknown): LineageDiagnostic {
  if (!value || typeof value !== "object" || Array.isArray(value)) return { message: String(value || "") };
  const record = value as Record<string, unknown>;
  return {
    code: typeof record["code"] === "string" ? record["code"] : undefined,
    message: typeof record["message"] === "string" ? record["message"] : undefined,
  };
}

function diagnosticKey(item: unknown, index: number): string {
  const diagnostic = diagnosticValue(item);
  return `${diagnostic.code || "DIAGNOSTIC"}-${diagnostic.message || ""}-${index}`;
}

function normalizeView(value: string): LineageView {
  return value === "detail" ? "detail" : "table";
}

const DIRECTIONS = ["upstream", "both", "downstream"] as const;

export interface LineagePageProps {
  modules: string[];
  route: LineageRoute;
  onRouteChange: (route: LineageRoute) => void;
  onBootstrap: (bootstrap: LineageBootstrap) => void;
  selectedNodeId: string | null;
  focusRequest: { nodeId: string; sequence: number } | null;
  onFocusRequestHandled: (sequence: number) => void;
  onNodesChange: (nodes: LineageNode[]) => void;
  onSelectedNodeChange: (nodeId: string | null) => void;
}

export function LineagePage({
  route,
  onRouteChange,
  modules,
  onBootstrap,
  selectedNodeId,
  focusRequest,
  onFocusRequestHandled,
  onNodesChange,
  onSelectedNodeChange,
}: LineagePageProps) {
  const { t, i18n } = useTranslation("lineage");
  const [graph, setGraph] = React.useState<LineageSubgraph | null>(null);
  const [pendingFilters, setPendingFilters] = React.useState<PendingLineageFilters>(() => routeFilters(route));
  const [query, setQuery] = React.useState("");
  const [queryError, setQueryError] = React.useState("");
  const [querying, setQuerying] = React.useState(false);
  const [candidates, setCandidates] = React.useState<LineageNode[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [bootstrap, setBootstrap] = React.useState<LineageBootstrap | null>(null);
  const [noticeCode, setNoticeCode] = React.useState<string | null>(null);
  const [comparison, setComparison] = React.useState<null | {table: string; environment: string; sql_profile: string} | "all">(null);
  const [audit, setAudit] = React.useState(false);
  const [impactRoot, setImpactRoot] = React.useState<LineageNode | null>(null);
  const [listView, setListView] = React.useState(() => window.matchMedia("(max-width: 600px)").matches);
  const [inspectedEdgeId, setInspectedEdgeId] = React.useState<string | null>(null);
  React.useEffect(() => {
    if (focusRequest) {
      setListView(false);
      setInspectedEdgeId(null);
      setImpactRoot(null);
      setComparison(null);
      setAudit(false);
    }
  }, [focusRequest]);
  const [detailOpen, setDetailOpen] = React.useState(false);
  const toggleRef = React.useRef<HTMLButtonElement>(null);
  const workspaceRef = React.useRef<HTMLDivElement>(null);
  const [fullscreen, setFullscreen] = React.useState(false);
  const [fullscreenError, setFullscreenError] = React.useState(false);
  React.useEffect(() => {
    const update = () => setFullscreen(Boolean(document.fullscreenElement && document.fullscreenElement === workspaceRef.current));
    document.addEventListener("fullscreenchange", update);
    return () => document.removeEventListener("fullscreenchange", update);
  }, []);
  const toggleFullscreen = async () => {
    setFullscreenError(false);
    try {
      if (fullscreen) await document.exitFullscreen();
      else await workspaceRef.current?.requestFullscreen();
    } catch { setFullscreenError(true); }
  };
  const closeDetail = () => {
    setDetailOpen(false);
    setInspectedEdgeId(null);
    toggleRef.current?.focus();
  };
  const appliedRouteRef = React.useRef<string | null>(null);
  const requestSequenceRef = React.useRef(0);
  const routeDirection = route.direction;
  const routeDepth = route.depth;
  const routeView = route.view;

  const loadGraph = React.useCallback(async (nextRoute: LineageRoute): Promise<void> => {
    const sequence = requestSequenceRef.current + 1;
    requestSequenceRef.current = sequence;
    setImpactRoot(null);
    setLoading(true);
    setError(null);
    setNoticeCode(null);
    try {
      const request = nextRoute.initialEntry ? { useShowcaseDefault: true } : {
        rootId: nextRoute.rootId || undefined,
        direction: nextRoute.direction,
        depth: nextRoute.depth,
        view: nextRoute.view,
      };
      const result = await getLineageInitialView({ ...request, maxNodes: MAX_NODES });
      if (requestSequenceRef.current !== sequence) return;
      setInspectedEdgeId(null);
      setBootstrap(result.bootstrap);
      onBootstrap(result.bootstrap);
      if (!result.graph) {
        appliedRouteRef.current = routeKey(nextRoute);
        setGraph(null);
        onNodesChange([]);
        onSelectedNodeChange(null);
        return;
      }
      const data = result.graph;
      setNoticeCode(result.noticeCode);
      const resolvedRoute: LineageRoute = {
        rootId: data.rootId,
        direction: nextRoute.direction,
        depth: result.appliedDepth ?? nextRoute.depth,
        view: normalizeView(data.view),
      };
      appliedRouteRef.current = routeKey(resolvedRoute);
      setGraph({ ...data, view: resolvedRoute.view });
      onNodesChange(data.nodes);
      onSelectedNodeChange(data.rootId);
      onRouteChange(resolvedRoute);
    } catch (cause: unknown) {
      if (isAbortError(cause) || requestSequenceRef.current !== sequence) return;
      if (cause && typeof cause === "object" && "status" in cause && (cause.status === 403 || cause.status === 401)) {
        setGraph(null);
        onNodesChange([]);
        onSelectedNodeChange(null);
      }
      setError(getErrorMessage(cause, ""));
    } finally {
      if (requestSequenceRef.current === sequence) setLoading(false);
    }
  }, [onBootstrap, onNodesChange, onRouteChange, onSelectedNodeChange]);

  React.useEffect(() => {
    setComparison(null);
    setAudit(false);
    const key = routeKey(route);
    if (appliedRouteRef.current !== key) {
      void loadGraph(route);
    } else {
      // Back/forward can restore the displayed graph while another root is loading.
      requestSequenceRef.current += 1;
      setLoading(false);
    }
  }, [loadGraph, route]);

  React.useEffect(() => {
    setPendingFilters({ direction: routeDirection, depth: routeDepth, view: routeView });
  }, [routeDirection, routeDepth, routeView]);

  React.useEffect(() => () => {
    requestSequenceRef.current += 1;
    onNodesChange([]);
    onSelectedNodeChange(null);
  }, [onNodesChange, onSelectedNodeChange]);

  const openCandidate = async (candidate: LineageNode): Promise<void> => {
    const view: LineageView = candidate.kind === "task" ? "detail" : pendingFilters.view;
    await loadGraph({ ...pendingFilters, rootId: candidate.id, view });
  };

  const submitQuery = async (event: React.FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    const nodeName = query.trim();
    if (querying) return;
    setQuerying(true);
    setQueryError("");
    setCandidates([]);
    try {
      if (!nodeName) {
        const currentRoot = graph?.nodes.find((node) => node.id === graph.rootId);
        await loadGraph({
          ...pendingFilters,
          rootId: pendingFilters.view === "table" && currentRoot?.kind !== "table"
            ? bootstrap?.defaultRootId || route.rootId
            : graph?.rootId || route.rootId,
        });
        return;
      }
      const sequence = requestSequenceRef.current;
      const matches = await findLineageNodes(nodeName);
      if (sequence !== requestSequenceRef.current) return;
      if (!matches.length) {
        setQueryError(t("noMatch", { name: nodeName }));
      } else {
        const resolution = resolveLineageSearchMatches(nodeName, matches);
        if (resolution.directMatch) {
          await openCandidate(resolution.directMatch);
        } else {
          setCandidates(resolution.candidates);
        }
      }
    } catch (cause: unknown) {
      if (!isAbortError(cause)) setQueryError(getErrorMessage(cause, t("searchError")));
    } finally {
      setQuerying(false);
    }
  };

  const selectCandidate = (candidate: LineageNode) => {
    setCandidates([]);
    setQuery(lineageSearchQueryForCandidate(candidate));
    void openCandidate(candidate);
  };

  const errorMessage = error === null ? "" : error || t("errorDescription");
  const modes = supportsRemoteReconciliation && modules.includes("dwm") && (
    <nav className="impact-toolbar lineage-modes" aria-label={t("audit.modes")}>
      <Button size="sm" aria-pressed={!comparison && !audit} onClick={() => { setAudit(false); setComparison(null); }}>{t("audit.explore")}</Button>
      <Button size="sm" aria-pressed={!!comparison} onClick={() => { setAudit(false); setComparison("all"); }}>{t("rec.title")}</Button>
      <Button size="sm" aria-pressed={audit} onClick={() => { setComparison(null); setAudit(true); }}>{t("audit.title")}</Button>
    </nav>
  );
  if (audit) {
    const canLocate = !loading && error === null && bootstrap?.mode === "persistent"
      && (graph?.view === "detail" || graph?.businessFactStatus === "explicit");
    return <>{modes}<LineageAuditPanel coveragePanel={<LineageCoveragePanel />} graph={canLocate ? graph : null}
      onLocate={(id) => { setAudit(false); setListView(false); setInspectedEdgeId(null); onSelectedNodeChange(id); setDetailOpen(true); }} /></>;
  }
  if (comparison) return <>{modes}<ReconciliationPanel origin={comparison === "all" ? null : comparison} onBack={() => setComparison(null)}/></>;
  if (!graph) {
    const state = lineageUnavailableState(loading, error, bootstrap?.status);
    const retry = () => void loadGraph(route);
    if (state === "loading") {
      return <LoadingState title={t("loadingTitle")} desc={t("loadingDescription")} />;
    }
    if (state === "error") {
      return <>{modes}<ErrorState title={t("errorTitle")} desc={errorMessage} retryText={t("retry")} onRetry={retry} /></>;
    }
    return <>{modes}<EmptyState title={t("emptyTitle")} desc={t(state)} actionText={t("retry")} actionIcon="refresh" onAction={retry} /></>;
  }

  const selected = graph.nodes.find((node) => node.id === selectedNodeId)
    || graph.nodes.find((node) => node.id === graph.rootId);
  const related = graph.edges.filter((edge) => edge.sourceId === selected?.id || edge.targetId === selected?.id);
  const upstreamCount = new Set(graph.edges.filter((edge) => edge.targetId === selected?.id).map((edge) => edge.sourceId)).size;
  const downstreamCount = new Set(graph.edges.filter((edge) => edge.sourceId === selected?.id).map((edge) => edge.targetId)).size;
  const unverified = graph.businessFactStatus === "unverified";
  const root = graph.nodes.find((node) => node.id === graph.rootId);
  const verticalLayout = graph.view === "detail"
    && Boolean(bootstrap?.recommendedAssets?.some((asset) => asset.id === graph.rootId));
  const sourceLabel = t(bootstrap?.mode === "persistent" ? "persistent" : "demo");

  if (impactRoot && !loading) return <LineageImpactPanel key={JSON.stringify([impactRoot.id, graph.snapshot.snapshotId])}
    rootId={impactRoot.id} title={impactRoot.displayName || impactRoot.name} snapshot={graph.snapshot.snapshotId}
    onBack={() => setImpactRoot(null)} onReload={() => void loadGraph(route)} />;
  const canAnalyze = bootstrap?.mode === "persistent" && modules.includes("dwm");
  const selectedLabel = selected && describeLineageNode(selected);
  const retailLabels = listView ? retailTaskLabels(graph.nodes, i18n.resolvedLanguage ?? "zh-CN") : null;
  const inspectedEdge = graph.edges.find(edge => edge.id === inspectedEdgeId);
  const inspectEdge = (id: string) => {
    const edge = graph.edges.find(candidate => candidate.id === id);
    if (!edge) return;
    if (selectedNodeId !== edge.sourceId && selectedNodeId !== edge.targetId) {
      onSelectedNodeChange(edge.sourceId);
    }
    setInspectedEdgeId(id);
    setDetailOpen(true);
  };
  const inspectNode = (id: string) => {
    setInspectedEdgeId(null);
    onSelectedNodeChange(id);
    setDetailOpen(true);
  };
  const notice = noticeCode === "ROOT_NOT_IN_SNAPSHOT" ? t("rootMissing")
    : noticeCode === "TABLE_VIEW_REQUIRES_TABLE_ROOT" ? t("tableRootRequired") : "";

  return (
    <div className="lineage-page">
      {modes}
      <div className="lineage-toolbar">
        <div className="page-head">
          <div>
            <div className="page-title">{t("title")}</div>
            <div className="page-sub">{t("snapshotDescription", { id: graph.snapshot.snapshotId })}</div>
          </div>
        </div>
        <div className="lineage-options">
          <div className="lineage-actions">
            <label>
              {t("view")}
              <Select<string>
                aria-label={t("viewLabel")}
                disabled={loading || querying}
                items={[{ label: t("viewType.table"), value: "table" }, { label: t("viewType.detail"), value: "detail" }]}
                value={pendingFilters.view || null}
                onValueChange={(value) => setPendingFilters((current) => ({ ...current, view: normalizeView(value || "table") }))}
              />
            </label>
            <div className="lineage-direction" role="radiogroup" aria-label={t("directionLabel")}>
              <span>{t("direction")}</span>
              <div className="lineage-direction-choices">
                {DIRECTIONS.map((direction) => (
                  <label key={direction}>
                    <input
                      type="radio"
                      name="lineage-direction"
                      value={direction}
                      checked={pendingFilters.direction === direction}
                      disabled={loading || querying}
                      onChange={() => setPendingFilters((current) => ({ ...current, direction }))}
                    />
                    <span>{t(`directionType.${direction}`)}</span>
                  </label>
                ))}
              </div>
            </div>
            <label>
              {t("depth")}
              <Select<string>
                aria-label={t("depthLabel")}
                disabled={loading || querying}
                items={[1, 2, 3, 4, 5].map((value) => ({ label: t("depthValue", { count: value }), value: String(value) }))}
                value={String(pendingFilters.depth)}
                onValueChange={(value) => setPendingFilters((current) => ({ ...current, depth: Number(value || 1) }))}
              />
            </label>
            <Button className="btn" variant="secondary" type="button" onClick={() => void loadGraph({ ...pendingFilters, rootId: route.rootId })} disabled={loading}>
              <Icon name="refresh" size={15} />{loading ? t("loading") : t("refresh")}
            </Button>
          </div>
          <form className="lineage-query" onSubmit={(event) => void submitQuery(event)}>
            <label htmlFor="lineage-node-name">{t("queryLabel")}</label>
            <Input
              id="lineage-node-name"
              aria-label={t("queryInput")}
              value={query}
              onChange={(event) => { setQuery(event.target.value); setQueryError(""); setCandidates([]); }}
              placeholder={t("queryPlaceholder")}
              disabled={querying}
              aria-describedby="lineage-query-status"
            />
            <Button className="btn primary" variant="primary" type="submit" disabled={querying}>
              {querying ? t("searching") : t("search")}
            </Button>
            <Button className="btn" variant="secondary" type="button" onClick={() => { setQuery(""); setQueryError(""); setCandidates([]); }} disabled={!query || querying}>
              {t("clear")}
            </Button>
            <span id="lineage-query-status" className="lineage-query-status" role={queryError ? "alert" : "status"} aria-live="polite">
              {queryError}
            </span>
          </form>
        </div>
      </div>
      {candidates.length ? (
        <div className="lineage-candidates" role="list" aria-label={t("candidates")}>
          {candidates.map((candidate) => {
            const label = describeLineageNode(candidate);
            return (
              <button
                className="lineage-candidate"
                type="button"
                role="listitem"
                key={candidate.id}
                onClick={() => selectCandidate(candidate)}
              >
                <b>{label.title}</b>
                <span>{t(lineageNodeKindKey(candidate.kind))}</span>
                <small>{[label.namespace, label.subtitle].filter(Boolean).join(" · ")}</small>
              </button>
            );
          })}
        </div>
      ) : null}
      {notice ? <p className="lineage-notice" role="status">{notice}</p> : null}
      <ActionErrorBanner title={t("errorTitle")} message={errorMessage} />
      {unverified ? <p className="lineage-notice" role="status">{t("businessFactsUnverified")}</p> : null}
      {graph.truncated ? <p className="lineage-notice" role="status">{t("truncated")}</p> : null}
      {graph.diagnostics?.length ? <details className="lineage-diagnostics"><summary>{t("diagnostics", { count: graph.diagnostics.length })}</summary><ul>{graph.diagnostics.map((item, index) => { const diagnostic = diagnosticValue(item); return <li key={diagnosticKey(item, index)}><b>{diagnostic.code || t("diagnosticLabel")}</b>{diagnostic.message || String(item)}</li>; })}</ul></details> : null}
      <div className="lineage-layout" data-inspecting={detailOpen} ref={workspaceRef}>
        <section className="lineage-card" aria-busy={loading}>
          <div className="lineage-card-head"><span>{t("graphHeading", { source: sourceLabel, root: root ? describeLineageNode(root).title : graph.rootId, view: t(`viewType.${route.view}`) })}</span><span className="tag tag-info">{t("graphCount", { nodes: graph.nodes.length, edges: graph.edges.length })}</span>
            <div className="lineage-panel-actions">
              {canAnalyze && root?.kind === "table" && !detailOpen && <Button size="sm" onClick={() => setImpactRoot(root)}>{t("impact.title")}</Button>}
              <Button size="sm" onClick={() => setListView(!listView)}>{t(listView ? "showGraph" : "showList")}</Button>
              <Button size="sm" ref={toggleRef} aria-expanded={detailOpen} aria-controls="lineage-inspector" onClick={() => detailOpen ? closeDetail() : setDetailOpen(true)}>{t("detail")}</Button>
              {document.fullscreenEnabled && <Button size="sm" onClick={() => void toggleFullscreen()}>{t(fullscreen ? "exitFullscreen" : "fullscreen")}</Button>}
            </div>
          </div>
          {fullscreenError && <p role="alert">{t("fullscreenError")}</p>}
          {listView ? <ul className="lineage-node-list" aria-label={t("assetInGraph")}>
            {graph.nodes.map(node => {
              const label = describeLineageNode(node);
              const display = retailLabels?.get(node.id);
              return <li key={node.id}><button type="button" aria-pressed={node.id === selected?.id} onClick={() => inspectNode(node.id)}>
                <span>{t(lineageNodeKindKey(node.kind))}</span>
                <strong>{display || label.subtitle || t("missing")}</strong>
                {!display && <small>{label.title}</small>}
              </button></li>;
            })}
          </ul> : <LineageCanvas mode={graph.view} truncated={graph.truncated} pending={loading || querying || error !== null} traceable={graph.view === "detail" || graph.businessFactStatus === "explicit"} verticalLayout={verticalLayout} graph={graph} selectedNodeId={selectedNodeId} inspectedEdgeId={inspectedEdgeId} direction={route.direction} onInspectEdge={inspectEdge} focusRequest={focusRequest} onFocusRequestHandled={onFocusRequestHandled} onSelect={inspectNode} />}
        </section>
        {detailOpen && selected && selectedLabel && <LineageInspector graph={graph} selected={selected} related={related} modules={modules} edge={inspectedEdge} onInspectEdge={inspectEdge} onClose={closeDetail} onSelect={inspectNode}>
          {canAnalyze && selected.kind === "table" && typeof selected.attributes["environment"] === "string" &&
            typeof selected.attributes["sourceProfile"] === "string" && resolveLineageNodeSchema(selected) && <Button size="sm" onClick={() => {
              const schema = resolveLineageNodeSchema(selected);
              const table = selected.name.includes(".") ? selected.name : schema + "." + selected.name;
              setComparison({table: table.toUpperCase(), environment: String(selected.attributes["environment"]),
                sql_profile: String(selected.attributes["sourceProfile"])});
            }}>{t("rec.target")} · {t("rec.title")}</Button>}
          {canAnalyze && selected.kind === "table" && <Button size="sm" onClick={() => setImpactRoot(selected)}>{t("impact.title")}</Button>}
          <details className="lineage-tech"><summary>{t("technical")}</summary>
            <dl>
              <dt>{t("stableId")}</dt><dd className="mono">{selected.id}</dd>
              {selectedLabel.namespace && <><dt>{t("namespace")}</dt><dd>{selectedLabel.namespace}</dd></>}
              <dt>{t("upstream")}</dt><dd>{unverified ? t("unverifiedCount") : upstreamCount}</dd>
              <dt>{t("downstream")}</dt><dd>{unverified ? t("unverifiedCount") : downstreamCount}</dd>
              <dt>{t("dwf")}</dt><dd>{selected.attributes?.["dwfBoundary"] || ["dwf", "dws_dwf"].includes(selected.namespace) ? t("yes") : t("no")}</dd>
              <dt>{t("snapshotTime")}</dt><dd><LineageSnapshotTime value={graph.snapshot.generatedAt} /></dd>
            </dl>
          </details>
        </LineageInspector>}
      </div>
    </div>
  );
}
