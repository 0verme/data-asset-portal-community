import { createHash } from "node:crypto";
import { readdirSync } from "node:fs";
import { isAbsolute, join, relative, sep } from "node:path";
import ts from "typescript";

const presentationProps = new Set([
  "alt", "aria-description", "aria-label", "aria-valuetext", "data-label",
  "title", "label", "ariaLabel", "description", "desc", "content", "placeholder", "emptyText",
  "emptyLabel", "retryText", "actionText", "confirmText", "cancelText", "confirmKeywordLabel",
  "keywordPlaceholder", "loadingText", "helpText", "hint", "emptyMessage", "message",
]);
const collectionProps = new Set(["items", "options", "columns"]);
const confirmOptions = new Set([...presentationProps, "content", "details", "consequences", "typeLabel", "impact"]);
const technicalText = new Set([
  "API", "CSV", "DDL", "HTTP", "HTTPS", "ID", "IP", "JSON", "MCP", "PNG", "RAG",
  "SQL", "SSE", "SVG", "TSV", "UI", "URL", "UTC", "HH:mm",
]);
const literalDataTags = new Set(["code", "pre", "kbd", "samp", "script", "style"]);
const sourceFile = /\.(?:[cm]?[jt]s|[jt]sx)$/u;
const testFile = /(?:\.(?:test|spec)\.|\.d\.)[cm]?[jt]sx?$/u;

function relativePath(root, path) {
  return relative(root, path).split(sep).join("/");
}

function openingTag(node) {
  if (ts.isJsxElement(node)) return node.openingElement;
  if (ts.isJsxSelfClosingElement(node)) return node;
}

function ancestry(node, stop) {
  const result = [];
  for (let current = node; current && !ts.isSourceFile(current); current = current.parent) {
    const name = stop(current);
    if (name) result.unshift(name);
  }
  return result.join("/");
}

function owner(node) {
  if (ts.isFunctionDeclaration(node) || ts.isMethodDeclaration(node)
      || ts.isVariableDeclaration(node) || ts.isPropertyAssignment(node)) return node.name?.getText();
}

function markup(node) {
  const tag = openingTag(node);
  if (!tag) return;
  const identity = tag.attributes.properties.filter(property => ts.isJsxAttribute(property)
    && ["className", "role", "type", "id"].includes(property.name.getText())
    && property.initializer && ts.isStringLiteral(property.initializer));
  return [tag.tagName.getText(), ...identity.map(property => `${property.name.getText()}=${property.initializer.text}`)].join(" ");
}

function markupSite(node) {
  const shape = markup(node);
  if (!shape || !node.parent?.children) return shape;
  let siblingIndex = 0;
  for (const sibling of node.parent.children) {
    if (sibling === node) break;
    if (markup(sibling) === shape) siblingIndex++;
  }
  return `${shape}[${siblingIndex}]`;
}

function childSlot(site) {
  if (!ts.isJsxText(site) && !ts.isJsxExpression(site)) return "";
  let slot = 0;
  for (const sibling of site.parent?.children || []) {
    if (sibling === site) break;
    if (!ts.isJsxText(sibling) || sibling.text.trim()) slot++;
  }
  return String(slot);
}

function isLiteralData(node) {
  for (let current = node; current; current = current.parent) {
    const tag = openingTag(current);
    if (tag && literalDataTags.has(tag.tagName.getText())) return true;
  }
  return false;
}

