import assert from "node:assert/strict";
import test from "node:test";

import {
  buildNavigationLocation,
  buildPathname,
  parseInitialLocation,
  resolveHistoryAction,
} from "./location.ts";
import {
  createNavigationState,
  getActiveModuleRoute,
} from "./navigation.ts";
import type {
  LocationSnapshot,
  NavigationRoute,
  NavigationRoutes,
} from "./types.ts";

type LocationRouteKey =
  | "assetRoute"
  | "reportRoute"
  | "apiAssetRoute"
  | "upRoute"
  | "pushRoute"
  | "systemRoute";

type LocationCase = readonly [
  url: string,
  module: LocationSnapshot["module"],
  route: NavigationRoute | null,
  routeKey: LocationRouteKey | null,
];

function parseLocation(url: string): LocationSnapshot {
  const previousWindow = globalThis.window;
  const parsedUrl = new URL(url, "http://localhost");
  Object.defineProperty(globalThis, "window", {
    configurable: true,
    value: {
      location: {
        pathname: parsedUrl.pathname,
        search: parsedUrl.search,
      },
    },
  });
  try {
    return parseInitialLocation();
  } finally {
    Object.defineProperty(globalThis, "window", {
      configurable: true,
      value: previousWindow,
    });
  }
}

const emptyRoutes: NavigationRoutes = {
  asset: { page: "home", table: null },
  push: { page: "systems", sys: null, job: null },
  indicator: { page: "list", id: null },
  report: { page: "list", code: null },
  root: { page: "library", abbr: null },
  upstream: { page: "list", id: null },
  mapping: { tab: "table", sourceSystemId: "", sourceTable: "", dwfTable: "" },
  lineage: { rootId: null, direction: "both", depth: 2, view: "table" },
  system: { page: "users" },
};

test("only a bare lineage entry requests the initial graph before URL canonicalization", () => {
  const bare = parseLocation("/lineage");
  assert.equal(bare.lineageRoute.initialEntry, true);
  assert.equal(parseLocation("/data-warehouse?view=card").lineageRoute.initialEntry, true);
  assert.equal(buildNavigationLocation({
    module: "lineage",
    routes: { ...emptyRoutes, lineage: bare.lineageRoute },
  }).url, "/lineage");
  for (const query of ["rootId=orders", "view=table", "direction=both", "depth=2"]) {
    assert.equal(parseLocation(`/lineage?${query}`).lineageRoute.initialEntry, undefined);
  }
});

test("reserved new identifiers round trip separately from creation routes", () => {
  for (const page of ["view", "edit"] as const) {
    const indicator = { page, id: "new" };
    const report = { page, code: "new" };
    assert.deepEqual(parseLocation(buildPathname("indicator", indicator, { page: "users" })).indicatorRoute, indicator);
    assert.deepEqual(parseLocation(buildPathname("report", report, { page: "users" })).reportRoute, report);
  }
  assert.equal(parseLocation("/report-assets/new").reportRoute.page, "new");
  assert.equal(parseLocation("/indicator-maintenance/new").indicatorRoute.page, "new");
});

test("initial location parsing restores deep links and query state", () => {
  const location = parseLocation(
    "/indicator-maintenance/指标%2F001/edit?q=orders&dimension=prd&status=enabled&view=card",
  );

  assert.equal(location.module, "indicator");
  assert.deepEqual(location.indicatorRoute, { page: "edit", id: "指标/001" });
  assert.equal(location.query, "orders");
  assert.deepEqual(location.indicatorFilter, { dimension: "prd", status: "enabled" });
  assert.equal(location.indicatorView, "card");
});

test("asset deep links preserve layer codes supplied by the live catalog", () => {
  const location = parseLocation("/data-warehouse?domain=synthetic&layer=MART");

  assert.equal(location.assetDomain, "synthetic");
  assert.equal(location.assetLayer, "MART");
});

