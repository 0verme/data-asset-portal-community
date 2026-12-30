// Copyright 2025 Jearhe
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { AppearanceSettings } from "../../appearance/AppearanceSettings.tsx";
import { WorkspaceRail, useWorkspaceDesktop, type WorkspacePage } from "./WorkspaceRail.tsx";
import type { PortalView } from "./appTypes.ts";
import type { MenuItem } from "../../data/menus.ts";
import type { UseAuthSessionResult } from "../../hooks/useAuthSession.ts";
import { LanguageSwitcher } from "../../i18n/LanguageSwitcher.tsx";
import { resolveMenuDisplayName } from "../../routing/menuLabels.ts";
import {
  getNavigationPrimaryLimit,
  splitNavigationMenus,
  type NavigationMenuFitMetrics,
} from "../../routing/navigationMenuGrouping.ts";
import type { ModuleId } from "../../routing/types.ts";
import { Button, DropdownMenu, IconButton, Input } from "../../ui/index.ts";
import { AuthBar } from "../AuthControls.tsx";
import { BrandLogo } from "../BrandLogo.tsx";
import { Icon } from "../ui.tsx";
import type { AppModuleContext } from "./appTypes.ts";

export type NavigationMenuStatus = "loading" | "ready" | "error";

type NavigationFitSnapshot = NavigationMenuFitMetrics & { menuKey: string };

export interface AppHeaderProps {
  workspace?: WorkspacePage | undefined;
  portalView: PortalView;
  developmentVisible: boolean;
  module: ModuleId;
  isHome: boolean;
  isPortal: boolean;
  hasSidebar: boolean;
  showFilterLabel: boolean;
  branding: AppModuleContext["branding"];
  visibleNavMenus: readonly MenuItem[];
  navMenuStatus: NavigationMenuStatus;
  catalogDataAccessReady: boolean;
  onRetryLoadMenus: () => void;
  onSelectModule: (code: string) => void;
  onGoHome: () => void;
  sidebarOpen: boolean;
  onToggleSidebar: () => void;
  hamburgerRef: React.RefObject<HTMLButtonElement | null>;
  mobileSearchOpen: boolean;
  onToggleMobileSearch: () => void;
  searchToggleRef: React.RefObject<HTMLButtonElement | null>;
  searchInputRef: React.RefObject<HTMLInputElement | null>;
  query: string;
  searchPlaceholder: string;
  onQueryChange: (nextQuery: string) => void;
  onClearQuery: () => void;
  theme: string;
  themeToggleLabel: string;
  onToggleTheme: () => void;
  auth: UseAuthSessionResult["auth"];
  authReady?: boolean;
  onLogin: () => void;
  onLogout: () => void | Promise<void>;
}

