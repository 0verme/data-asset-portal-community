import assert from "node:assert/strict";
import test from "node:test";
import { getRootDetail, normalizeCollection } from "../api/root.ts";
import { changeLanguage, i18nReady } from "../i18n/index.ts";
import { rootErrorMessage } from "./rootErrors.ts";

test("the same root failure renders in the active language while server text stays verbatim", async () => {
  await i18nReady;
  const abbr = "示例 & {{name}}";
  const missing = await getRootDetail(abbr).catch((error: unknown) => error);
  const backend = new Error(`词根不存在：${abbr}`);
  const resolveToast = () => rootErrorMessage(null, "saveFailed");

  for (const lng of ["zh-CN", "en-US", "zh-CN"] as const) {
    await changeLanguage(lng);
    assert.equal(rootErrorMessage(missing, "detailFailed"), lng === "en-US"
      ? `Root not found: ${abbr}` : `词根不存在：${abbr}`);
    assert.equal(rootErrorMessage(backend, "detailFailed"), backend.message);
    assert.equal(resolveToast(), lng === "en-US" ? "Could not save the root." : "保存词根失败。");
  }
});

test("a malformed root list retains its contract failure and has a localized explanation", async () => {
  await i18nReady;
  try {
    await changeLanguage("en-US");
    assert.throws(() => normalizeCollection({ data: [] }), (error: unknown) =>
      error instanceof Error && rootErrorMessage(error, "loadFailed") ===
        "Invalid root list response. Expected an array or an items array.");
  } finally {
    await changeLanguage("zh-CN");
  }
});
