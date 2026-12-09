import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";

import fieldMappingEn from "./i18n/locales/en-US/fieldMapping.json" with { type: "json" };
import fieldMappingZh from "./i18n/locales/zh-CN/fieldMapping.json" with { type: "json" };

const SRC = path.resolve(import.meta.dirname);
const read = (relativePath: string) => fs.readFileSync(path.join(SRC, relativePath), "utf8");

test("#671: AuthBar renders a loading placeholder instead of the login button while authReady is false", () => {
  const authControls = read("components/AuthControls.tsx");
  const appHeader = read("components/app/AppHeader.tsx");
  const app = read("App.tsx");

  assert.match(authControls, /if \(!authReady && !auth\.user\)/);
  assert.match(authControls, /authbar-skeleton/);
  assert.match(appHeader, /authReady\?: boolean/);
  assert.match(appHeader, /authReady=\{authReady\}/);
  assert.match(app, /authReady=\{authReady\}/);
});

test("#671: Sidebars suppress initial 0 counts while loading", () => {
  const filterGroup = read("components/sidebar/common/SidebarFilterGroup.tsx");
  const indicatorSidebar = read("components/sidebar/IndicatorSidebar.tsx");
  const codeTableSidebar = read("components/sidebar/ManualCodeTableSidebar.tsx");
  const lineageSidebar = read("components/sidebar/LineageAssetSidebar.tsx");

  assert.match(filterGroup, /count-skeleton/);
  assert.match(indicatorSidebar, /isInitialLoading/);
  assert.match(codeTableSidebar, /isInitialLoading/);
  assert.match(lineageSidebar, /loading = false/);
});

test("#671: ModuleReadiness renders excluded-disabled reconciliation note and FieldMappingControls separates field vs table coverage", () => {
  const moduleReadiness = read("components/sidebar/common/ModuleReadiness.tsx");
  const fieldMappingControls = read("components/fieldMapping/FieldMappingControls.tsx");

  assert.match(moduleReadiness, /excludedDisabledCount/);
  assert.match(moduleReadiness, /readiness\.excludedDisabled/);
  assert.match(fieldMappingControls, /t\("stats\.coverage", \{ value: stats\.coverage \}\)/);
  assert.match(fieldMappingControls, /t\("stats\.configCoverage", \{ value: stats\.tableConfigCoverage \}\)/);
  assert.match(fieldMappingZh.stats.coverage, /字段粒度/);
  assert.match(fieldMappingZh.stats.configCoverage, /表粒度/);
  assert.match(fieldMappingEn.stats.coverage, /registered fields/i);
  assert.match(fieldMappingEn.stats.configCoverage, /all source tables/i);
});
