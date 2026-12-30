import { type ReactNode, useEffect, useState, useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";
import { Bell, CaretRight, Flask, FunnelSimple, House, MagnifyingGlass, Question, SidebarSimple, Star } from "@phosphor-icons/react";
import type { MenuItem } from "../../data/menus.ts";
import type { ModuleId } from "../../routing/types.ts";
import { useLibraryActions } from "./SessionLibrary.tsx";
import { Button, Dialog, IconButton, Tooltip } from "../../ui/index.ts";
import { Icon } from "../ui.tsx";
import type { PortalView } from "./appTypes.ts";

export type WorkspacePage = ModuleId | "ai" | "detail";

// Share one breakpoint with the header. Keep the module tree mounted on resize.
const desktopQuery = "(min-width: 1200px)";
function subscribe(onChange: () => void) {
  const media = window.matchMedia(desktopQuery);
  media.addEventListener("change", onChange);
  return () => media.removeEventListener("change", onChange);
}
export function useWorkspaceDesktop() {
  return useSyncExternalStore(subscribe, () => window.matchMedia(desktopQuery).matches);
}

interface WorkspaceRailProps {
  page: WorkspacePage;
  portalView: PortalView;
  module: ModuleId;
  menus: readonly MenuItem[];
  label: (menu: MenuItem) => string;
  onSelect: (code: string) => void;
  onHome: () => void;
  collapsed: boolean;
  onCollapse: () => void;
  catalogReady: boolean;
  developmentVisible: boolean;
}

export function WorkspaceRail({ page, portalView, module, menus, label, onSelect, onHome, collapsed, onCollapse, catalogReady, developmentVisible }: WorkspaceRailProps) {
  const activeView = page === "portal" ? portalView : undefined;
  const { t } = useTranslation("navigation");
  const { t: common } = useTranslation("common");
  const modules = menus.filter(item => item.code !== "system");
  const main = modules.filter(item => item.navPlacement !== "more");
  const more = modules.filter(item => item.navPlacement === "more");
  const system = menus.find(item => item.code === "system");
  const current = menus.find(item => item.code === module);
  const [hiddenFilters, setHiddenFilters] = useState<ModuleId | null>(null);
  const hasFilters = module !== "system" && page !== "portal" && page !== "lineage" && page !== "detail";
  const filtersOpen = hiddenFilters !== module;
  const sectionName = page === "ai" ? common("systemManagement.ai") : page === "detail" ? t("workspace.detail")
    : page === "portal" ? (portalView === "development" ? t("workspace.development")
      : portalView === "search" ? t("workspace.search") : t("workspace.home"))
    : current ? label(current) : module === "notFound" || module === "portal" ? t("workspace.title") : t(`menus.${module}`);
  const focusQuery = () => {
    const searchInput = document.getElementById("portal-search-query");
    searchInput?.focus({ preventScroll: true });
    searchInput?.scrollIntoView({ block: "nearest" });
  };
  const openSearch = () => {
    if (page !== "portal" || activeView === "development") onHome();
    window.requestAnimationFrame(focusQuery);
  };

  useEffect(() => {
    if (page !== "portal" || !catalogReady) return;
    function focusOnShortcut(event: KeyboardEvent) {
      if (event.defaultPrevented || event.isComposing || event.altKey || event.shiftKey
        || !(event.metaKey || event.ctrlKey)) return;
      // Some platforms report a control character instead of "k" for Ctrl+K.
      // Keep printable keys layout-aware, and respect open menus and dialogs.
      const controlK = event.code === "KeyK" && (event.key === "Unidentified" || event.key.charCodeAt(0) < 32);
      if (event.key.toLowerCase() !== "k" && !controlK) return;
      if ((event.target instanceof Element && event.target.closest("input, textarea, [contenteditable=true]"))
        || document.querySelector('[aria-modal="true"], [role="menu"]:not([data-closed]), dialog[open]')) return;
      if (!document.getElementById("portal-search-query")) return;
      event.preventDefault();
      focusQuery();
    }
    window.addEventListener("keydown", focusOnShortcut);
    return () => window.removeEventListener("keydown", focusOnShortcut);
  }, [catalogReady, page]);

  function railButton(key: string, text: string, icon: ReactNode, active: boolean, action: () => void, className = "") {
    const button = (
      <Button type="button" key={key} variant="tertiary" aria-label={text} className={className}
        aria-current={active ? "page" : undefined} onClick={action}>
        {icon}<span>{text}</span>
      </Button>
    );
    return collapsed ? <Tooltip key={key} trigger={button} content={text} side="right" /> : button;
  }

  function moduleButton(item: MenuItem) {
    return railButton(item.code, label(item), <Icon name={item.icon} size={17} />,
      item.code === module, () => onSelect(item.code));
  }

  function section(items: MenuItem[], title: string) {
    return items.length ? (
      <div className="workspace-cluster">
        <div className="workspace-group-name">{title}</div>
        {items.map(moduleButton)}
      </div>
    ) : null;
  }

  function openDevelopment() {
    if (activeView === "development") {
      focusQuery();
      return;
    }
    if (page !== "portal") onHome();
    window.requestAnimationFrame(() => {
      window.location.hash = "indicator-development";
    });
  }

  return (
    <>
      <nav id="workspace-rail" className="workspace-rail" aria-label={t("workspace.catalog")} data-folded={collapsed}>
        <div className="workspace-cluster">
          <div className="workspace-group-name">{t("workspace.title")}</div>
          {railButton("home", t("workspace.home"), <House size={17} />, activeView === "home", onHome)}
          {catalogReady && railButton("search", t("workspace.search"), <MagnifyingGlass size={17} />,
            activeView === "search", openSearch)}
          {developmentVisible && railButton("development", t("workspace.development"), <Flask size={17} />,
            activeView === "development", openDevelopment, "workspace-development")}
        </div>
        {section(main, t("workspace.data"))}
        {section(more, t("workspace.modules"))}
        {system && <div className="workspace-cluster workspace-admin">{moduleButton(system)}</div>}
      </nav>
      <div className="workspace-crumb">
        <IconButton type="button" size="sm" variant="tertiary" icon={<SidebarSimple size={19} />}
          onClick={onCollapse} aria-expanded={!collapsed} aria-controls="workspace-rail"
          aria-label={t(collapsed ? "workspace.expand" : "workspace.collapse")} />
        <button type="button" className="workspace-reset" onClick={onHome}>{t("workspace.title")}</button>
        <CaretRight size={12} />
        {current && (page === "ai" || page === "detail") && (
          <><button type="button" onClick={() => onSelect(current.code)}>{label(current)}</button><CaretRight size={12} /></>
        )}
        <strong>{sectionName}</strong>
        {hasFilters && (
          <button type="button" className="workspace-filter-switch"
            aria-expanded={filtersOpen} aria-controls="mobile-sidebar"
            aria-label={t(filtersOpen ? "workspace.hideFilters" : "workspace.showFilters")}
            onClick={() => setHiddenFilters(filtersOpen ? module : null)}>
            <FunnelSimple size={14} />{common("navigation.filters")}
          </button>
        )}
      </div>
      {page === "portal" && catalogReady && (
        <PortalTools search={openSearch} menus={menus} label={label} onSelect={onSelect} />
      )}
    </>
  );
}

function PortalTools({ search, menus, label, onSelect }: Pick<WorkspaceRailProps, "menus" | "label" | "onSelect"> & {
  search: () => void;
}) {
  const { t } = useTranslation("navigation");
  const { t: common } = useTranslation("common");
  const { favorites, notifications, unread } = useLibraryActions();
  const [help, setHelp] = useState(false);
  const go = (action: () => void) => {
    setHelp(false);
    window.requestAnimationFrame(action);
  };
  return (
    <div className="workspace-tools">
      <button type="button" className="workspace-shortcut" onClick={search} aria-keyshortcuts="Meta+k Control+k">
        <MagnifyingGlass size={15} />{t("workspace.find")}<kbd>{t("workspace.keys")}</kbd>
      </button>
      {favorites && <Tooltip content={t("library.saved")} trigger={
        <IconButton type="button" icon={<Star size={18} />} size="sm" variant="tertiary"
          aria-label={t("library.saved")} aria-haspopup="dialog" onClick={favorites} />
      } />}
      {notifications && <Tooltip content={t("accountPanels.inbox.title")} trigger={
        <IconButton type="button" icon={<span className="library-bell"><Bell size={18} />
            {unread > 0 && <small>{unread > 99 ? "99+" : unread}</small>}</span>} size="sm" variant="tertiary"
          aria-label={t("accountPanels.inbox.title")} aria-haspopup="dialog"
          aria-description={unread > 0 ? t("library.unread", { count: unread }) : undefined} onClick={notifications} />
      } />}
      <Tooltip content={t("workspace.help")} trigger={
        <IconButton type="button" icon={<Question size={18} />} size="sm" variant="tertiary"
          aria-label={t("workspace.help")} aria-haspopup="dialog" onClick={() => setHelp(true)} />
      } />
      {help && <Dialog title={t("workspace.help")} size="sm" open onOpenChange={setHelp}>
        <div className="workspace-guide">
          <Button type="button" variant="tertiary" onClick={() => go(search)}>
            <MagnifyingGlass size={17} />{t("workspace.find")}<kbd>{t("workspace.keys")}</kbd>
          </Button>
          {menus.map(menu => {
            const code = menu.code;
            if (code !== "dwm" && code !== "lineage" && code !== "indicator") return null;
            return <Button key={code} type="button" variant="tertiary" onClick={() => go(() => onSelect(code))}>
              <Icon name={menu.icon} size={17} />
              <span>{label(menu)}<small>{common(`portalSearch.shortcutHints.${code}`)}</small></span>
            </Button>;
          })}
          <p>{t("workspace.keyboardHelp")}</p>
          {favorites && <p>{t("library.emptySaved")}</p>}
        </div>
      </Dialog>}
    </div>
  );
}
