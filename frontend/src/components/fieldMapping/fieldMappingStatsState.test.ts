import assert from "node:assert/strict";
import test from "node:test";

import {
  fieldMappingStatDisplayValue,
  fieldMappingStatsHintKey,
} from "./fieldMappingStatsState.ts";

test("field mapping stats distinguish real zero from unknown, loading, and error", () => {
  assert.equal(fieldMappingStatDisplayValue(0, "ready"), 0);
  assert.equal(fieldMappingStatDisplayValue(undefined, "unknown"), "—");
  assert.equal(fieldMappingStatDisplayValue(undefined, "loading"), "…");
  assert.equal(fieldMappingStatDisplayValue(undefined, "error"), "—");
  assert.equal(fieldMappingStatsHintKey("unknown"), "stats.waiting");
  assert.equal(fieldMappingStatsHintKey("loading"), "stats.loading");
  assert.equal(fieldMappingStatsHintKey("error"), "stats.error");
  assert.equal(fieldMappingStatsHintKey("ready"), null);
});