function inspectSource(file, checker) {
  const occurrences = [];
  function record(site, sink, text) {
    const message = text.trim().replace(/\s+/gu, " ");
    if (!/\p{L}/u.test(message) || technicalText.has(message)) return;
    const { line } = file.getLineAndCharacterOfPosition(site.getStart(file));
    const context = [ancestry(site, owner), ancestry(site, markupSite), sink, childSlot(site)].join(" | ");
    const anchor = createHash("sha256").update(context).digest("hex").slice(0, 20);
    occurrences.push({ line: line + 1, fingerprint: `${anchor} ${sink}: ${message}` });
  }

  function inspectValue(node, visit, seen = new Set()) {
    if (!node) return;
    if (ts.isParenthesizedExpression(node) || ts.isJsxExpression(node) || ts.isAsExpression(node)
        || ts.isSatisfiesExpression(node) || ts.isNonNullExpression(node)) {
      inspectValue(node.expression, visit, seen);
    } else if (ts.isConditionalExpression(node)) {
      inspectValue(node.whenTrue, visit, seen);
      inspectValue(node.whenFalse, visit, seen);
    } else if (ts.isBinaryExpression(node) && ["??", "||", "&&", "+"].includes(node.operatorToken.getText())) {
      if (node.operatorToken.getText() !== "&&") inspectValue(node.left, visit, seen);
      inspectValue(node.right, visit, seen);
    } else if (ts.isIdentifier(node)) {
      const binding = checker.getSymbolAtLocation(node);
      const symbol = binding?.flags & ts.SymbolFlags.Alias ? checker.getAliasedSymbol(binding) : binding;
      const declaration = symbol?.valueDeclaration;
      if (declaration && ts.isVariableDeclaration(declaration)
          && (declaration.parent.flags & ts.NodeFlags.Const) && !seen.has(declaration)) {
        inspectValue(declaration.initializer, visit, new Set([...seen, declaration]));
      }
    } else {
      visit(node, seen);
    }
  }

  function textAt(site, sink, value) {
    const collect = (node, seen) => {
      if (ts.isStringLiteralLike(node)) record(site, sink, node.text);
      if (ts.isTemplateExpression(node)
          && /\p{L}/u.test(node.head.text + node.templateSpans.map(span => span.literal.text).join(""))) {
        record(site, sink, node.head.text + node.templateSpans.map(span => `{${span.expression.getText()}}${span.literal.text}`).join(""));
      }
      if (ts.isArrayLiteralExpression(node)) {
        for (const element of node.elements) inspectValue(element, collect, seen);
      }
    };
    inspectValue(value, collect);
  }

  function fieldsAt(site, sink, value, fields, collection) {
    inspectValue(value, node => {
      if (collection && ts.isArrayLiteralExpression(node)) {
        for (const element of node.elements) fieldsAt(site, sink, element, fields, false);
      }
      if (!collection && ts.isObjectLiteralExpression(node)) {
        for (const property of node.properties) {
          if (!ts.isPropertyAssignment(property)) continue;
          const name = property.name.text;
          if (fields.has(name)) textAt(site, `${sink}.${name}`, property.initializer);
        }
      }
    });
  }

  function visit(node) {
    if (ts.isJsxAttribute(node)) {
      const name = node.name.getText();
      if (presentationProps.has(name)) textAt(node, name, node.initializer);
      if (collectionProps.has(name)) fieldsAt(node, name, node.initializer, presentationProps, true);
    }
    if (ts.isJsxText(node) && !isLiteralData(node)) record(node, "child", node.text);
    if (ts.isJsxExpression(node) && !ts.isJsxAttribute(node.parent) && !isLiteralData(node)) {
      textAt(node, "child", node.expression);
    }
    if (ts.isCallExpression(node)) {
      const call = node.expression.getText();
      if (/^toast\.(error|success|info|warning)$/u.test(call)) textAt(node, call, node.arguments[0]);
      if (/^(confirmAction|confirmDelete|confirmDeleteAction)$/u.test(call)) {
        fieldsAt(node, call, node.arguments[0], confirmOptions, false);
      }
      if (call === "getErrorMessage") textAt(node, "error fallback", node.arguments[1]);
    }
    ts.forEachChild(node, visit);
  }

  visit(file);
  return occurrences;
}

function verifySourceImports(file, root, options) {
  for (const { fileName } of ts.preProcessFile(file.text, true, true).importedFiles) {
    if (!fileName.startsWith(".")) continue;
    const resolved = ts.resolveModuleName(fileName, file.fileName, options, ts.sys).resolvedModule?.resolvedFileName;
    if (!resolved || !sourceFile.test(resolved) || /\.d\.[cm]?ts$/u.test(resolved)) continue;
    const path = relativePath(root, resolved);
    if (testFile.test(path) || path.startsWith("../") || isAbsolute(path)) {
      throw new Error(`${relativePath(root, file.fileName)}: runtime imports outside the copy scan: ${fileName}`);
    }
  }
}

export function scanCopy(root) {
  const files = readdirSync(root, { withFileTypes: true, recursive: true })
    .filter(entry => entry.isFile() && sourceFile.test(entry.name) && !testFile.test(entry.name))
    .map(entry => join(entry.parentPath, entry.name)).sort();
  const program = ts.createProgram(files, {
    allowJs: true,
    jsx: ts.JsxEmit.Preserve,
    module: ts.ModuleKind.ESNext,
    moduleResolution: ts.ModuleResolutionKind.Bundler,
    noLib: true,
    noResolve: true,
    types: [],
  });
  const checker = program.getTypeChecker();
  const result = new Map();
  for (const path of files) {
    const file = program.getSourceFile(path);
    verifySourceImports(file, root, program.getCompilerOptions());
    const found = inspectSource(file, checker);
    if (found.length) result.set(relativePath(root, path), found);
  }
  return result;
}

export function debtSnapshot(found) {
  return Object.fromEntries([...found].map(([path, entries]) =>
    [path, entries.map(entry => entry.fingerprint).sort()]));
}

export function newCopy(found, allowed) {
  const violations = [];
  for (const [path, entries] of found) {
    const remaining = new Map();
    for (const entry of allowed[path] || []) remaining.set(entry, (remaining.get(entry) || 0) + 1);
    for (const { line, fingerprint } of entries) {
      const count = remaining.get(fingerprint) || 0;
      if (count) remaining.set(fingerprint, count - 1);
      else violations.push(`${path}:${line} ${fingerprint}`);
    }
  }
  return violations;
}
