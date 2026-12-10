import assert from "node:assert/strict";
import test from "node:test";

import {
  DEFAULT_LANGUAGE,
  LANGUAGE_STORAGE_KEY,
  normalizeLanguage,
  persistLanguagePreference,
  resolveInitialLanguage,
  resolveEntryLanguage,
} from "./locale.ts";

const storage = (value: string | null, onWrite?: (key: string, next: string) => void) => ({
  getItem: (key: string) => key === LANGUAGE_STORAGE_KEY ? value : null,
  setItem: (key: string, next: string) => onWrite?.(key, next),
});

test("language resolution supports only the two exact locales and defaults safely to Chinese", () => {
  assert.equal(normalizeLanguage("en-US"), "en-US");
  for (const invalid of ["en", "en-GB", "zh", "fr-FR", "", null, undefined, 3]) {
    assert.equal(normalizeLanguage(invalid), DEFAULT_LANGUAGE);
  }
  assert.equal(resolveInitialLanguage(() => storage("en-US")), "en-US");
  assert.equal(resolveInitialLanguage(() => storage("invalid")), DEFAULT_LANGUAGE);
  assert.equal(resolveInitialLanguage(() => null), DEFAULT_LANGUAGE);
});

test("unavailable or throwing storage degrades without throwing", () => {
  assert.equal(resolveInitialLanguage(() => { throw new Error("storage blocked"); }), DEFAULT_LANGUAGE);
  assert.equal(resolveInitialLanguage(() => ({
    getItem: () => { throw new Error("storage blocked"); },
    setItem: () => { throw new Error("storage blocked"); },
  })), DEFAULT_LANGUAGE);
  assert.doesNotThrow(() => persistLanguagePreference("en-US", () => { throw new Error("storage blocked"); }));
  assert.doesNotThrow(() => persistLanguagePreference("zh-CN", () => ({
    getItem: () => null,
    setItem: () => { throw new Error("storage blocked"); },
  })));
});

test("entry links accept only one exact supported locale and retain it in this tab", () => {
  const cache = new Map<string, string>();
  const tab = { getItem: (key: string) => cache.get(key) ?? null, setItem: cache.set.bind(cache) };
  const resolve = (query: string) => resolveEntryLanguage(new URL(`https://demo.example/${query}`), tab);
  assert.equal(resolve("?lang=en"), undefined);
  assert.equal(resolve("?lang=en-US&lang=zh-CN"), undefined);
  assert.equal(resolve("?assetId=22&lang=en-US#fields"), "en-US");
  assert.equal(resolve(""), "en-US");
  assert.equal(resolve("?lang=invalid"), "en-US");
  assert.equal(resolve("?lang=zh-CN"), "zh-CN");
  assert.equal(cache.has(LANGUAGE_STORAGE_KEY), false);
});

test("explicit entry language works even when session storage is denied", () => {
  const denied = () => { throw new Error("storage blocked"); };
  const tab = { getItem: denied, setItem: denied };
  assert.equal(resolveEntryLanguage(new URL("https://demo.example/?lang=en-US"), tab), "en-US");
  assert.equal(resolveEntryLanguage(new URL("https://demo.example/?lang=unknown"), tab), undefined);
});

test("language preference persistence uses its own storage key", () => {
  let written: [string, string] | undefined;
  persistLanguagePreference("en-US", () => storage(null, (key, value) => { written = [key, value]; }));
  assert.deepEqual(written, [LANGUAGE_STORAGE_KEY, "en-US"]);
  assert.equal(LANGUAGE_STORAGE_KEY, "dap-language");
});
