import React from "react";
import { CornersOut, Crosshair, Minus, Play, Plus, Stop, TreeStructure } from "@phosphor-icons/react";
import { useTranslation } from "react-i18next";
import {
    getRootNeighborhoodNodeIds,
    type DomainLineageGraph,
} from "@lineage-viewer/domain-adapter";
import {
    LineageViewerCanvas,
    type LineageViewerCanvasHandle,
} from "@lineage-viewer/react";
import { LineageMiniMap } from "./LineageMiniMap.tsx";
import { Icon } from "../ui.tsx";
import { Button } from "../../ui/index.ts";
import { LineageImageMenu } from "./LineageImageMenu.tsx";
import type { FlowStatus, LineageViewerElement, LineageViewerOptions } from "lineage-viewer";

import type { LineageFocusRequest } from "./lineageAssetNavigation.ts";
import { toViewerGraph } from "./lineageAdapter.ts";
import { useAppearance } from "../../appearance/AppearanceProvider.tsx";
import { lineageLegend, lineageTheme } from "./lineageTheme.ts";
import "./lineageTheme.css";

const SELECTION_FIT_OPTIONS = { padding: 24, maxScale: 1 };
const ROOT_NEIGHBORHOOD_FIT_OPTIONS = { padding: 48, maxScale: 1 };

// A split inspector changes the drawing area, not the desktop reading direction.
function useVerticalLayout() {
    const [query] = React.useState(() => window.matchMedia("(max-width: 600px)"));
    const [vertical, setVertical] = React.useState(query.matches);
    React.useEffect(() => {
        const update = () => setVertical(query.matches);
        query.addEventListener("change", update);
        return () => query.removeEventListener("change", update);
    }, [query]);
    return vertical;
}

function SelectionFocus({ viewer, selected, compact }: { viewer: LineageViewerElement; selected: string | null; compact: boolean }) {
    const { t } = useTranslation("lineage");
    const [zoom, setZoom] = React.useState<number | null>(null);
    React.useEffect(() => {
        const update = () => {
            const transform = viewer.getViewportTransform();
            if (transform) setZoom(Math.round(transform.scale * 100));
        };
        update();
        viewer.addEventListener("lineage-viewport-change", update);
        return () => viewer.removeEventListener("lineage-viewport-change", update);
    }, [viewer]);
    return <>
        <span className="lineage-zoom">{zoom !== null && `${zoom}%`}</span>
        {selected && <button type="button" className="lineage-view-tool" data-small={zoom !== null && zoom < 65}
            title={t("explore.focus")} aria-label={t("explore.focus")}
            onClick={() => {
                viewer.fitNodes([selected], SELECTION_FIT_OPTIONS);
                viewer.scrollIntoView({ block: "nearest" });
            }}>{compact ? <Crosshair aria-hidden /> : t("explore.focus")}</button>}
    </>;
}

export interface LineageCanvasProps {
    graph: DomainLineageGraph;
    finder?: React.ReactNode;
    renderToolbar?: (tools: React.ReactNode) => React.ReactNode;
    comparison?: boolean;
    mode: string;
    truncated: boolean;
    pending?: boolean;
    traceable?: boolean;
    detailOpen?: boolean;
    selectedNodeId: string | null;
    inspectedEdgeId: string | null;
    direction: "both" | "upstream" | "downstream";
    onInspectEdge: (id: string) => void;
    focusRequest: LineageFocusRequest | null;
    onFocusRequestHandled: (sequence: number) => void;
    onSelect: (nodeId: string) => void;
}

export interface LineageCanvasHandle {
    zoomIn: () => void;
    zoomOut: () => void;
    fitView: () => void;
    focusRoot: () => void;
}

export const LineageCanvas = React.forwardRef<
    LineageCanvasHandle,
    LineageCanvasProps
