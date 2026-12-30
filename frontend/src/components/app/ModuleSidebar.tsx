import { API_MODE } from "../../config/apiMode.ts";
import { useEffect, useState, type ReactElement } from "react";

import {
  getMockModuleReadiness,
  getModuleReadiness,
  isRemoteReadinessMode,
} from "../../api/moduleReadiness.ts";
import {
  AssetSidebar,
  ApiAssetSidebar,
  IndicatorSidebar,
  LineageAssetSidebar,
  MappingSidebar,
  ManualCodeTableSidebar,
  PushSidebar,
  ReportSidebar,
  RootSidebar,
  SystemSidebar,
  UpstreamCoverageSummary,
  UpstreamSidebar,
} from "../sidebar/index.ts";
import { GovernanceSidebar } from "../sidebar/GovernanceSidebar.tsx";
import { ModuleReadiness } from "../sidebar/common/ModuleReadiness.tsx";
import {
  getModuleReadinessSkeleton,
  normalizeReadinessModuleId,
  readinessPercentage,
  type ModuleReadinessResult,
  type ReadinessWorkspaceModuleInput,
} from "../sidebar/common/moduleReadiness.ts";
import type { ModuleId } from "../../routing/types.ts";
import type { AppModuleContext } from "./appTypes.ts";

type WorkspaceModuleId = Exclude<ModuleId, "portal" | "notFound">;

export interface ModuleSidebarProps {
  module: WorkspaceModuleId;
  context: AppModuleContext;
}

function moduleReadinessRefreshKey(
  module: ReadinessWorkspaceModuleInput,
  context: AppModuleContext,
): string {
  switch (module) {
    case "dwm":
    case "data-warehouse":
      // Global readiness changes on writes, independently of the selected page.
      return `dwm:${context.asset.readinessRevision}`;
    case "mapping":
      return "mapping";
    case "root":
      return `root:${context.root.rootGlobalTotal}:${context.root.roots.length}:${context.root.rootLoading}:${context.root.rootError}`;
    case "indicator":
      // Refresh on changes to catalog state, not on translated error copy.
      return `indicator:${context.indicator.indicatorCount}:${context.indicator.indicators.length}:${context.indicator.indicatorLoading}:${Boolean(context.indicator.indicatorError)}`;
    case "codeTable":
      return `codeTable:${context.manualCodeTable.stats.total}:${context.manualCodeTable.stats.enabled}:${context.manualCodeTable.items.length}:${context.manualCodeTable.loading}:${Boolean(context.manualCodeTable.error)}`;
    case "report":
      return `report:${context.report.reportCount}:${context.report.reports.length}:${context.report.reportLoading}:${Boolean(context.report.reportError)}`;
    case "apiAsset":
      return `apiAsset:${context.apiAsset.readinessRevision}`;
    case "push":
      return `push:${context.push.pushSystemCount}:${context.push.pushSystems.length}:${context.push.pushLoading}:${Boolean(context.push.pushError)}`;
    case "lineage":
      return `lineage:${context.lineageBootstrap?.snapshotId || ""}:${context.lineageBootstrap?.nodeCount ?? ""}:${context.lineageNodes.length}`;
    case "system":
      return "system";
  }
}

