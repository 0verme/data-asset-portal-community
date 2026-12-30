import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import type { LineageViewerElement } from "lineage-viewer";
import { mountMiniMap } from "lineage-viewer/minimap";

export function LineageMiniMap({ viewer, jobDetail }: { viewer: LineageViewerElement; jobDetail: boolean }) {
    const slot = useRef<HTMLDivElement>(null);
    const { t } = useTranslation("lineage");
    const map = useRef<ReturnType<typeof mountMiniMap> | null>(null);
    useEffect(() => {
        if (!slot.current) return;
        // On shorter job graphs the lower-right branch shares space with the
        // overview. Respect a manual expansion after this initial decision.
        const compact = jobDetail && viewer.clientHeight < 600;
        const instance = mountMiniMap(slot.current, viewer, compact ? { initialOpen: false } : {});
        map.current = instance;
        return () => {
            instance.destroy();
            map.current = null;
        };
    }, [viewer, jobDetail]);
    useEffect(() => {
        map.current?.setLabels({ title: t("v2.map"), instructions: t("v2.keys") });
    }, [t, viewer]);
    return <div className="lineage-minimap-slot" ref={slot} />;
}
