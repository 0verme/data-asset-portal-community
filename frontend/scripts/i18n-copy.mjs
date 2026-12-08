import { createHash } from "node:crypto";
import { readdirSync } from "node:fs";
import { isAbsolute, join, relative, sep } from "node:path";
import ts from "typescript";

const presentationProps = new Set([
  "alt", "aria-description", "aria-label", "aria-valuetext", "data-label",
  "title", "subtitle", "label", "ariaLabel", "description", "desc", "content", "details", "placeholder", "emptyText",
  "emptyLabel", "retryText", "actionText", "confirmText", "cancelText", "confirmKeywordLabel",
  "keywordPlaceholder", "loadingText", "helpText", "hint", "emptyMessage", "message",
]);
const collectionProps = new Set(["items", "options", "columns"]);
const jsxIdentityProps = new Set(["className", "role", "type", "id", "data-testid", "aria-controls", "key"]);
const itemIdentityProps = new Set(["id", "key", "value", "accessorKey"]);
const shortCircuit = new Set(["??", "||", "&&"]);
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

function identityValue(node) {
  if (ts.isStringLiteralLike(node)) return JSON.stringify(node.text);
  if (ts.isNumericLiteral(node)) return node.text;
  return syntax(node);
}

function reactKey(initializer) {
  if (ts.isStringLiteral(initializer)) {
    if (!initializer.text.includes("&")) return JSON.stringify(initializer.text);
    // Vite leaves out-of-range numeric references literal. Escape their
    // ampersand before TypeScript attempts to decode the code point.
    const attribute = initializer.getText().replace(/&#(x[\da-fA-F]+|\d+);/gu, (reference, digits) => {
      const point = digits.startsWith("x") ? Number.parseInt(digits.slice(1), 16) : Number(digits);
      return point > 0x10FFFF ? `&amp;${reference.slice(1)}` : reference;
    });
    // Use the JSX emit rules to read the decoded attribute. The emitted code
    // is parsed as data so the guard never executes source under inspection.
    const { outputText } = ts.transpileModule(`(<div key=${attribute} />);`, {
      fileName: "key.tsx",
      compilerOptions: { jsx: ts.JsxEmit.React, target: ts.ScriptTarget.ES2022 },
    });
    const emitted = ts.createSourceFile("key.js", outputText, ts.ScriptTarget.Latest, true);
    const call = ts.skipOuterExpressions(emitted.statements.at(-1).expression);
    return JSON.stringify(call.arguments[1].properties[0].initializer.text);
  }
  if (!ts.isJsxExpression(initializer) || !initializer.expression) return syntax(initializer);
  const value = ts.skipOuterExpressions(initializer.expression);
  if (value.kind === ts.SyntaxKind.NullKeyword || value.kind === ts.SyntaxKind.TrueKeyword
      || value.kind === ts.SyntaxKind.FalseKeyword) return JSON.stringify(value.getText());
  if (ts.isNumericLiteral(value)) return JSON.stringify(String(Number(value.text)));
  if (ts.isBigIntLiteral(value)) return JSON.stringify(String(BigInt(value.text.slice(0, -1))));
  if (ts.isPrefixUnaryExpression(value)) {
    const operand = ts.skipOuterExpressions(value.operand);
    const minus = value.operator === ts.SyntaxKind.MinusToken;
    if ((minus || value.operator === ts.SyntaxKind.PlusToken) && ts.isNumericLiteral(operand)) {
      const number = Number(operand.text);
      return JSON.stringify(String(minus ? -number : number));
    }
    if (minus && ts.isBigIntLiteral(operand)) return JSON.stringify(String(-BigInt(operand.text.slice(0, -1))));
  }
  return identityValue(value);
}

