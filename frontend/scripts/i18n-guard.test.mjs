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
  const registration = `
    import zhCore from "./locales/zh-CN/core.json" with { type: "json" };
    import enCore from "./locales/en-US/core.json" with { type: "json" };
    import zhPage from "./locales/zh-CN/newPage.json" with { type: "json" };
    import enPage from "./locales/en-US/newPage.json" with { type: "json" };
    import { DEFAULT_LANGUAGE } from "./locale.ts";
    const resources = {
      "zh-CN": { core: zhCore, newPage: zhPage },
      "en-US": { core: enCore, newPage: enPage },
    } as const;
    export const i18nReady = i18n.use(plugin).init({ resources, fallbackLng: DEFAULT_LANGUAGE, ns: ["core", "newPage"] });
    throw new Error("This source must be parsed, never executed");
  `;
  const localeModule = 'export const DEFAULT_LANGUAGE = "zh-CN";';
  assert.equal(verifyBundles(bundles, registration, localeModule), 2);
  assert.throws(() => verifyBundles(bundles, registration.replace('ns: ["core", "newPage"]', 'ns: ["core"]'), localeModule), /registered/);
  assert.throws(() => verifyBundles(bundles, registration.replace("newPage: enPage", "newPage: zhPage"), localeModule), /registered/);
  assert.throws(() => verifyBundles(bundles, registration.replace("init({ resources,", "init({ ...unknown, resources,"), localeModule), /unsupported/);
  assert.throws(() => verifyBundles(bundles, registration, localeModule.replace("zh-CN", "en-US")), /fall back/);
  rmSync(join(root, "en-US/newPage.json"));
  assert.throws(() => verifyBundles(loadBundles(root), registration, localeModule), /namespace files differ/);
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

test("bundle roots must be objects and ordinal groups do not shadow ordinary keys", () => {
  assert.throws(() => validatePair("namespace", "字串", "String"), /namespace root/);
  const zh = { rank_ordinal: "排名", rank_ordinal_other: "{{count}} 名" };
  const en = {
    rank_ordinal: "Rank", rank_ordinal_one: "{{count}}st", rank_ordinal_two: "{{count}}nd",
    rank_ordinal_few: "{{count}}rd", rank_ordinal_other: "{{count}}th",
  };
  assert.equal(validatePair("namespace", zh, en), 2);
  assert.throws(() => validatePair("namespace", zh, { ...en, rank_ordinal_one: "First" }), /rank_ordinal_one interpolation/);
});

test("known spread props and aliased feedback helpers expose static copy", t => {
  const root = tempTree(t, {
    "feedback.ts": `export const toast = { error };
      export function confirmDelete(options) { return options; }`,
    "panel.tsx": `
      import { toast as notify, confirmDelete as remove } from "./feedback.ts";
      const props = { "aria-label": "固定按钮", value: "业务值" };
      const extra = { ...props, title: "Inspect item" };
      notify.error("Unable to save");
      remove({ title: "Delete the item?" });
      export const Foo = () => <button {...extra} {...dynamicData} />;
    `,
  });
  const entries = debtSnapshot(scanCopy(root))["panel.tsx"];
  for (const message of ["固定按钮", "Inspect item", "Unable to save", "Delete the item?"]) {
    assert.ok(entries.some(row => row.endsWith(`: ${message}`)), message);
  }
  assert.equal(entries.length, 4);
});

test("short-circuit conditions distinguish otherwise identical JSX branches", t => {
  const source = `<>{enabled && <p>Legacy</p>}{disabled && <p>{t('disabled')}</p>}</>`;
  const base = debtSnapshot(scanCopy(tempTree(t, { "panel.tsx": source })));
  const moved = source.replace(">Legacy<", ">{t('enabled')}<").replace("{t('disabled')}", "Legacy");
  const check = scanCopy(tempTree(t, { "panel.tsx": moved }));
  assert.equal(newCopy(check, base).length, 1);
});

test("inserting translated siblings preserves debt and a same-size transfer still fails", t => {
  const source = "<section><p>Legacy</p><p>{t('details')}</p></section>";
  const base = debtSnapshot(scanCopy(tempTree(t, { "panel.tsx": source })));
  const insertion = source.replace("<section>", "<section><p>{t('newLabel')}</p>");
  assert.deepEqual(newCopy(scanCopy(tempTree(t, { "panel.tsx": insertion })), base), []);
  const moved = source.replace(">Legacy<", ">{t('existing')}<").replace("{t('details')}", "Legacy");
  assert.equal(newCopy(scanCopy(tempTree(t, { "panel.tsx": moved })), base).length, 1);
});

test("React keys keep debt attached to the same control even if siblings are inserted", t => {
  const a = `<p key="summary">Legacy</p>`;
  const b = `<p key={"details"}>{t('details')}</p>`;
  const extra = `<p key="help">{t('help')}</p>`;
  const scan = body => scanCopy(tempTree(t, { "panel.tsx": `<>${body}</>` }));
  const base = debtSnapshot(scan(a + b));
  assert.deepEqual(newCopy(scan(extra + a + b), base), []);
  assert.deepEqual(newCopy(scan(a.replace('key="summary"', "key={'summary'}") + b), base), []);
  const moved = a.replace("Legacy", "{t('summary')}") + b.replace("{t('details')}", "Legacy") + extra;
  assert.equal(newCopy(scan(moved), base).length, 1);
});

