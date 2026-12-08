import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";
import { debtSnapshot, newCopy, scanCopy } from "./i18n-copy.mjs";
import { loadBundles, parseUniqueJson, validatePair, verifyBundles } from "./i18n-resources.mjs";

test("localization JSON rejects nested duplicate and escaped duplicate keys", () => {
  assert.deepEqual(parseUniqueJson("common.json", '{"a":{"name":"Name"},"name":"Title"}'),
    { a: { name: "Name" }, name: "Title" });
  assert.throws(() => parseUniqueJson("common.json", '{"a":{"name":"Name","na\\u006de":"Title"}}'), /duplicate key "name"/);
});

test("locale parity checks nested keys, placeholders, and escaping mode", () => {
  const zh = { list: { title: "{{ name }}：{{count, number}}" } };
  assert.equal(validatePair("sample", zh, { list: { title: "{{count, number}}: {{name}}" } }), 1);
  assert.throws(() => validatePair("sample", zh, { list: { heading: "{{name}} {{count}}" } }), /missing semantic key/);
  assert.throws(() => validatePair("sample", { copy: "{{- name}}" }, { copy: "{{ - name}}" }), /invalid interpolation/);
  for (const message of ["{{name}}", "{{- name}} {{count}}", "{{name}} {{count"]) {
    assert.throws(() => validatePair("sample", zh, { list: { title: message } }), /interpolation/);
  }
});

test("plural groups require locale categories and consistent interpolation", () => {
  const zh = { count_other: "{{name}}：{{count}} 项" };
  const en = { count_one: "{{name}}: one item", count_other: "{{name}}: {{count}} items" };
  assert.equal(validatePair("sample", zh, en), 1);
  assert.equal(validatePair("sample", zh, { ...en, count_zero: "{{name}}: no items" }), 1);
  assert.throws(() => validatePair("sample", { ...zh, count_one: "extra" }, en), /invalid plural forms/);
  assert.throws(() => validatePair("sample", zh, { count_other: en.count_other }), /missing: one/);
  assert.throws(() => validatePair("sample", zh, { ...en, count: "ambiguous" }), /invalid plural forms/);
  assert.throws(() => validatePair("sample", zh, { ...en, count_one: "one item" }), /interpolation differs from _other/);
  assert.equal(validatePair("sample", { rank_ordinal_other: "{{count}} 名" }, {
    rank_ordinal_one: "{{count}}st", rank_ordinal_two: "{{count}}nd",
    rank_ordinal_few: "{{count}}rd", rank_ordinal_other: "{{count}}th",
  }), 1);
  assert.throws(() => validatePair("sample", { rank_ordinal_other: "{{count}} 名" }, {
    rank_ordinal_one: "{{count}}st", rank_ordinal_two: "nd",
    rank_ordinal_few: "{{count}}rd", rank_ordinal_other: "{{count}}th",
  }), /rank_ordinal_two interpolation differs/);
});

