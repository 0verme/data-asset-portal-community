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

import { positiveCatalogId } from "../utils/catalogId.ts";
import {
  ASSET_LAYOUT_OPTIONS,
  DEFAULT_ASSET_ROUTE,
  DEFAULT_API_ASSET_FILTER,
  DEFAULT_API_ASSET_ROUTE,
  DEFAULT_API_ASSET_VIEW,
  DEFAULT_DETAIL_TAB,
  DEFAULT_LAYOUT,
  DEFAULT_PUSH_FILTER,
  DEFAULT_PUSH_ROUTE,
  DEFAULT_PUSH_VIEW,
  DEFAULT_MAPPING_ROUTE,
  DEFAULT_INDICATOR_FILTER,
  DEFAULT_INDICATOR_ROUTE,
  DEFAULT_INDICATOR_VIEW,
  DEFAULT_REPORT_FILTER,
  DEFAULT_REPORT_ROUTE,
  DEFAULT_REPORT_VIEW,
  DEFAULT_SYSTEM_ROUTE,
  DEFAULT_UP_FILTER,
  DEFAULT_UP_ROUTE,
  DEFAULT_UP_VIEW,
  INDICATOR_VIEW_OPTIONS,
  ASSET_VIEW_OPTIONS,
} from "../config/defaults.ts";
import { normalizeIndicatorDimensionCode } from "../data/indicatorDimensions.ts";
import { getActiveModuleRoute } from "./navigation.ts";
import type {
  ApiAssetFilter,
  BuildNavigationLocationOptions,
  IndicatorFilter,
  LineageRoute,
  LocationSnapshot,
  MappingRoute,
  NavigationLocation,
  NavigationRoute,
  ReportFilter,
  HistoryAction,
  HistoryActionOptions,
  PushFilter,
  UpstreamFilter,
} from "./types.ts";

const DEFAULT_LINEAGE_ROUTE: LineageRoute = {
  initialEntry: true,
  rootId: null,
  direction: "both",
  depth: 2,
  view: "table",
};

function readAllowedString(
  value: string | null,
  allowed: readonly string[],
  fallback: string,
): string {
  return value !== null && allowed.includes(value) ? value : fallback;
}

function readAllowedNullable(
  value: string | null,
  allowed: readonly string[],
  fallback: string | null = null,
): string | null {
  return value !== null && allowed.includes(value) ? value : fallback;
}

function readOption(
  options: ReadonlySet<string>,
  value: string | null,
  fallback: string,
): string {
  return value !== null && options.has(value) ? value : fallback;
}

function readEnum<T extends string>(
  value: string | null,
  allowed: readonly T[],
  fallback: T,
): T {
  if (value === null) return fallback;
  return allowed.includes(value as T) ? (value as T) : fallback;
}

/**
 * Read the indicator dimension filter from the URL.
 *
 * Any real dimension code is accepted so deep links keep working for business
 * dimensions the frontend has no static list for (CUS/EMP/DUE/...). An explicit
 * empty value addresses the "未标注维度" bucket.
 */
function readIndicatorDimension(value: string | null): string | null {
  if (value === null) return DEFAULT_INDICATOR_FILTER.dimension;
  if (value === "") return value;
  return normalizeIndicatorDimensionCode(value) || DEFAULT_INDICATOR_FILTER.dimension;
}

function readApiSystemId(value: string | null): string | null {
  if (!value) return null;
  // The API accepts signed, padded decimal IDs. Keep invalid filters intact
  // so they cannot become an unfiltered query, and never round a bigint.
  const digits = value.trim();
  return /^[+-]?[0-9]{1,19}$/.test(digits) ? String(BigInt(digits)) : value;
}