test("canonical module paths restore their existing route shapes", () => {
  const cases: LocationCase[] = [
    ["/data-warehouse/orders/edit", "dwm", { page: "edit", table: "orders" }, "assetRoute"],
    ["/report-assets/RPT%2F001/edit", "report", { page: "edit", code: "RPT/001" }, "reportRoute"],
    ["/api-assets/API%2F001", "apiAsset", { page: "view", code: "API/001" }, "apiAssetRoute"],
    ["/upstream/CRM%201", "upstream", { page: "detail", id: "CRM 1" }, "upRoute"],
    ["/push/SYS/JOB/edit", "push", { page: "jobEdit", sys: "SYS", job: "JOB" }, "pushRoute"],
    ["/system-management/roles", "system", { page: "roles" }, "systemRoute"],
    ["/system-management/ai", "system", { page: "ai" }, "systemRoute"],
    ["/system-management/branding", "system", { page: "branding" }, "systemRoute"],
    ["/system-management/search-recommendations", "system", { page: "search-recommendations" }, "systemRoute"],
    ["/root-management", "root", null, null],
    ["/governance-todos", "governanceTodos", null, null],
    ["/code-table-maintenance", "codeTable", null, null],
    ["/portal", "portal", null, null],
  ];

  for (const [url, module, route, routeKey] of cases) {
    const location = parseLocation(url);
    assert.equal(location.module, module, url);
    if (routeKey) assert.deepEqual(location[routeKey], route, url);
  }
});

test("mapping keeps the canonical sourceSystemId parameter", () => {
  const location = parseLocation(
    "/field-mapping?tab=field&sourceSystemId=legacy-system&sourceTable=orders&dwfTable=dws_orders",
  );

  assert.equal(location.module, "mapping");
  assert.deepEqual(location.mappingRoute, {
    tab: "field",
    sourceSystemId: "legacy-system",
    sourceTable: "orders",
    dwfTable: "dws_orders",
  });
});

test("AI management and site branding have independent system-management routes", () => {
  for (const page of ["ai", "branding", "search-recommendations"] as const) {
    const location = buildNavigationLocation({
      module: "system",
      routes: { ...emptyRoutes, system: { page } },
    });
    assert.equal(location.url, `/system-management/${page}`);
    assert.deepEqual(parseLocation(location.url).systemRoute, { page });
  }
});

test("mapping routes skip blank aliases and preserve exact zero and wide identities", () => {
  const route = parseLocation("/field-mapping?sourceSystemId=%20&source_system_id=0&upstreamSystemId=9");
  assert.equal(route.mappingRoute.sourceSystemId, "0");
  const wide = "9007199254740993";
  const target = buildNavigationLocation({
    module: "mapping",
    routes: { ...emptyRoutes, mapping: { ...route.mappingRoute, sourceSystemId: " ", upstreamSystemId: wide, tablePk: 0 } },
  });
  assert.equal(target.url, "/field-mapping?sourceSystemId=9007199254740993&tablePk=0");
  assert.equal(parseLocation(target.url).mappingRoute.sourceSystemId, wide);
  for (const key of ["sourceSystemId", "sourceSystemPk"]) {
    const url = "/field-mapping?" + key + "=-9223372036854775808";
    const mapping = parseLocation(url).mappingRoute;
    assert.equal(buildNavigationLocation({ module: "mapping", routes: { ...emptyRoutes, mapping } }).url, url);
  }
});

test("mapping routes retain the persistent table identity", () => {
  const location = parseLocation("/field-mapping?sourceSystemId=101&tablePk=301");
  assert.equal(location.mappingRoute.tablePk, "301");

  const serialized = buildNavigationLocation({
    module: "mapping",
    routes: {
      ...emptyRoutes,
      mapping: {
        tab: "field",
        sourceSystemId: "101",
        sourceTable: "src",
        dwfTable: "dwf",
        tablePk: 301,
      },
    },
  });
  assert.equal(
    serialized.url,
    "/field-mapping?sourceSystemId=101&sourceTable=src&dwfTable=dwf&tablePk=301&tab=field",
  );
});

test("mapping normalizes the legacy upstreamSystemId URL alias", () => {
  const location = parseLocation("/field-mapping?upstreamSystemId=101");
  assert.equal(location.mappingRoute.sourceSystemId, "101");
});

test("lineage and invalid query values use the existing safe defaults", () => {
  const location = parseLocation(
    "/lineage?rootId=orders&direction=sideways&depth=99&view=graph&layout=invalid&status=unknown",
  );

  assert.equal(location.module, "lineage");
  assert.deepEqual(location.lineageRoute, {
    rootId: "orders",
    direction: "both",
    depth: 2,
    view: "table",
  });
  assert.equal(location.assetLayout, "list");
  assert.equal(location.reportFilter.status, null);
});

