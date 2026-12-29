import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const apiAssetViewPath = fileURLToPath(
  new URL("./ApiAssetView.tsx", import.meta.url),
);
const indicatorEditorPath = fileURLToPath(
  new URL("../IndicatorEditor.tsx", import.meta.url),
);
const apiClientPath = fileURLToPath(
  new URL("../../api/apiAssets.ts", import.meta.url),
);
const assetReferenceSelectorPath = fileURLToPath(
  new URL("../common/AssetReferenceSelector.tsx", import.meta.url),
);

test("API asset editor reuses the binary status toggle for create and edit", async () => {
  const [apiAssetView, indicatorEditor] = await Promise.all([
    readFile(apiAssetViewPath, "utf8"),
    readFile(indicatorEditorPath, "utf8"),
  ]);

  assert.match(
    apiAssetView,
    /import \{[^}]*BinaryStatusToggle[^}]*\} from "\.\.\/common\/index\.ts"/,
  );
  assert.match(
    apiAssetView,
    /<BinaryStatusToggle\s+mode="status"\s+name="status"\s+value=\{form\.status\}/,
  );
  assert.match(
    apiAssetView,
    /onChange=\{\s*\(value\)\s*=>\s*set\(\s*"status",\s*typeof value === "boolean"/,
  );
  assert.doesNotMatch(
    apiAssetView,
    /<select className="sel" value=\{form\.status\}/,
  );
  assert.match(
    indicatorEditor,
    /<BinaryStatusToggle\s+mode="status"\s+value=\{form\.status\}/,
  );
});

test("API asset create and edit keep enabled/disabled payload values", async () => {
  const [apiAssetView, apiClient] = await Promise.all([
    readFile(apiAssetViewPath, "utf8"),
    readFile(apiClientPath, "utf8"),
  ]);

  assert.match(apiAssetView, /status: "enabled"/);
  assert.match(apiAssetView, /apiAssetFormIssues\(/);
  assert.match(apiAssetView, /focusApiAssetField\(firstInvalidField\)/);
  assert.match(apiAssetView, /data-api-asset-field=\{key\}/);
  assert.doesNotMatch(apiAssetView, /disabled=\{!form\.downstreamSystemId\}/);
  assert.match(apiClient, /body:\s*payload/);
  assert.match(apiClient, /body:\s*\{\s*status\s*\}/);
});

test("related asset pickers expose stable search accessible names", async () => {
  const assetReferenceSelector = await readFile(
    assetReferenceSelectorPath,
    "utf8",
  );

  const view = await readFile(apiAssetViewPath, "utf8");
  assert.match(assetReferenceSelector, /const searchLabel = t\("shared\.searchFor", \{ title \}\)/);
  assert.match(assetReferenceSelector, /aria-label=\{searchLabel\}/);
  assert.match(assetReferenceSelector, /title=\{t\("shared\.relatedTables"\)\}/);
  assert.match(assetReferenceSelector, /title=\{t\("shared\.relatedIndicators"\)\}/);
  assert.match(assetReferenceSelector, /<input value=\{searchValue\} disabled=\{disabled\}/);
  assert.match(view, /<AssetReferenceSelector\s+disabled=\{saving\}/);
  assert.match(view, /<AssetReferenceSummary selectedTables=\{relations.tables\}/);
});