export function parseInitialLocation(): LocationSnapshot {
  if (typeof window === "undefined") {
    return {
      module: "portal",
      query: "",
      assetRoute: DEFAULT_ASSET_ROUTE,
      assetLayout: DEFAULT_LAYOUT,
      assetDomain: null,
      assetLayer: null,
      assetDetailTab: DEFAULT_DETAIL_TAB,
      indicatorRoute: DEFAULT_INDICATOR_ROUTE,
      indicatorFilter: DEFAULT_INDICATOR_FILTER,
      indicatorView: DEFAULT_INDICATOR_VIEW,
      reportRoute: DEFAULT_REPORT_ROUTE,
      reportFilter: DEFAULT_REPORT_FILTER,
      reportView: DEFAULT_REPORT_VIEW,
      apiAssetRoute: DEFAULT_API_ASSET_ROUTE,
      apiAssetFilter: DEFAULT_API_ASSET_FILTER,
      apiAssetView: DEFAULT_API_ASSET_VIEW,
      pushRoute: DEFAULT_PUSH_ROUTE,
      pushFilter: DEFAULT_PUSH_FILTER,
      pushView: DEFAULT_PUSH_VIEW,
      upRoute: DEFAULT_UP_ROUTE,
      upFilter: DEFAULT_UP_FILTER,
      upstreamView: DEFAULT_UP_VIEW,
      mappingRoute: DEFAULT_MAPPING_ROUTE,
      lineageRoute: DEFAULT_LINEAGE_ROUTE,
      systemRoute: DEFAULT_SYSTEM_ROUTE,
    };
  }

  const pathname = (window.location.pathname || "/").replace(/\/+$/, "") || "/";
  const searchParams = new URLSearchParams(window.location.search || "");
  const segments = pathname.split("/").filter(Boolean);
  const top = segments[0] || "";

  const incomplete = searchParams.get("readiness") === "incomplete";
  const indicatorDimension = searchParams.get("dimension");
  const indicatorView = readOption(
    INDICATOR_VIEW_OPTIONS,
    searchParams.get("view"),
    DEFAULT_INDICATOR_VIEW,
  );
  const indicatorFilter: IndicatorFilter = {
    dimension: readIndicatorDimension(indicatorDimension),
    status: readAllowedString(
      searchParams.get("status"),
      ["all", "enabled", "disabled"],
      DEFAULT_INDICATOR_FILTER.status,
    ),
  };
  const reportFilter: ReportFilter = {
    type: searchParams.get("type") || DEFAULT_REPORT_FILTER.type,
    status: readAllowedNullable(searchParams.get("status"), ["enabled", "disabled"]),
    ownerDept: searchParams.get("ownerDept") || DEFAULT_REPORT_FILTER.ownerDept,
  };
  const reportView = readOption(ASSET_VIEW_OPTIONS, searchParams.get("view"), DEFAULT_REPORT_VIEW);
  const apiAssetFilter: ApiAssetFilter = {
    status: readAllowedNullable(searchParams.get("status"), ["enabled", "disabled"]),
    method: searchParams.get("method") || null,
    downstreamSystemId: readApiSystemId(searchParams.get("downstreamSystemId")),
  };
  const apiAssetView = readOption(ASSET_VIEW_OPTIONS, searchParams.get("view"), DEFAULT_API_ASSET_VIEW);
  const pushFilter: PushFilter = {
    status: readAllowedNullable(searchParams.get("status"), ["enabled", "disabled"]),
    protocol: searchParams.get("protocol") || DEFAULT_PUSH_FILTER.protocol,
    dept: searchParams.get("dept") || DEFAULT_PUSH_FILTER.dept,
    importanceLevel: readAllowedNullable(
      searchParams.get("importanceLevel"),
      ["important", "normal"],
      DEFAULT_PUSH_FILTER.importanceLevel,
    ),
  };
  const pushView = readAllowedString(searchParams.get("view"), ["card", "list"], DEFAULT_PUSH_VIEW);
  const upFilter: UpstreamFilter = {
    status: readAllowedNullable(searchParams.get("status"), ["enabled", "disabled"]),
    dbType: searchParams.get("dbType") || DEFAULT_UP_FILTER.dbType,
  };
  const upstreamView = readAllowedString(searchParams.get("view"), ["card", "list"], DEFAULT_UP_VIEW);
  const assetLayout = readOption(ASSET_LAYOUT_OPTIONS, searchParams.get("layout"), DEFAULT_LAYOUT);
  const assetId = positiveCatalogId(searchParams.get("assetId"));
  const fieldId = positiveCatalogId(searchParams.get("fieldId"));
  // Layer codes are supplied by the live asset catalog; do not reject a valid
  // deep-link filter merely because it is absent from this bundle's static UI options.
  const requestedLayer = searchParams.get("layer")?.trim() || "";
  const assetLayer = requestedLayer || null;
  const hasLineageParams = ["rootId", "direction", "depth", "view"].some((key) => searchParams.has(key));
  const lineageRoute: LineageRoute = top === "lineage" && hasLineageParams ? {
    rootId: searchParams.get("rootId") || null,
    direction: readEnum(
      searchParams.get("direction"),
      ["upstream", "downstream", "both"],
      "both",
    ),
    depth: [1, 2, 3, 4, 5].includes(Number(searchParams.get("depth")))
      ? Number(searchParams.get("depth"))
      : 2,
    view: readEnum(searchParams.get("view"), ["table", "detail"], "table"),
  } : DEFAULT_LINEAGE_ROUTE;

  const base: Omit<LocationSnapshot, "module"> = {
    query: searchParams.get("q") || "",
    assetRoute: DEFAULT_ASSET_ROUTE,
    assetLayout,
    assetDomain: searchParams.get("domain") || null,
    assetLayer,
    assetDetailTab: searchParams.get("tab") === "ddl" ? "ddl" : DEFAULT_DETAIL_TAB,
    indicatorRoute: DEFAULT_INDICATOR_ROUTE,
    indicatorFilter,
    indicatorView,
    reportRoute: DEFAULT_REPORT_ROUTE,
    reportFilter,
    reportView,
    apiAssetRoute: DEFAULT_API_ASSET_ROUTE,
    apiAssetFilter,
    apiAssetView,
    pushRoute: DEFAULT_PUSH_ROUTE,
    pushFilter,
    pushView,
    upRoute: DEFAULT_UP_ROUTE,
    upFilter,
    upstreamView,
    mappingRoute: DEFAULT_MAPPING_ROUTE,
    lineageRoute,
    systemRoute: DEFAULT_SYSTEM_ROUTE,
  };

  // Reject malformed URL encoding before decoding detail identifiers.
  try {
    segments.forEach((segment) => decodeURIComponent(segment));
  } catch {
    return { ...base, module: "notFound" };
  }

  const [, id, action, jobAction] = segments;
  const invalidDetailPath = segments.length > 3
    || (segments.length === 3 && (id === "new" || action !== "edit"));
  const notFound = { ...base, module: "notFound" as const };

  if (top === "indicator-maintenance") {
    if (invalidDetailPath) return notFound;
    if (segments[1] === "new") {
      return { ...base, module: "indicator", indicatorRoute: { page: "new", id: null } };
    }
    if (segments[1] && segments[2] === "edit") {
      return { ...base, module: "indicator", indicatorRoute: { page: "edit", id: decodeURIComponent(segments[1]) } };
    }
    if (segments[1]) {
      return { ...base, module: "indicator", indicatorRoute: { page: "view", id: decodeURIComponent(segments[1]) } };
    }
    return { ...base, module: "indicator", indicatorRoute: incomplete
      ? { ...DEFAULT_INDICATOR_ROUTE, readiness: "incomplete" } : DEFAULT_INDICATOR_ROUTE };
  }
  if (top === "report-assets") {
    if (invalidDetailPath) return notFound;
    if (segments[1] === "new") {
      return { ...base, module: "report", reportRoute: { page: "new", code: null } };
    }
    if (segments[1] && segments[2] === "edit") {
      return { ...base, module: "report", reportRoute: { page: "edit", code: decodeURIComponent(segments[1]) } };
    }
    if (segments[1]) {
      return { ...base, module: "report", reportRoute: { page: "view", code: decodeURIComponent(segments[1]) } };
    }
    return { ...base, module: "report", reportRoute: incomplete
      ? { ...DEFAULT_REPORT_ROUTE, readiness: "incomplete" } : DEFAULT_REPORT_ROUTE };
  }
  if (top === "api-assets") {
    if (invalidDetailPath) return notFound;
    if (segments[1] === "new") return { ...base, module: "apiAsset", apiAssetRoute: { page: "new", code: null } };
    if (segments[1] && segments[2] === "edit") return { ...base, module: "apiAsset", apiAssetRoute: { page: "edit", code: decodeURIComponent(segments[1]) } };
    if (segments[1]) return { ...base, module: "apiAsset", apiAssetRoute: { page: "view", code: decodeURIComponent(segments[1]) } };
    return { ...base, module: "apiAsset", apiAssetRoute: incomplete
      ? { ...DEFAULT_API_ASSET_ROUTE, readiness: "incomplete" } : DEFAULT_API_ASSET_ROUTE };
  }
  if (top === "field-mapping" && segments.length > 1) return notFound;
  if (top === "field-mapping") {
    const sourceSystemPk = searchParams.get("sourceSystemPk")?.trim();
    return {
      ...base,
      module: "mapping",
      mappingRoute: {
        tab: searchParams.get("tab") === "field" ? "field" : "table",
        ...(sourceSystemPk ? { sourceSystemPk } : {}),
        // sourceSystemId is canonical; old upstreamSystemId URLs are read
        // and normalized without changing the underlying identity.
        sourceSystemId: searchParams.get("sourceSystemId")?.trim()
          || searchParams.get("source_system_id")?.trim()
          || searchParams.get("upstreamSystemId")?.trim()
          || "",
        sourceTable: searchParams.get("sourceTable") || "",
        dwfTable: searchParams.get("dwfTable") || "",
        ...(searchParams.get("tablePk") ? { tablePk: searchParams.get("tablePk") || "" } : {}),
      },
    };
  }
  if (top === "lineage" && segments.length > 1) return notFound;
  if (top === "lineage") return { ...base, module: "lineage", lineageRoute };
  if (top === "data-warehouse") {
    if (invalidDetailPath) return notFound;
    const mode = base.query.trim() && searchParams.get("keywordMode") === "expanded"
      ? { keywordMode: "expanded" as const } : {};
    if (segments[1] === "new") {
      return { ...base, module: "dwm", assetRoute: { page: "new", table: null, ...mode } };
    }
    if (segments[1]) {
      const table = decodeURIComponent(segments[1]);
      const identity = assetId !== null ? { assetId } : {};
      if (segments[2] === "edit") {
        return { ...base, module: "dwm", assetRoute: { page: "edit", table, ...identity, ...mode } };
      }
      if (searchParams.has("fieldId") && (fieldId === null || assetId === null)) return notFound;
      return {
        ...base,
        assetDetailTab: fieldId !== null ? DEFAULT_DETAIL_TAB : base.assetDetailTab,
        module: "dwm",
        assetRoute: { page: "detail", table, ...identity, ...mode, ...(fieldId !== null ? { fieldId } : {}) },
      };
    }
    return {
      ...base, module: "dwm",
      assetRoute: { ...DEFAULT_ASSET_ROUTE, ...mode, ...(incomplete ? { readiness: "incomplete" as const } : {}) },
    };
  }
  if (top === "upstream") {
    if (invalidDetailPath) return notFound;
    if (segments[1] === "new") {
      return { ...base, module: "upstream", upRoute: { page: "new", id: null } };
    }
    if (segments[1] && segments[2] === "edit") {
      return {
        ...base,
        module: "upstream",
        upRoute: { page: "edit", id: decodeURIComponent(segments[1]) },
      };
    }
    if (segments[1]) {
      return {
        ...base,
        module: "upstream",
        upRoute: { page: "detail", id: decodeURIComponent(segments[1]) },
      };
    }
    return { ...base, module: "upstream" };
  }
  if (top === "push" || top === "downstream-push") {
    if (segments.length > 4 || (id === "new" && action)
      || (jobAction && (jobAction !== "edit" || action === "new" || action === "edit"))) return notFound;
    if (segments[1] === "new") {
      return { ...base, module: "push", pushRoute: { page: "sysNew", sys: null, job: null } };
    }
    if (segments[1] && segments[2] === "edit") {
      return {
        ...base,
        module: "push",
        pushRoute: { page: "sysEdit", sys: decodeURIComponent(segments[1]), job: null },
      };
    }
    if (segments[1] && segments[2] === "new") {
      return {
        ...base,
        module: "push",
        pushRoute: { page: "jobNew", sys: decodeURIComponent(segments[1]), job: null },
      };
    }
    if (segments[1] && segments[2] && segments[3] === "edit") {
      return {
        ...base,
        module: "push",
        pushRoute: { page: "jobEdit", sys: decodeURIComponent(segments[1]), job: decodeURIComponent(segments[2]) },
      };
    }
    if (segments[1] && segments[2]) {
      return {
        ...base,
        module: "push",
        pushRoute: { page: "fields", sys: decodeURIComponent(segments[1]), job: decodeURIComponent(segments[2]) },
      };
    }
    if (segments[1]) {
      return {
        ...base,
        module: "push",
        pushRoute: { page: "jobs", sys: decodeURIComponent(segments[1]), job: null },
      };
    }
    return { ...base, module: "push" };
  }
  if (top === "root-management" && segments.length > 1) return notFound;
  if (top === "root-management") return { ...base, module: "root" };
  if (top === "code-table-maintenance" && segments.length > 1) return notFound;
  if (top === "code-table-maintenance") return { ...base, module: "codeTable" };
  if (top === "governance-todos" && !id) return { ...base, module: "governanceTodos", query: "" };
  if (top === "system-management") {
    if (segments.length > 2) return notFound;
    if (!id) return { ...base, module: "system", systemRoute: { page: "landing" } };
    if (segments[1] === "menus") {
      return { ...base, module: "system", systemRoute: { page: "menus" } };
    }
    if (segments[1] === "param-dicts") {
      return { ...base, module: "system", systemRoute: { page: "param-dicts" } };
    }
    if (segments[1] === "ai") {
      return { ...base, module: "system", systemRoute: { page: "ai" } };
    }
    if (segments[1] === "branding") {
      return { ...base, module: "system", systemRoute: { page: "branding" } };
    }
    if (segments[1] === "search-recommendations") {
      return { ...base, module: "system", systemRoute: { page: "search-recommendations" } };
    }
    if (segments[1] === "roles") {
      return { ...base, module: "system", systemRoute: { page: "roles" } };
    }
    if (id === "operation-logs" || id === "logs") {
      return { ...base, module: "system", systemRoute: { page: "operation-logs" } };
    }
    if (id === "users") return { ...base, module: "system", systemRoute: DEFAULT_SYSTEM_ROUTE };
    return notFound;
  }
  if (pathname === "/" || pathname === "/portal") return { ...base, module: "portal" };
  return notFound;
}