function tempTree(t, files) {
  const root = mkdtempSync(join(tmpdir(), "dap-i18n-test-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const [file, source] of Object.entries(files)) {
    const path = join(root, file);
    mkdirSync(dirname(path), { recursive: true });
    writeFileSync(path, source);
  }
  return root;
}

test("namespace discovery checks both locale folders and the real registration shape", t => {
  const root = tempTree(t, {
    "zh-CN/core.json": '{"title":"标题"}', "en-US/core.json": '{"title":"Title"}',
    "zh-CN/newPage.json": '{"title":"其他标题"}', "en-US/newPage.json": '{"title":"Other title"}',
  });
  const bundles = loadBundles(root);
  const i18n = {
    options: { ns: ["core", "newPage"], fallbackLng: "zh-CN" },
    services: {
      resourceStore: { data: bundles },
      languageUtils: { getFallbackCodes: lng => [lng] },
    },
  };
  assert.equal(verifyBundles(bundles, i18n), 2);
  i18n.options.ns = ["core"];
  assert.throws(() => verifyBundles(bundles, i18n), /registered/);
  i18n.options.ns.push("newPage");
  i18n.services.resourceStore = { data: { ...bundles, "en-US": { ...bundles["en-US"], newPage: { title: "stale" } } } };
  assert.throws(() => verifyBundles(bundles, i18n), /registered/);
  i18n.services.resourceStore.data = bundles;
  i18n.options.fallbackLng = "en-US";
  assert.throws(() => verifyBundles(bundles, i18n), /fall back/);
  rmSync(join(root, "en-US/newPage.json"));
  assert.throws(() => verifyBundles(loadBundles(root), i18n), /namespace files differ/);
});

test("static copy probes both languages at JSX, toast, and confirmation sinks", t => {
  const root = tempTree(t, {
    "copy.ts": 'export const help = "Delete securely";',
    "component.tsx": `
      import { help } from "./copy.ts";
      const label = "继续操作";
      function Widget({ ready, name }) {
        toast.error(getErrorMessage(error, "Retry later"));
        confirmDelete({ title: "Delete this?", details: ["保留历史"] });
        return <Button title={help} aria-label={label} items={[{label: "重试", value: "RETRY"}]}>
          {ready ? "Cancel" : "继续"}
          {\`已选择 \${name}\`}
        </Button>;
      }
    `,
  });
  const actual = [...scanCopy(root).values()].flat().map(({ fingerprint }) => fingerprint);
  for (const text of ["Retry later", "Delete this?", "保留历史", "Delete securely", "继续操作", "重试", "Cancel", "继续", "已选择 {name}"]) {
    assert.ok(actual.some(message => message.endsWith(`: ${text}`)), text);
  }
  assert.equal(actual.length, 9);
});

test("dynamic data and technical literals stay outside the copy policy", t => {
  const root = tempTree(t, {
    "panel.tsx": `
      const config = { title: "中文配置", status: "enabled" };
      const sql = "SELECT '中文记录'";
      const formula = "SUM(余额)";
      const rows = [{ name: "供应链部", label: "中文业务值" }];
      const model = useAnswer();
      console.error("中文诊断");
      export const View = () => <section data-mode="中文配置">
        <input name="业务名称" value="未保存输入" />
        <pre>{sql}</pre><code>{formula}</code><kbd>Esc</kbd>
        <label>{item.label}</label><p>{model.answer}</p><span>{config.title}</span>
        <span>{\`\${model.page} / \${model.pageCount}\`}</span>
        <Table rows={rows} /><button aria-label={t("save")}>{t("save")}</button>
      </section>;
    `,
    "probe.test.tsx": '<h1>测试夹具标题</h1>',
  });
  assert.deepEqual(debtSnapshot(scanCopy(root)), {});
});

test("copy ratchet allows only existing sites and occurrence counts, even at equal totals", t => {
  const original = 'export function Page() { return <div><button>继续</button></div>; }';
  const originalScan = scanCopy(tempTree(t, { "screen.tsx": original }));
  const base = debtSnapshot(originalScan);
  assert.deepEqual(newCopy(originalScan, base), []);
  const check = (name, source) => newCopy(scanCopy(tempTree(t, { [name]: source })), base);
  assert.deepEqual(check("screen.tsx", "\n" + original), []);
  assert.match(check("moved.tsx", original)[0], /moved\.tsx/);
  assert.match(check("screen.tsx", original.replace("Page()", "Renamed()"))[0], /继续/);
  assert.match(check("screen.tsx", original.replace("button>", "h1>").replace("/button>", "/h1>"))[0], /继续/);
  assert.match(check("screen.tsx", original.replace("继续", "Next"))[0], /Next/);
  assert.match(check("screen.tsx", original.replace("</div>", "<button>继续</button></div>"))[0], /继续/);
  assert.match(check("screen.tsx", original.replace("继续", "Next /* i18n-ignore */"))[0], /Next/);
  const clean = scanCopy(tempTree(t, { "screen.tsx": original.replace("继续", "{t('action.continue')}") }));
  assert.deepEqual(newCopy(clean, base), []);
  const tightened = debtSnapshot(clean);
  assert.deepEqual(tightened, {});
  assert.match(newCopy(originalScan, tightened)[0], /继续/);
});

test("renaming product copy to an excluded test file cannot hide a live runtime import", t => {
  const root = tempTree(t, {
    "src/screen.tsx": 'export { Dialog } from "./dialog.test.tsx";',
    "src/dialog.test.tsx": 'export const Dialog = () => <button>继续</button>;',
  });
  assert.throws(() => scanCopy(join(root, "src")), /runtime imports outside the copy scan/);
});

test("the scan rejects moving a live component outside the frontend source tree", t => {
  const root = tempTree(t, {
    "src/main.ts": 'void import("../e2e/screen.tsx");',
    "e2e/screen.tsx": 'export const Screen = () => <button>继续</button>;',
  });
  assert.throws(() => scanCopy(join(root, "src")), /runtime imports outside the copy scan/);
});

test("direct confirmation props are scanned and identical siblings cannot trade debt", t => {
  const original = '<ConfirmDialog content="Confirm your choice"><button>Save</button><button>Cancel</button></ConfirmDialog>';
  const base = debtSnapshot(scanCopy(tempTree(t, { "panel.tsx": original })));
  const moved = original.replace(">Save<", ">{t('save')}<").replace(">Cancel<", ">Save<");
  const candidate = scanCopy(tempTree(t, { "panel.tsx": moved.replace("Confirm your choice", "Confirm again") }));
  const violations = newCopy(candidate, base);
  assert.equal(violations.length, 2);
  assert.ok(violations.some(message => message.endsWith("content: Confirm again")));
  assert.ok(violations.some(message => message.endsWith("child: Save")));
});

test("legacy siblings can be removed without moving copy between surviving slots", t => {
  const initial = "<div><p>Legacy heading</p><p>Legacy description</p></div>";
  const base = debtSnapshot(scanCopy(tempTree(t, { "panel.tsx": initial })));
  const deletion = initial.replace("<p>Legacy heading</p>", "");
  assert.deepEqual(newCopy(scanCopy(tempTree(t, { "panel.tsx": deletion })), base), []);
  const moved = initial.replace("Legacy description", "{t('description')}").replace("Legacy heading", "Legacy description");
  assert.equal(newCopy(scanCopy(tempTree(t, { "panel.tsx": moved })), base).length, 1);
});

test("shared dialog props, shorthand confirmation labels, and separate toast branches are recognized", t => {
  const body = `function edit(save) {
    const title = "Delete now?";
    confirmAction({ title });
    if (save) toast.error("Save failed");
    else toast.error(t("loadFailed"));
    return <FormModal subtitle="Edit the record"><ConfirmDialog details={["不可恢复"]} /></FormModal>;
  }`;
  const base = debtSnapshot(scanCopy(tempTree(t, { "panel.tsx": body })));
  for (const value of ["Delete now?", "Edit the record", "不可恢复", "Save failed"]) {
    assert.ok(base["panel.tsx"].some(row => row.endsWith(`: ${value}`)), value);
  }
  const moved = body.replace('"Save failed"', 't("saveFailed")').replace('t("loadFailed")', '"Save failed"');
  const errors = newCopy(scanCopy(tempTree(t, { "panel.tsx": moved })), base);
  assert.equal(errors.length, 1);
  assert.match(errors[0], /Save failed/);
});

test("toast argument branches and JSX text relative to elements remain anchored", t => {
  const before = `function View(edit) {
    toast.success(edit ? "Updated" : t("saved"));
    return <p><Icon />Legacy</p>;
  }`;
  const after = before.replace('"Updated" : t("saved")', 't("updated") : "Updated"')
    .replace("<Icon />Legacy", "Legacy<Icon />");
  const base = debtSnapshot(scanCopy(tempTree(t, { "panel.tsx": before })));
  const violations = newCopy(scanCopy(tempTree(t, { "panel.tsx": after })), base);
  assert.equal(violations.length, 2);
  assert.ok(violations.some(error => error.endsWith("toast.success: Updated")));
  assert.ok(violations.some(error => error.endsWith("child: Legacy")));
});

test("source-ordered slot matching rejects reordering and accepts duplicate copy after deletions", t => {
  const before = "<div><p>Remove first</p><p>First label</p><p>Second label</p><p>Remove last</p></div>";
  const reordered = "<div><p>Second label</p><p>First label</p></div>";
  const base = debtSnapshot(scanCopy(tempTree(t, { "panel.tsx": before })));
  assert.ok(newCopy(scanCopy(tempTree(t, { "panel.tsx": reordered })), base).length > 0);

  const siblings = Array.from({ length: 13 }, (_, i) => i === 2 || i === 10 ? "<p>Repeated copy</p>" : "<p />");
  // Keep the same JSX shape for localized siblings and literal siblings.
  const nodes = siblings.map(sibling => sibling === "<p />" ? "<p>{t('label')}</p>" : sibling);
  const duplicated = debtSnapshot(scanCopy(tempTree(t, { "panel.tsx": "<div>" + nodes.join("") + "</div>" })));
  const survivors = [0, 2, 5, 10].map(i => nodes[i]).join("");
  assert.deepEqual(newCopy(scanCopy(tempTree(t, { "panel.tsx": "<div>" + survivors + "</div>" })), duplicated), []);
});

test("branch predicates tolerate whitespace and comments without changing legacy copy", t => {
  const before = 'function View(a, b) { if (a && b) toast.error("保留原文"); }';
  const formatted = before.replace("a && b", "a\n && /* note */ b");
  const base = debtSnapshot(scanCopy(tempTree(t, { "panel.tsx": before })));
  assert.deepEqual(newCopy(scanCopy(tempTree(t, { "panel.tsx": formatted })), base), []);
});
