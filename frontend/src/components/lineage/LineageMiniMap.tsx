import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import type { LineageViewerElement } from "lineage-viewer";
import { mountMiniMap } from "lineage-viewer/minimap";

export function LineageMiniMap({ viewer }: { viewer: LineageViewerElement }) {
    const slot = useRef<HTMLDivElement>(null);
    const { t } = useTranslation("lineage");
    const map = useRef<ReturnType<typeof mountMiniMap> | null>(null);
    useEffect(() => {
        if (!slot.current) return;
        const instance = mountMiniMap(slot.current, viewer);
        map.current = instance;
        return () => {
            instance.destroy();
            map.current = null;
        };
    }, [viewer]);
    useEffect(() => {
        map.current?.setLabels({ title: t("v2.map"), instructions: t("v2.keys") });
    }, [t, viewer]);
    return <div className="lineage-minimap-slot" ref={slot} />;
}