// The raw path segment "new" selects the creation page. Encode its first
// character when it is a stored identifier so reloading stays on the record.
function catalogSegment(value: string) {
  return value === "new" ? "%6Eew" : encodeURIComponent(value);
}

export function buildPathname(
  module: LocationSnapshot["module"],
  moduleRoute: NavigationRoute | null | undefined,
  systemRoute: { page: string },
): string {
  const route = moduleRoute || {};
  if (module === "dwm") {
    if (route.page === "new") return "/data-warehouse/new";
    if (route.page === "edit" && route.table) {
      return `/data-warehouse/${encodeURIComponent(route.table)}/edit`;
    }
    if (route.page === "detail" && route.table) {
      return `/data-warehouse/${encodeURIComponent(route.table)}`;
    }
    return "/data-warehouse";
  }
  if (module === "indicator") {
    if (route.page === "new") return "/indicator-maintenance/new";
    if (route.page === "edit" && route.id) {
      return `/indicator-maintenance/${catalogSegment(route.id)}/edit`;
    }
    if (route.page === "view" && route.id) {
      return `/indicator-maintenance/${catalogSegment(route.id)}`;
    }
    return "/indicator-maintenance";
  }
  if (module === "report") {
    if (route.page === "new") return "/report-assets/new";
    if (route.page === "edit" && route.code) {
      return `/report-assets/${catalogSegment(route.code)}/edit`;
    }
    if (route.page === "view" && route.code) {
      return `/report-assets/${catalogSegment(route.code)}`;
    }
    return "/report-assets";
  }
  if (module === "apiAsset") {
    if (route.page === "new") return "/api-assets/new";
    if (route.page === "edit" && route.code) return `/api-assets/${encodeURIComponent(route.code)}/edit`;
    if (route.page === "view" && route.code) return `/api-assets/${encodeURIComponent(route.code)}`;
    return "/api-assets";
  }
  if (module === "mapping") return "/field-mapping";
  if (module === "lineage") return "/lineage";
  if (module === "root") return "/root-management";
  if (module === "governanceTodos") return "/governance-todos";
  if (module === "codeTable") return "/code-table-maintenance";
  if (module === "upstream") {
    if (route.page === "new") return "/upstream/new";
    if (route.page === "edit" && route.id) {
      return `/upstream/${encodeURIComponent(route.id)}/edit`;
    }
    if (route.page === "detail" && route.id) {
      return `/upstream/${encodeURIComponent(route.id)}`;
    }
    return "/upstream";
  }
  if (module === "push") {
    if (route.page === "sysNew") return "/push/new";
    if (route.page === "sysEdit" && route.sys) {
      return `/push/${encodeURIComponent(route.sys)}/edit`;
    }
    if (route.page === "jobNew" && route.sys) {
      return `/push/${encodeURIComponent(route.sys)}/new`;
    }
    if (route.page === "jobEdit" && route.sys && route.job) {
      return `/push/${encodeURIComponent(route.sys)}/${encodeURIComponent(route.job)}/edit`;
    }
    if (route.page === "fields" && route.sys && route.job) {
      return `/push/${encodeURIComponent(route.sys)}/${encodeURIComponent(route.job)}`;
    }
    if (route.page === "jobs" && route.sys) {
      return `/push/${encodeURIComponent(route.sys)}`;
    }
    return "/push";
  }
  if (module === "system") {
    if (systemRoute.page === "landing") return "/system-management";
    if (systemRoute.page === "menus") return "/system-management/menus";
    if (systemRoute.page === "param-dicts") return "/system-management/param-dicts";
    if (systemRoute.page === "ai") return "/system-management/ai";
    if (systemRoute.page === "branding") return "/system-management/branding";
    if (systemRoute.page === "search-recommendations") return "/system-management/search-recommendations";
    if (systemRoute.page === "roles") return "/system-management/roles";
    if (systemRoute.page === "operation-logs") return "/system-management/operation-logs";
    return "/system-management/users";
  }
  if (module === "portal") return "/";
  return "/data-warehouse";
}