function markup(node) {
  const tag = openingTag(node);
  if (!tag) return;
  const identity = [];
  for (const property of tag.attributes.properties) {
    if (!ts.isJsxAttribute(property) || !property.initializer) continue;
    const name = property.name.getText();
    if (!jsxIdentityProps.has(name)) continue;
    const value = property.initializer;
    if (name === "key") {
      identity.push(`key=${reactKey(value)}`);
    } else if (ts.isStringLiteral(value)) {
      identity.push(`${name}=${value.text}`);
    }
  }
  return [tag.tagName.getText(), ...identity].join(" ");
}

function slot(node, include) {
  const siblings = node.parent?.children;
  if (!siblings) return;
  const peers = siblings.filter(include);
  const index = peers.indexOf(node);
  if (index >= 0) return `${index}/${peers.length}`;
}

function markupSlot(node) {
  const shape = markup(node);
  return shape && slot(node, sibling => markup(sibling) === shape);
}

function childSlot(node) {
  const textChild = child => ts.isJsxExpression(child) || (ts.isJsxText(child) && child.text.trim());
  return textChild(node) && !ts.isJsxAttribute(node.parent)
    && slot(node, child => !ts.isJsxText(child) || child.text.trim());
}

function syntax(node) {
  const scanner = ts.createScanner(ts.ScriptTarget.Latest, true, ts.LanguageVariant.Standard, node.getText());
  const tokens = [];
  for (let token = scanner.scan(); token !== ts.SyntaxKind.EndOfFileToken; token = scanner.scan()) {
    tokens.push(scanner.getTokenText());
  }
  return tokens.join(" ");
}

function branch(node) {
  const parent = node.parent;
  if (!parent) return;
  if (ts.isIfStatement(parent) && node !== parent.expression) {
    return `if(${syntax(parent.expression)})/${node === parent.thenStatement ? "then" : "else"}`;
  }
  if (ts.isConditionalExpression(parent) && node !== parent.condition) {
    return `ternary(${syntax(parent.condition)})/${node === parent.whenTrue ? "yes" : "no"}`;
  }
  if (ts.isBinaryExpression(parent) && shortCircuit.has(parent.operatorToken.getText())
      && (node === parent.left || node === parent.right)) {
    return `logical(${syntax(parent.left)})${parent.operatorToken.getText()}/${node === parent.right ? "right" : "left"}`;
  }
  if (ts.isCaseClause(node)) return `case ${syntax(node.expression)}`;
  if (ts.isDefaultClause(node)) return "default";
  if (ts.isCatchClause(node)) return "catch";
  if (ts.isTryStatement(parent)) return node === parent.tryBlock ? "try" : "finally";
}

function isLiteralData(node) {
  for (let current = node; current; current = current.parent) {
    const tag = openingTag(current);
    if (tag && literalDataTags.has(tag.tagName.getText())) return true;
  }
  return false;
}

function itemIdentity(object, indexes) {
  const fields = object.properties.filter(property => ts.isPropertyAssignment(property)
    && itemIdentityProps.has(property.name.text))
    .map(property => JSON.stringify([property.name.text, identityValue(property.initializer)]))
    .sort();
  return fields.length ? JSON.stringify(fields) : `index=${indexes.join(".")}`;
}