test("invalid push and upstream query values use their existing defaults", () => {
  const push = parseLocation("/push?view=grid&status=unknown&importanceLevel=unknown");
  assert.equal(push.pushView, "card");
  assert.deepEqual(push.pushFilter, { status: null, protocol: null, dept: null, importanceLevel: null });

  const upstream = parseLocation("/upstream?view=grid&status=unknown&dbType=");
  assert.equal(upstream.upstreamView, "card");
  assert.deepEqual(upstream.upFilter, { status: null, dbType: null });
});

test("unknown pathnames retain their query in the not-found state", () => {
  const location = parseLocation("/not-a-module?q=ignored");

  assert.equal(location.module, "notFound");
  assert.equal(location.query, "ignored");
});

test("navigation URL serialization preserves pathname and query contracts", () => {
  const location = buildNavigationLocation({
    module: "dwm",
    routes: {
      ...emptyRoutes,
      asset: { page: "detail", table: "orders/daily" },
    },
    query: " orders ",
    urlState: {
      asset: {
        domain: "sales",
        selectedLayer: "DWF",
        layout: "card",
        detailTab: "ddl",
      },
    },
  });

  assert.deepEqual(location, {
    pathname: "/data-warehouse/orders%2Fdaily",
    search: "?q=orders&domain=sales&layer=DWF&layout=card&tab=ddl",
    url: "/data-warehouse/orders%2Fdaily?q=orders&domain=sales&layer=DWF&layout=card&tab=ddl",
  });
});

test("module URL serialization covers filter, view, mapping, lineage, and system routes", () => {
  const report = buildNavigationLocation({
    module: "report",
    routes: { ...emptyRoutes, report: { page: "view", code: "RPT/001" } },
    query: "sales",
    urlState: { report: { filter: { type: "daily", status: "enabled", ownerDept: "finance" }, view: "card" } },
  });
  assert.equal(
    report.url,
    "/report-assets/RPT%2F001?q=sales&type=daily&status=enabled&ownerDept=finance&view=card",
  );

  const apiAsset = buildNavigationLocation({
    module: "apiAsset",
    routes: { ...emptyRoutes, apiAsset: { page: "list", code: null } },
    urlState: { apiAsset: { filter: { status: "enabled", method: "GET", downstreamSystemId: "sys-1" }, view: "group" } },
  });
  assert.equal(apiAsset.url, "/api-assets?status=enabled&method=GET&downstreamSystemId=sys-1&view=group");

  const mapping = buildNavigationLocation({
    module: "mapping",
    routes: { ...emptyRoutes, mapping: { tab: "field", sourceSystemId: "101", sourceTable: "src", dwfTable: "dwf" } },
  });
  assert.equal(mapping.url, "/field-mapping?sourceSystemId=101&sourceTable=src&dwfTable=dwf&tab=field");

  const lineage = buildNavigationLocation({
    module: "lineage",
    routes: { ...emptyRoutes, lineage: { rootId: "root", direction: "upstream", depth: 4, view: "detail" } },
  });
  assert.equal(lineage.url, "/lineage?rootId=root&direction=upstream&depth=4&view=detail");

  const system = buildNavigationLocation({
    module: "system",
    routes: { ...emptyRoutes, system: { page: "operation-logs" } },
  });
  assert.equal(system.url, "/system-management/operation-logs");
});

test("clearing one filter dimension omits only its query parameter", () => {
  const apiAsset = buildNavigationLocation({
    module: "apiAsset",
    routes: { ...emptyRoutes, apiAsset: { page: "list", code: null } },
    urlState: {
      apiAsset: {
        filter: { status: "enabled", method: null, downstreamSystemId: "sys-1" },
      },
    },
  });
  assert.equal(apiAsset.url, "/api-assets?status=enabled&downstreamSystemId=sys-1");

  const push = buildNavigationLocation({
    module: "push",
    routes: { ...emptyRoutes, push: { page: "systems", sys: null, job: null } },
    urlState: {
      push: {
        filter: { status: "enabled", protocol: null, dept: null, importanceLevel: "important" },
      },
    },
  });
  assert.equal(push.url, "/push?status=enabled&importanceLevel=important");
});

