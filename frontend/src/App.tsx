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

import { VITE_API_MODE } from "./config/apiMode.ts";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { DEFAULT_FAVICON_URL, resolveBrandingAssetUrl } from "./api/branding.ts";
import type { LineageFocusRequest } from "./components/lineage/lineageAssetNavigation.ts";
import { clearInFlightGetRequests } from "./api/http.ts";
import type { LineageBootstrap, LineageNode } from "./api/lineage.ts";
import { getMenus, MENUS_CHANGED_EVENT } from "./api/menus.ts";
import type { MenuItem } from "./data/menus.ts";
import { isDbAuthMode } from "./auth.ts";
import { AuthContext, LoginModal } from "./components/AuthControls.tsx";
import { cycleModalTab } from "./ui/modalFocus.ts";
import { AppHeader, type NavigationMenuStatus } from "./components/app/AppHeader.tsx";
import { SessionLibraryProvider } from "./components/app/SessionLibrary.tsx";
import { AppShell } from "./components/app/AppShell.tsx";
import { ModuleContent } from "./components/app/ModuleContent.tsx";
import { ModuleSidebar } from "./components/app/ModuleSidebar.tsx";
import type { AppModuleContext, PortalView } from "./components/app/appTypes.ts";
import { ModuleErrorBoundary } from "./components/common/index.ts";
import { Icon } from "./components/ui.tsx";
import { LanguageSwitcher } from "./i18n/LanguageSwitcher.tsx";
import { resolveMenuDisplayName } from "./routing/menuLabels.ts";
import { Button, ConfirmDialogHost } from "./ui/index.ts";
import { DEFAULT_SYSTEM_ROUTE } from "./config/defaults.ts";
import { WORKSPACE_LAYOUT } from "./config/workspaceLayout.ts";
import { APP_RELEASE_METADATA } from "./config/releaseMetadata.ts";
import { useAiAvailability } from "./hooks/useAiAvailability.ts";
import { useAssetModule } from "./hooks/useAssetModule.ts";
import { useApiAssetModule } from "./hooks/useApiAssetModule.ts";
import { useAuthSession, type UseAuthSessionResult } from "./hooks/useAuthSession.ts";
import { useIndicatorModule } from "./hooks/useIndicatorModule.ts";
import { useManualCodeTableModule } from "./hooks/useManualCodeTableModule.ts";
import { usePublicCatalogConfig } from "./hooks/usePublicCatalogConfig.ts";
import { usePublicBrandingConfig } from "./hooks/usePublicBrandingConfig.ts";
import { useAppearance } from "./appearance/AppearanceProvider.tsx";
import { usePushModule } from "./hooks/usePushModule.ts";
import { useReportModule } from "./hooks/useReportModule.ts";
import { useRootModule } from "./hooks/useRootModule.ts";
import { useStatusOptions } from "./hooks/useStatusOptions.ts";
import { useUpstreamModule } from "./hooks/useUpstreamModule.ts";
import { loadCapabilities } from "./capabilities/capabilities.ts";
import {
  getNavigationAuthKey,
  getNavigationMenusForAuth,
  getVisibleNavigationMenus,
  loadNavigationMenus,
} from "./routing/navigationMenus.ts";
import { useLocationSynchronization } from "./hooks/useLocationSynchronization.ts";
import {
  useNavigationController,
  type NavigationActions,
} from "./hooks/useNavigationController.ts";
import { scrollMainToTop } from "./utils/ui.ts";
import type { MappingRoute, ModuleId, SystemRoute } from "./routing/types.ts";
import type { DictOption } from "./utils/optionUtils.ts";

const MODULE_CODES = new Set<string>([
  "portal",
  "dwm",
  "upstream",
  "mapping",
  "lineage",
  "root",
  "indicator",
  "report",
  "apiAsset",
  "push",
  "codeTable",
  "governanceTodos",
  "system",
]);

function isModuleId(value: string): value is ModuleId {
  return MODULE_CODES.has(value);
}

type NavigationTarget = Parameters<NavigationActions["goToModuleWithQuery"]>[0];

export default function App(): React.ReactElement {
  const { i18n } = useTranslation("common");
  const authSession = useAuthSession();
  const { config: branding, showFooterExternalLinks } = usePublicBrandingConfig(i18n.resolvedLanguage || i18n.language);
  const { setDefaultAccent } = useAppearance();
  const publicCatalog = usePublicCatalogConfig();
  const authKey = getNavigationAuthKey(authSession.auth);
  const readOwner = JSON.stringify([authKey, publicCatalog.config.profile]);

  // Drop the previous owner's in-flight GETs during commit, before any
  // descendant (including list views with layout effects) starts reading.
  // A parent layout effect runs too late and can split a single initial load.
  React.useInsertionEffect(() => clearInFlightGetRequests, [readOwner]);

  useEffect(() => {
    setDefaultAccent(branding.site.default_accent);
  }, [branding.site.default_accent, setDefaultAccent]);

  // Even publicly reachable URLs can return additional fields to a signed-in user.
  // Discard the old route's in-memory data when the identity or permissions change.
  return (
    <AppSession
      key={authKey}
      authSession={authSession}
      branding={branding}
      showFooterExternalLinks={showFooterExternalLinks}
      publicCatalog={publicCatalog}
    />
  );
}