function inspectSource(file, checker) {
  const occurrences = [];
  function record(site, sink, text, valueBranch = "") {
    const message = text.trim().replace(/\s+/gu, " ");
    if (!/\p{L}/u.test(message) || technicalText.has(message)) return;
    const { line } = file.getLineAndCharacterOfPosition(site.getStart(file));
    const context = [ancestry(site, owner), ancestry(site, markup), ancestry(site, branch), valueBranch, sink].join(" | ");
    const anchor = createHash("sha256").update(context).digest("hex").slice(0, 20);
    const markupSlots = ancestry(site, markupSlot);
    const slots = [markupSlots, childSlot(site)].filter(Boolean).join(":") || "-";
    // Keep index/size pairs separate from the context hash so sibling changes
    // can shift a surviving site without changing its structural identity.
    occurrences.push({ line: line + 1, fingerprint: `${slots} ${anchor} ${sink}: ${message}` });
  }

  function inspectValue(node, visit, seen = new Set(), valueBranch = "") {
    if (!node) return;
    if (ts.isParenthesizedExpression(node) || ts.isJsxExpression(node) || ts.isAsExpression(node)
        || ts.isSatisfiesExpression(node) || ts.isNonNullExpression(node)) {
      inspectValue(node.expression, visit, seen, valueBranch);
    } else if (ts.isConditionalExpression(node)) {
      inspectValue(node.whenTrue, visit, seen, `${valueBranch}/${branch(node.whenTrue)}`);
      inspectValue(node.whenFalse, visit, seen, `${valueBranch}/${branch(node.whenFalse)}`);
    } else if (ts.isBinaryExpression(node)) {
      const operator = node.operatorToken.getText();
      if (operator === "+") {
        inspectValue(node.left, visit, seen, valueBranch);
        inspectValue(node.right, visit, seen, valueBranch);
      } else if (shortCircuit.has(operator)) {
        if (operator !== "&&") inspectValue(node.left, visit, seen, `${valueBranch}/${branch(node.left)}`);
        inspectValue(node.right, visit, seen, `${valueBranch}/${branch(node.right)}`);
      }
    } else if (ts.isSpreadElement(node)) {
      inspectValue(node.expression, visit, seen, valueBranch);
    } else if (ts.isIdentifier(node)) {
      const binding = ts.isShorthandPropertyAssignment(node.parent)
        ? checker.getShorthandAssignmentValueSymbol(node.parent)
        : checker.getSymbolAtLocation(node);
      const symbol = binding?.flags & ts.SymbolFlags.Alias ? checker.getAliasedSymbol(binding) : binding;
      const declaration = symbol?.valueDeclaration;
      if (declaration && ts.isVariableDeclaration(declaration)
          && (declaration.parent.flags & ts.NodeFlags.Const) && !seen.has(declaration)) {
        inspectValue(declaration.initializer, visit, new Set([...seen, declaration]), valueBranch);
      }
    } else {
      visit(node, seen, valueBranch);
    }
  }

  function textAt(site, sink, value, inherited = "") {
    const collect = (node, seen, valueBranch) => {
      if (ts.isStringLiteralLike(node)) record(site, sink, node.text, valueBranch);
      if (ts.isTemplateExpression(node)
          && /\p{L}/u.test(node.head.text + node.templateSpans.map(span => span.literal.text).join(""))) {
        const text = node.head.text + node.templateSpans.map(span => `{${syntax(span.expression)}}${span.literal.text}`).join("");
        record(site, sink, text, valueBranch);
      }
      if (ts.isArrayLiteralExpression(node)) {
        for (const element of node.elements) inspectValue(element, collect, seen, valueBranch);
      }
    };
    inspectValue(value, collect, new Set(), inherited);
  }

  function fieldsAt(site, sink, value, fields, collection, seen = new Set(), inherited = "", indexes = []) {
    inspectValue(value, (node, visited, valueBranch) => {
      if (collection && ts.isArrayLiteralExpression(node)) {
        for (const [index, element] of node.elements.entries()) {
          fieldsAt(site, sink, element, fields, ts.isSpreadElement(element), visited, valueBranch, [...indexes, index]);
        }
      }
      if (!collection && ts.isObjectLiteralExpression(node)) {
        const location = indexes.length ? `${valueBranch}/item(${itemIdentity(node, indexes)})` : valueBranch;
        for (const property of node.properties) {
          if (ts.isSpreadAssignment(property)) {
            fieldsAt(site, sink, property.expression, fields, false, visited, location);
            continue;
          }
          if (!ts.isPropertyAssignment(property) && !ts.isShorthandPropertyAssignment(property)) continue;
          const name = property.name.text;
          const initializer = ts.isShorthandPropertyAssignment(property) ? property.name : property.initializer;
          if (fields.has(name)) textAt(site, `${sink}.${name}`, initializer, location);
          if (sink === "props" && name === "children" && !isLiteralData(site)) {
            textAt(site, "child", initializer, location);
          }
          if (sink === "props" && collectionProps.has(name)) {
            fieldsAt(site, name, initializer, presentationProps, true, visited, location);
          }
        }
      }
    }, seen, inherited);
  }

  function callName(expression, visited = new Set()) {
    if (ts.isIdentifier(expression)) {
      const symbol = checker.getSymbolAtLocation(expression);
      const declaration = symbol?.valueDeclaration;
      if (declaration && ts.isVariableDeclaration(declaration) && declaration.initializer
          && (declaration.parent.flags & ts.NodeFlags.Const) && !visited.has(declaration)
          && (ts.isIdentifier(declaration.initializer) || ts.isPropertyAccessExpression(declaration.initializer))) {
        return callName(declaration.initializer, new Set([...visited, declaration]));
      }
      const imported = symbol?.declarations?.find(ts.isImportSpecifier);
      return imported?.propertyName?.text || expression.text;
    }
    if (ts.isPropertyAccessExpression(expression)) {
      const receiver = expression.expression;
      if (ts.isIdentifier(receiver)
          && checker.getSymbolAtLocation(receiver)?.declarations?.some(ts.isNamespaceImport)) {
        return expression.name.text;
      }
      return `${callName(receiver, visited)}.${expression.name.text}`;
    }
    return expression.getText();
  }

  function visit(node) {
    if (ts.isJsxAttribute(node)) {
      const name = node.name.getText();
      if (presentationProps.has(name)) textAt(node, name, node.initializer);
      if (name === "children" && !isLiteralData(node)) textAt(node, "child", node.initializer);
      if (collectionProps.has(name)) fieldsAt(node, name, node.initializer, presentationProps, true);
    }
    if (ts.isJsxSpreadAttribute(node)) fieldsAt(node, "props", node.expression, presentationProps, false);
    if (ts.isJsxText(node) && !isLiteralData(node)) record(node, "child", node.text);
    if (ts.isJsxExpression(node) && !ts.isJsxAttribute(node.parent) && !isLiteralData(node)) {
      textAt(node, "child", node.expression);
    }
    if (ts.isCallExpression(node)) {
      const call = callName(node.expression);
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
    [path, entries.map(entry => entry.fingerprint)]));
}

