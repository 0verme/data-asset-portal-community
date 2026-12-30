import {
  BookOpen, BracketsCurly, ChartBar, ChartLineUp, Code, Database, Flask, HardDrives,
  PaperPlaneTilt, Rows, SquaresFour, Stack, Table, TreeStructure, type Icon as PhosphorIcon,
} from "@phosphor-icons/react";
import { memo } from "react";
import { useTranslation } from "react-i18next";
import type { ModuleId } from "../../routing/types.ts";
import { Button } from "../../ui/index.ts";
import { Icon } from "../ui.tsx";

// Keep the decorative paths static even as the interactive orb tracks keystrokes.
export const PortalWaves = memo(function PortalWaves() {
  return (
    <svg className="sp-waves" viewBox="0 0 1200 320" preserveAspectRatio="none" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id="portal-wave-color">
          <stop stopColor="var(--accent)" />
          <stop offset=".22" stopColor="var(--accent)" stopOpacity=".5" />
          <stop offset=".48" stopColor="var(--accent)" stopOpacity=".06" />
          <stop offset=".73" stopColor="var(--accent)" stopOpacity=".48" />
          <stop offset="1" stopColor="#40aafa" />
        </linearGradient>
      </defs>
      <g fill="none" stroke="url(#portal-wave-color)" strokeWidth=".8">
        {Array.from({ length: 24 }, (_, index) => {
          const t = index / 23;
          return <path key={index} opacity={.23 - t * .15}
            d={`M-30 ${106 + t * 106} C175 ${65 + t * 138} 251 ${376 - t * 98} 560 ${222 - t * 45} S936 ${9 + t * 163} 1230 ${147 - t * 92}`} />;
        })}
      </g>
    </svg>
  );
});

const shortcuts = [
  ["lineage", "link"],
  ["dwm", "db"],
  ["governanceTodos", "checklist"],
  ["report", "file"],
  ["indicator", "columns"],
  ["apiAsset", "api"],
] as const;

export function PortalShortcuts({ modules, onOpen, onDevelop }: {
  onDevelop: (() => void) | undefined;
  modules: readonly string[];
  onOpen: (module: ModuleId) => void;
}) {
  const { t } = useTranslation();
  const visible = shortcuts.filter(([module]) => modules.includes(module));
  if (!visible.length && !onDevelop) return null;
  return (
    <nav className="sp-shortcuts" aria-label={t("portalSearch.shortcutsTitle")}>
      {onDevelop && (
        <Button type="button" variant="tertiary" className="sp-shortcut" data-module="development" onClick={onDevelop}>
          <span className="sp-symbol" aria-hidden="true"><Flask size={21} /></span>
          <span className="sp-shortcut-copy">
            <strong>{t("workspace.development", { ns: "navigation" })}</strong>
            <span>{t("portalSearch.shortcutHints.development")}</span>
          </span>
          <span className="sp-shortcut-arrow" aria-hidden="true"><Icon name="arrow" size={17} /></span>
        </Button>
      )}
      {visible.map(([module, icon]) => (
        <Button key={module} type="button" variant="tertiary" className="sp-shortcut"
          data-module={module} onClick={() => onOpen(module)}>
          <span className="sp-symbol" aria-hidden="true"><Icon name={icon} size={21} /></span>
          <span className="sp-shortcut-copy">
            <strong>{t(`menus.${module}`, { ns: "navigation" })}</strong>
            <span>{t(`portalSearch.shortcutHints.${module}`)}</span>
          </span>
          <span className="sp-shortcut-arrow" aria-hidden="true"><Icon name="arrow" size={17} /></span>
        </Button>
      ))}
    </nav>
  );
}

// The endpoint sends labels, including legacy aliases, without stable metric IDs.
// Select decoration by the original value, independently of language and order.
const statSymbols = new Map<string, readonly [PhosphorIcon, string]>([
  ["源系统", [HardDrives, "blue"]], ["源表", [Table, "green"]],
  ["字段", [BracketsCurly, "orange"]], ["源字段", [BracketsCurly, "orange"]],
  ["指标", [ChartBar, "accent"]], ["下游系统", [TreeStructure, "blue"]],
  ["下游推送", [PaperPlaneTilt, "rose"]], ["下游推送文件", [PaperPlaneTilt, "rose"]],
  ["主题域", [Stack, "accent"]], ["主题表", [Database, "blue"]],
  ["报表", [ChartLineUp, "green"]], ["API", [Code, "blue"]],
  ["词根", [BookOpen, "orange"]], ["码值表", [Rows, "accent"]], ["手工码表管理", [Rows, "accent"]],
]);

export function PortalStatIcon({ label }: { label: string }) {
  const [Symbol, tone] = statSymbols.get(label) ?? [SquaresFour, "accent"];
  return <span className="sp-symbol" data-tone={tone}><Symbol size={19} aria-hidden="true" /></span>;
}
