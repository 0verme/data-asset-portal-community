export const SUPPORTED_LANGUAGES = ["zh-CN", "en-US"] as const;
export type SupportedLanguage = (typeof SUPPORTED_LANGUAGES)[number];
export const DEFAULT_LANGUAGE: SupportedLanguage = "zh-CN";
export const LANGUAGE_STORAGE_KEY = "dap-language";
const ENTRY_LANGUAGE_KEY = "dap-entry-language";
const ENTRY_LANGUAGE_PARAM = "lang";

export interface LanguageStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export function normalizeLanguage(value: unknown): SupportedLanguage {
  return value === "en-US" ? "en-US" : DEFAULT_LANGUAGE;
}

function getBrowserStorage(): LanguageStorage | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

export function resolveInitialLanguage(
  getStorage: () => LanguageStorage | null = getBrowserStorage,
): SupportedLanguage {
  try {
    return normalizeLanguage(getStorage()?.getItem(LANGUAGE_STORAGE_KEY));
  } catch {
    return DEFAULT_LANGUAGE;
  }
}

function readEntryLanguage(values: readonly string[]): SupportedLanguage | undefined {
  return values.length === 1 && SUPPORTED_LANGUAGES.find(language => language === values[0]) || undefined;
}

export function resolveEntryLanguage(
  url: URL,
  storage: Pick<Storage, "getItem" | "setItem">,
): SupportedLanguage | undefined {
  const values = url.searchParams.getAll(ENTRY_LANGUAGE_PARAM);
  const explicit = readEntryLanguage(values);
  if (explicit) {
    try { storage.setItem(ENTRY_LANGUAGE_KEY, explicit); } catch { /* This document can still honor the link. */ }
    return explicit;
  }
  try {
    const remembered = storage.getItem(ENTRY_LANGUAGE_KEY);
    return remembered ? readEntryLanguage([remembered]) : undefined;
  } catch { return undefined; }
}

export function resolveBrowserLanguage(): SupportedLanguage {
  if (typeof window === "undefined") return resolveInitialLanguage();
  const url = new URL(window.location.href);
  // Read the query even when access to the storage property itself is denied.
  const storage = {
    getItem: (key: string) => window.sessionStorage.getItem(key),
    setItem: (key: string, value: string) => window.sessionStorage.setItem(key, value),
  };
  const language = resolveEntryLanguage(url, storage);
  if (url.searchParams.has(ENTRY_LANGUAGE_PARAM)) {
    url.searchParams.delete(ENTRY_LANGUAGE_PARAM);
    window.history.replaceState(window.history.state, "", url);
  }
  return language ?? resolveInitialLanguage();
}

export function clearEntryLanguage(): void {
  if (typeof window === "undefined") return;
  try { window.sessionStorage.removeItem(ENTRY_LANGUAGE_KEY); } catch { /* Storage may be unavailable. */ }
}

export function persistLanguagePreference(
  language: SupportedLanguage,
  getStorage: () => LanguageStorage | null = getBrowserStorage,
): void {
  try {
    getStorage()?.setItem(LANGUAGE_STORAGE_KEY, language);
  } catch {
    // Language remains active for this session when storage is unavailable.
  }
}
