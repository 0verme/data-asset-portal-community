import React from "react";
import { CornersIn, CornersOut, TreeStructure } from "@phosphor-icons/react";
import { useTranslation } from "react-i18next";

import {
  findLineageNodes,
  supportsRemoteReconciliation,
  getLineageInitialView,
  type LineageBootstrap,
  type LineageNode,
  type LineageSubgraph,
} from "../api/lineage.ts";
import type { DisplayedBootstrap } from "../api/lineageInitialView.ts";
import { buildNavigationLocation } from "../routing/location.ts";
import type { LineageRoute } from "../routing/types.ts";
import { ActionErrorBanner, EmptyState, ErrorState, LoadingState } from "./common/index.ts";
import LineageCoveragePanel from "./lineage/LineageCoveragePanel.tsx";
import { LineageSnapshotInfo } from "./lineage/LineageSnapshotInfo.tsx";
import { LineageAuditPanel } from "./lineage/LineageAuditPanel.tsx";
import { ReconciliationPanel } from "./lineage/ReconciliationPanel.tsx";
import { resolveLineageNodeSchema, type LineageFocusRequest } from "./lineage/lineageAssetNavigation.ts";
import { LineageImpactPanel } from "./lineage/LineageImpactPanel.tsx";
import { LineageCanvas } from "./lineage/LineageCanvas.tsx";
import { LineageAssets } from "./lineage/LineageAssets.tsx";
import { LineageInspector } from "./lineage/LineageInspector.tsx";
import { lineageUnavailableState } from "./lineage/lineageUnavailableState.ts";
import { describeLineageNode, lineageNodeKindKey } from "./lineage/lineageNodePresentation.ts";
import {
  lineageSearchQueryForCandidate,
  resolveLineageSearchMatches,
} from "./lineage/lineageSearch.ts";
import { Icon } from "./ui.tsx";
import { Button, IconButton, Input, Select } from "../ui/index.ts";
import { LineageGraphSummary } from "./lineage/LineageGraphSummary.tsx";
import "./lineage/lineageWorkspace.css";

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

function routeFilters({ direction, depth, view }: LineageRoute): PendingLineageFilters {
  return { direction, depth, view };
}

function isAbortError(error: unknown): boolean {
  return error instanceof Error && error.name === "AbortError";
}

