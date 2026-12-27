import React from "react";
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
import { Button } from "../../ui/index.ts";
import { LineageImageMenu } from "./LineageImageMenu.tsx";
import type { FlowStatus, LineageViewerElement, LineageViewerOptions } from "lineage-viewer";

import { toViewerGraph } from "./lineageAdapter.ts";

const SELECTION_FIT_OPTIONS = { padding: 24, maxScale: 1 };
const ROOT_NEIGHBORHOOD_FIT_OPTIONS = { padding: 48, maxScale: 1 };

function SelectionFocus({ viewer, selected }: { viewer: LineageViewerElement; selected: string | null }) {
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
            onClick={() => {
                viewer.fitNodes([selected], SELECTION_FIT_OPTIONS);
                viewer.scrollIntoView({ block: "nearest" });
            }}>{t("explore.focus")}</button>}
    </>;
}

export interface LineageCanvasProps {
    graph: DomainLineageGraph;
    finder?: React.ReactNode;
    comparison?: boolean;
    mode: string;
    truncated: boolean;
    pending?: boolean;
    traceable?: boolean;
    verticalLayout?: boolean;
    detailOpen?: boolean;
    selectedNodeId: string | null;
    inspectedEdgeId: string | null;
    direction: "both" | "upstream" | "downstream";
    onInspectEdge: (id: string) => void;
    focusRequest: { nodeId: string; sequence: number } | null;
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
>(function LineageCanvas({ graph, finder, comparison = false, mode, truncated, pending = false, traceable = false, verticalLayout = false, detailOpen = false, selectedNodeId, inspectedEdgeId, direction, onInspectEdge, focusRequest, onFocusRequestHandled, onSelect }, ref) {
    const { t, i18n } = useTranslation("lineage");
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
    const viewerOptions = React.useMemo<LineageViewerOptions>(
        () => ({
            direction: verticalLayout ? "TB" : "LR",
            // Explicitly restore the Viewer 1.4 gaps when returning to the horizontal layout.
            layerGap: verticalLayout ? 22 : 72,
            nodeGap: verticalLayout ? 110 : 32,
            fitOnLoad: true,
            semanticZoom: true,
            flowAnimationStyle: "flight",
            flowAnimation: "off",
            nodeWidth: 260,
            nodeHeight: 72,
            highlightMode: direction,
            showSelfLoops: true,
            validationMode: "strict",
        }),
        [direction, verticalLayout],
    );

    // For tall job diagrams, start with the root's immediate context when the
    // overview is too small to read. Never refit on resize, selection or zoom.
    React.useEffect(() => {
        if (!verticalLayout) return;
        const viewer = viewerRef.current?.getElement();
        const scale = viewer?.getViewportTransform()?.scale;
        if (viewer && scale && scale < 0.65) {
            viewer.fitNodes(rootNodeIds, ROOT_NEIGHBORHOOD_FIT_OPTIONS);
        }
    }, [verticalLayout, rootNodeIds]);

    React.useEffect(() => {
        if (inspectedEdgeId !== null) {
            viewerRef.current?.clearSelection();
            viewerRef.current?.inspectEdgeById(inspectedEdgeId);
            return;
        }
        viewerRef.current?.inspectEdgeById(null);
        if (!selectedNodeId || !graph.nodes.some((node) => node.id === selectedNodeId)) return;
        viewerRef.current?.selectNode(selectedNodeId);
        // The vertical neighborhood is wider than the split view. Keep its
        // selected node visible without changing the user's zoom.
        if (verticalLayout && detailOpen) viewerRef.current?.focusNode(selectedNodeId);
    }, [graph.nodes, selectedNodeId, inspectedEdgeId, viewerGraph, verticalLayout, detailOpen]);

    React.useEffect(() => {
        const viewer = viewerRef.current;
        if (!focusRequest || !viewer) return;
        if (graph.nodes.some((node) => node.id === focusRequest.nodeId)) {
            viewer.selectNode(focusRequest.nodeId);
            const scale = viewer.getElement()?.getViewportTransform()?.scale ?? 0;
            if (scale >= 1) viewer.focusNode(focusRequest.nodeId);
            else viewer.fitNodes([focusRequest.nodeId], SELECTION_FIT_OPTIONS);
            // A stacked inspector may be below the fold. Moving the camera
            // must not scroll its focused picker out of the workspace.
            if (!document.activeElement?.closest("#lineage-inspector")) {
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

    return (
        <div className={verticalLayout ? "lineage-canvas-shell lineage-canvas-vertical" : "lineage-canvas-shell"}>
            <div
                className="lineage-view-tools"
                role="group"
                aria-label={t("tools")}
            >
                {finder}
                <button
                    type="button"
                    className="lineage-view-tool"
                    onClick={() => viewerRef.current?.zoomBy(1 / 1.2)}
                    aria-label={t("zoomOut")}
                    title={t("zoomOut")}
                >
                    −
                </button>
                <button
                    type="button"
                    className="lineage-view-tool"
                    onClick={() => viewerRef.current?.zoomBy(1.2)}
                    aria-label={t("zoomIn")}
                    title={t("zoomIn")}
                >
                    +
                </button>
                {finder && viewer && <SelectionFocus viewer={viewer} selected={inspectedEdgeId ? null : selectedNodeId} />}
                <button
                    type="button"
                    className="lineage-view-tool"
                    onClick={() =>
                        viewerRef.current?.fitNodes(
                            rootNodeIds,
                            ROOT_NEIGHBORHOOD_FIT_OPTIONS,
                        )
                    }
                    aria-label={t("focusRoot")}
                    title={t("focusRoot")}
                >
                    {t("locate")}
                </button>
                <button
                    type="button"
                    className="lineage-view-tool"
                    onClick={() => viewerRef.current?.fitView()}
                    aria-label={t("fitAll")}
                    title={t("fitAll")}
                >
                    {t("fit")}
                </button>
                {available && viewer && traceable && <Button size="sm" className="lineage-view-tool"
                    disabled={!selection || !graph.edges.some(edge =>
                        (direction !== "upstream" && edge.sourceId === selection) ||
                        (direction !== "downstream" && edge.targetId === selection))}
                    onClick={() => {
                        if (flow === "playing") viewer.stopFlowAnimation();
                        else if (viewer.options.flowAnimation === "selection") viewer.replayFlowAnimation();
                        else viewer.setOptions({ flowAnimation: "selection" });
                    }}>{t(flow === "playing" ? "v2.stop" : flow === "idle" ? "v2.play" : "v2.replay")}</Button>}
                {available && viewer && <LineageImageMenu key={JSON.stringify([graph.rootId, mode, direction, truncated])}
                    viewer={viewer} asset={graph.rootId || graph.nodes[0]!.id} mode={mode} truncated={truncated} />}
                {available && traceable && flow.startsWith("static-") && <span role="status">{t("v2.static")}</span>}
            </div>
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
                {available && viewer && <LineageMiniMap viewer={viewer} />}
            </div>
        </div>
    );
});
