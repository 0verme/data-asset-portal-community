import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (relativePath: string) => readFileSync(new URL(relativePath, import.meta.url), "utf8");
const controls = read("./components/fieldMapping/FieldMappingControls.tsx");
const page = read("./components/FieldMappingPage.tsx");
const lineage = read("./components/LineagePage.tsx");
const wideTable = read("./components/fieldMapping/FieldMappingWideTable.tsx");

test("field mapping query keeps four text filters and the native empty-comment condition", () => {
  assert.match(controls, /import \{ Button, IconButton, Input, Tooltip \} from "\.\.\/\.\.\/ui\/index\.ts"/);
  assert.equal((controls.match(/<Input/g) ?? []).length, 4);
  assert.equal((controls.match(/<Button/g) ?? []).length, 3, "query, reset, and discard pending edits");
  assert.match(controls, /<Button className="fm-discard"[^>]+onClick=\{onDiscard\}/);
  assert.match(controls, /<IconButton[\s\S]*?onRemove\(key\)/);
  assert.equal((controls.match(/<Select/g) ?? []).length, 0);
  assert.equal((controls.match(/<select/g) ?? []).length, 1, "only emptyComment remains native");
  assert.equal((controls.match(/<button/g) ?? []).length, 2, "collapse and help triggers stay native");
  assert.match(controls, /aria-label=\{t\("filters\.helpLabel"\)\}/);
  assert.match(controls, /filters\.sourceTable[\s\S]*filters\.sourceField[\s\S]*filters\.targetTable[\s\S]*filters\.targetField/);
  assert.doesNotMatch(controls, /onChange\("srcSystem"\)|onChange\("sourceSystemId"\)/);
  assert.match(controls, /<option value="">\{t\("filters\.all"\)\}/);
  assert.match(controls, /<option value="yes">\{t\("filters\.commentEmpty"\)\}/);
  assert.match(controls, /<option value="no">\{t\("filters\.commentPresent"\)\}/);
  assert.doesNotMatch(page, /setDraftSourceSystem/);
});

test("field mapping page uses adapters for actions and pagination", () => {
  assert.match(page, /import \{ Button, DropdownMenu, TablePagination \} from "\.\.\/ui\/index\.ts"/);
  assert.match(page, /<DropdownMenu\.Trigger\s+render=\{<Button\b/);
  assert.equal((page.match(/<Button/g) ?? []).length, 9, "including the source label retry");
  assert.match(page, /<Button\b[^>]*onClick=\{currentSource\.retry\}/);
  assert.equal((page.match(/<Select<string>/g) ?? []).length, 0);
  assert.match(page, /<TablePagination[\s\S]*?pageSizeOptions=\{FIELD_MAPPING_PAGE_SIZE_OPTIONS\}/);
  assert.equal((page.match(/<button/g) ?? []).length, 1, "dimension tabs stay native");
});

test("lineage toolbar uses adapters around the shared canvas", () => {
  assert.match(lineage, /import \{ Button, IconButton, Input, Select \} from "\.\.\/ui\/index\.ts"/);
  assert.equal((lineage.match(/<Select<string>/g) ?? []).length, 2, "view and depth retain DAP Select");
  assert.match(lineage, /role="radiogroup" aria-label=\{t\("directionLabel"\)\}/);
  assert.match(lineage, /<input\s+type="radio"\s+name="lineage-direction"/);
  assert.equal((lineage.match(/<Input/g) ?? []).length, 1);
  assert.equal((lineage.match(/<Button/g) ?? []).length, 14);
  assert.equal((lineage.match(/<IconButton/g) ?? []).length, 1, "clear search has an accessible icon button");
  assert.equal((lineage.match(/<button/g) ?? []).length, 1, "candidate list uses native buttons");
  const assets = read("./components/lineage/LineageAssets.tsx");
  assert.equal((assets.match(/<button/g) ?? []).length, 1, "subgraph list uses native buttons");
  assert.match(assets, /<Input ref=/);
  assert.match(lineage, /<LineageCanvas/);
  assert.doesNotMatch(lineage, /from "@cloudflare\/kumo\//);
});

test("wide table keeps its own layout implementation", () => {
  assert.doesNotMatch(wideTable, /<Input|<Select|<Button/);
  assert.match(wideTable, /fm-table/);
});