function useWorkspaceModuleReadiness(
  module: WorkspaceModuleId,
  context: AppModuleContext,
  retry: number,
): ModuleReadinessResult | null {
  const isUpstream = module === "upstream";
  const readinessModule: ReadinessWorkspaceModuleInput = isUpstream || module === "governanceTodos" ? "system" : module;
  const canonicalId = normalizeReadinessModuleId(readinessModule);
  const remoteMode = isRemoteReadinessMode();
  const shared = module === "mapping" && context.catalogDataAccessReady ? context.mappingReadiness : null;
  const unavailable = shared?.status === "unavailable" || (shared?.status === "ready" && readinessPercentage(shared) === null);
  const useSummary = shared !== null && !(unavailable && retry > 0);
  const refreshKey = isUpstream ? "upstream" : moduleReadinessRefreshKey(readinessModule, context);
  const [remoteState, setRemoteState] = useState<{
    moduleId: string;
    result: ModuleReadinessResult;
  } | null>(null);

  useEffect(() => {
    if (isUpstream || canonicalId === "system" || !remoteMode || useSummary) {
      return undefined;
    }
    if (!context.catalogDataAccessReady) {
      setRemoteState({
        moduleId: canonicalId,
        result: getModuleReadinessSkeleton(canonicalId, {
          status: context.businessAccessReady ? "unavailable" : "loading",
        }),
      });
      return undefined;
    }
    const controller = new AbortController();
    const { signal } = controller;
    setRemoteState((current) =>
      current?.moduleId === canonicalId && current.result.status !== "unavailable"
        ? current
        : {
            moduleId: canonicalId,
            result: getModuleReadinessSkeleton(canonicalId, { status: "loading" }),
          },
    );
    // A readiness request made before a write cannot satisfy the refresh
    // after it commits. Cancel the old read when the revision changes.
    queueMicrotask(() => {
      if (signal.aborted) return;
      void getModuleReadiness(canonicalId, signal).then((result) => {
        if (!signal.aborted) {
          setRemoteState({ moduleId: canonicalId, result });
        }
      })
      .catch(() => {
        if (!signal.aborted) {
          setRemoteState({
            moduleId: canonicalId,
            result: getModuleReadinessSkeleton(canonicalId, { status: "unavailable" }),
          });
        }
      });
    });
    return () => controller.abort();
  }, [
    canonicalId,
    context.businessAccessReady,
    context.catalogDataAccessReady,
    isUpstream,
    refreshKey,
    useSummary,
    remoteMode,
    retry,
  ]);

  if (isUpstream || canonicalId === "system") return null;
  if (!remoteMode) {
    if (!context.catalogDataAccessReady) {
      return getModuleReadinessSkeleton(canonicalId, {
        status: context.businessAccessReady ? "unavailable" : "loading",
      });
    }
    return getMockModuleReadiness(canonicalId);
  }
  if (useSummary) return shared ?? getModuleReadinessSkeleton(canonicalId, { status: "loading" });
  if (remoteState?.moduleId === canonicalId) {
    return remoteState.result;
  }
  return getModuleReadinessSkeleton(canonicalId, { status: "loading" });
}

export function ModuleSidebar({ module, context }: ModuleSidebarProps): ReactElement {
  const [retry, setRetry] = useState(0);
  const readiness = useWorkspaceModuleReadiness(module, context, retry);
  const resolvedReadiness =
    module === "upstream" || module === "system" || module === "governanceTodos"
      ? null
      : (readiness ?? getModuleReadinessSkeleton(module));
  const showProgress =
    module === "upstream" ||
    (resolvedReadiness !== null && resolvedReadiness.status !== "not_applicable");
  return (
    <>
      <div className="sidebar-content">{renderModuleSidebar(module, context)}</div>
      {showProgress ? (
        <div className="sidebar-progress">
          {module === "upstream" ? (
            <UpstreamCoverageSummary upstream={context.upstream} statusOptions={context.statusOptions} />
          ) : (
            <ModuleReadiness
              result={resolvedReadiness!}
              onRetry={context.catalogDataAccessReady && isRemoteReadinessMode() ? () => setRetry(n => n + 1) : undefined}
              filter={context.auth.user ? context.readinessFilter : null}
            />
          )}
        </div>
      ) : null}
    </>
  );
}