function denied(error: unknown): boolean {
  return !!error && typeof error === "object" && "status" in error && (error.status === 403 || error.status === 401);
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
  onBootstrap: (bootstrap: LineageBootstrap | null) => void;
  selectedNodeId: string | null;
  focusRequest: LineageFocusRequest | null;
  onFocusRequestHandled: (sequence: number) => void;
  onNodesChange: (nodes: LineageNode[]) => void;
  onLocateNode: (nodeId: string, target?: LineageFocusRequest["target"]) => void;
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
  onLocateNode,
}: LineagePageProps) {
  const { t } = useTranslation("lineage");
  const [loaded, setLoaded] = React.useState<{
    graph: LineageSubgraph; applied: PendingLineageFilters; revision: number;
  } | null>(null);
  const graph = loaded?.graph;
  const [pendingFilters, setPendingFilters] = React.useState<PendingLineageFilters>(() => routeFilters(route));
  const queryInput = React.useRef<HTMLInputElement>(null);
  const candidateList = React.useRef<HTMLDivElement>(null);
  const [query, setQuery] = React.useState("");
  const [queryError, setQueryError] = React.useState("");
  const [querying, setQuerying] = React.useState(false);
  const [candidates, setCandidates] = React.useState<LineageNode[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [bootstrap, setBootstrap] = React.useState<LineageBootstrap | null>(null);
  const [noticeCode, setNoticeCode] = React.useState<string | null>(null);
  const [comparison, setComparison] = React.useState<null | {table: string; environment: string; sql_profile: string} | "all">(null);
  const [audit, setAudit] = React.useState<false | "issues" | "coverage">(false);
  const [impactRoot, setImpactRoot] = React.useState<LineageNode | null>(null);
  const [assetFilter, setAssetFilter] = React.useState({ query: "", kind: "" });
  const listTrigger = React.useRef<HTMLButtonElement | null>(null);
  const [listView, setListView] = React.useState(() => window.matchMedia("(max-width: 600px)").matches);
  const [inspectedEdgeId, setInspectedEdgeId] = React.useState<string | null>(null);
  const [detailRequested, setDetailOpen] = React.useState(false);
  // A stacked inspector scrolls itself into view on selection. Explicit graph
  // navigation must keep the canvas visible from the first render.
  const revealCanvas = focusRequest?.target === "canvas" && window.matchMedia("(max-width: 1100px)").matches;
  const detailOpen = detailRequested && !revealCanvas;
  React.useEffect(() => {
    if (focusRequest) {
      if (revealCanvas) setDetailOpen(false);
      setListView(false);
      setInspectedEdgeId(null);
      setImpactRoot(null);
      setComparison(null);
      setAudit(false);
    }
  }, [focusRequest, revealCanvas]);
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
    if (listView && listTrigger.current?.isConnected) listTrigger.current.focus();
    else toggleRef.current?.focus();
    listTrigger.current = null;
  };
  const appliedRouteRef = React.useRef<LineageRoute | null>(null);
  const graphRequestRef = React.useRef<AbortController | null>(null);
  const displayed = React.useRef<DisplayedBootstrap | null>(null);
  const requestSequenceRef = React.useRef(0);
  const searchRef = React.useRef<AbortController | null>(null);
  const routeDirection = route.direction;
  const routeDepth = route.depth;
  const routeView = route.view;

  const clearAccess = React.useCallback(() => {
    graphRequestRef.current?.abort();
    appliedRouteRef.current = null;
    displayed.current = null;
    setBootstrap(null);
    onBootstrap(null);
    setLoaded(null);
    onNodesChange([]);
    onSelectedNodeChange(null);
    setDetailOpen(false);
    setCandidates([]);
    setImpactRoot(null);
    setComparison(null);
    setAudit(false);
  }, [onBootstrap, onNodesChange, onSelectedNodeChange]);

  const loadGraph = React.useCallback(async (nextRoute: LineageRoute): Promise<void> => {
    const sequence = requestSequenceRef.current + 1;
    requestSequenceRef.current = sequence;
    graphRequestRef.current?.abort();
    const controller = new AbortController();
    graphRequestRef.current = controller;
    searchRef.current?.abort();
    setQuerying(false);
    setCandidates([]);
    setQueryError("");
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
      // Let an immediate effect cleanup (including Strict Mode) cancel before dispatch.
      await Promise.resolve();
      if (controller.signal.aborted) return;
      const result = await getLineageInitialView({ ...request, maxNodes: MAX_NODES }, displayed.current, {
        signal: controller.signal,
      });
      if (controller.signal.aborted || requestSequenceRef.current !== sequence) return;
      displayed.current = result.bootstrapVersion && result.bootstrap.status === "ready" &&
        result.bootstrap.snapshotId === result.graph?.snapshot.snapshotId
        ? { bootstrap: result.bootstrap, bootstrapVersion: result.bootstrapVersion }
        : null;
      setInspectedEdgeId(null);
      setBootstrap(result.bootstrap);
      onBootstrap(result.bootstrap);
      if (!result.graph) {
        appliedRouteRef.current = nextRoute;
        setLoaded(null);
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
      appliedRouteRef.current = resolvedRoute;
      setAssetFilter({ query: "", kind: "" });
      setPendingFilters(routeFilters(resolvedRoute));
      setLoaded({ graph: { ...data, view: resolvedRoute.view }, applied: routeFilters(resolvedRoute), revision: sequence });
      onNodesChange(data.nodes);
      onSelectedNodeChange(data.rootId);
      onRouteChange(resolvedRoute);
    } catch (cause: unknown) {
      if (controller.signal.aborted || isAbortError(cause) || requestSequenceRef.current !== sequence) return;
      displayed.current = null;
      if (denied(cause)) clearAccess();
      setError(getErrorMessage(cause, ""));
    } finally {
      if (requestSequenceRef.current === sequence) {
        graphRequestRef.current = null;
        setLoading(false);
      }
    }
  }, [clearAccess, onBootstrap, onNodesChange, onRouteChange, onSelectedNodeChange]);

  React.useEffect(() => {
    setComparison(null);
    setAudit(false);
    // Skip only the exact route we published. Back/forward creates a fresh route
    // even when it points to the root still displayed during a pending change.
    if (appliedRouteRef.current !== route) void loadGraph(route);
  }, [loadGraph, route]);

  React.useEffect(() => {
    setPendingFilters({ direction: routeDirection, depth: routeDepth, view: routeView });
  }, [routeDirection, routeDepth, routeView]);

  React.useEffect(() => () => {
    requestSequenceRef.current += 1;
    graphRequestRef.current?.abort();
    searchRef.current?.abort();
    displayed.current = null;
    onBootstrap(null);
    onNodesChange([]);
    onSelectedNodeChange(null);
  }, [onBootstrap, onNodesChange, onSelectedNodeChange]);

  const openCandidate = async (candidate: LineageNode): Promise<void> => {
    const view: LineageView = candidate.kind === "task" ? "detail" : pendingFilters.view;
    await loadGraph({ ...pendingFilters, rootId: candidate.id, view });
  };

  const submitQuery = async (event: React.FormEvent<HTMLFormElement>): Promise<void> => {
    event.preventDefault();
    const nodeName = query.trim();
    if (querying || loading) return;
    const controller = new AbortController();
    searchRef.current = controller;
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
      const matches = await findLineageNodes(nodeName, { signal: controller.signal });
      if (controller.signal.aborted || sequence !== requestSequenceRef.current) return;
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
      if (controller.signal.aborted || isAbortError(cause)) return;
      if (denied(cause)) {
        clearAccess();
        setError(getErrorMessage(cause, ""));
      } else setQueryError(getErrorMessage(cause, t("searchError")));
    } finally {
      if (searchRef.current === controller) setQuerying(false);
    }
  };

  const selectCandidate = (candidate: LineageNode) => {
    setCandidates([]);
    setQuery(lineageSearchQueryForCandidate(candidate));
    void openCandidate(candidate);
  };

  const errorMessage = error === null ? "" : error || t("errorDescription");
  const canReview = supportsRemoteReconciliation && modules.includes("dwm");
  const showAssets = (list: boolean) => {
    if (listView && !list && graph && selectedNodeId && !inspectedEdgeId && selectedNodeId !== graph.rootId) {
      onLocateNode(selectedNodeId);
    }
    setAudit(false);
    setComparison(null);
    setListView(list);
  };
  const modes = (
    <nav className="lineage-modes" aria-label={t("audit.modes")}>
      <Button size="sm" variant="tertiary" aria-pressed={!comparison && !audit && !listView} onClick={() => showAssets(false)}>
        <TreeStructure aria-hidden />{t("showGraph")}
      </Button>
      <Button size="sm" variant="tertiary" aria-pressed={!comparison && !audit && listView} onClick={() => showAssets(true)}>
        <Icon name="list" />{t("showList")}
      </Button>
      {canReview && <>
        <Button size="sm" variant="tertiary" aria-pressed={!!comparison} onClick={() => { setAudit(false); setComparison("all"); }}>
          <Icon name="link" />{t("rec.title")}
        </Button>
        <Button size="sm" variant="tertiary" aria-pressed={audit === "issues"} onClick={() => { setComparison(null); setAudit("issues"); }}>
          <Icon name="shield" />{t("audit.title")}
        </Button>
        <Button size="sm" variant="tertiary" aria-pressed={audit === "coverage"} onClick={() => { setComparison(null); setAudit("coverage"); }}>
          <Icon name="checklist" />{t("audit.coverage")}
        </Button>
      </>}
    </nav>
  );
  if (audit === "coverage") {
    return <>{modes}<LineageCoveragePanel back={<Button size="sm" onClick={() => setAudit("issues")}>{t("audit.issues")}</Button>} /></>;
  }
  if (audit === "issues") {
    const canLocate = !loading && error === null && bootstrap?.mode === "persistent"
      && (graph?.view === "detail" || graph?.businessFactStatus === "explicit");
    return <>{modes}<LineageAuditPanel graph={canLocate ? graph : null}
      onLocate={(id) => { setAudit(false); setListView(false); setInspectedEdgeId(null); onSelectedNodeChange(id); setDetailOpen(true); }} /></>;
  }
  if (comparison) return <>{modes}<ReconciliationPanel origin={comparison === "all" ? null : comparison} onBack={() => setComparison(null)}/></>;
  if (!graph || !loaded) {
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

  const { applied, revision } = loaded;
  const selected = graph.nodes.find((node) => node.id === selectedNodeId)
    || graph.nodes.find((node) => node.id === graph.rootId);
  const unverified = graph.businessFactStatus === "unverified";
  const root = graph.nodes.find((node) => node.id === graph.rootId);
  const sourceLabel = t(bootstrap?.mode === "persistent" ? "persistent" : "demo");

  if (impactRoot && !loading) return <LineageImpactPanel key={JSON.stringify([impactRoot.id, graph.snapshot.snapshotId])}
    rootId={impactRoot.id} title={impactRoot.displayName || impactRoot.name} snapshot={graph.snapshot.snapshotId}
    onBack={() => setImpactRoot(null)} onReload={() => void loadGraph(route)} />;
  const canAnalyze = bootstrap?.mode === "persistent" && modules.includes("dwm");
  const pending = loading || querying;
  const filtersChanged = pendingFilters.direction !== applied.direction || pendingFilters.view !== applied.view || pendingFilters.depth !== applied.depth;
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
  const locateNode = (id: string, target: LineageFocusRequest["target"]) => {
    setInspectedEdgeId(null);
    onLocateNode(id, target);
    setDetailOpen(true);
  };
  const finder = <LineageAssets key={revision} graph={graph} selectedId={selected?.id ?? null}
    filter={assetFilter} onFilter={setAssetFilter} listView={listView} onSelect={(id, trigger) => {
      if (listView) {
        listTrigger.current = trigger;
        inspectNode(id);
      } else locateNode(id, "canvas");
    }} />;
  const notice = noticeCode === "ROOT_NOT_IN_SNAPSHOT" ? t("rootMissing")
    : noticeCode === "TABLE_VIEW_REQUIRES_TABLE_ROOT" ? t("tableRootRequired") : "";

  const impact = canAnalyze && root?.kind === "table" && !detailOpen && (
    <Button className="lineage-impact-action" variant="primary" disabled={pending} onClick={() => setImpactRoot(root)}>
      <TreeStructure aria-hidden />{t("impact.title")}
    </Button>
  );

  const renderToolbar = (tools?: React.ReactNode) => (
    <>
      <div className="lineage-card-head">
        <LineageGraphSummary graph={graph} source={sourceLabel} applied={applied}
          changed={filtersChanged} pending={pending} onReset={() => setPendingFilters(applied)} />
        {tools}
        <div className="lineage-panel-actions">
          {fullscreen && <>
            {impact}
            <Button size="sm" onClick={() => showAssets(!listView)}>{t(listView ? "showGraph" : "showList")}</Button>
          </>}
          <Button size="sm" ref={toggleRef} aria-expanded={detailOpen} aria-controls="lineage-inspector" onClick={() => detailOpen ? closeDetail() : setDetailOpen(true)}><Icon name="columns" size={14} />{t("detail")}</Button>
          {document.fullscreenEnabled && <Button size="sm" onClick={() => void toggleFullscreen()}>
            {fullscreen ? <CornersIn aria-hidden /> : <CornersOut aria-hidden />}
            {t(fullscreen ? "exitFullscreen" : "fullscreen")}
          </Button>}
        </div>
      </div>
      {fullscreen && <div className="lineage-fullscreen-status" role="status">
        {unverified && <span>{t("businessFactsUnverified")}</span>}
        {graph.truncated && <span>{t("truncated")}</span>}
        {errorMessage && <span>{t("explore.stale")}</span>}
      </div>}
      {fullscreenError && <p role="alert">{t("fullscreenError")}</p>}
    </>
  );

  return (
    <div className="lineage-page">
      <div className="lineage-toolbar">
        <div className="page-head">
          <div>
            <h1 className="page-title">{t("title")}</h1>
            <LineageSnapshotInfo key={graph.snapshot.snapshotId} graph={graph} bootstrap={bootstrap} />
          </div>
        </div>
        <form className="lineage-query" aria-label={t("queryLabel")} onSubmit={(event) => void submitQuery(event)}>
          <div className="lineage-query-field">
            <Icon name="search" />
            <Input
              id="lineage-node-name"
              ref={queryInput}
              aria-controls={candidates.length ? "lineage-candidates" : undefined}
              onKeyDown={event => {
                if (!candidates.length || event.nativeEvent.isComposing) return;
                if (event.key === "ArrowDown") {
                  event.preventDefault();
                  candidateList.current?.querySelector("button")?.focus();
                } else if (event.key === "Escape") {
                  event.preventDefault();
                  setCandidates([]);
                }
              }}
              aria-label={t("queryInput")}
              value={query}
              onChange={(event) => { setQuery(event.target.value); setQueryError(""); setCandidates([]); }}
              placeholder={t("queryPlaceholder")}
              readOnly={querying}
              aria-describedby="lineage-query-status"
            />
            {query && <IconButton size="sm" type="button" variant="tertiary" aria-label={t("clear")} icon={<Icon name="close" />}
              onClick={() => { setQuery(""); setQueryError(""); setCandidates([]); queryInput.current?.focus(); }} disabled={querying} />}
          </div>
          <Button className="btn primary" variant="primary" type="submit" disabled={pending}>{querying ? t("searching") : t("search")}</Button>
          <span id="lineage-query-status" className="lineage-query-status" role={queryError ? "alert" : "status"} aria-live="polite">
            {queryError}
          </span>
        </form>
        {!fullscreen && impact}
      </div>
      <div className="lineage-control-strip">
        {modes}
        <div className="lineage-actions" data-changed={filtersChanged}>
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
          <Button className="btn" variant={filtersChanged ? "primary" : "secondary"} type="button" onClick={() => void loadGraph({ ...pendingFilters, rootId: route.rootId })} disabled={pending}>
            <Icon name="refresh" size={15} />{loading ? t("loading") : t("refresh")}
          </Button>
        </div>
      </div>
      {candidates.length ? (
        <div className="lineage-candidates" id="lineage-candidates" ref={candidateList} role="group" aria-label={t("candidates")}
          onKeyDown={event => {
            if (event.key === "Escape") {
              event.preventDefault();
              setCandidates([]);
              queryInput.current?.focus();
            } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
              event.preventDefault();
              const buttons = Array.from(event.currentTarget.querySelectorAll("button"));
              const index = buttons.findIndex(button => event.target === button);
              if (event.key === "ArrowUp" && index === 0) queryInput.current?.focus();
              else buttons[index + (event.key === "ArrowUp" ? -1 : 1)]?.focus();
            }
          }}>
          {candidates.map((candidate) => {
            const label = describeLineageNode(candidate);
            return (
              <button
                className="lineage-candidate"
                type="button"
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
      <ActionErrorBanner title={t("errorTitle")} message={errorMessage ? `${errorMessage} ${t("explore.stale")}` : ""} />
      {!fullscreen && unverified ? <p className="lineage-notice" role="status">{t("businessFactsUnverified")}</p> : null}
      {!fullscreen && graph.truncated ? <p className="lineage-notice" role="status">{t("truncated")}</p> : null}
      {graph.diagnostics?.length ? <details className="lineage-diagnostics"><summary>{t("diagnostics", { count: graph.diagnostics.length })}</summary><ul>{graph.diagnostics.map((item, index) => { const diagnostic = diagnosticValue(item); return <li key={diagnosticKey(item, index)}><b>{diagnostic.code || t("diagnosticLabel")}</b>{diagnostic.message || String(item)}</li>; })}</ul></details> : null}
      <div className="lineage-layout" data-inspecting={detailOpen} ref={workspaceRef}>
        <section className="lineage-card" aria-busy={loading}>
          {listView ? <>{renderToolbar()}{finder}</> : <LineageCanvas renderToolbar={renderToolbar} finder={finder} mode={graph.view} truncated={graph.truncated}
            pending={pending || error !== null} traceable={graph.view === "detail" || graph.businessFactStatus === "explicit"}
            detailOpen={detailOpen} graph={graph} selectedNodeId={selectedNodeId} inspectedEdgeId={inspectedEdgeId}
            direction={applied.direction} onInspectEdge={inspectEdge} focusRequest={focusRequest}
            onFocusRequestHandled={onFocusRequestHandled} onSelect={inspectNode} />}
        </section>
        {detailOpen && selected && <LineageInspector key={revision} graph={graph} selected={selected} modules={modules}
          edge={inspectedEdge} onInspectEdge={inspectEdge} onClose={closeDetail} onSelect={listView ? inspectNode : id => locateNode(id, "inspector")} onBack={() => setInspectedEdgeId(null)}>
          {selected.id !== graph.rootId && !pending && <a className="lineage-reroot" href={buildNavigationLocation({
            module: "lineage", routes: { lineage: { ...applied, rootId: selected.id } },
          }).url} onClick={(event) => {
            if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey ||
              event.altKey || event.shiftKey) return;
            // Same-path filter updates replace history. An explicit link must
            // keep a Back entry, including when the new root falls back.
            try {
              window.history.pushState({}, "", event.currentTarget.href);
            } catch {
              return; // Let the browser follow the ordinary link.
            }
            event.preventDefault();
            closeDetail();
            onRouteChange({ ...applied, rootId: selected.id });
          }}>{t("explore.reRoot")}</a>}
          {canAnalyze && selected.kind === "table" && <Button size="sm" disabled={pending} onClick={() => setImpactRoot(selected)}><Icon name="link" size={14} />{t("impact.title")}</Button>}
          {canAnalyze && selected.kind === "table" && typeof selected.attributes["environment"] === "string" &&
            typeof selected.attributes["sourceProfile"] === "string" && resolveLineageNodeSchema(selected) && <Button size="sm" onClick={() => {
              const schema = resolveLineageNodeSchema(selected);
              const table = selected.name.includes(".") ? selected.name : schema + "." + selected.name;
              setComparison({table: table.toUpperCase(), environment: String(selected.attributes["environment"]),
                sql_profile: String(selected.attributes["sourceProfile"])});
            }}>{t("rec.target")} · {t("rec.title")}</Button>}
        </LineageInspector>}
      </div>
    </div>
  );
}