test("API system filters use numeric identities for valid deep links only", () => {
  for (const [raw, expected] of [
    ["003", "3"], [" +003 ", "3"], ["-004", "-4"], ["-0", "0"], ["0", "0"],
    ["9223372036854775807", "9223372036854775807"], ["00000000000000000003", "00000000000000000003"],
    ["sys-1", "sys-1"], ["1.0", "1.0"], ["1e2", "1e2"], [" ", " "],
  ] as const) {
    const parsed = parseLocation(`/api-assets?downstreamSystemId=${encodeURIComponent(raw)}`);
    assert.equal(parsed.apiAssetFilter.downstreamSystemId, expected);
  }
});

test("API asset filter deep links distinguish a selected method from all methods", () => {
  const selected = parseLocation("/api-assets?method=POST&status=enabled");
  assert.deepEqual(selected.apiAssetFilter, {
    status: "enabled",
    method: "POST",
    downstreamSystemId: null,
  });

  const all = parseLocation("/api-assets?status=enabled");
  assert.deepEqual(all.apiAssetFilter, {
    status: "enabled",
    method: null,
    downstreamSystemId: null,
  });
});

test("module route mapping is centralized for representative and special modules", () => {
  const routes: NavigationRoutes = {
    asset: { page: "asset", table: null },
    push: { page: "push", sys: null, job: null },
    upstream: { page: "upstream", id: null },
    indicator: { page: "indicator", id: null },
    report: { page: "report", code: null },
    apiAsset: { page: "apiAsset", code: null },
    system: { page: "system" },
  };

  assert.strictEqual(getActiveModuleRoute("dwm", routes), routes.asset);
  assert.strictEqual(getActiveModuleRoute("push", routes), routes.push);
  assert.strictEqual(getActiveModuleRoute("upstream", routes), routes.upstream);
  assert.strictEqual(getActiveModuleRoute("indicator", routes), routes.indicator);
  assert.strictEqual(getActiveModuleRoute("report", routes), routes.report);
  assert.strictEqual(getActiveModuleRoute("apiAsset", routes), routes.apiAsset);
  assert.strictEqual(getActiveModuleRoute("system", routes), routes.system);
});

test("parsed location state is restored as one navigation snapshot", () => {
  const parsed = parseLocation("/push/CRM?q=job&view=list&importanceLevel=important");
  const state = createNavigationState(parsed);

  assert.equal(state.module, "push");
  assert.deepEqual(state.pushRoute, { page: "jobs", sys: "CRM", job: null });
  assert.equal(state.query, "job");
  assert.equal(state.pushViewFromUrl, "list");
  assert.equal(state.pushFilterFromUrl.importanceLevel, "important");
});

test("asset deep links carry the canonical assetId without changing the legacy table path", () => {
  const parsed = parseLocation("/data-warehouse/orders?assetId=42");
  assert.deepEqual(parsed.assetRoute, { page: "detail", table: "orders", assetId: 42 });

  const edit = parseLocation("/data-warehouse/orders/edit?assetId=42");
  assert.deepEqual(edit.assetRoute, { page: "edit", table: "orders", assetId: 42 });

  const built = buildNavigationLocation({
    module: "dwm",
    routes: { ...emptyRoutes, asset: { page: "detail", table: "orders", assetId: 42 } },
  });
  assert.equal(built.url, "/data-warehouse/orders?assetId=42");
});

test("asset expansion travels with the query through list and detail URLs only when explicit", () => {
  for (const url of [
    "/data-warehouse?q=user&keywordMode=expanded",
    "/data-warehouse/member?q=user&keywordMode=expanded&assetId=42",
    "/data-warehouse/member/edit?q=user&keywordMode=expanded&assetId=42",
    "/data-warehouse/new?q=user&keywordMode=expanded",
  ]) {
    const { assetRoute, query } = parseLocation(url);
    assert.equal(assetRoute.keywordMode, "expanded");
    const routes = { ...emptyRoutes, asset: assetRoute };
    const rebuilt = buildNavigationLocation({ module: "dwm", query, routes }).url;
    assert.equal(new URL(rebuilt, "http://localhost").searchParams.get("keywordMode"), "expanded");
    assert.deepEqual(parseLocation(rebuilt).assetRoute, assetRoute);
    assert.doesNotMatch(buildNavigationLocation({ module: "dwm", query: "  ", routes }).url, /keywordMode/);
    assert.doesNotMatch(buildNavigationLocation({ module: "report", query, routes }).url, /keywordMode/);
  }
  for (const params of ["keywordMode=expanded", "q=user", "q=user&keywordMode=unknown"]) {
    assert.equal(parseLocation("/data-warehouse?" + params).assetRoute.keywordMode, undefined);
  }
});

