import i18next from "i18next";
import { initReactI18next } from "react-i18next";

import apiAssetEn from "./locales/en-US/apiAsset.json" with { type: "json" };
import authEn from "./locales/en-US/auth.json" with { type: "json" };
import commonEn from "./locales/en-US/common.json" with { type: "json" };
import dictionaryEn from "./locales/en-US/dictionary.json" with { type: "json" };
import fieldMappingEn from "./locales/en-US/fieldMapping.json" with { type: "json" };
import governanceTodosEn from "./locales/en-US/governanceTodos.json" with { type: "json" };
import indicatorEn from "./locales/en-US/indicator.json" with { type: "json" };
import lineageEn from "./locales/en-US/lineage.json" with { type: "json" };
import manualGovernanceEn from "./locales/en-US/manualGovernance.json" with { type: "json" };
import navigationEn from "./locales/en-US/navigation.json" with { type: "json" };
import pushEn from "./locales/en-US/push.json" with { type: "json" };
import reportEn from "./locales/en-US/report.json" with { type: "json" };
import upstreamEn from "./locales/en-US/upstream.json" with { type: "json" };
import warehouseEn from "./locales/en-US/warehouse.json" with { type: "json" };
import apiAssetZh from "./locales/zh-CN/apiAsset.json" with { type: "json" };
import authZh from "./locales/zh-CN/auth.json" with { type: "json" };
import commonZh from "./locales/zh-CN/common.json" with { type: "json" };
import dictionaryZh from "./locales/zh-CN/dictionary.json" with { type: "json" };
import fieldMappingZh from "./locales/zh-CN/fieldMapping.json" with { type: "json" };
import governanceTodosZh from "./locales/zh-CN/governanceTodos.json" with { type: "json" };
import indicatorZh from "./locales/zh-CN/indicator.json" with { type: "json" };
import lineageZh from "./locales/zh-CN/lineage.json" with { type: "json" };
import manualGovernanceZh from "./locales/zh-CN/manualGovernance.json" with { type: "json" };
import navigationZh from "./locales/zh-CN/navigation.json" with { type: "json" };
import pushZh from "./locales/zh-CN/push.json" with { type: "json" };
import reportZh from "./locales/zh-CN/report.json" with { type: "json" };
import upstreamZh from "./locales/zh-CN/upstream.json" with { type: "json" };
import warehouseZh from "./locales/zh-CN/warehouse.json" with { type: "json" };

import {
  clearEntryLanguage,
  DEFAULT_LANGUAGE,
  normalizeLanguage,
  persistLanguagePreference,
  resolveBrowserLanguage,
  type SupportedLanguage,
} from "./locale.ts";

export { DEFAULT_LANGUAGE, LANGUAGE_STORAGE_KEY, SUPPORTED_LANGUAGES, normalizeLanguage, resolveInitialLanguage } from "./locale.ts";
export type { SupportedLanguage } from "./locale.ts";

export const i18n = i18next.createInstance();

const resources = {
  "zh-CN": { common: commonZh, dictionary: dictionaryZh, fieldMapping: fieldMappingZh, lineage: lineageZh, navigation: navigationZh, auth: authZh, warehouse: warehouseZh, indicator: indicatorZh, report: reportZh, apiAsset: apiAssetZh, upstream: upstreamZh, push: pushZh, manualGovernance: manualGovernanceZh, governanceTodos: governanceTodosZh },
  "en-US": { common: commonEn, dictionary: dictionaryEn, fieldMapping: fieldMappingEn, lineage: lineageEn, navigation: navigationEn, auth: authEn, warehouse: warehouseEn, indicator: indicatorEn, report: reportEn, apiAsset: apiAssetEn, upstream: upstreamEn, push: pushEn, manualGovernance: manualGovernanceEn, governanceTodos: governanceTodosEn },
} as const;

function syncDocumentLanguage(language: string): void {
  if (typeof document === "undefined") return;
  const locale = normalizeLanguage(language);
  document.documentElement.lang = locale;
  document.title = i18n.t("app.documentTitle", { ns: "common", lng: locale });
}

i18n.on("languageChanged", syncDocumentLanguage);

export const i18nReady = i18n
  .use(initReactI18next)
  .init({
    resources,
    lng: resolveBrowserLanguage(),
    fallbackLng: DEFAULT_LANGUAGE,
    supportedLngs: ["zh-CN", "en-US"],
    load: "currentOnly",
    ns: ["common", "navigation", "auth", "warehouse", "lineage", "dictionary", "fieldMapping", "indicator", "report", "apiAsset", "upstream", "push", "manualGovernance", "governanceTodos"],
    defaultNS: "common",
    returnNull: false,
    saveMissing: false,
    interpolation: { escapeValue: false },
    parseMissingKeyHandler: (_key, defaultValue) => typeof defaultValue === "string" ? defaultValue : "",
    react: { useSuspense: false },
  })
  .then(() => {
    syncDocumentLanguage(i18n.resolvedLanguage || i18n.language);
  });

export async function changeLanguage(value: unknown): Promise<SupportedLanguage> {
  const language = normalizeLanguage(value);
  await i18n.changeLanguage(language);
  persistLanguagePreference(language);
  clearEntryLanguage();
  return language;
}
