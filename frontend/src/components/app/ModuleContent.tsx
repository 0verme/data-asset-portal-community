import React from "react";
import { useTranslation } from "react-i18next";

import { todoAssetTarget } from "../../routing/todoAssetTarget.ts";
import { positiveCatalogId } from "../../utils/catalogId.ts";
import type { SearchResultGroup, SearchResultItem } from "../../api/search.ts";
import type { NavigationActions } from "../../hooks/useNavigationController.ts";
import type { PortalTarget } from "../../routing/portalNavigation.ts";
import type { ModuleId } from "../../routing/types.ts";
import { BusinessEvidencePage } from "../BusinessEvidencePage.tsx";
import { SearchPortalPage } from "../SearchPortalPage.tsx";
import { clearCompletedAsk } from "../portal/aiAskHistory.ts";
import type { ViewMode } from "../common/ViewModeSwitcher.tsx";
import type { AppModuleContext } from "./appTypes.ts";

const GovernanceTodosView = React.lazy(() =>
  import("../views/GovernanceTodosView.tsx").then(({ GovernanceTodosView: component }) => ({ default: component })),
);
const AssetView = React.lazy(() =>
  import("../views/AssetView.tsx").then(({ AssetView: component }) => ({ default: component })),
);
const ApiAssetView = React.lazy(() =>
  import("../views/ApiAssetView.tsx").then(({ ApiAssetView: component }) => ({ default: component })),
);
const IndicatorView = React.lazy(() =>
  import("../views/IndicatorView.tsx").then(({ IndicatorView: component }) => ({ default: component })),
);
const PushView = React.lazy(() =>
  import("../views/PushView.tsx").then(({ PushView: component }) => ({ default: component })),
);
const ReportView = React.lazy(() =>
  import("../views/ReportView.tsx").then(({ ReportView: component }) => ({ default: component })),
);
const RootView = React.lazy(() =>
  import("../views/RootView.tsx").then(({ RootView: component }) => ({ default: component })),
);
const SystemView = React.lazy(() =>
  import("../views/SystemView.tsx").then(({ SystemView: component }) => ({ default: component })),
);
const UpstreamView = React.lazy(() =>
  import("../views/UpstreamView.tsx").then(({ UpstreamView: component }) => ({ default: component })),
);
const FieldMappingPage = React.lazy(() =>
  import("../FieldMappingPage.tsx").then(({ FieldMappingPage: component }) => ({ default: component })),
);
const LineagePage = React.lazy(() =>
  import("../LineagePage.tsx").then(({ LineagePage: component }) => ({ default: component })),
);
const ManualCodeTablePage = React.lazy(() =>
  import("../ManualCodeTablePage.tsx").then(({ ManualCodeTablePage: component }) => ({ default: component })),
);

interface ModuleRendererProps {
  context: AppModuleContext;
}

type ModuleRenderer = (props: ModuleRendererProps) => React.ReactElement;
type SearchNavigationTarget = SearchResultItem | SearchResultGroup;
type PortalNavigationTarget = Extract<
  Parameters<NavigationActions["goToModuleWithQuery"]>[0],
  object
>;