test("source field deep links preserve both stable asset and field identity", () => {
  const parsed = parseLocation("/data-warehouse/orders?assetId=42&fieldId=99");
  assert.deepEqual(parsed.assetRoute, {
    page: "detail",
    table: "orders",
    assetId: 42,
    fieldId: 99,
  });

  const built = buildNavigationLocation({
    module: "dwm",
    routes: { ...emptyRoutes, asset: parsed.assetRoute },
  });
  assert.equal(built.url, "/data-warehouse/orders?assetId=42&fieldId=99");
});

test("field links take precedence over a persisted DDL tab and require two valid IDs", () => {
  const path = "/data-warehouse/orders?";
  assert.equal(parseLocation(path + "assetId=42&fieldId=99&tab=ddl").assetDetailTab, "fields");
  for (const query of ["assetId=42&fieldId=", "assetId=42&fieldId=-1", "fieldId=99", "assetId=bad&fieldId=99"]) {
    assert.equal(parseLocation(path + query).module, "notFound");
  }
  assert.equal(parseLocation(path + "assetId=42&tab=ddl").assetDetailTab, "ddl");
});

test("legacy asset URLs stay valid and never invent an assetId", () => {
  const parsed = parseLocation("/data-warehouse/orders");
  assert.deepEqual(parsed.assetRoute, { page: "detail", table: "orders" });
  assert.equal(Object.prototype.hasOwnProperty.call(parsed.assetRoute, "assetId"), false);

  const invalid = parseLocation("/data-warehouse/orders?assetId=abc");
  assert.deepEqual(invalid.assetRoute, { page: "detail", table: "orders" });

  const zero = parseLocation("/data-warehouse/orders?assetId=0");
  assert.deepEqual(zero.assetRoute, { page: "detail", table: "orders" });
});

test("查看全部 group navigation keeps the keyword on the asset list URL", () => {
  const group = buildNavigationLocation({
    module: "dwm",
    routes: emptyRoutes,
    query: " 包裹数 ",
  });
  assert.deepEqual(group, {
    pathname: "/data-warehouse",
    search: "?q=%E5%8C%85%E8%A3%B9%E6%95%B0",
    url: "/data-warehouse?q=%E5%8C%85%E8%A3%B9%E6%95%B0",
  });
  assert.equal(
    parseLocation(group.url).query,
    "包裹数",
    "the asset list must reload with the same keyword",
  );

  const canonical = buildNavigationLocation({
    module: "dwm",
    routes: { ...emptyRoutes, asset: { page: "detail", table: "orders", assetId: 42 } },
    query: "包裹数",
  });
  assert.equal(canonical.url, "/data-warehouse/orders?q=%E5%8C%85%E8%A3%B9%E6%95%B0&assetId=42");
});

test("history policy distinguishes initial replace, pathname push, query replace, and no-op", () => {
  const common = { currentUrl: "/data-warehouse", currentPathname: "/data-warehouse" };

  assert.equal(resolveHistoryAction({ ...common, nextUrl: "/data-warehouse?q=orders", nextPathname: "/data-warehouse", historyReady: false }), "replace");
  assert.equal(resolveHistoryAction({ ...common, nextUrl: "/data-warehouse/orders", nextPathname: "/data-warehouse/orders", historyReady: true }), "push");
  assert.equal(resolveHistoryAction({ ...common, nextUrl: "/data-warehouse?q=orders", nextPathname: "/data-warehouse", historyReady: true }), "replace");
  assert.equal(resolveHistoryAction({ ...common, nextUrl: "/data-warehouse", nextPathname: "/data-warehouse", historyReady: true }), "noop");
  assert.equal(resolveHistoryAction({ ...common, nextUrl: "/portal", nextPathname: "/portal", historyReady: true, isPopstate: true }), "replace");
});