export function buildNavigationLocation({
  module,
  routes = {},
  query = "",
  urlState = {},
}: BuildNavigationLocationOptions): NavigationLocation {
  const pathname = buildPathname(
    module,
    getActiveModuleRoute(module, routes),
    routes.system || DEFAULT_SYSTEM_ROUTE,
  );
  const params = new URLSearchParams();
  const filterRoute = module === "dwm" ? routes.asset : module === "indicator" ? routes.indicator
    : module === "report" ? routes.report : module === "apiAsset" ? routes.apiAsset : null;
  if (filterRoute?.readiness === "incomplete" && (filterRoute.page === "home" || filterRoute.page === "list")) {
    params.set("readiness", "incomplete");
  }
  const asset = urlState.asset || {};
  const indicator = urlState.indicator || {};
  const report = urlState.report || {};
  const apiAsset = urlState.apiAsset || {};
  const upstream = urlState.upstream || {};
  const push = urlState.push || {};
  const indicatorFilter = indicator.filter || DEFAULT_INDICATOR_FILTER;
  const reportFilter = report.filter || DEFAULT_REPORT_FILTER;
  const apiAssetFilter = apiAsset.filter || DEFAULT_API_ASSET_FILTER;
  const upstreamFilter = upstream.filter || DEFAULT_UP_FILTER;
  const pushFilter = push.filter || DEFAULT_PUSH_FILTER;
  const assetLayout = asset.layout || DEFAULT_LAYOUT;
  const assetDetailTab = asset.detailTab || DEFAULT_DETAIL_TAB;
  const indicatorView = indicator.view || DEFAULT_INDICATOR_VIEW;
  const reportView = report.view || DEFAULT_REPORT_VIEW;
  const apiAssetView = apiAsset.view || DEFAULT_API_ASSET_VIEW;
  const upstreamView = upstream.view || DEFAULT_UP_VIEW;
  const pushView = push.view || DEFAULT_PUSH_VIEW;
  const mappingRoute: MappingRoute = routes.mapping || DEFAULT_MAPPING_ROUTE;
  const lineageRoute = routes.lineage || DEFAULT_LINEAGE_ROUTE;
  const normalizedQuery = String(query || "").trim();

  if (module === "dwm") {
    if (normalizedQuery) {
      params.set("q", normalizedQuery);
      if (routes.asset?.keywordMode === "expanded") params.set("keywordMode", "expanded");
    }
    if (asset.domain) params.set("domain", asset.domain);
    if (asset.selectedLayer) params.set("layer", asset.selectedLayer);
    if (assetLayout !== DEFAULT_LAYOUT) params.set("layout", assetLayout);
    const assetId = positiveCatalogId(routes.asset?.assetId);
    const fieldId = positiveCatalogId(routes.asset?.fieldId);
    if ((routes.asset?.assetId != null && !assetId) || (routes.asset?.fieldId != null && (!fieldId || !assetId))) {
      // Never serialize an already rounded number as a seemingly precise catalog link.
      return buildNavigationLocation({ module, query, urlState });
    }
    if (assetId) params.set("assetId", String(assetId));
    if (routes.asset?.page === "detail" && fieldId) params.set("fieldId", String(fieldId));
    if (routes.asset?.page === "detail" && assetDetailTab !== DEFAULT_DETAIL_TAB) {
      params.set("tab", assetDetailTab);
    }
  }

  if (module === "report") {
    if (normalizedQuery) params.set("q", normalizedQuery);
    if (reportFilter.type) params.set("type", reportFilter.type);
    if (reportFilter.status) params.set("status", reportFilter.status);
    if (reportFilter.ownerDept) params.set("ownerDept", reportFilter.ownerDept);
    if (reportView !== DEFAULT_REPORT_VIEW) {
      params.set("view", reportView);
    }
  }

  if (module === "apiAsset") {
    if (normalizedQuery) params.set("q", normalizedQuery);
    if (apiAssetFilter.status) params.set("status", apiAssetFilter.status);
    if (apiAssetFilter.method) params.set("method", apiAssetFilter.method);
    if (apiAssetFilter.downstreamSystemId) params.set("downstreamSystemId", apiAssetFilter.downstreamSystemId);
    if (apiAssetView !== DEFAULT_API_ASSET_VIEW) {
      params.set("view", apiAssetView);
    }
  }

  if (module === "indicator") {
    if (normalizedQuery) params.set("q", normalizedQuery);
    if (indicatorFilter.dimension !== null) params.set("dimension", indicatorFilter.dimension);
    if (indicatorFilter.status !== "all") params.set("status", indicatorFilter.status);
    if (indicatorView !== DEFAULT_INDICATOR_VIEW) {
      params.set("view", indicatorView);
    }
  }

  if (module === "mapping") {
    const sourceSystemId = mappingRoute.sourceSystemId?.trim() || mappingRoute.upstreamSystemId?.trim();
    if (mappingRoute.sourceSystemPk?.trim()) params.set("sourceSystemPk", mappingRoute.sourceSystemPk.trim());
    else if (sourceSystemId) params.set("sourceSystemId", sourceSystemId);
    if (mappingRoute.sourceTable) params.set("sourceTable", mappingRoute.sourceTable);
    if (mappingRoute.dwfTable) params.set("dwfTable", mappingRoute.dwfTable);
    if (String(mappingRoute.tablePk ?? "").trim()) params.set("tablePk", String(mappingRoute.tablePk));
    if (mappingRoute.tab && mappingRoute.tab !== DEFAULT_MAPPING_ROUTE.tab) {
      params.set("tab", mappingRoute.tab);
    }
  }

  if (module === "lineage" && !lineageRoute.initialEntry) {
    if (lineageRoute.rootId) params.set("rootId", lineageRoute.rootId);
    params.set("direction", lineageRoute.direction);
    params.set("depth", String(lineageRoute.depth));
    if (lineageRoute.view !== DEFAULT_LINEAGE_ROUTE.view) params.set("view", lineageRoute.view);
  }

  if (module === "upstream") {
    if (normalizedQuery) params.set("q", normalizedQuery);
    if (upstreamFilter.status) params.set("status", upstreamFilter.status);
    if (upstreamFilter.dbType) params.set("dbType", upstreamFilter.dbType);
    if (upstreamView !== DEFAULT_UP_VIEW && routes.upstream?.page === "list") {
      params.set("view", upstreamView);
    }
  }

  if (module === "push") {
    if (normalizedQuery) params.set("q", normalizedQuery);
    if (pushFilter.status) params.set("status", pushFilter.status);
    if (pushFilter.protocol) params.set("protocol", pushFilter.protocol);
    if (pushFilter.dept) params.set("dept", pushFilter.dept);
    if (pushFilter.importanceLevel) params.set("importanceLevel", pushFilter.importanceLevel);
    if (pushView !== DEFAULT_PUSH_VIEW && routes.push?.page === "systems") {
      params.set("view", pushView);
    }
  }

  if (module === "codeTable" && normalizedQuery) params.set("q", normalizedQuery);

  const search = params.toString() ? `?${params.toString()}` : "";
  return { pathname, search, url: `${pathname}${search}` };
}

export function resolveHistoryAction({
  currentUrl,
  currentPathname,
  nextUrl,
  nextPathname,
  historyReady,
  isPopstate = false,
}: HistoryActionOptions): HistoryAction {
  if (currentUrl === nextUrl) return "noop";
  if (isPopstate) return "replace";
  if (historyReady && currentPathname !== nextPathname) return "push";
  return "replace";
}