test("React key identity uses decoded JSX attributes and coerced numeric literals", t => {
  const scan = key => scanCopy(tempTree(t, { "panel.tsx": `<p key=${key}>Legacy</p>` }));
  const numeric = debtSnapshot(scan('"42"'));
  for (const key of ["{42}", "{0x2a}", "{4_2n}", "{(42)}"]) assert.deepEqual(newCopy(scan(key), numeric), []);
  assert.deepEqual(newCopy(scan("{-0}"), debtSnapshot(scan('"0"'))), []);
  assert.deepEqual(newCopy(scan("{-42n}"), debtSnapshot(scan('"-42"'))), []);
  assert.deepEqual(newCopy(scan("{null}"), debtSnapshot(scan('"null"'))), []);
  const entity = debtSnapshot(scan('"A&amp;B"'));
  assert.deepEqual(newCopy(scan("{'A&B'}"), entity), []);
  assert.equal(newCopy(scan("{'A&amp;B'}"), entity).length, 1);
  const mixed = debtSnapshot(scan('"A&amp;&#x110000;&#1114112;&#x1F600;B"'));
  assert.deepEqual(newCopy(scan("{'A&&#x110000;&#1114112;😀B'}"), mixed), []);
  assert.equal(newCopy(scan("{'A&&#x110001;&#1114112;😀B'}"), mixed).length, 1);
});

test("collection labels stay bound to their option value and static spreads are scanned", t => {
  const a = `{value:"abbr:asc",label:"Legacy"}`;
  const b = `{value:"name:asc",label:t("name")}`;
  const scan = body => scanCopy(tempTree(t, { "panel.tsx": `const presets = [${body}]; <Select items={presets} />` }));
  const base = debtSnapshot(scan([a, b].join(",")));
  assert.deepEqual(newCopy(scan([b, a].join(",")), base), []);
  assert.deepEqual(newCopy(scan([a.replace('"abbr:asc"', "'abbr:asc'"), b].join(",")), base), []);
  const moved = a.replace('"Legacy"', 't("abbr")') + "," + b.replace('t("name")', '"Legacy"');
  assert.equal(newCopy(scan(moved), base).length, 1);
  const spread = scanCopy(tempTree(t, { "panel.tsx": `const presets = [${a}]; <Select items={[...presets]} />` }));
  assert.match(debtSnapshot(spread)["panel.tsx"][0], /items.label: Legacy$/);
});

test("the copy ratchet distinguishes resolved option aliases and ignores a spread's offset for keyed values", t => {
  const scan = body => scanCopy(tempTree(t, { "panel.tsx": body }));
  const a = 'const a = {value:"a", label:"Legacy"};';
  const b = 'const b = {value:"b", label:t("b")};';
  const aliases = debtSnapshot(scan(a + b + "<Select items={[a,b]} />;"));
  const moved = a.replace('"Legacy"', 't("a")') + b.replace('t("b")', '"Legacy"') + "<Select items={[b,a]} />;";
  assert.equal(newCopy(scan(moved), aliases).length, 1);

  const spread = a + b + "const extras = condition ? [a] : []; <Select items={[...extras,b]} />;";
  const inserted = spread.replace("[...extras,b]", '[{value:"new",label:t("new")},...extras,b]');
  const existing = debtSnapshot(scan(spread));
  assert.deepEqual(newCopy(scan(inserted), existing), []);
});

test("explicit and spread children plus immutable feedback aliases are scanned", t => {
  const root = tempTree(t, { "panel.tsx": `
    const notify = toast;
    const handle = notify.error;
    const remove = confirmDelete;
    handle("Unable to save");
    remove({ title: "Delete the item?" });
    <><button children="Review request" /><button {...{children: "批准请求"}} />
      <code children="SELECT DISTINCT id FROM records" /></>;
  ` });
  const entries = debtSnapshot(scanCopy(root))["panel.tsx"];
  assert.deepEqual(entries.map(entry => entry.split(" ").slice(2).join(" ")), [
    "toast.error: Unable to save", "confirmDelete.title: Delete the item?", "child: Review request", "child: 批准请求",
  ]);
});

test("feedback aliases into an imported namespace preserve known call checks", t => {
  const root = tempTree(t, {
    "feedback.ts": "export const toast = {error}; export function confirmDelete(options) {}",
    "panel.tsx": `
      import * as feedback from "./feedback.ts";
      const toast = feedback.toast;
      const remove = feedback.confirmDelete;
      toast.error("Try again");
      remove({title:"Confirm deletion"});
      feedback.toast.error("Refresh failed");
    `,
  });
  const entries = debtSnapshot(scanCopy(root))["panel.tsx"];
  assert.deepEqual(entries.map(entry => entry.split(" ").slice(2).join(" ")), [
    "toast.error: Try again", "confirmDelete.title: Confirm deletion", "toast.error: Refresh failed",
  ]);
});
