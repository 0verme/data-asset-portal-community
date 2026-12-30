import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import type { LineageViewerElement } from "lineage-viewer";
import { Icon } from "../ui.tsx";
import { Button, DropdownMenu } from "../../ui/index.ts";

export function LineageImageMenu({ viewer, asset, mode, truncated }: {
    viewer: LineageViewerElement; asset: string; mode: string; truncated: boolean;
}) {
    const { t } = useTranslation("lineage");
    const [busy, setBusy] = useState(false);
    const [message, setMessage] = useState("");
    const active = useRef(false);
    useEffect(() => {
        active.current = true;
        return () => { active.current = false; };
    }, []);

    async function download(format: "svg" | "png") {
        if (busy) return;
        setBusy(true);
        setMessage("");
        const options = { scope: "scene", background: "theme", scale: 1 } as const;
        try {
            if (format === "png" && !viewer.getExportSize(options).withinPngBudget) {
                setMessage(t("v2.pngSize"));
                return;
            }
            const blob = format === "svg" ? await viewer.exportSvg(options) : await viewer.exportPng(options);
            if (!active.current) return;
            const link = document.createElement("a");
            const safeAsset = Array.from(asset.replace(/[^\p{L}\p{N}._-]+/gu, "_")).slice(0, 42).join("");
            const timestamp = new Date().toISOString().replace(/:/g, "-");
            link.download = `lineage-${safeAsset}-${mode}-${truncated ? "truncated" : "loaded"}-${timestamp}.${format}`;
            link.href = URL.createObjectURL(blob);
            try { link.click(); } finally { setTimeout(() => URL.revokeObjectURL(link.href), 1000); }
        } catch {
            if (active.current) setMessage(t("v2.exportError"));
        } finally {
            if (active.current) setBusy(false);
        }
    }
    return <>
        <DropdownMenu>
            <DropdownMenu.Trigger render={<Button size="sm" className="lineage-view-tool" disabled={busy} />}>
                <Icon name="download" size={14} />{t("v2.export")}
            </DropdownMenu.Trigger>
            <DropdownMenu.Content align="end" container={viewer.parentElement}>
                {(["svg", "png"] as const).map(format =>
                    <DropdownMenu.Item key={format} onClick={() => void download(format)}>
                        {t("v2.save", { format: format.toUpperCase() })}
                    </DropdownMenu.Item>)}
            </DropdownMenu.Content>
        </DropdownMenu>
        {message && <span role="status">{message}</span>}
    </>;
}
