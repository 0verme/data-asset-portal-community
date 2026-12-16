import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (relativePath: string) => readFileSync(new URL(relativePath, import.meta.url), "utf8");
const list = read("./components/report/ReportList.tsx");
const editor = read("./components/report/ReportEditor.tsx");
const drawer = read("./components/report/ReportDetailDrawer.tsx");

test("report list and detail drawer use the frozen DAP Button adapter", () => {
  assert.match(list, /import \{ Button \} from "\.\.\/\.\.\/ui\/index\.ts"/);
  assert.match(list, /<Button className="btn primary" variant="primary" type="button" onClick=\{onNew\}>/);
  assert.match(drawer, /import \{ Button \} from "\.\.\/\.\.\/ui\/index\.ts"/);
  assert.match(drawer, /<Button className="btn" variant="secondary" type="button" onClick=\{onClose\}>/);
  const deleteClick = drawer.match(/<Button className="btn ghost-danger" variant="danger" type="button" onClick=\{\(event\) => \{([\s\S]*?)\}\}>/)?.[1];
  assert.ok(deleteClick);
  assert.match(deleteClick, /event\.currentTarget\.focus\(\{ preventScroll: true \}\);\s*void onDelete\(report\.code\);/);
});

test("report editor fields use frozen DAP adapters without raw controls", () => {
  assert.match(editor, /FormErrorSummary,[\s\S]*?FormField,[\s\S]*?Input,[\s\S]*?type FormFieldErrors,[\s\S]*?from "\.\.\/\.\.\/ui\/index\.ts"/);
  assert.match(editor, /import \{ validateReportForm \} from "\.\/reportFormErrors\.ts"/);
  assert.match(editor, /focusFirstFormError\(formRef\.current, errors, "auto"\)/);
  assert.match(editor, /const nextErrors = validateReportForm\(form, t\);[\s\S]*?Object\.keys\(nextErrors\)\.length/);
  assert.match(editor, /name="expireDate" label=\{t\("editor\.expireOptional"\)\} error=\{errors\["expireDate"\]\}/);
  assert.match(editor, /onBeforeFocus=\{\(field\) => \{[\s\S]*?field === "effectiveDate" \|\| field === "expireDate"[\s\S]*?lifecycleDetailsRef\.current\.open = true/);
  assert.match(editor, /lifecycleDetailsRef\.current\.open = true/);
  assert.equal((editor.match(/<Input/g) ?? []).length, 10);
  assert.equal((editor.match(/<Select<string>/g) ?? []).length, 4);
  assert.equal((editor.match(/<Textarea/g) ?? []).length, 4);
  assert.equal((editor.match(/<Checkbox/g) ?? []).length, 1);
  assert.doesNotMatch(editor, /<input|<select|<textarea/);
  assert.match(editor, /placeholder=\{t\("editor\.chooseType"\)\}/);
  assert.match(editor, /placeholder=\{t\("editor\.chooseDepartment"\)\}/);
  assert.match(editor, /placeholder=\{t\("editor\.choosePeriod"\)\}/);
  assert.match(editor, /label=\{t\("editor\.differentMaintainer"\)\}/);
  assert.match(editor, /type="date"/);
  assert.doesNotMatch(editor, /from "@cloudflare\/kumo\//);
});

test("report reference chips keep their documented native remove control", () => {
  assert.match(drawer, /className="report-ref-chip-remove"/);
  assert.equal((drawer.match(/<button/g) ?? []).length, 1);
  assert.doesNotMatch(drawer, /from "@cloudflare\/kumo\//);
});
