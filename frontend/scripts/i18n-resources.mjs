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
  if (!bundle || typeof bundle !== "object" || Array.isArray(bundle) || !Object.keys(bundle).length) {
    throw new Error(`${locale}/${namespace}: namespace root must be a nonempty object`);
  }
  const groups = new Map();
  for (const [key, message] of flatten(bundle, "")) {
    const suffix = key.match(pluralSuffix);
    const base = suffix ? key.slice(0, -suffix[0].length) : key;
    const type = suffix?.[1] ? "ordinal" : "cardinal";
    const groupKey = JSON.stringify([type, base]);
    if (!groups.has(groupKey)) groups.set(groupKey, new Map());
    groups.get(groupKey).set(suffix?.[2] || "", variables(message));
  }
  for (const [group, forms] of groups) {
    if (forms.size === 1 && forms.has("")) continue;
    const [type, base] = JSON.parse(group);
    const key = type === "ordinal" ? `${base}_ordinal` : base;
    const required = new Intl.PluralRules(locale, { type }).resolvedOptions().pluralCategories;
    const unexpected = [...forms.keys()].filter(form => !required.includes(form)
      && !(form === "zero" && type === "cardinal"));
    const missing = required.filter(form => !forms.has(form));
    if (unexpected.length || missing.length) {
      throw new Error(`${locale}/${namespace}:${key} invalid plural forms (missing: ${missing}; unexpected: ${unexpected.map(form => JSON.stringify(form))})`);
    }
    const reference = forms.get("other");
    for (const [form, names] of forms) {
      const mayOmitCount = type === "cardinal" && (form === "one" || form === "zero") && !names.includes("count");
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
  for (const group of new Set([...left.keys(), ...right.keys()])) {
    const [type, base] = JSON.parse(group);
    const key = type === "ordinal" ? `${base} (ordinal)` : base;
    const source = left.get(group);
    const target = right.get(group);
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

function variable(file, name) {
  return file.statements.flatMap(statement =>
    ts.isVariableStatement(statement) ? [...statement.declarationList.declarations] : [])
    .find(declaration => ts.isIdentifier(declaration.name) && declaration.name.text === name)?.initializer;
}

function objectProperties(value) {
  const node = value && ts.isAsExpression(value) ? value.expression : value;
  if (!node || !ts.isObjectLiteralExpression(node)) {
    throw new Error("i18next registration must use literal objects");
  }
  const fields = new Map();
  for (const field of node.properties) {
    if ((!ts.isPropertyAssignment(field) && !ts.isShorthandPropertyAssignment(field))
        || (!ts.isIdentifier(field.name) && !ts.isStringLiteral(field.name)) || fields.has(field.name.text)) {
      throw new Error("i18next registration has unsupported or repeated properties");
    }
    fields.set(field.name.text, ts.isPropertyAssignment(field) ? field.initializer : field.name);
  }
  return fields;
}

function initialization(file) {
  let call = variable(file, "i18nReady");
  let options;
  while (call && ts.isCallExpression(call) && ts.isPropertyAccessExpression(call.expression)) {
    if (call.expression.name.text === "init") {
      if (options || call.arguments.length !== 1) throw new Error("Expected one i18next init configuration");
      options = call.arguments[0];
    }
    call = call.expression.expression;
  }
  if (!call || !ts.isIdentifier(call) || call.text !== "i18n") {
    throw new Error("Expected i18nReady to initialize the i18n instance");
  }
  return objectProperties(options);
}

export function verifyBundles(bundles, registrationSource, localeSource) {
  const names = Object.keys(bundles["zh-CN"]).sort();
  if (!isDeepStrictEqual(names, Object.keys(bundles["en-US"]).sort())) {
    throw new Error("Locale namespace files differ");
  }
  const registration = ts.createSourceFile("index.ts", registrationSource, ts.ScriptTarget.Latest, true);
  const options = initialization(registration);
  const resources = options.get("resources");
  const ns = options.get("ns");
  if (!resources || !ts.isIdentifier(resources)
      || !ns || !ts.isArrayLiteralExpression(ns)
      || !isDeepStrictEqual(ns.elements.map(node => ts.isStringLiteral(node) ? node.text : null).sort(), names)) {
    throw new Error("Discovered namespace files do not match the registered i18next bundles");
  }

  const imports = new Map();
  let importsDefaultLocale = false;
  for (const statement of registration.statements) {
    if (!ts.isImportDeclaration(statement) || !ts.isStringLiteral(statement.moduleSpecifier)) continue;
    const { importClause, moduleSpecifier } = statement;
    if (importClause?.name && !importClause.isTypeOnly) imports.set(importClause.name.text, moduleSpecifier.text);
    if (moduleSpecifier.text === "./locale.ts" && importClause && !importClause.isTypeOnly
        && importClause.namedBindings && ts.isNamedImports(importClause.namedBindings)) {
      importsDefaultLocale ||= importClause.namedBindings.elements.some(binding =>
        !binding.isTypeOnly && binding.name.text === "DEFAULT_LANGUAGE" && !binding.propertyName);
    }
  }
  const registry = objectProperties(variable(registration, resources.text));
  if (!isDeepStrictEqual([...registry.keys()].sort(), [...locales].sort())) {
    throw new Error("Discovered locales do not match the registered i18next bundles");
  }
  for (const locale of locales) {
    const mapping = objectProperties(registry.get(locale));
    if (!isDeepStrictEqual([...mapping.keys()].sort(), names) || names.some(name => {
      const binding = mapping.get(name);
      return !ts.isIdentifier(binding) || imports.get(binding.text) !== `./locales/${locale}/${name}.json`;
    })) {
      throw new Error(`${locale}: discovered namespace files do not match the registered i18next bundles`);
    }
  }
  const fallback = options.get("fallbackLng");
  const localeFile = ts.createSourceFile("locale.ts", localeSource, ts.ScriptTarget.Latest, true);
  const localeDefault = variable(localeFile, "DEFAULT_LANGUAGE");
  const zhDefault = localeDefault && ts.isStringLiteral(localeDefault) && localeDefault.text === "zh-CN";
  const fallbackIsChinese = fallback && ((ts.isStringLiteral(fallback) && fallback.text === "zh-CN")
    || (ts.isIdentifier(fallback) && fallback.text === "DEFAULT_LANGUAGE" && importsDefaultLocale && zhDefault));
  if (!fallbackIsChinese) throw new Error("English must fall back to zh-CN");

  return names.reduce((total, name) => total + validatePair(name, bundles["zh-CN"][name], bundles["en-US"][name]), 0);
}
