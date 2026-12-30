import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (relativePath: string) => readFileSync(new URL(relativePath, import.meta.url), "utf8");
const rootPages = read("./components/RootPages.tsx");
const codeTablePage = read("./components/ManualCodeTablePage.tsx");

test("root pages use frozen DAP adapters and keep legacy classes", () => {
  assert.match(rootPages, /import \{[\s\S]*?\bButton,[\s\S]*?\bFormErrorSummary,[\s\S]*?\bFormField,[\s\S]*?\bfocusFirstFormError,[\s\S]*?\bInput,[\s\S]*?\bSelect,[\s\S]*?\bTextarea,[\s\S]*?\} from "\.\.\/ui\/index\.ts"/);
  assert.match(rootPages, /<Button className="btn" variant="secondary" type="button" onClick=\{onImport\}>/);
  assert.match(rootPages, /<Button className="btn primary" variant="primary" type="button" onClick=\{onNew\}>/);
  assert.match(rootPages, /<Button className="btn" variant="secondary" type="button" onClick=\{onBack\}>/);
  assert.equal((rootPages.match(/<Input/g) ?? []).length, 3);
  assert.equal((rootPages.match(/<Select<string>/g) ?? []).length, 1);
  assert.equal((rootPages.match(/<Textarea/g) ?? []).length, 3);
  assert.match(rootPages, /<Select<string> aria-label=\{t\("fields\.cat"\)\} className="sel"/);
  assert.match(rootPages, /<Textarea[\s\S]*?className="paste-ta"/);
  assert.match(rootPages, /<Button className="btn primary" variant="primary" type="button" disabled=\{submitting \|\| \(!summary\.new && !summary\.update\)\}/);
});

test("root pages keep the documented native exceptions only", () => {
  const nativeButtons = rootPages.match(/<button/g) ?? [];
  assert.equal(nativeButtons.length, 2, "only the two chip-clear micro buttons stay native");
  assert.match(rootPages, /<button type="button" aria-label=\{t\("library\.clearCategory", \{ category: activeCategory \}\)\} onClick=\{\(\) => onSetCategory\(null\)\}>/);
  assert.match(rootPages, /<button type="button" aria-label=\{t\("library\.clearQuery", \{ query \}\)\} onClick=\{onClearQuery\}>/);
  assert.match(rootPages, /ref=\{fileRef\}[\s\S]*?type="file"/);
  assert.doesNotMatch(rootPages, /from "@cloudflare\/kumo\//);
});

test("code-table page uses frozen DAP adapters without raw controls", () => {
  const adapters = codeTablePage.match(/import \{([^}]+)\} from "\.\.\/ui\/index\.ts"/)?.[1]?.split(",").map(name => name.trim());
  for (const expected of ["Button", "ConfirmDialog", "IconButton", "Input", "Select", "TablePagination", "Textarea"]) {
    assert.ok(adapters?.includes(expected), expected);
  }
  assert.equal((codeTablePage.match(/<ConfirmDialog\b/g) ?? []).length, 2);
  assert.match(codeTablePage, /import \{ FormErrorSummary, FormField \} from "\.\.\/ui\/FormErrors\.tsx"/);
  assert.match(codeTablePage, /import \{ focusFirstFormError \} from "\.\.\/ui\/formErrors\.ts"/);
  assert.equal((codeTablePage.match(/<Input/g) ?? []).length, 6);
  assert.equal((codeTablePage.match(/<Select<string>/g) ?? []).length, 4);
  assert.equal((codeTablePage.match(/<Textarea/g) ?? []).length, 2);
  assert.equal((codeTablePage.match(/<Button/g) ?? []).length, 7);
  assert.match(codeTablePage, /<Button[^>]+className="std-table-name"/);
  assert.match(codeTablePage, /workspace\.clearEntries/);
  assert.match(codeTablePage, /workspace\.clearTables/);
  assert.match(codeTablePage, /remote && canReadCandidates/);
  assert.doesNotMatch(codeTablePage, /aria-label="状态筛选"|code-table-status-filter/);
  assert.match(codeTablePage, /<Select<string> aria-label=\{t\("manualCodeTable\.fields\.style"\)\} placeholder=\{t\("manualCodeTable\.form\.chooseStyle"\)\} className=\{`inp\$\{fieldErrors\["style"\]/);
  assert.doesNotMatch(codeTablePage, /<input|<select|<textarea/);
  assert.doesNotMatch(codeTablePage, /<input|<select|<textarea|<button/);
  assert.equal((codeTablePage.match(/<IconButton\b/g) ?? []).length, 2);
  assert.match(codeTablePage, /className="code-table-filter-clear"/);
  assert.doesNotMatch(codeTablePage, /from "@cloudflare\/kumo\//);
});