const MODULE_CODES: ReadonlySet<string> = new Set([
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

function toPortalRef(value: unknown): PortalTarget["ref"] {
  if (!value || typeof value !== "object" || Array.isArray(value)) return undefined;
  return value as NonNullable<PortalTarget["ref"]>;
}

function toNavigationTarget(target: SearchNavigationTarget, keywordMode?: "expanded"): PortalNavigationTarget {
  const navigationTarget: PortalNavigationTarget = {};
  if (isModuleId(target.module)) navigationTarget.module = target.module;
  if (keywordMode) navigationTarget.keywordMode = keywordMode;
  if ("ref" in target) {
    const ref = toPortalRef(target.ref);
    if (ref) navigationTarget.ref = ref;
  }
  if ("assetId" in target && target.assetId != null) {
    const assetId = positiveCatalogId(target.assetId);
    if (assetId != null) navigationTarget.assetId = assetId;
  }
  if (target.type === "asset" && "ref" in target && typeof target.ref === "string" && target.ref) {
    navigationTarget.assetName = target.ref;
    if (target.fieldId != null) navigationTarget.fieldId = target.fieldId;
  }
  if ("ref" in target && typeof target.ref === "string" && target.ref) {
    if (target.type === "report") navigationTarget.reportRoute = { page: "view", code: target.ref };
    if (target.type === "indicator") navigationTarget.indicatorRoute = { page: "view", id: target.ref };
    if (target.type === "api") navigationTarget.apiAssetRoute = { page: "view", code: target.ref };
  }
  return navigationTarget;
}

function canReadMappingReferences(context: AppModuleContext): boolean {
  return Boolean(context.auth.user) && ["field_mapping:read", "code_table:read", "asset:read"].every(p => context.can(p));
}

function canAccess(context: AppModuleContext, permission: string): boolean {
  return context.can(permission);
}

const MODULE_RENDERERS: Record<ModuleId, ModuleRenderer> = {
  notFound: ({ context }) => <NotFoundState onHome={() => context.goToModuleWithQuery("portal")} />,
  portal: ({ context }) => (
    <SearchPortalPage
      key={context.askHistoryOwner}
      askHistoryOwner={context.askHistoryOwner}
      onNavigate={(target, term, mode) => context.goToModuleWithQuery(toNavigationTarget(target, mode), term)}
      onOpenModule={(module) => context.goToModuleWithQuery(module)}
      availableModules={context.visibleModuleKeys}
      publicAccessReady={context.businessAccessReady}
      resetRequest={context.portalResetRequest}
      onViewChange={context.onPortalViewChange}
      aiAvailability={context.aiAvailability}
      openAiManagement={context.canViewParams ? context.openAiManagement : undefined}
      heroTitle={context.branding.hero.title}
      heroSubtitle={context.branding.hero.subtitle}
      searchPlaceholder={context.branding.hero.search_placeholder}
    />
  ),
  governanceTodos: ({ context }) => (
    <GovernanceTodosView
      query={context.query}
      setQuery={context.setQuery}
      canReadReports={context.can("governance_todo:read") && context.can("metadata:read") && context.can("asset:read")}
      canEdit={context.can("governance_todo:write")}
      canBatch={context.can("governance_todo:write") && context.can("governance_todo:batch:write")}
      canDelete={context.can("governance_todo:delete:write")}
      canExport={context.can("governance_todo:export:read")}
      onOpenAsset={(asset) => context.goToModuleWithQuery(todoAssetTarget(asset))}
    />
  ),
  codeTable: ({ context }) => (
    <ManualCodeTablePage
      module={context.manualCodeTable}
      canReadMappings={canReadMappingReferences(context)}
      canReadLineage={context.can("lineage:read")}
      canReadCandidates={Boolean(context.auth.user) && context.auth.role === "admin" && canAccess(context, "code_table:read")
        && canAccess(context, "asset:read") && canAccess(context, "lineage:read")}
      canReadCandidateHistory={canAccess(context, "operation_log:read") || canAccess(context, "operation_log:all:read")}
      canReadAssets={Boolean(context.auth.user) && canAccess(context, "asset:read") && canAccess(context, "code_table:read")}
      query={context.query}
      canEdit={canAccess(context, "code_table:write")}
      canExport={context.auth.user
        ? canAccess(context, "code_table:read")
        : context.catalogExportEnabled && !context.catalogAccessDisabled}
    />
  ),
  push: ({ context }) => (
    <PushView
      push={context.push}
      query={context.query}
      statusOptions={context.statusOptions}
      requireLogin={context.requireLogin}
      canEdit={canAccess(context, "push:write")}
      pushRoute={context.pushRoute}
    />
  ),
  indicator: ({ context }) => (
    <IndicatorView
      indicator={context.indicator}
      query={context.query}
      setQuery={context.setQuery}
      indicatorRoute={context.indicatorRoute}
      indicatorFilter={context.indicatorFilter}
      setIndicatorFilter={context.setIndicatorFilter}
      indicatorView={context.indicatorView as ViewMode}
      setIndicatorView={context.setIndicatorView}
    />
  ),
  report: ({ context }) => (
    <ReportView
      report={context.report}
      query={context.query}
      reportRoute={context.reportRoute}
      view={context.reportView as ViewMode}
      onChangeView={context.setReportView}
      canEdit={canAccess(context, "report:write")}
    />
  ),
  apiAsset: ({ context }) => (
    <ApiAssetView
      apiAsset={context.apiAsset}
      query={context.query}
      route={context.apiAssetRoute}
      view={context.apiAssetView as ViewMode}
      onChangeView={context.setApiAssetView}
      canEdit={canAccess(context, "api_asset:write")}
    />
  ),
  root: ({ context }) => (
    <RootView
      root={context.root}
      query={context.query}
      setQuery={context.setQuery}
      requireLogin={context.requireLogin}
      rootRoute={context.rootRoute}
      setRootRoute={context.setRootRoute}
      canEdit={canAccess(context, "root:write")}
    />
  ),
  system: ({ context }) => (
    <SystemView
      systemRoute={context.systemRoute}
      query={context.query}
      authenticated={Boolean(context.auth.user)}
      canManageMenus={context.canManageMenus}
      canManageParams={context.canManageParams}
      canManageRoles={context.canManageRoles}
      canManageUsers={context.canManageUsers}
      canViewUsers={context.canViewUsers}
      canViewRoles={context.canViewRoles}
      canViewMenus={context.canViewMenus}
      canViewParams={context.canViewParams}
      canViewAllOperationLogs={context.canViewAllOperationLogs}
      canViewOperationLog={context.canViewOperationLog}
      requireLogin={context.requireLogin}
      systemActionIntent={context.systemActionIntent}
      setSystemActionIntent={context.setSystemActionIntent}
    />
  ),
  upstream: ({ context }) => (
    <UpstreamView
      upstream={context.upstream}
      query={context.query}
      statusOptions={context.statusOptions}
      requireLogin={context.requireLogin}
      canEdit={canAccess(context, "upstream:write")}
      upRoute={context.upRoute}
      setUpRoute={context.setUpRoute}
      onViewTables={context.goToMapping}
    />
  ),
  mapping: ({ context }) => (
    <FieldMappingPage
      key={context.askHistoryOwner}
      reportReadiness={context.reportMappingReadiness}
      selectedSource={context.selectedMappingSource}
      keyword={context.query}
      canReadReferences={canReadMappingReferences(context)}
      canWriteReferences={context.can("field_mapping:write")}
      route={context.mappingRoute}
      setRoute={context.setMappingRoute}
      onBackToUpstream={context.backToUpstreamList}
      canExport={context.auth.user
        ? canAccess(context, "field_mapping:read")
        : context.catalogExportEnabled && !context.catalogAccessDisabled}
    />
  ),
  lineage: ({ context }) => (
    <LineagePage
      modules={context.visibleModuleKeys}
      route={context.lineageRoute}
      onRouteChange={context.setLineageRoute}
      onBootstrap={context.setLineageBootstrap}
      selectedNodeId={context.lineageSelectedNodeId}
      focusRequest={context.lineageFocusRequest}
      onFocusRequestHandled={context.handleLineageFocusRequestHandled}
      onNodesChange={context.setLineageNodes}
      onSelectedNodeChange={context.handleLineageSelectionChange}
      onLocateNode={context.focusLineageNode}
    />
  ),
  dwm: ({ context }) => (
    <AssetView
      asset={context.asset}
      query={context.query}
      route={context.route}
      canEdit={canAccess(context, "asset:write")}
    />
  ),
};

function NotFoundState({ onHome }: { onHome: () => void }): React.ReactElement {
  const { t } = useTranslation("common");
  return (
    <div className="state-card">
      <h1>{t("navigation.notFoundTitle")}</h1>
      <p>{t("navigation.notFoundDescription")}</p>
      <button className="btn primary" type="button" onClick={onHome}>{t("navigation.backHome")}</button>
    </div>
  );
}

function ModuleLoadingState(): React.ReactElement {
  const { t } = useTranslation("common");
  return (
    <div className="state-card" role="status" aria-live="polite">
      <div className="state-spinner" aria-hidden="true"></div>
      <h4>{t("access.moduleLoadingTitle")}</h4>
      <p>{t("access.moduleLoadingDescription")}</p>
    </div>
  );
}

function PublicAccessLoadingState(): React.ReactElement {
  const { t } = useTranslation("common");
  return (
    <div className="state-card" role="status" aria-live="polite">
      <div className="state-spinner" aria-hidden="true"></div>
      <h4>{t("access.publicLoadingTitle")}</h4>
      <p>{t("access.publicLoadingDescription")}</p>
    </div>
  );
}

function DisabledAnonymousCatalogState({ context }: { context: AppModuleContext }): React.ReactElement {
  const { t } = useTranslation("common");
  return (
    <div className="state-card">
      <h4>{t("access.catalogDisabledTitle")}</h4>
      <p>{t("access.catalogDisabledDescription")}</p>
      <button className="btn primary" type="button" onClick={() => context.requireLogin()}>
        {t("access.loginToContinue")}
      </button>
    </div>
  );
}

function GovernanceAccessState({ context }: ModuleRendererProps): React.ReactElement {
  const { t } = useTranslation("common");
  return (
    <div className="state-card" role="alert">
      <h4>{t(context.auth.user ? "access.governanceDenied" : "access.governanceLogin")}</h4>
      {!context.auth.user && (
        <button className="btn primary" type="button" onClick={() => context.requireLogin()}>
          {t("access.loginToContinue")}
        </button>
      )}
    </div>
  );
}

function EditorAccessState({ context }: { context: AppModuleContext }): React.ReactElement {
  const { t } = useTranslation("common");
  if (!context.auth.user) {
    return (
      <div className="state-card">
        <h4>{t("access.editorLoginRequired")}</h4>
        <button className="btn primary" type="button" onClick={() => context.requireLogin()}>
          {t("access.loginToContinue")}
        </button>
      </div>
    );
  }
  return (
    <div className="state-card state-card-error" role="alert">
      <h4>{t("access.editorDenied")}</h4>
      <p>{t("access.editorDeniedDescription")}</p>
    </div>
  );
}

function IncompleteFilter({ context }: ModuleRendererProps): React.ReactElement {
  const { t } = useTranslation("common");
  return (
    <div className="readiness-filter">
      <span>{context.auth.user ? t("readiness.active") : t("readiness.signIn")}</span>
      {!context.auth.user && (
        <button type="button" className="btn primary" onClick={() => context.requireLogin()}>
          {t("access.loginToContinue")}
        </button>
      )}
      <button type="button" className="btn" onClick={() => context.readinessFilter?.setIncomplete(false)}>
        {t("readiness.clear")}
      </button>
    </div>
  );
}

export interface ModuleContentProps {
  module: ModuleId;
  context: AppModuleContext;
}

export function ModuleContent({ module, context }: ModuleContentProps): React.ReactElement {
  // On reload or Back, the sign-in prompt can replace the portal entirely.
  // Drop the inaccessible answer but keep the ordinary search deep link.
  React.useEffect(() => {
    if (module === "portal" && context.businessAccessReady && context.catalogAccessDisabled) clearCompletedAsk();
  }, [module, context.businessAccessReady, context.catalogAccessDisabled]);

  const renderer = MODULE_RENDERERS[module] || MODULE_RENDERERS.dwm;
  if (module === "notFound") return renderer({ context });
  if (context.businessAccessReady === false) {
    return <PublicAccessLoadingState />;
  }
  if (module === "governanceTodos" && (!context.auth.user || !context.can("governance_todo:read"))) {
    return <GovernanceAccessState context={context} />;
  }
  if (context.editorAccessDenied) return <EditorAccessState context={context} />;
  if (context.catalogAccessDisabled && module !== "system") {
    return <DisabledAnonymousCatalogState context={context} />;
  }
  if (module === "portal") {
    const ref = typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("evidence");
    if (ref !== null) {
      return <BusinessEvidencePage key={`${context.askHistoryOwner}:${ref}`} reference={ref} />;
    }
    return renderer({ context });
  }
  const filtered = context.readinessFilter?.incomplete;
  if (filtered && !context.auth.user) return <IncompleteFilter context={context} />;
  const content = renderer({ context });
  return (
    <React.Suspense fallback={<ModuleLoadingState />}>
      {filtered && <IncompleteFilter context={context} />}
      {content}
    </React.Suspense>
  );
}

export { MODULE_RENDERERS };