test("legacy paths resolve explicitly and unsupported paths do not become the portal", () => {
  assert.equal(parseLocation("/downstream-push").module, "push");
  assert.equal(parseLocation("/system-management/logs").systemRoute.page, "operation-logs");
  assert.equal(parseLocation("/system-management").systemRoute.page, "landing");
  for (const path of [
    "/unknown",
    "/portal/unknown",
    "/system-management/unknown",
    "/system-management/branding/extra",
    "/data-warehouse/table/unknown",
    "/data-warehouse/%FF",
    "/push/system/job/unknown",
  ]) {
    assert.equal(parseLocation(path).module, "notFound", path);
  }
});

test("incomplete readiness round-trips only on the four remediation lists", () => {
  for (const [path, key, route] of [
    ["/data-warehouse", "assetRoute", "asset"],
    ["/indicator-maintenance", "indicatorRoute", "indicator"],
    ["/report-assets", "reportRoute", "report"],
    ["/api-assets", "apiAssetRoute", "apiAsset"],
  ] as const) {
    const url = path + "?readiness=incomplete";
    const list = parseLocation(url);
    assert.equal(list[key].readiness, "incomplete");
    assert.equal(buildNavigationLocation({
      module: list.module, routes: { [route]: list[key] },
    }).url, url);
    for (const ignored of [path + "?readiness=other", path + "/ITEM?readiness=incomplete",
      path + "/ITEM/edit?readiness=incomplete", path]) {
      assert.equal(parseLocation(ignored)[key].readiness, undefined, ignored);
    }
    const detail = parseLocation(path + "/ITEM");
    assert.equal(buildNavigationLocation({
      module: detail.module, routes: { [route]: { ...detail[key], readiness: "incomplete" } },
    }).url, path + "/ITEM");
  }
});

test("governance keywords stay out of URLs and unknown nested paths are rejected", () => {
  assert.equal(buildNavigationLocation({ module: "governanceTodos", query: "internal note" }).url, "/governance-todos");
  assert.equal(parseLocation("/governance-todos?q=external").query, "");
  assert.equal(parseLocation("/governance-todos/edit").module, "notFound");
});

test("warehouse links preserve adjacent large IDs and reject an out-of-range field", () => {
  for (const id of ["9007199254740992", "9007199254740993"]) {
    const path = "/data-warehouse/orders?assetId=" + id + "&fieldId=9223372036854775807";
    const parsed = parseLocation(path);
    assert.equal(parsed.assetRoute?.assetId, id);
    assert.equal(parsed.assetRoute?.fieldId, "9223372036854775807");
    assert.equal(buildNavigationLocation({
      module: "dwm", routes: { ...emptyRoutes, asset: parsed.assetRoute },
    }).url, path);
  }
  assert.equal(parseLocation("/data-warehouse/orders?assetId=7&fieldId=9223372036854775808").module, "notFound");
});

test("navigation never serializes a rounded asset or field ID into a usable warehouse URL", () => {
  for (const ids of [{ assetId: 2 ** 53 }, { assetId: 7, fieldId: 2 ** 53 }]) {
    const built = buildNavigationLocation({
      module: "dwm",
      routes: { asset: { page: "detail", table: "orders", ...ids } },
    });
    assert.equal(built.url, "/data-warehouse");
  }
});

test("indicator filter round-trips all records, no assigned dimension and the literal all code independently", () => {
  for (const dimension of [null, "", "all", "mem", "constructor"]) {
    const { url } = buildNavigationLocation({
      module: "indicator",
      routes: { ...emptyRoutes, indicator: { page: "list", id: null, readiness: "incomplete" } },
      urlState: { indicator: { filter: { dimension, status: "enabled" } } },
    });
    assert.equal(new URL(url, "http://localhost").searchParams.get("dimension"), dimension);
    const parsed = parseLocation(url);
    assert.deepEqual(parsed.indicatorFilter, { dimension, status: "enabled" });
    assert.equal(parsed.indicatorRoute.readiness, "incomplete");
  }
});
