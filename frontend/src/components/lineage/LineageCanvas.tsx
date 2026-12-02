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
import type { LineageViewerOptions } from "lineage-viewer";

import { toViewerGraph } from "./lineageAdapter.ts";

const ROOT_NEIGHBORHOOD_FIT_OPTIONS = { padding: 48, maxScale: 1 };

export interface LineageCanvasProps {
    graph: DomainLineageGraph;
    comparison?: boolean;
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
>(function LineageCanvas({ graph, comparison = false, selectedNodeId, inspectedEdgeId, direction, onInspectEdge, focusRequest, onFocusRequestHandled, onSelect }, ref) {
    const { t } = useTranslation("lineage");
    const viewerRef = React.useRef<LineageViewerCanvasHandle | null>(null);
    const viewerGraph = React.useMemo(() => {
        const adapted = toViewerGraph(graph, t("missing"));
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
    }, [graph, t, comparison]);
    const rootNodeIds = React.useMemo(
        () => getRootNeighborhoodNodeIds(graph),
        [graph],
    );
    const viewerOptions = React.useMemo<LineageViewerOptions>(
        () => ({
            direction: "LR",
            fitOnLoad: true,
            nodeWidth: 260,
            nodeHeight: 72,
            highlightMode: direction,
            showSelfLoops: true,
            validationMode: "strict",
        }),
        [direction],
    );

    React.useEffect(() => {
        if (inspectedEdgeId !== null) {
            viewerRef.current?.clearSelection();
            viewerRef.current?.inspectEdgeById(inspectedEdgeId);
            return;
        }
        viewerRef.current?.inspectEdgeById(null);
        if (!selectedNodeId || !graph.nodes.some((node) => node.id === selectedNodeId)) return;
        viewerRef.current?.selectNode(selectedNodeId);
    }, [graph.nodes, selectedNodeId, inspectedEdgeId, viewerGraph]);

    React.useEffect(() => {
        const viewer = viewerRef.current;
        if (!focusRequest || !viewer) return;
        if (graph.nodes.some((node) => node.id === focusRequest.nodeId)) {
            viewer.selectNode(focusRequest.nodeId);
            viewer.focusNode(focusRequest.nodeId);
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
        <div className="lineage-canvas-shell">
            <div
                className="lineage-view-tools"
                role="group"
                aria-label={t("tools")}
            >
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
            </div>
            <LineageViewerCanvas
                ref={viewerRef}
                className="lineage-canvas"
                aria-label={t("canvas")}
                data={viewerGraph}
                options={viewerOptions}
                initialFit="view"
                onEdgeSelect={({ edge }) => {
                    if (edge.id !== undefined) onInspectEdge(edge.id);
                }}
                onNodeSelect={({ nodeId }) => onSelect(nodeId)}
            />
        </div>
    );
});