export function AppHeader({
  workspace,
  portalView,
  developmentVisible,
  module,
  isHome,
  isPortal,
  hasSidebar,
  showFilterLabel: showModuleFilters,
  branding,
  visibleNavMenus,
  navMenuStatus,
  catalogDataAccessReady,
  onRetryLoadMenus,
  onSelectModule,
  onGoHome,
  sidebarOpen,
  onToggleSidebar,
  hamburgerRef,
  mobileSearchOpen,
  onToggleMobileSearch,
  searchToggleRef,
  searchInputRef,
  query,
  searchPlaceholder,
  onQueryChange,
  onClearQuery,
  theme,
  themeToggleLabel,
  onToggleTheme,
  auth,
  authReady = true,
  onLogin,
  onLogout,
}: AppHeaderProps): React.ReactElement {
  const { t: tCommon } = useTranslation("common");
  const { t: tNavigation } = useTranslation("navigation");
  const displayMenuName = (item: MenuItem): string =>
    resolveMenuDisplayName(
      item,
      (key, defaultValue) => tNavigation(key, { defaultValue }),
    );

  const desktop = useWorkspaceDesktop();
  const activePage = desktop ? workspace : undefined;
  const showFilterLabel = showModuleFilters || activePage === "detail" || activePage === "lineage";
  const [folded, setFolded] = useState(false);
  const headerRef = useRef<HTMLElement | null>(null);
  const brandMeasureRef = useRef<HTMLSpanElement | null>(null);
  const navSlotRef = useRef<HTMLDivElement | null>(null);
  const navMeasureRef = useRef<HTMLElement | null>(null);
  const navActionsRef = useRef<HTMLDivElement | null>(null);
  const [moreNavOpen, setMoreNavOpen] = useState(false);
  const [navigationFitSnapshot, setNavigationFitSnapshot] = useState<NavigationFitSnapshot | null>(null);

  const brandText = <>{branding.site.display_name}<small>{tCommon("app.brandTagline")}</small></>;
  const navigationMenuKey = JSON.stringify(
    visibleNavMenus.map((item) => [item.code, displayMenuName(item), item.icon]),
  );

  useLayoutEffect(() => {
    const header = headerRef.current;
    const actions = navActionsRef.current;
    const slot = navSlotRef.current;
    const measure = navMeasureRef.current;
    const brandMeasure = brandMeasureRef.current;
    if (!header || !actions || !slot || !measure || !brandMeasure) return;

    const brandGroup = header.querySelector<HTMLElement>(".topbar-brand")!;
    const brandName = brandGroup.querySelector<HTMLElement>(".brand-name")!;
    const buttons = [...measure.querySelectorAll<HTMLElement>("[data-nav-measure-item]")];
    const more = measure.querySelector<HTMLElement>("[data-nav-measure-more]")!;
    const cssPixels = (value: string): number => Number.parseFloat(value) || 0;
    const measureNavigation = (): void => {
      if (activePage) {
        header.toggleAttribute("data-hide-tagline", brandMeasure.getBoundingClientRect().width > brandName.clientWidth);
        return;
      }
      if (getComputedStyle(header).display !== "grid") return;
      const style = getComputedStyle(measure);
      const chromeWidth = cssPixels(style.paddingLeft) + cssPixels(style.paddingRight)
        + cssPixels(style.borderLeftWidth) + cssPixels(style.borderRightWidth);
      const moreTriggerWidth = more.getBoundingClientRect().width;

      // The intrinsic copy always includes the tagline, even when the visible name is clipped.
      const brandStart = brandName.getBoundingClientRect().left - brandGroup.getBoundingClientRect().left;
      const brandWidth = Math.ceil(brandStart + brandMeasure.getBoundingClientRect().width);
      header.style.setProperty("--header-brand-width", `${brandWidth}px`);
      header.style.setProperty("--header-tools-width", `${actions.getBoundingClientRect().width}px`);
      header.style.setProperty("--header-nav-min", `${Math.ceil(chromeWidth + moreTriggerWidth)}px`);
      header.toggleAttribute("data-hide-tagline", brandWidth > brandGroup.getBoundingClientRect().width);

      const availableWidth = slot.getBoundingClientRect().width;
      if (availableWidth <= 0 || style.display === "none") return;
      const next: NavigationFitSnapshot = {
        menuKey: navigationMenuKey,
        availableWidth,
        menuWidths: buttons.map((button) => button.getBoundingClientRect().width),
        moreTriggerWidth,
        chromeWidth,
        gap: cssPixels(style.columnGap),
      };

      setNavigationFitSnapshot((current) => {
        const sameWidths = current?.menuWidths.length === next.menuWidths.length
          && current.menuWidths.every((width, index) => {
            const nextWidth = next.menuWidths[index];
            return nextWidth !== undefined && Math.abs(width - nextWidth) < 0.5;
          });
        if (
          current?.menuKey === next.menuKey
          && Math.abs(current.availableWidth - next.availableWidth) < 0.5
          && sameWidths
          && Math.abs(current.moreTriggerWidth - next.moreTriggerWidth) < 0.5
          && Math.abs(current.chromeWidth - next.chromeWidth) < 0.5
          && Math.abs(current.gap - next.gap) < 0.5
        ) {
          return current;
        }
        return next;
      });
    };

    measureNavigation();
    let frame = 0;
    const scheduleMeasurement = (): void => {
      if (frame) return;
      frame = window.requestAnimationFrame(() => {
        frame = 0;
        measureNavigation();
      });
    };
    const observer = new ResizeObserver(scheduleMeasurement);
    // Observe inputs, never the tracks resized by measureNavigation.
    for (const input of [header, actions, brandMeasure, measure, more, ...buttons]) observer.observe(input);
    window.addEventListener("resize", measureNavigation);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", measureNavigation);
      window.cancelAnimationFrame(frame);
    };
  }, [activePage, folded, isHome, hasSidebar, module, navigationMenuKey, branding.site.display_name, auth.user, auth.name, authReady]);

  useEffect(() => {
    setMoreNavOpen(false);
    const hiddenNavigation = window.matchMedia(isPortal ? "(max-width: 768px)" : "(max-width: 959px)");
    const closeWhenHidden = (): void => {
      if (hiddenNavigation.matches) setMoreNavOpen(false);
    };
    hiddenNavigation.addEventListener("change", closeWhenHidden);
    return () => hiddenNavigation.removeEventListener("change", closeWhenHidden);
  }, [isHome, isPortal]);

  const navigationFitMetrics = navigationFitSnapshot?.menuKey === navigationMenuKey
    ? navigationFitSnapshot
    : null;
  const maxPrimaryMenus = navigationFitMetrics
    ? getNavigationPrimaryLimit(visibleNavMenus, navigationFitMetrics)
    : visibleNavMenus.length;
  const { primary: primaryNavMenus, more: moreNavMenus } = useMemo(
    () => splitNavigationMenus(visibleNavMenus, { maxPrimary: activePage ? 0 : maxPrimaryMenus }),
    [activePage, maxPrimaryMenus, visibleNavMenus],
  );
  const moreNavActive = moreNavMenus.some((item) => item.code === module);

  return (
    <header ref={headerRef} data-workbench={activePage} className={`topbar${isPortal ? " portal-topbar" : ""}${isHome ? " portal-home-topbar" : ""}`}>
      <div className="topbar-brand">
        {hasSidebar ? (
          <IconButton
            ref={hamburgerRef}
            className="hamburger"
            type="button"
            variant="tertiary"
            size="sm"
            onClick={onToggleSidebar}
            aria-controls="mobile-sidebar"
            aria-expanded={sidebarOpen}
            aria-label={showFilterLabel
              ? tCommon(sidebarOpen ? "navigation.closeWithFilters" : "navigation.openWithFilters")
              : tCommon(sidebarOpen ? "navigation.close" : "navigation.open")}
            icon={showFilterLabel ? (
              <span aria-hidden="true" className="hamburger-filter-label">
                <Icon name="menu" size={15} />
                {tCommon("navigation.filters")}
              </span>
            ) : <Icon name="menu" size={18} />}
          />
        ) : null}

        <button type="button" className="brand" title={branding.site.display_name} aria-label={branding.site.display_name} onClick={onGoHome}>
          <span className="brand-mark">
            <BrandLogo src={branding.site.logo_url} alt={branding.site.display_name} />
          </span>
          <span className="brand-name">{brandText}</span>
        </button>
        <span className="topbar-measure-clip" aria-hidden="true" inert>
          <span className="brand-natural" ref={brandMeasureRef}>{brandText}</span>
        </span>
      </div>

      {activePage && (
        <WorkspaceRail page={activePage} module={module} menus={visibleNavMenus} label={displayMenuName}
          onSelect={onSelectModule} onHome={onGoHome} collapsed={folded} onCollapse={() => setFolded(value => !value)}
          catalogReady={catalogDataAccessReady} portalView={portalView} developmentVisible={developmentVisible} />
      )}
      <div className="topbar-nav-slot" ref={navSlotRef}>
        <nav className="mainnav" aria-label={tCommon("navigation.main")}>
          {navMenuStatus === "loading" ? (
            <Button type="button" variant="tertiary" size="sm" disabled className="navigation-message">{tCommon("navigation.loadingMenus")}</Button>
          ) : navMenuStatus === "error" ? (
            <Button
              type="button"
              variant="tertiary"
              size="sm"
              className="navigation-message"
              onClick={onRetryLoadMenus}
            >
              {tCommon("navigation.menuLoadFailed")}
            </Button>
          ) : catalogDataAccessReady && visibleNavMenus.length === 0 ? (
            <span className="navigation-status" role="status">{tCommon("navigation.noMenus")}</span>
          ) : null}
          {primaryNavMenus.map((item) => (
            <Button
              key={item.code}
              type="button"
              variant="tertiary"
              size="sm"
              className={module === item.code ? "active" : ""}
              onClick={() => onSelectModule(item.code)}
            >
              <Icon name={item.icon} size={15} />{displayMenuName(item)}
            </Button>
          ))}
          {moreNavMenus.length ? (
            <div className="more-nav">
              <DropdownMenu open={moreNavOpen} onOpenChange={(open) => setMoreNavOpen(open)}>
                <DropdownMenu.Trigger
                  render={(
                    <Button
                      variant="tertiary"
                      size="sm"
                      className={`more-nav-trigger${moreNavActive ? " active" : ""}${moreNavOpen ? " open" : ""}`}
                      type="button"
                      aria-expanded={moreNavOpen}
                      aria-label={activePage ? tNavigation("workspace.all") : tCommon("navigation.more")}
                      aria-controls="more-nav-menu"
                    />
                  )}
                >
                  {activePage ? tNavigation("workspace.all") : tCommon("navigation.more")}
                  <Icon name="chevron" size={13} />
                </DropdownMenu.Trigger>
                <DropdownMenu.Content
                  id="more-nav-menu"
                  className={isHome ? "more-nav-menu portal-more-nav-menu" : "more-nav-menu"}
                  align="end"
                  side="bottom"
                  positionMethod="fixed"
                >
                  {moreNavMenus.map((item) => (
                    <DropdownMenu.Item
                      key={item.code}
                      className="more-nav-menu-item"
                      icon={<Icon name={item.icon} size={15} />}
                      selected={module === item.code}
                      aria-current={module === item.code ? "page" : undefined}
                      onClick={() => {
                        setMoreNavOpen(false);
                        onSelectModule(item.code);
                      }}
                    >
                      {displayMenuName(item)}
                    </DropdownMenu.Item>
                  ))}
                </DropdownMenu.Content>
              </DropdownMenu>
            </div>
          ) : null}
        </nav>

        <div className="topbar-measure-clip">
          <nav ref={navMeasureRef} className="mainnav mainnav-measure" aria-hidden="true" inert>
            {visibleNavMenus.map((item) => (
              <Button
                key={item.code}
                type="button"
                variant="tertiary"
                size="sm"
                className={module === item.code ? "active" : ""}
                data-nav-measure-item={item.code}
              >
                <Icon name={item.icon} size={15} />{displayMenuName(item)}
              </Button>
            ))}
            <div className="more-nav">
              <Button
                type="button"
                variant="tertiary"
                size="sm"
                className="more-nav-trigger active"
                data-nav-measure-more=""
              >
                {tCommon("navigation.more")}<Icon name="chevron" size={13} />
              </Button>
            </div>
          </nav>
        </div>
      </div>

      <div className="topbar-actions" ref={navActionsRef}>
        {!isPortal ? (
          <button
            ref={searchToggleRef}
            className="mobile-search-toggle"
            type="button"
            onClick={onToggleMobileSearch}
            aria-controls="global-search"
            aria-expanded={mobileSearchOpen}
            aria-label={mobileSearchOpen ? tCommon("search.closeMobile") : tCommon("search.openMobile")}
          >
            <Icon name={mobileSearchOpen ? "close" : "search"} size={17} />
          </button>
        ) : null}
        {!isPortal ? (
          <div id="global-search" className={`search${query ? " has-val" : ""}${mobileSearchOpen ? " mobile-open" : ""}`}>
            <span className="ico-search"><Icon name="search" size={16} /></span>
            <Input
              ref={searchInputRef}
              aria-label={tCommon("search.global")}
              className="search-input"
              placeholder={searchPlaceholder}
              value={query}
              onChange={(event) => onQueryChange(event.target.value)}
            />
            <Button
              type="button"
              variant="tertiary"
              size="sm"
              className="clear"
              aria-label={tCommon("search.clear")}
              onClick={onClearQuery}
            >
              <Icon name="close" size={13} />
            </Button>
          </div>
        ) : null}

        <LanguageSwitcher />
        <span className="theme-toggle-wrapper" title={themeToggleLabel}>
          <IconButton
            type="button"
            variant="secondary"
            size="sm"
            className="theme-toggle"
            onClick={onToggleTheme}
            aria-label={themeToggleLabel}
            icon={<Icon name={theme === "dark" ? "sun" : "moon"} size={16} />}
          />
        </span>

        <AppearanceSettings />

        <AuthBar
          auth={auth}
          authReady={authReady}
          onLogin={onLogin}
          onLogout={onLogout}
        />
      </div>
    </header>
  );
}