>(function LineageCanvas({ graph, finder, renderToolbar, comparison = false, mode, truncated, pending = false, traceable = false, detailOpen = false, selectedNodeId, inspectedEdgeId, direction, onInspectEdge, focusRequest, onFocusRequestHandled, onSelect }, ref) {
    const { t, i18n } = useTranslation("lineage");
    const { theme } = useAppearance();
    const preferredVertical = useVerticalLayout();
    const [layout, setLayout] = React.useState<{ root: string | undefined; mode: string; vertical: boolean } | null>(null);
    const verticalLayout = layout && layout.root === graph.rootId && layout.mode === mode
        ? layout.vertical : preferredVertical;
    const layoutAction = t(verticalLayout ? "workspace.horizontal" : "workspace.vertical");
    const language = i18n.resolvedLanguage;
    const viewerRef = React.useRef<LineageViewerCanvasHandle | null>(null);
    const [viewer, setViewer] = React.useState<LineageViewerElement | null>(null);
    const [selection, setSelection] = React.useState<string | null>(null);
    const [flow, setFlow] = React.useState<FlowStatus>("idle");
    const [ready, setReady] = React.useState(false);
    React.useEffect(() => {
        setViewer(viewerRef.current?.getElement() ?? null);
    }, []);
    React.useEffect(() => {
        if (!viewer) return;
        const sync = () => setReady(Boolean(viewer.getSceneOverview()?.nodes.length));
        sync();
        viewer.addEventListener("lineage-ready", sync);
        viewer.addEventListener("lineage-scene-change", sync);
        viewer.addEventListener("lineage-error", sync);
        return () => {
            viewer.removeEventListener("lineage-ready", sync);
            viewer.removeEventListener("lineage-scene-change", sync);
            viewer.removeEventListener("lineage-error", sync);
        };
    }, [viewer]);
    const available = ready && !pending && graph.nodes.length > 0;
    React.useEffect(() => {
        if (!viewer || !traceable || !available) return;
        const disarm = () => {
            if (viewer.options.flowAnimation !== "off") viewer.setOptions({ flowAnimation: "off" });
        };
        const onSelection = () => {
            disarm();
            setSelection(viewer.selectedNodeId);
            setFlow("idle");
        };
        const onFlow = (event: Event) => setFlow((event as CustomEvent<FlowStatus>).detail);
        onSelection();
        viewer.addEventListener("lineage-selection-change", onSelection);
        viewer.addEventListener("lineage-flow-status", onFlow);
        return () => {
            viewer.removeEventListener("lineage-selection-change", onSelection);
            viewer.removeEventListener("lineage-flow-status", onFlow);
            disarm();
        };
    }, [viewer, traceable, available, graph, direction, mode]);
    const viewerGraph = React.useMemo(() => {
        const adapted = toViewerGraph(graph, t("missing"), language);
        if (comparison) adapted.nodes.forEach((card, index) => {
            const asset = graph.nodes[index]!;
            card.label = asset.displayName || asset.name;
            card.subtitle = asset.displayName ? asset.name : "";
            delete card.layer;
        });
        if (comparison) adapted.edges.forEach((edge, index) => {
            const kind = graph.edges[index]!.kind;
            edge.metadata = { ...edge.metadata, styleToken: kind.toLowerCase().replaceAll("_", "-") };
        });
        return adapted;
    }, [graph, t, language, comparison]);
    const rootNodeIds = React.useMemo(
        () => getRootNeighborhoodNodeIds(graph),
        [graph],
    );
    const appearance = React.useMemo(
        () => lineageTheme(graph, theme, t, comparison),
        [graph, theme, t, comparison],
    );
    const legend = React.useMemo(
        () => comparison || preferredVertical ? [] : lineageLegend(graph, theme, t),
        [comparison, preferredVertical, graph, theme, t],
    );
    // The portal preselects the root. Leave the wires in their domain colors
    // until an explicit inspection or trace asks for a highlighted path.
    const highlightMode = !detailOpen && selectedNodeId === graph.rootId ? "none" : direction;
    const viewerOptions = React.useMemo<LineageViewerOptions>(
        () => ({
            ...appearance,
            direction: verticalLayout ? "TB" : "LR",
            // Explicitly reset the routing when the mounted viewer returns to a table graph.
            edgeRouting: mode === "detail" ? "orthogonal" : "curve",
            layerGap: verticalLayout ? 26 : mode === "detail" ? 80 : 72,
            nodeGap: verticalLayout ? 22 : 42,
            fitOnLoad: true,
            semanticZoom: true,
            flowAnimationStyle: "flight",
            flowAnimation: "off",
            nodeWidth: verticalLayout ? 208 : 224,
            nodeHeight: verticalLayout ? 84 : 94,
            highlightMode,
            showSelfLoops: true,
            validationMode: "strict",
        }),
        [appearance, highlightMode, mode, verticalLayout],
    );

    // Long job chains can shrink beyond readability in either direction.
    // Only refit on a new graph or direction change, never on zoom or split.
    React.useEffect(() => {
        if (mode !== "detail" || !rootNodeIds.length || rootNodeIds.length === graph.nodes.length) return;
        const viewer = viewerRef.current?.getElement();
        const scale = viewer?.getViewportTransform()?.scale;
        if (!viewer || !scale || scale >= 0.65) return;

        // A table's immediate neighbors can all be jobs. Include their inputs
        // and outputs when two hops still fit at a readable desktop scale.
        if (!verticalLayout) {
            const adjacent = new Set(rootNodeIds);
            const context = new Set(adjacent);
            for (const { sourceId, targetId } of graph.edges) {
                if (adjacent.has(sourceId)) context.add(targetId);
                if (adjacent.has(targetId)) context.add(sourceId);
            }
            if (context.size > adjacent.size) {
                viewer.fitNodes([...context], SELECTION_FIT_OPTIONS);
                if ((viewer.getViewportTransform()?.scale ?? 0) >= 0.75) return;
            }
        }
        viewer.fitNodes(rootNodeIds, ROOT_NEIGHBORHOOD_FIT_OPTIONS);
    }, [mode, verticalLayout, rootNodeIds, graph]);

    React.useEffect(() => {
        if (inspectedEdgeId !== null) {
            viewerRef.current?.clearSelection();
            viewerRef.current?.inspectEdgeById(inspectedEdgeId);
            return;
        }
        viewerRef.current?.inspectEdgeById(null);
        if (!selectedNodeId || !graph.nodes.some((node) => node.id === selectedNodeId)) return;
        viewerRef.current?.selectNode(selectedNodeId);
        // Keep the selected asset visible in split view without changing zoom.
        if (detailOpen) viewerRef.current?.focusNode(selectedNodeId);
    }, [graph.nodes, selectedNodeId, inspectedEdgeId, viewerGraph, verticalLayout, detailOpen]);

    React.useEffect(() => {
        const viewer = viewerRef.current;
        if (!focusRequest || !viewer) return;
        if (graph.nodes.some((node) => node.id === focusRequest.nodeId)) {
            viewer.selectNode(focusRequest.nodeId);
            const scale = viewer.getElement()?.getViewportTransform()?.scale ?? 0;
            if (scale >= 1) viewer.focusNode(focusRequest.nodeId);
            else viewer.fitNodes([focusRequest.nodeId], SELECTION_FIT_OPTIONS);
            if (focusRequest.target === "canvas") {
                viewer.getElement()?.scrollIntoView({ block: "nearest" });
            }
        }
        onFocusRequestHandled(focusRequest.sequence);
    }, [focusRequest, graph.nodes, viewerGraph, onFocusRequestHandled]);

    React.useImperativeHandle(
        ref,
        () => ({
            zoomIn: () => viewerRef.current?.zoomBy(1.2),
            zoomOut: () => viewerRef.current?.zoomBy(1 / 1.2),
            fitView: () => viewerRef.current?.fitView(),
            focusRoot: () =>
                viewerRef.current?.fitNodes(
                    rootNodeIds,
                    ROOT_NEIGHBORHOOD_FIT_OPTIONS,
                ),
        }),
        [rootNodeIds],
    );

    const cameraTools = <>
        <button type="button" className="lineage-view-tool"
            onClick={() => viewerRef.current?.zoomBy(1 / 1.2)}
            aria-label={t("zoomOut")} title={t("zoomOut")}>
            <Minus aria-hidden />
        </button>
        <button type="button" className="lineage-view-tool"
            onClick={() => viewerRef.current?.zoomBy(1.2)}
            aria-label={t("zoomIn")} title={t("zoomIn")}>
            <Plus aria-hidden />
        </button>
        {viewer && <SelectionFocus viewer={viewer} compact={!preferredVertical}
            selected={finder && !inspectedEdgeId ? selectedNodeId : null} />}
        <button type="button" className="lineage-view-tool"
            onClick={() => viewerRef.current?.fitNodes(rootNodeIds, ROOT_NEIGHBORHOOD_FIT_OPTIONS)}
            aria-label={t("focusRoot")} title={t("focusRoot")}>
            {preferredVertical ? t("locate") : <TreeStructure aria-hidden />}
        </button>
        <button type="button" className="lineage-view-tool"
            onClick={() => viewerRef.current?.fitView()}
            aria-label={t("fitAll")} title={t("fitAll")}>
            {preferredVertical ? t("fit") : <CornersOut aria-hidden />}
        </button>
    </>;

    const tools = (
        <div className="lineage-view-tools" role="group" aria-label={t("tools")}>
            {finder}
            {preferredVertical && cameraTools}
            {finder && <button type="button" className="lineage-view-tool lineage-rotate" disabled={!available}
                aria-label={layoutAction} title={layoutAction}
                onClick={() => setLayout({ root: graph.rootId, mode, vertical: !verticalLayout })}>
                <Icon name={verticalLayout ? "columns" : "list"} size={15} />
                {t(verticalLayout ? "workspace.toHorizontal" : "workspace.toVertical")}
            </button>}
            {available && viewer && traceable && <Button size="sm" className="lineage-view-tool"
                disabled={!selection || !graph.edges.some(edge =>
                    (direction !== "upstream" && edge.sourceId === selection) ||
                    (direction !== "downstream" && edge.targetId === selection))}
                onClick={() => {
                    if (flow === "playing") viewer.stopFlowAnimation();
                    else if (viewer.options.flowAnimation === "selection") viewer.replayFlowAnimation();
                    else viewer.setOptions({ flowAnimation: "selection", highlightMode: direction });
                }}>
                {flow === "playing" ? <Stop aria-hidden /> : <Play aria-hidden />}
                {t(flow === "playing" ? "v2.stop" : flow === "idle" ? "v2.play" : "v2.replay")}
            </Button>}
            {available && viewer && <LineageImageMenu key={JSON.stringify([graph.rootId, mode, direction, truncated])}
                viewer={viewer} asset={graph.rootId || graph.nodes[0]!.id} mode={mode} truncated={truncated} />}
            {available && traceable && flow.startsWith("static-") && <span role="status">{t("v2.static")}</span>}
        </div>
    );

    return (
        <div className={verticalLayout ? "lineage-canvas-shell lineage-canvas-vertical" : "lineage-canvas-shell"}>
            {renderToolbar ? renderToolbar(tools) : tools}
            <div className="lineage-surface">
                <LineageViewerCanvas
                    ref={viewerRef}
                    className="lineage-canvas"
                    aria-label={t("canvas")}
                    data={viewerGraph}
                    options={viewerOptions}
                    // The core already fits each new scene. A second fit at lineage-ready
                    // would discard manual zoom performed before the first resize notification.
                    initialFit="none"
                    onEdgeSelect={({ edge }) => {
                        if (edge.id !== undefined) onInspectEdge(edge.id);
                    }}
                    onNodeSelect={({ nodeId }) => onSelect(nodeId)}
                />
                <div className="lineage-canvas-footer">
                    {!preferredVertical && <div className="lineage-camera-tools" role="group" aria-label={t("tools")}>
                        {cameraTools}
                    </div>}
                    {legend.length > 1 && <div className="lineage-kind-legend">
                        {legend.map(item => <span key={item.kind}>
                            <i style={{ borderColor: item.color }} data-kind={item.kind} />
                            {item.label}
                        </span>)}
                    </div>}
                    {available && viewer && <LineageMiniMap viewer={viewer} jobDetail={mode === "detail"} />}
                </div>
            </div>
        </div>
    );
});