function parts(fingerprint) {
  const space = fingerprint.indexOf(" ");
  const anchorEnd = fingerprint.indexOf(" ", space + 1);
  return { position: fingerprint.slice(0, space), anchor: fingerprint.slice(space + 1, anchorEnd), copy: fingerprint.slice(anchorEnd + 1) };
}

function preservesSlot(current, previous) {
  const slots = current.match(/\d+\/\d+/gu) || [];
  const before = previous.match(/\d+\/\d+/gu) || [];
  return slots.length === before.length && slots.every((slotId, i) => {
    const [index, size] = slotId.split("/").map(Number);
    const [oldIndex, oldSize] = before[i].split("/").map(Number);
    const shift = index - oldIndex;
    const delta = size - oldSize;
    return shift >= Math.min(0, delta) && shift <= Math.max(0, delta);
  });
}

export function newCopy(found, allowed) {
  const violations = [];
  for (const [path, entries] of found) {
    const baseline = new Map();
    for (const entry of allowed[path] || []) {
      const { anchor, ...candidate } = parts(entry);
      if (!baseline.has(anchor)) baseline.set(anchor, { entries: [], cursor: 0 });
      baseline.get(anchor).entries.push(candidate);
    }
    for (const { line, fingerprint } of entries) {
      const { anchor, position, copy } = parts(fingerprint);
      const group = baseline.get(anchor);
      // Match the earliest compatible site in source order. Later occurrences
      // can only match sites that follow it, even when sibling edits shift indices.
      const match = group?.entries.findIndex((previous, index) => index >= group.cursor
        && copy === previous.copy && preservesSlot(position, previous.position)) ?? -1;
      if (match >= 0) group.cursor = match + 1;
      else violations.push(`${path}:${line} ${fingerprint}`);
    }
  }
  return violations;
}