interface AppSessionProps {
  authSession: UseAuthSessionResult;
  branding: AppModuleContext["branding"];
  showFooterExternalLinks: boolean;
  publicCatalog: ReturnType<typeof usePublicCatalogConfig>;
}

function AppSession({ authSession, branding, showFooterExternalLinks, publicCatalog }: AppSessionProps): React.ReactElement {
  const { t: tCommon } = useTranslation("common");
  const { t: tNavigation } = useTranslation("navigation");
  const displayMenuName = (item: MenuItem): string => resolveMenuDisplayName(
    item,
    (key, defaultValue) => tNavigation(key, { defaultValue }),
  );
  const hamburgerRef = React.useRef<HTMLButtonElement | null>(null);
  const sidebarRef = React.useRef<HTMLElement | null>(null);
  const searchToggleRef = React.useRef<HTMLButtonElement | null>(null);
  const searchInputRef = React.useRef<HTMLInputElement | null>(null);

  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [mobileSearchOpen, setMobileSearchOpen] = useState(false);
  const [portalResetRequest, setPortalResetRequest] = useState(0);
  const [portalView, setPortalView] = useState<PortalView>("home");
  const [dismissedAnnouncementVersion, setDismissedAnnouncementVersion] = useState<string | null>(null);
  const [lineageBootstrap, setLineageBootstrap] = useState<LineageBootstrap | null>(null);
  const [lineageNodes, setLineageNodes] = useState<LineageNode[]>([]);
  const [lineageSelectedNodeId, setLineageSelectedNodeId] = useState<string | null>(null);
  const [lineageSelectionSequence, setLineageSelectionSequence] = useState(0);
  const handleLineageSelectionChange = React.useCallback((nodeId: string | null): void => {
    setLineageSelectedNodeId(nodeId);
    setLineageSelectionSequence((current) => current + 1);
  }, []);
  const [lineageFocusRequest, setLineageFocusRequest] = useState<LineageFocusRequest | null>(null);
  const lineageFocusSequenceRef = useRef(0);
  const focusLineageNode = React.useCallback((nodeId: string, target: LineageFocusRequest["target"] = "canvas"): void => {
    handleLineageSelectionChange(nodeId);
    lineageFocusSequenceRef.current += 1;
    setLineageFocusRequest({ nodeId, target, sequence: lineageFocusSequenceRef.current });
  }, [handleLineageSelectionChange]);
  const handleLineageFocusRequestHandled = React.useCallback((sequence: number): void => {
    setLineageFocusRequest((current) => current?.sequence === sequence ? null : current);
  }, []);
  const [systemActionIntent, setSystemActionIntent] = useState("");
  const [navMenuSnapshot, setNavMenuSnapshot] = useState<{ authKey: string; menus: MenuItem[] }>({
    authKey: "",
    menus: [],
  });
  const [navMenuStatus, setNavMenuStatus] = useState<NavigationMenuStatus>("loading");
  const navMenuRequestRef = useRef(0);

  const handlePopState = React.useCallback((): void => {
    setSidebarOpen(false);
    setSystemActionIntent("");
  }, []);
  const navigation = useNavigationController({ onPopState: handlePopState });
  const {
    module,
    query,
    setQuery,
    route,
    setRoute,
    pushRoute,
    setPushRoute,
    indicatorRoute,
    setIndicatorRoute,
    reportRoute,
    setReportRoute,
    apiAssetRoute,
    setApiAssetRoute,
    rootRoute,
    setRootRoute,
    upRoute,
    setUpRoute,
    mappingRoute,
    setMappingRoute,
    lineageRoute,
    setLineageRoute,
    systemRoute,
    setSystemRoute,
    assetLayoutFromUrl,
    assetDomainFromUrl,
    assetLayerFromUrl,
    assetDetailTabFromUrl,
    pushViewFromUrl,
    pushFilterFromUrl,
    upFilterFromUrl,
    upstreamViewFromUrl,
    indicatorFilter,
    setIndicatorFilter,
    indicatorView,
    setIndicatorView,
    reportFilter,
    setReportFilter,
    reportView,
    setReportView,
    apiAssetFilter,
    setApiAssetFilter,
    apiAssetView,
    setApiAssetView,
  } = navigation;

  useEffect(() => {
    if (module === "lineage") return;
    setLineageBootstrap(null);
    setLineageNodes([]);
    setLineageSelectedNodeId(null);
    setLineageFocusRequest(null);
  }, [module]);

  const { theme, setThemeMode } = useAppearance();
  const toggleTheme = () => setThemeMode(theme === "dark" ? "light" : "dark");
  const themeToggleLabel = theme === "dark" ? tCommon("theme.switchToLight") : tCommon("theme.switchToDark");
  const { statusOptions: rawStatusOptions } = useStatusOptions();
  const statusOptions = useMemo<DictOption[]>(
    () => rawStatusOptions.map((item) => ({ code: item.value, ...item })),
    [rawStatusOptions],
  );
  const {
    auth,
    authReady,
    can,
    canEdit,
    canManageRoles,
    canManageSystem,
    canViewMenus,
    canViewAllOperationLogs,
    canViewOperationLog,
    canViewParams,
    canViewRoles,
    canViewUsers,
    loginOpen,
    setLoginOpen,
    authBusy,
    authError,
    setAuthError,
    requireLogin,
    runProtectedMutation,
    handleLoginSubmit,
    handleLogout,
    revalidateSession,
  } = authSession;
  // Wait for both identity and public policy before issuing business-data requests.
  const { config: publicCatalogConfig, ready: publicCatalogConfigReady } = publicCatalog;

  useEffect(() => {
    document.title = branding.site.title || tCommon("app.documentTitle");
    const favicon = branding.site.favicon_url || DEFAULT_FAVICON_URL;
    const faviconUrl = new URL(resolveBrandingAssetUrl(favicon), document.baseURI);
    faviconUrl.searchParams.set("v", branding.version);
    const existingIcons = Array.from(document.querySelectorAll<HTMLLinkElement>('link[rel~="icon"]'));
    const icon = existingIcons[0] || document.createElement("link");
    icon.rel = "icon";
    icon.href = faviconUrl.origin === window.location.origin
      ? `${faviconUrl.pathname}${faviconUrl.search}`
      : faviconUrl.href;
    icon.type = favicon.toLowerCase().endsWith(".svg")
      ? "image/svg+xml"
      : favicon.toLowerCase().endsWith(".png") ? "image/png" : "image/x-icon";
    icon.removeAttribute("sizes");
    if (!icon.isConnected) document.head.appendChild(icon);
    existingIcons.slice(1).forEach((item) => item.remove());
  }, [branding.site.favicon_url, branding.site.title, branding.version, tCommon]);

  const showAnnouncement = Boolean(branding.site.announcement)
    && dismissedAnnouncementVersion !== branding.version;
  const businessAccessReady = (!isDbAuthMode() || authReady) && publicCatalogConfigReady;
  const catalogAccessDisabled = publicCatalogConfig.profile === "disabled" && !auth.user;
  const catalogDataAccessReady = businessAccessReady && !catalogAccessDisabled;
  const navigationAuthKey = getNavigationAuthKey(auth);
  const portalOwner = JSON.stringify([navigationAuthKey, publicCatalogConfig.profile, VITE_API_MODE]);
  // Returning from an asset link must verify availability before the portal
  // restores an answer from history, even for the same account.
  const availabilityKey = catalogDataAccessReady ? JSON.stringify([portalOwner, module === "portal"]) : null;
  const aiAvailability = useAiAvailability(availabilityKey, revalidateSession);
  const developmentVisible = aiAvailability.status?.indicatorDevelopmentVisible === true;
  const navMenus = getNavigationMenusForAuth(navMenuSnapshot, navigationAuthKey);
  const currentNavMenuStatus = navMenuSnapshot.authKey === navigationAuthKey ? navMenuStatus : "loading";
  const canManageUsers = can("system:user:write");
  const canManageMenus = can("system:menu:write");
  const canManageParams = can("system:param:write");

  const loadMenus = React.useCallback(async (authKey: string): Promise<void> => {
    const requestId = navMenuRequestRef.current + 1;
    navMenuRequestRef.current = requestId;
    setNavMenuSnapshot({ authKey, menus: [] });
    setNavMenuStatus("loading");
    try {
      const menus = await loadNavigationMenus(getMenus);
      if (requestId !== navMenuRequestRef.current) return;
      setNavMenuSnapshot({ authKey, menus });
      setNavMenuStatus("ready");
    } catch (error) {
      if (requestId !== navMenuRequestRef.current) return;
      console.error("Failed to load navigation menus.", error);
      setNavMenuSnapshot({ authKey, menus: [] });
      setNavMenuStatus("error");
    }
  }, []);

  const refreshCapabilities = React.useCallback(async (): Promise<void> => {
    try {
      // The capability contract load is observed for diagnostics only. Its
      // HTTP load state must never control module navigation or deep links.
      await loadCapabilities();
    } catch (error) {
      console.error("Failed to load the repository-module capability contract.", error);
    }
  }, []);

  useEffect(() => {
    if (!catalogDataAccessReady) {
      navMenuRequestRef.current += 1;
      setNavMenuSnapshot({ authKey: navigationAuthKey, menus: [] });
      setNavMenuStatus(authReady ? "ready" : "loading");
      return undefined;
    }
    const refreshMenus = (): void => {
      void loadMenus(navigationAuthKey);
    };
    refreshMenus();
    window.addEventListener(MENUS_CHANGED_EVENT, refreshMenus);
    return () => {
      navMenuRequestRef.current += 1;
      window.removeEventListener(MENUS_CHANGED_EVENT, refreshMenus);
    };
  }, [authReady, catalogDataAccessReady, loadMenus, navigationAuthKey]);

  useEffect(() => {
    refreshCapabilities();
    return undefined;
  }, [refreshCapabilities]);

  useEffect(() => {
    if (!sidebarOpen) return undefined;
    const previousOverflow = document.body.style.overflow;
    const handleDrawerKey = (event: KeyboardEvent): void => {
      if (event.defaultPrevented) return;
      if (event.key === "Tab" && sidebarRef.current) cycleModalTab(event, sidebarRef.current);
      if (event.key !== "Escape") return;
      setSidebarOpen(false);
    };
    const opener = hamburgerRef.current;
    document.body.style.overflow = "hidden";
    const frame = requestAnimationFrame(() => sidebarRef.current?.focus());
    window.addEventListener("keydown", handleDrawerKey);
    return () => {
      cancelAnimationFrame(frame);
      if (!document.activeElement?.closest('[aria-modal="true"]:not(#mobile-sidebar)')) opener?.focus();
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", handleDrawerKey);
    };
  }, [sidebarOpen]);

  useEffect(() => {
    if (!mobileSearchOpen) return undefined;
    requestAnimationFrame(() => searchInputRef.current?.focus());
    const closeOnEscape = (event: KeyboardEvent): void => {
      if (event.key !== "Escape") return;
      setMobileSearchOpen(false);
      requestAnimationFrame(() => searchToggleRef.current?.focus());
    };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [mobileSearchOpen]);

  const isHome = module === "portal";

  useEffect(() => {
    const desktopSidebarViewport = window.matchMedia(isHome ? "(min-width: 769px)" : "(min-width: 960px)");
    const desktopSearchViewport = window.matchMedia("(min-width: 769px)");
    const workbenchViewport = window.matchMedia("(min-width: 1200px)");
    const closeWorkspaceDrawer = () => setSidebarOpen(false);
    workbenchViewport.addEventListener("change", closeWorkspaceDrawer);
    const closeSidebarOnDesktop = (event: MediaQueryListEvent): void => {
      if (event.matches) setSidebarOpen(false);
    };
    const closeSearchOnDesktop = (event: MediaQueryListEvent): void => {
      if (event.matches) setMobileSearchOpen(false);
    };
    desktopSidebarViewport.addEventListener("change", closeSidebarOnDesktop);
    desktopSearchViewport.addEventListener("change", closeSearchOnDesktop);
    return () => {
      workbenchViewport.removeEventListener("change", closeWorkspaceDrawer);
      desktopSidebarViewport.removeEventListener("change", closeSidebarOnDesktop);
      desktopSearchViewport.removeEventListener("change", closeSearchOnDesktop);
    };
  }, [isHome]);

  const canReadGovernanceTodos = Boolean(auth.user) && can("governance_todo:read");
  const visibleNavMenus = useMemo(
    () => getVisibleNavigationMenus(navMenus, { canManageSystem, canViewOperationLog, canReadGovernanceTodos }),
    [canManageSystem, canViewOperationLog, canReadGovernanceTodos, navMenus],
  );

  const visibleModuleKeys = useMemo(
    () => visibleNavMenus.map((item) => item.code),
    [visibleNavMenus],
  );

  const writeRoutes: Partial<Record<ModuleId, { page: string; pages: string[]; permission: string }>> = {
    dwm: { page: route.page, pages: ["new", "edit"], permission: "asset:write" },
    push: { page: pushRoute.page, pages: ["sysNew", "sysEdit", "jobNew", "jobEdit"], permission: "push:write" },
    root: { page: rootRoute.page, pages: ["new", "edit", "import"], permission: "root:write" },
    upstream: { page: upRoute.page, pages: ["new", "edit"], permission: "upstream:write" },
    indicator: { page: indicatorRoute.page, pages: ["new", "edit"], permission: "indicator:write" },
    report: { page: reportRoute.page, pages: ["new", "edit"], permission: "report:write" },
    apiAsset: { page: apiAssetRoute.page, pages: ["new", "edit"], permission: "api_asset:write" },
  };
  const writeRoute = writeRoutes[module];
  const editorAccessDenied = Boolean(writeRoute?.pages.includes(writeRoute.page) && !can(writeRoute.permission));
  const listRoute = module === "dwm" && route.page === "home" ? route
    : module === "indicator" && indicatorRoute.page === "list" ? indicatorRoute
    : module === "report" && reportRoute.page === "list" ? reportRoute
    : module === "apiAsset" && apiAssetRoute.page === "list" ? apiAssetRoute : null;
  const incomplete = listRoute?.readiness === "incomplete";
  const activeCatalogModule = catalogDataAccessReady && !editorAccessDenied && (!incomplete || auth.user) ? module : null;

  const mappingOwner = activeCatalogModule === "mapping" ? portalOwner : null;
  const [selectedSource, setSelectedSource] = useState<{ owner: string; id: string; label: string } | null>(null);
  const [mappingSummary, setMappingSummary] = useState<{
    owner: string; result: AppModuleContext["mappingReadiness"];
  } | null>(null);
  useEffect(() => {
    if (!mappingOwner) {
      setMappingSummary(null);
      setSelectedSource(null);
    }
  }, [mappingOwner]);
  const reportMappingReadiness = React.useCallback<AppModuleContext["reportMappingReadiness"]>((result) => {
    if (!mappingOwner) return;
    setMappingSummary(current => {
      // A filtered page doesn't invalidate the global figure for this visit.
      if (!result && current?.owner === mappingOwner) return current;
      return { owner: mappingOwner, result };
    });
  }, [mappingOwner]);

  const asset = useAssetModule({
    active: activeCatalogModule === "dwm",
    viewerKey: navigationAuthKey,
    query,
    setQuery,
    route,
    setRoute,
    locationRevision: navigation.locationRevision,
    initialLayout: assetLayoutFromUrl,
    initialDomain: assetDomainFromUrl,
    initialSelectedLayer: assetLayerFromUrl,
    initialDetailTab: assetDetailTabFromUrl,
    requireLogin,
    runProtectedMutation,
  });

  const root = useRootModule({
    active: activeCatalogModule === "root",
    query,
    setQuery,
    rootRoute,
    setRootRoute,
    runProtectedMutation,
  });

  const indicator = useIndicatorModule({
    owner: portalOwner,
    active: activeCatalogModule === "indicator",
    query,
    indicatorRoute,
    setIndicatorRoute,
    indicatorFilter,
    canEdit: can("indicator:write"),
    requireLogin,
    setAuthError,
    setLoginOpen,
  });

  const report = useReportModule({
    owner: portalOwner,
    active: activeCatalogModule === "report",
    query,
    reportRoute,
    setReportRoute,
    reportFilter,
    canEdit: can("report:write"),
    requireLogin,
    setAuthError,
    setLoginOpen,
  });
  const apiAsset = useApiAssetModule({
    active: activeCatalogModule === "apiAsset", query, route: apiAssetRoute, setRoute: setApiAssetRoute,
    filter: apiAssetFilter, canEdit: can("api_asset:write"), requireLogin, setAuthError, setLoginOpen,
  });

  const push = usePushModule({
    active: activeCatalogModule === "push",
    query,
    setQuery,
    pushRoute,
    setPushRoute,
    initialView: pushViewFromUrl,
    initialFilter: pushFilterFromUrl,
    canEdit: can("push:write"),
    requireLogin,
    runProtectedMutation,
  });

  const upstream = useUpstreamModule({
    active: activeCatalogModule === "upstream",
    query,
    setQuery,
    upRoute,
    setUpRoute,
    initialView: upstreamViewFromUrl,
    initialFilter: upFilterFromUrl,
    canEdit: can("upstream:write"),
    requireLogin,
    runProtectedMutation,
    setAuthError,
    setLoginOpen,
  });

  const manualCodeTable = useManualCodeTableModule({
    owner: portalOwner,
    active: activeCatalogModule === "codeTable",
    governance: Boolean(auth.user) && can("code_table:read") && can("asset:read"),
    query,
    requireLogin,
  });

  const { changeAssetQuery, resetAssetNavigation } = asset;
  const { rootBack } = root;
  const { indicatorBack } = indicator;
  const { reportBack } = report;
  const { pushGoList, resetPushNavigation } = push;
  const { upBack, resetUpstreamNavigation } = upstream;
  const { resetRootNavigation } = root;

  useLocationSynchronization({ navigation, asset, push, upstream });

  const systemLandingRoute = useMemo<SystemRoute>(() => {
    if (canViewUsers) return { page: "users" };
    if (canViewRoles) return { page: "roles" };
    if (canViewMenus) return { page: "menus" };
    if (canViewParams) return { page: "param-dicts" };
    if (canViewOperationLog) return { page: "operation-logs" };
    return DEFAULT_SYSTEM_ROUTE;
  }, [canViewMenus, canViewOperationLog, canViewParams, canViewRoles, canViewUsers]);

  const currentSystemRoute = systemRoute.page === "landing" ? systemLandingRoute : systemRoute;

  const {
    switchModule: switchNavigationModule,
    goToMapping: navigateToMapping,
    backToUpstreamList: navigateBackToUpstreamList,
    goToModuleWithQuery: navigateToModuleWithQuery,
  } = navigation.actions;

  const switchModule = (nextModule: ModuleId): void => {
    setSidebarOpen(false);
    setMobileSearchOpen(false);
    resetAssetNavigation();
    resetPushNavigation();
    resetRootNavigation();
    resetUpstreamNavigation();
    if (nextModule === "portal") {
      setPortalResetRequest((current) => current + 1);
    }
    switchNavigationModule(nextModule, { systemRoute: systemLandingRoute });
    setSystemActionIntent("");
    scrollMainToTop();
  };

  const goToMapping = (nextMappingRoute?: Partial<MappingRoute>): void => {
    navigateToMapping(nextMappingRoute);
    setSidebarOpen(false);
    scrollMainToTop();
  };

  const backToUpstreamList = (): void => {
    navigateBackToUpstreamList();
    setSidebarOpen(false);
    scrollMainToTop();
  };

  const goToModuleWithQuery = (target: NavigationTarget, nextQuery?: string): void => {
    const nextModule = typeof target === "string" ? target : target.module;
    if (!nextModule) return;
    if (nextModule === "dwm" && module === "portal") resetAssetNavigation();
    navigateToModuleWithQuery(target, nextQuery, { systemRoute: systemLandingRoute });
    setSidebarOpen(false);
    setSystemActionIntent("");
    scrollMainToTop();
  };

  const switchModuleFromMenu = (code: string): void => {
    if (isModuleId(code)) switchModule(code);
  };

  const isPush = module === "push";
  const isIndicator = module === "indicator";
  const isReport = module === "report";
  const isRoot = module === "root";
  const isSystem = module === "system";
  const isUpstream = module === "upstream";
  const isMapping = module === "mapping";
  const isCodeTable = module === "codeTable";
  const hasSidebar = module !== "notFound";
  const showFilterLabel = (activeCatalogModule === "dwm" && route.page === "home")
    || (activeCatalogModule === "indicator" && indicatorRoute.page === "list")
    || (activeCatalogModule === "report" && reportRoute.page === "list");
  const isPortal = isHome || !hasSidebar;

  const searchPlaceholder = module === "governanceTodos" ? tCommon("search.placeholder.governanceTodos") : isPush
    ? tCommon("search.placeholder.push")
    : isCodeTable
      ? tCommon("search.placeholder.codeTable")
      : isReport
        ? tCommon("search.placeholder.report")
        : isIndicator
          ? tCommon("search.placeholder.indicator")
          : isRoot
            ? tCommon("search.placeholder.root")
            : isSystem
              ? currentSystemRoute.page === "menus"
                ? tCommon("search.placeholder.systemMenus")
                : currentSystemRoute.page === "param-dicts"
                  ? tCommon("search.placeholder.systemParams")
                    : currentSystemRoute.page === "ai"
                      ? tCommon("search.placeholder.systemAi")
                      : currentSystemRoute.page === "branding"
                        ? tCommon("search.placeholder.systemBranding")
                        : currentSystemRoute.page === "search-recommendations"
                          ? tCommon("search.placeholder.systemSearchRecommendations")
                  : currentSystemRoute.page === "roles"
                    ? tCommon("search.placeholder.systemRoles")
                    : currentSystemRoute.page === "operation-logs"
                      ? tCommon("search.placeholder.systemLogs")
                      : tCommon("search.placeholder.systemUsers")
              : isUpstream
                ? tCommon("search.placeholder.upstream")
                : isMapping
                  ? tCommon("search.placeholder.mapping")
                  : tCommon("search.placeholder.default");

  const sidebarResetKey = `${module}:${root.rootCategory || ""}:${systemRoute.page}:${manualCodeTable.styleFilter}`;
  const mainResetKey = [
    module,
    route.page,
    pushRoute.page,
    indicatorRoute.page,
    reportRoute.page,
    reportRoute.code || "",
    apiAssetRoute.page,
    apiAssetRoute.code || "",
    rootRoute.page,
    rootRoute.abbr || "",
    upRoute.page,
    upRoute.id || "",
    systemRoute.page,
  ].join(":");

  const authContextValue = useMemo(() => ({
    auth,
    can,
    canEdit,
    requireLogin,
    logout: handleLogout,
    revalidateSession,
  }), [auth, can, canEdit, requireLogin, handleLogout, revalidateSession]);

  const setIncomplete = (enabled: boolean) => {
    if (!listRoute) return;
    if (module === "dwm") asset.setIncomplete(enabled);
    else navigation.setListReadiness(enabled);
    setSidebarOpen(false);
    scrollMainToTop();
  };

  const moduleContext: AppModuleContext = {
    readinessFilter: listRoute ? { incomplete, setIncomplete } : null,
    branding,
    apiAsset,
    apiAssetFilter,
    apiAssetRoute,
    apiAssetView,
    asset,
    auth,
    backToUpstreamList,
    businessAccessReady,
    askHistoryOwner: portalOwner,
    selectedMappingSource: selectedSource?.owner === mappingOwner ? selectedSource : null,
    selectMappingSource: (id, label) => setSelectedSource(mappingOwner && id ? { owner: mappingOwner, id, label } : null),
    mappingReadiness: mappingSummary?.owner === mappingOwner ? mappingSummary?.result : undefined,
    reportMappingReadiness,
    catalogAccessDisabled,
    catalogDataAccessReady,
    catalogExportEnabled: publicCatalogConfig.exportEnabled,
    can,
    canEdit,
    canManageMenus,
    canManageParams,
    canManageRoles,
    canManageUsers,
    canViewMenus,
    canViewAllOperationLogs,
    canViewOperationLog,
    canViewParams,
    canViewRoles,
    canViewUsers,
    editorAccessDenied,
    showIncompleteAssets: (target) => {
      switchModule(target);
      if (target === "dwm") asset.setIncomplete(true);
      else navigation.setListReadiness(true);
    },
    goToMapping,
    goToModuleWithQuery,
    indicator,
    indicatorFilter,
    indicatorRoute,
    indicatorView,
    lineageBootstrap,
    lineageNodes,
    lineageSelectedNodeId,
    lineageSelectionSequence,
    handleLineageSelectionChange,
    lineageFocusRequest,
    handleLineageFocusRequestHandled,
    lineageRoute,
    manualCodeTable,
    mappingRoute,
    portalResetRequest,
    onPortalViewChange: setPortalView,
    aiAvailability,
    openAiManagement: () => {
      if (canViewParams) switchNavigationModule("system", { systemRoute: { page: "ai" } });
    },
    push,
    pushRoute,
    query,
    report,
    reportFilter,
    reportRoute,
    reportView,
    requireLogin,
    root,
    rootRoute,
    route,
    setApiAssetFilter,
    setApiAssetRoute,
    setApiAssetView,
    setAuthError,
    setIndicatorFilter,
    setIndicatorRoute,
    setIndicatorView,
    setLineageBootstrap,
    setLineageNodes,
    setLineageSelectedNodeId,
    focusLineageNode,
    setLineageFocusRequest,
    setLineageRoute,
    setMappingRoute,
    setPushRoute,
    setQuery,
    setReportFilter,
    setReportRoute,
    setReportView,
    setRootRoute,
    setSystemActionIntent,
    setSystemRoute,
    setUpRoute,
    statusOptions,
    systemActionIntent,
    systemRoute: currentSystemRoute,
    upRoute,
    upstream,
    visibleModuleKeys,
  };
  const moduleContent = <ModuleContent module={module} context={moduleContext} />;
  const moduleSidebar = module === "portal" || module === "notFound" || editorAccessDenied ? null : <ModuleSidebar key={module === "mapping" ? mappingOwner : null} module={module} context={moduleContext} />;

  const footer = (
    <footer className="app-footer-shell" role="contentinfo">
      <div className="app-footer">
        <span className="app-footer-copy">
          {isHome ? branding.site.display_name : branding.site.title}{" "}
          {showFooterExternalLinks ? (
            <a
              className="app-footer-version"
              href={APP_RELEASE_METADATA.releaseUrl}
              target="_blank"
              rel="noopener noreferrer"
            >
              {APP_RELEASE_METADATA.version}
            </a>
          ) : <span>{APP_RELEASE_METADATA.version}</span>}
        </span>
        {showFooterExternalLinks && (
          <a
            className="app-footer-link"
            href={APP_RELEASE_METADATA.repositoryUrl}
            target="_blank"
            rel="noopener noreferrer"
          >
            GitHub ↗
          </a>
        )}
      </div>
    </footer>
  );

  const handleGlobalSearchQueryChange = (nextQuery: string): void => {
    if (module === "dwm") return changeAssetQuery(nextQuery);
    setQuery(nextQuery);
    if (module === "governanceTodos") return;
    if (isIndicator && indicatorRoute.page !== "list") indicatorBack();
    if (isReport && reportRoute.page !== "list") reportBack();
    if (isPush && pushRoute.page !== "systems") pushGoList();
    if (isRoot && rootRoute.page !== "library") rootBack();
    if (isUpstream && upRoute.page !== "list") upBack();
  };

  return (
    <AuthContext.Provider value={authContextValue}>
      <SessionLibraryProvider auth={auth} ready={catalogDataAccessReady} module={module}
        modules={visibleModuleKeys} navigate={goToModuleWithQuery} onPasswordChanged={authSession.passwordChanged} onLogout={handleLogout}>
      <AppShell isHome={isHome}>
        <AppHeader
          portalView={portalView}
          developmentVisible={developmentVisible}
          module={module}
          workspace={!hasSidebar ? undefined : isSystem && currentSystemRoute.page === "ai" && canViewParams ? "ai"
            : module === "dwm" && route.page === "detail" ? "detail" : module}
          isHome={isHome}
          isPortal={isPortal}
          hasSidebar={hasSidebar}
          showFilterLabel={showFilterLabel}
          branding={branding}
          visibleNavMenus={visibleNavMenus}
          navMenuStatus={currentNavMenuStatus}
          catalogDataAccessReady={catalogDataAccessReady}
          onRetryLoadMenus={() => void loadMenus(navigationAuthKey)}
          onSelectModule={switchModuleFromMenu}
          onGoHome={() => switchModule("portal")}
          sidebarOpen={sidebarOpen}
          onToggleSidebar={() => {
            setMobileSearchOpen(false);
            setSidebarOpen((prev) => !prev);
          }}
          hamburgerRef={hamburgerRef}
          mobileSearchOpen={mobileSearchOpen}
          onToggleMobileSearch={() => {
            setSidebarOpen(false);
            setMobileSearchOpen((prev) => !prev);
          }}
          searchToggleRef={searchToggleRef}
          searchInputRef={searchInputRef}
          query={query}
          searchPlaceholder={searchPlaceholder}
          onQueryChange={handleGlobalSearchQueryChange}
          onClearQuery={() => module === "dwm" ? changeAssetQuery("") : setQuery("")}
          theme={theme}
          themeToggleLabel={themeToggleLabel}
          onToggleTheme={toggleTheme}
          auth={auth}
          authReady={authReady}
          onLogin={() => {
            setAuthError("");
            setLoginOpen(true);
          }}
          onLogout={handleLogout}
        />

        {showAnnouncement ? (
          <aside className="app-announcement" role="status">
            <span className="app-announcement-text">{branding.site.announcement}</span>
            <button
              className="app-announcement-close"
              type="button"
              aria-label={tCommon("branding.closeAnnouncement")}
              onClick={() => setDismissedAnnouncementVersion(branding.version)}
            >
              <Icon name="close" size={15} />
            </button>
          </aside>
        ) : null}

        <div className="body" data-workspace-layout={isPortal ? undefined : WORKSPACE_LAYOUT[module]}>
          {hasSidebar ? (
            <>
              <div
                className={`sidebar-overlay${sidebarOpen ? " open" : ""}`}
                onClick={() => setSidebarOpen(false)}
                role="presentation"
              />
              <aside
                key={isHome ? "portal" : "module"}
                ref={sidebarRef}
                role={sidebarOpen ? "dialog" : undefined}
                aria-modal={sidebarOpen || undefined}
                id="mobile-sidebar"
                className={`sidebar ${isHome ? "sidebar--portal" : "sidebar--workspace"}${sidebarOpen ? " open" : ""}`}
                aria-label={tCommon(isHome ? "navigation.module" : "navigation.moduleAndFilters")}
                tabIndex={-1}
                onClick={(event) => {
                  if (sidebarOpen && event.target instanceof Element && event.target.closest("[data-sidebar-dismiss]")) {
                    setSidebarOpen(false);
                  }
                }}
              >
                <div className="sidebar-panel">
                  {!isPortal ? <div className="sidebar-language-switcher"><LanguageSwitcher /></div> : null}
                  <nav className="mobile-module-nav" aria-label={tCommon("navigation.module")}>
                    <div className="side-title">{tCommon("navigation.module")}</div>
                    {currentNavMenuStatus === "loading" ? (
                      <Button className="mobile-module-link" type="button" variant="tertiary" size="sm" disabled>{tCommon("navigation.loadingMenus")}</Button>
                    ) : currentNavMenuStatus === "error" ? (
                      <Button className="mobile-module-link" type="button" variant="tertiary" size="sm" onClick={() => void loadMenus(navigationAuthKey)}>
                        {tCommon("navigation.menuLoadFailed")}
                      </Button>
                    ) : catalogDataAccessReady && visibleNavMenus.length === 0 ? (
                      <span className="navigation-status" role="status">{tCommon("navigation.noMenus")}</span>
                    ) : null}
                    {developmentVisible && (
                      <Button className="mobile-module-link" type="button" variant="tertiary" size="sm"
                        aria-current={module === "portal" && portalView === "development" ? "page" : undefined}
                        onClick={() => {
                          setSidebarOpen(false);
                          if (module !== "portal") switchModule("portal");
                          window.requestAnimationFrame(() => { window.location.hash = "indicator-development"; });
                        }}>
                        <Icon name="layers" size={16} />{tNavigation("workspace.development")}
                      </Button>
                    )}
                    {visibleNavMenus.map((item) => (
                      <Button
                        key={item.code}
                        className={`mobile-module-link${module === item.code ? " active" : ""}`}
                        type="button"
                        variant="tertiary"
                        size="sm"
                        onClick={() => switchModuleFromMenu(item.code)}
                      >
                        <Icon name={item.icon} size={16} />{displayMenuName(item)}
                      </Button>
                    ))}
                  </nav>
                  {moduleSidebar ? (
                    <ModuleErrorBoundary
                      resetKey={sidebarResetKey}
                      title={tCommon("navigation.sidebarErrorTitle")}
                      desc={tCommon("navigation.sidebarErrorDescription")}
                      onRetry={() => window.location.reload()}
                    >
                      {moduleSidebar}
                    </ModuleErrorBoundary>
                  ) : null}
                </div>
              </aside>
            </>
          ) : null}

          <main className={isHome ? "main portal-home-main" : "main"}>
            <div className="main-inner">
              <ModuleErrorBoundary
                resetKey={mainResetKey}
                title={tCommon("navigation.moduleErrorTitle")}
                desc={tCommon("navigation.moduleErrorDescription")}
                onRetry={() => window.location.reload()}
              >
                {moduleContent}
              </ModuleErrorBoundary>
            </div>
            {isHome ? footer : null}
          </main>
        </div>

        {!isHome ? footer : null}

        <LoginModal
          open={loginOpen}
          busy={authBusy}
          error={authError}
          branding={{
            logoUrl: branding.site.logo_url,
            displayName: branding.site.display_name,
            hint: branding.login.hint,
          }}
          onClose={() => {
            if (authBusy) return;
            setLoginOpen(false);
            setAuthError("");
          }}
          onSubmit={handleLoginSubmit}
        />

        <ConfirmDialogHost />
      </AppShell>
      </SessionLibraryProvider>
    </AuthContext.Provider>
  );
}