function renderModuleSidebar(module: WorkspaceModuleId, context: AppModuleContext): ReactElement {
  const {
    apiAsset,
    apiAssetFilter,
    asset,
    can,
    canEdit,
    auth,
    catalogAccessDisabled,
    catalogDataAccessReady,
    catalogExportEnabled,
    canManageMenus,
    canManageParams,
    canManageRoles,
    canManageUsers,
    indicator,
    indicatorFilter,
    lineageBootstrap,
    lineageNodes,
    lineageSelectedNodeId,
    lineageSelectionSequence,
    focusLineageNode,
    manualCodeTable,
    mappingRoute,
    setMappingRoute,
    push,
    pushRoute,
    report,
    reportFilter,
    requireLogin,
    root,
    setApiAssetFilter,
    setIndicatorFilter,
    setIndicatorRoute,
    setReportFilter,
    setReportRoute,
    setRootRoute,
    setSystemActionIntent,
    setSystemRoute,
    setUpRoute,
    statusOptions,
    systemRoute,
    canViewMenus,
    canViewOperationLog,
    canViewParams,
    canViewRoles,
    canViewUsers,
    upstream,
  } = context;
  const canPermission = can || (() => canEdit);

  if (module === "governanceTodos") {
    return auth.user && can("governance_todo:read")
      ? <GovernanceSidebar
          modules={context.visibleModuleKeys}
          onOpenTodos={() => context.goToModuleWithQuery("governanceTodos")}
          onShowIncomplete={context.showIncompleteAssets}
        />
      : <></>;
  }
  if (module === "codeTable") {
    return (
      <ManualCodeTableSidebar
        module={manualCodeTable}
        canEdit={canPermission("code_table:write") && (API_MODE !== "remote" || (canPermission("asset:read") && canPermission("code_table:read")))}
        physical={API_MODE === "remote" && Boolean(auth.user) && canPermission("asset:read") && canPermission("code_table:read")}
        canExport={auth.user
          ? canPermission("code_table:read")
          : catalogExportEnabled && !catalogAccessDisabled}
      />
    );
  }
  if (module === "push") {
    return (
      <PushSidebar
        push={push}
        statusOptions={statusOptions}
        requireLogin={requireLogin}
        canEdit={canPermission("push:write")}
        pushRoute={pushRoute}
      />
    );
  }
  if (module === "indicator") {
    return (
      <IndicatorSidebar
        indicator={indicator}
        indicatorFilter={indicatorFilter}
        setIndicatorFilter={setIndicatorFilter}
        setIndicatorRoute={setIndicatorRoute}
        canEdit={canPermission("indicator:write")}
      />
    );
  }
  if (module === "report") {
    return (
      <ReportSidebar
        report={{ ...report, reportFilter, setReportFilter }}
        requireLogin={requireLogin}
        canEdit={canPermission("report:write")}
        setReportRoute={setReportRoute}
      />
    );
  }
  if (module === "apiAsset") {
    return (
      <ApiAssetSidebar
        apiAsset={apiAsset}
        filter={apiAssetFilter}
        setFilter={setApiAssetFilter}
        requireLogin={requireLogin}
        canEdit={canPermission("api_asset:write")}
      />
    );
  }
  if (module === "root") {
    return (
      <RootSidebar
        root={root}
        requireLogin={requireLogin}
        canEdit={canPermission("root:write")}
        setRootRoute={setRootRoute}
      />
    );
  }
  if (module === "system") {
    return (
      <SystemSidebar
        systemRoute={systemRoute}
        setSystemRoute={setSystemRoute}
        setSystemActionIntent={setSystemActionIntent}
        canViewUsers={canViewUsers}
        canViewRoles={canViewRoles}
        canViewMenus={canViewMenus}
        canViewParams={canViewParams}
        canViewOperationLog={canViewOperationLog}
        canManageUsers={canManageUsers || canPermission("system:user:write")}
        canManageRoles={canManageRoles || canPermission("system:role:write")}
        canManageMenus={canManageMenus || canPermission("system:menu:write")}
        canManageParams={canManageParams || canPermission("system:param:write")}
      />
    );
  }
  if (module === "upstream") {
    return (
      <UpstreamSidebar
        upstream={upstream}
        statusOptions={statusOptions}
        requireLogin={requireLogin}
        canEdit={canPermission("upstream:write")}
        setUpRoute={setUpRoute}
      />
    );
  }
  if (module === "mapping") {
    return (
      <MappingSidebar
        catalogAccessReady={catalogDataAccessReady}
        route={mappingRoute}
        onSelect={context.selectMappingSource}
        setRoute={setMappingRoute}
      />
    );
  }
  if (module === "lineage") {
    return (
      <LineageAssetSidebar
        nodes={lineageNodes}
        rootId={context.lineageRoute.rootId}
        selectedNodeId={lineageSelectedNodeId}
        selectionSequence={lineageSelectionSequence}
        snapshot={lineageBootstrap}
        loading={!catalogDataAccessReady || (lineageBootstrap === null && lineageNodes.length === 0)}
        onSelectNode={focusLineageNode}
        onOpenRoot={(rootId) => context.setLineageRoute(({ direction, depth, view }) => ({ rootId, direction, depth, view }))}
      />
    );
  }
  return <AssetSidebar asset={asset} route={context.route} canEdit={canPermission("asset:write")} />;
}
