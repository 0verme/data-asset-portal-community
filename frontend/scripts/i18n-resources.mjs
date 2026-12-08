import { isDeepStrictEqual } from "node:util";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import ts from "typescript";

export const locales = ["zh-CN", "en-US"];
const pluralSuffix = /_(ordinal_)?(zero|one|two|few|many|other)$/u;
const interpolation = /\{\{(-\s*)?\s*([\w.]+)\s*(?:,\s*[^{}]+)?\}\}/gu;

export function parseUniqueJson(filename, source) {
  const value = JSON.parse(source);
  const tree = ts.parseJsonText(filename, source);
  function check(node) {
    if (ts.isObjectLiteralExpression(node)) {
      const keys = new Set();
      for (const { name } of node.properties) {
        if (keys.has(name.text)) throw new Error(`${filename}: duplicate key "${name.text}"`);
        keys.add(name.text);
      }
    }
    ts.forEachChild(node, check);
  }
  check(tree);
  return value;
}

function flatten(value, path) {
  if (typeof value === "string" && value.trim()) return [[path, value]];
  if (!value || typeof value !== "object" || Array.isArray(value) || !Object.keys(value).length) {
    throw new Error(`${path || "<root>"}: expected a nonempty message or object`);
  }
  return Object.entries(value).flatMap(([key, child]) => {
    if (!key || key.includes(".")) throw new Error(`${path}: invalid key "${key}"`);
    return flatten(child, path ? `${path}.${key}` : key);
  });
}

function variables(message) {
  const values = new Set();
  const remainder = message.replace(interpolation, (_, raw, name) => {
    values.add(raw ? `-${name}` : name);
    return "";
  });
  if (/\{\{|\}\}/u.test(remainder)) throw new Error(`invalid interpolation in ${message}`);
  return [...values].sort();
}

function messageGroups(bundle, locale, namespace) {
  const groups = new Map();
  for (const [key, message] of flatten(bundle, "")) {
    const suffix = key.match(pluralSuffix);
    const base = suffix ? key.slice(0, -suffix[0].length) : key;
    const type = suffix?.[1] ? "ordinal" : "cardinal";
    const groupKey = type === "ordinal" ? `${base}_ordinal` : base;
    if (!groups.has(groupKey)) groups.set(groupKey, new Map());
    groups.get(groupKey).set(suffix?.[2] || "", variables(message));
  }
  for (const [key, forms] of groups) {
    if (forms.size === 1 && forms.has("")) continue;
    const type = key.endsWith("_ordinal") ? "ordinal" : "cardinal";
    const required = new Intl.PluralRules(locale, { type }).resolvedOptions().pluralCategories;
    const unexpected = [...forms.keys()].filter(form => !required.includes(form)
      && !(form === "zero" && type === "cardinal"));
    const missing = required.filter(form => !forms.has(form));
    if (unexpected.length || missing.length) {
      throw new Error(`${locale}/${namespace}:${key} invalid plural forms (missing: ${missing}; unexpected: ${unexpected.map(form => JSON.stringify(form))})`);
    }
    const reference = forms.get("other");
    for (const [form, names] of forms) {
      const mayOmitCount = (form === "one" || form === "zero") && !names.includes("count");
      const expected = mayOmitCount ? reference.filter(name => name !== "count") : reference;
      if (!isDeepStrictEqual(names, expected)) {
        throw new Error(`${locale}/${namespace}:${key}_${form} interpolation differs from _other`);
      }
    }
  }
  return groups;
}

export function validatePair(namespace, zh, en) {
  const left = messageGroups(zh, "zh-CN", namespace);
  const right = messageGroups(en, "en-US", namespace);
  for (const key of new Set([...left.keys(), ...right.keys()])) {
    const source = left.get(key);
    const target = right.get(key);
    if (!source || !target || source.has("") !== target.has("")) {
      throw new Error(`${namespace}:${key} missing semantic key or plural variant group`);
    }
    const representative = source.has("") ? "" : "other";
    if (!isDeepStrictEqual(source.get(representative), target.get(representative))) {
      throw new Error(`${namespace}:${key} interpolation differs between locales`);
    }
  }
  return left.size;
}

export function loadBundles(directory) {
  const entries = readdirSync(directory, { withFileTypes: true });
  if (!isDeepStrictEqual(entries.map(entry => entry.name).sort(), [...locales].sort())
      || entries.some(entry => !entry.isDirectory())) {
    throw new Error(`${directory}: expected exactly ${locales.join(", ")} directories`);
  }
  return Object.fromEntries(locales.map(locale => {
    const localePath = join(directory, locale);
    const files = readdirSync(localePath, { withFileTypes: true });
    if (!files.length || files.some(entry => !entry.isFile() || !/^[\w-]+\.json$/u.test(entry.name))) {
      throw new Error(`${localePath}: expected namespace JSON files`);
    }
    return [locale, Object.fromEntries(files.map(({ name }) => {
      const file = join(localePath, name);
      return [name.slice(0, -5), parseUniqueJson(file, readFileSync(file, "utf8"))];
    }))];
  }));
}

export function verifyBundles(bundles, i18n) {
  const names = Object.keys(bundles["zh-CN"]).sort();
  if (!isDeepStrictEqual(names, Object.keys(bundles["en-US"]).sort())) {
    throw new Error("Locale namespace files differ");
  }
  if (!isDeepStrictEqual(names, [...i18n.options.ns].sort())
      || !isDeepStrictEqual(bundles, i18n.services.resourceStore.data)) {
    throw new Error("Discovered namespace files do not match the registered i18next bundles");
  }
  if (!isDeepStrictEqual(i18n.services.languageUtils.getFallbackCodes(i18n.options.fallbackLng, "en-US"), ["zh-CN"])) {
    throw new Error("English must fall back to zh-CN");
  }
  return names.reduce((total, name) => total + validatePair(name, bundles["zh-CN"][name], bundles["en-US"][name]), 0);
}
