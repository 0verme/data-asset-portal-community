import assert from "node:assert/strict";
import test from "node:test";

import { MANUAL_CODE_TABLES } from "../../data/manualCodeTables.ts";
import { getManualCodeTableFacetCounts } from "./manualCodeTableFacets.ts";

const STYLES = [
  { value: "enum" },
  { value: "dim" },
  { value: "status" },
  { value: "map" },
  { value: "custom" },
] as const;

test("manual code-table fixtures use supported style facet values", () => {
  const supportedStyles = new Set<string>(STYLES.map((style) => style.value));
  for (const item of MANUAL_CODE_TABLES) {
    assert.ok(supportedStyles.has(item.style), `${item.tableCode} uses unsupported style ${item.style}`);
  }
});

test("facet counts apply search and peer filters while ignoring their own selection", () => {
  const all = getManualCodeTableFacetCounts(MANUAL_CODE_TABLES, STYLES, "", "", "");
  assert.equal(all.styleTotal, 11);
  assert.deepEqual(all.styles, { enum: 5, dim: 2, status: 1, map: 2, custom: 1 });
  assert.equal(all.statusTotal, 11);
  assert.deepEqual(all.statuses, { enabled: 10, disabled: 1 });

  const disabledOnly = getManualCodeTableFacetCounts(
    MANUAL_CODE_TABLES,
    STYLES,
    "",
    "",
    "disabled",
  );
  assert.equal(disabledOnly.styleTotal, 1);
  assert.deepEqual(disabledOnly.styles, { enum: 0, dim: 0, status: 0, map: 1, custom: 0 });

  const statusStyle = getManualCodeTableFacetCounts(
    MANUAL_CODE_TABLES,
    STYLES,
    "",
    "map",
    "",
  );
  assert.equal(statusStyle.statusTotal, 2);
  assert.deepEqual(statusStyle.statuses, { enabled: 1, disabled: 1 });

  const searched = getManualCodeTableFacetCounts(
    MANUAL_CODE_TABLES,
    STYLES,
    "DELIVERY_MODE",
    "",
    "",
  );
  assert.equal(searched.styleTotal, 1);
  assert.equal(searched.styles["map"], 1);
  assert.equal(searched.statusTotal, 1);
  assert.deepEqual(searched.statuses, { enabled: 0, disabled: 1 });
});
