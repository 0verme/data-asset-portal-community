import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import test from "node:test";

const src = fileURLToPath(new URL("..", import.meta.url));
const read = (relativePath: string) => readFile(`${src}/${relativePath}`, "utf8");

test("remote auth bootstrap treats /auth/me 401 as anonymous public-catalog access", async () => {
  const [app, search, moduleContent, moduleSidebar, mappingSidebar, pagedOptions] = await Promise.all([
    read("App.tsx"),
    read("components/SearchPortalPage.tsx"),
    read("components/app/ModuleContent.tsx"),
    read("components/app/ModuleSidebar.tsx"),
    read("components/sidebar/MappingSidebar.tsx"),
    read("hooks/usePagedOptions.ts"),
  ]);

  assert.match(app, /businessAccessReady = \(!isDbAuthMode\(\) \|\| authReady\) && publicCatalogConfigReady/);
  assert.match(app, /catalogAccessDisabled = publicCatalogConfig\.profile === "disabled" && !auth\.user/);
  assert.match(app, /navMenus = getNavigationMenusForAuth\(navMenuSnapshot, navigationAuthKey\)/);
  assert.match(app, /if \(!catalogDataAccessReady\)\s*\{\s*navMenuRequestRef\.current \+= 1;\s*setNavMenuSnapshot\(\{ authKey: navigationAuthKey, menus: \[\] \}\)/);
  assert.match(app, /loadMenus\(navigationAuthKey\)/);
  assert.match(app, /catalogDataAccessReady = businessAccessReady && !catalogAccessDisabled/);
  assert.match(moduleSidebar, /catalogAccessReady=\{catalogDataAccessReady\}/);
  assert.match(mappingSidebar, /usePagedOptions\(\{\s*active: catalogAccessReady,/);
  assert.match(pagedOptions, /if \(!active\)\s*\{\s*setResponse\(null\)/);
  assert.match(pagedOptions, /const ready = active &&/);
  assert.match(pagedOptions, /controller\.abort\(\)/);
  assert.match(pagedOptions, /retry: \(\) => setRetry/);
  assert.match(search, /publicAccessReady = true/);
  assert.doesNotMatch(search, /请先登录后搜索/);
  assert.doesNotMatch(moduleContent, /AuthenticatedBusinessPrompt/);
  assert.match(moduleContent, /publicAccessReady=\{context\.businessAccessReady\}/);
  assert.match(moduleContent, /access\.catalogDisabledTitle/);
});

test("catalog readiness gates API asset and root detail/candidate requests", async () => {
  const [apiAssetModule, apiAssetView, rootModule, rootView] = await Promise.all([
    read("hooks/useApiAssetModule.ts"),
    read("components/views/ApiAssetView.tsx"),
    read("hooks/useRootModule.ts"),
    read("components/views/RootView.tsx"),
  ]);

  assert.match(apiAssetModule, /if \(!active \|\| !\['view', 'edit'\]\.includes\(route\.page\) \|\| !code\)/);
  assert.match(apiAssetModule, /\[active, route\.code, route\.page\]/);
  assert.match(apiAssetView, /route\.page === "list" && apiAsset\.loading/);
  assert.match(apiAssetView, /route\.page === "list" && apiAsset\.error/);
  assert.match(rootView, /rootRoute\.page === "library" && rootLoading/);
  assert.match(rootView, /rootRoute\.page === "library" && rootError/);
  assert.match(rootModule, /if \(!active \|\| !\['edit', 'detail'\]\.includes\(rootRoute\.page\) \|\| !abbr\)/);
  assert.match(rootModule, /\[active, rootRoute\.abbr, rootRoute\.page\]/);
  assert.doesNotMatch(rootModule, /getRoots\(|getRootAbbreviations\(|lookupRoots\(/);
  assert.match(rootView, /if \(!canEdit && rootRoute\.page !== "library" && rootRoute\.page !== "detail"\)[\s\S]*?return[\s\S]*?if \(rootRoute\.page === "import"\)[\s\S]*?<RootImport/);
  const lookup = await read("hooks/useRootImportLookup.ts");
  assert.match(lookup, /if \(!request\.key\) return;/);
  assert.match(lookup, /controller\.abort\(\)/);
});

test("anonymous UI exposes catalog actions only and keeps write controls permission-gated", async () => {
  const sources = await Promise.all([
    read("components/views/AssetView.tsx"),
    read("components/IndicatorPage.tsx"),
    read("components/report/ReportList.tsx"),
    read("components/views/ApiAssetView.tsx"),
    read("components/views/UpstreamView.tsx"),
    read("components/views/PushView.tsx"),
    read("components/RootPages.tsx"),
  ]);

  for (const source of sources) assert.match(source, /canEdit/);
  const gatedButton = /canEdit\s*\?\s*\(?\s*<(?:button|Button)/;
  assert.match(sources[0], gatedButton);
  assert.match(sources[1], gatedButton);
  assert.match(sources[2], gatedButton);
  assert.match(sources[3], gatedButton);
  assert.match(sources[4], /onNew=\{\s*canEdit\s*\?/);
  assert.match(sources[5], gatedButton);
  assert.match(sources[6], gatedButton);
});

test("anonymous CSV export stays hidden unless the server explicitly enables it", async () => {
  const [moduleContent, codeTables, mappings, codeSidebar, mappingSidebar, mappingApi, codeTableApi, codeTableHook] = await Promise.all([
    read("components/app/ModuleContent.tsx"),
    read("components/ManualCodeTablePage.tsx"),
    read("components/FieldMappingPage.tsx"),
    read("components/sidebar/ManualCodeTableSidebar.tsx"),
    read("components/sidebar/MappingSidebar.tsx"),
    read("api/fieldMapping.ts"),
    read("api/manualCodeTables.ts"),
    read("hooks/useManualCodeTableModule.ts"),
  ]);

  assert.match(moduleContent, /catalogExportEnabled/);
  assert.match(codeTables, /canExport \? <(?:button|Button)/);
  assert.match(mappings, /canExport \? <(?:button|Button)/);
  assert.match(codeSidebar, /canExport\s*\?/);
  assert.match(mappingSidebar, /getFieldMappingSourceSystems/);
  assert.match(mappingSidebar, /aria-label=\{t\("sidebar\.title"\)\}/);
  assert.doesNotMatch(mappingSidebar, /查询说明|筛选建议/);
  assert.match(mappingApi, /field-mappings\/export/);
  assert.match(codeTableApi, /manual-code-tables\/export/);
  assert.match(codeTableHook, /exportManualCodeTablesCsv/);
});

test("public push mock projection retains contacts but omits connection fields", async () => {
  const source = await read("api/push.ts");
  assert.doesNotMatch(source, /host: system\.host/);
  assert.doesNotMatch(source, /account: system\.account/);
  assert.match(source, /downstreamContact: system\.downstreamContact/);
  assert.match(source, /dataDeveloperContact: system\.dataDeveloperContact/);
  assert.match(source, /fields: clone\(job\.fields \|\| \[\]\)/);
});
