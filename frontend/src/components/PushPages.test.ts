import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

import { i18n } from "../i18n/index.ts";
import { RemoteDiagnosticError } from "../api/http.ts";
import { pushErrorMessage } from "../hooks/usePushModule.ts";
import { PUSH_SYSTEMS } from "../data/pushSystems.ts";
import {
  comparePushSystemImportance,
  isValidLatestOutputTime,
  normalizeLatestOutputTime,
} from "../utils/push.ts";
import { DEFAULT_AUTH_OPTIONS } from "./push/pushConstants.ts";
import {
  PUSH_JOB_TABLE_COLUMNS,
  getPushJobTableValues,
} from "./push/pushJobTable.ts";
import { formatFreq, getJobFormFieldLabel, validateJob, validateSystem } from "./push/pushUtils.ts";

const defaultsPath = fileURLToPath(
  new URL("../config/defaults.ts", import.meta.url),
);
const commonCodesPath = fileURLToPath(
  new URL("../data/commonCodes.ts", import.meta.url),
);
const pushHookPath = fileURLToPath(
  new URL("../hooks/usePushModule.ts", import.meta.url),
);
const locationPath = fileURLToPath(
  new URL("../routing/location.ts", import.meta.url),
);
const pagePath = fileURLToPath(new URL("./PushPages.tsx", import.meta.url));
const pushSidebarPath = fileURLToPath(
  new URL("./sidebar/PushSidebar.tsx", import.meta.url),
);
const systemListPath = fileURLToPath(
  new URL("./push/PushSystemList.tsx", import.meta.url),
);
const jobListPath = fileURLToPath(
  new URL("./push/PushJobList.tsx", import.meta.url),
);
const systemEditorPath = fileURLToPath(
  new URL("./push/SystemEditor.tsx", import.meta.url),
);
const jobEditorPath = fileURLToPath(
  new URL("./push/JobEditor.tsx", import.meta.url),
);
const constantsPath = fileURLToPath(
  new URL("./push/pushConstants.ts", import.meta.url),
);
const pushApiPath = fileURLToPath(new URL("../api/push.ts", import.meta.url));
const utilsPath = fileURLToPath(
  new URL("./push/pushUtils.ts", import.meta.url),
);
const timeInputPath = fileURLToPath(
  new URL("./common/TimeInput.tsx", import.meta.url),
);
const readSources = async (...paths: string[]) =>
  (await Promise.all(paths.map((path) => readFile(path, "utf8")))).join("\n");

test("push systems keep downstream and data-developer contacts separate", async () => {
  const source = await readSources(systemListPath, systemEditorPath);

  assert.match(source, /t\("system\.downstreamContact"\)/);
  assert.match(source, /t\("system\.dataDeveloperContact"\)/);
  assert.match(source, /downstreamContact/);
  assert.match(source, /dataDeveloperContact/);
  assert.equal(
    PUSH_SYSTEMS.every(
      (system) => typeof system.downstreamContact === "string",
    ),
    true,
  );
  assert.equal(
    PUSH_SYSTEMS.every(
      (system) => typeof system.dataDeveloperContact === "string",
    ),
    true,
  );
});

test("public push cards keep business contacts without exposing connection details", async () => {
  const [source, api] = await Promise.all([
    readFile(systemListPath, "utf8"),
    readFile(pushApiPath, "utf8"),
  ]);

  assert.match(source, /t\("system\.downstreamContact"\)/);
  assert.match(source, /t\("system\.dataDeveloperContact"\)/);
  assert.doesNotMatch(api, /host: system\.host/);
  assert.match(api, /downstreamContact: system\.downstreamContact/);
  assert.match(api, /dataDeveloperContact: system\.dataDeveloperContact/);
});

test("push demo auth values follow the backend contract", async () => {
  const source = await readSources(defaultsPath, commonCodesPath);

  assert.match(
    source,
    /DEFAULT_PUSH_AUTH_OPTIONS = \["密钥认证", "账号密码"\]/,
  );
  assert.match(
    source,
    /category\("PUSH_AUTH_TYPE", "下游认证方式", \["密钥认证", "账号密码"\]\)/,
  );
  assert.equal(
    PUSH_SYSTEMS.every((system) => DEFAULT_AUTH_OPTIONS.includes(system.auth)),
    true,
  );
});

test("push jobs rely on system contacts instead of a duplicated owner", async () => {
  const source = await readSources(jobListPath, jobEditorPath);

  assert.doesNotMatch(source, /作业负责人/);
  assert.doesNotMatch(source, /job\.owner|form\.owner/);
  assert.equal(
    PUSH_SYSTEMS.every((system) =>
      system.jobs.every((job) => !("owner" in job)),
    ),
    true,
  );
});

test("push public job projection retains filenames and omits internal paths", async () => {
  const source = await readFile(pushApiPath, "utf8");

  assert.doesNotMatch(source, /sourcePath: job\.sourcePath/);
  assert.doesNotMatch(source, /targetPath: job\.targetPath/);
  assert.match(source, /sourceFileName: job\.sourceFileName/);
  assert.match(source, /fields: clone\(job\.fields \|\| \[\]\)/);
});

test("push job table keeps public business columns without connection paths", async () => {
  const source = await readFile(jobListPath, "utf8");
  const columnKeys = ["job", "frequency", "status", "action"];

  assert.deepEqual(
    PUSH_JOB_TABLE_COLUMNS.map((column) => column.key),
    columnKeys,
  );
  assert.equal(PUSH_JOB_TABLE_COLUMNS.length, columnKeys.length);
  assert.match(source, /PUSH_JOB_TABLE_COLUMNS\.map/);
  assert.match(source, /getPushJobTableValues\(job\)/);
  assert.doesNotMatch(source, /job\.sourcePath|job\.targetPath/);

  const cells = getPushJobTableValues({
    cn: "客户声音分析台每日推送",
    sourceFileName: "source.json",
    targetFileName: "target.json",
    freqType: "T+1",
    enabled: true,
  });
  assert.deepEqual(Object.keys(cells), columnKeys);
  assert.equal(cells.job.sourceFileName, "source.json");
  assert.equal(cells.job.targetFileName, "target.json");
  assert.equal(cells.frequency, "T+1");
  assert.equal(cells.status, "启用");
  assert.equal(cells.action, "编辑");
});

test("push system importance defaults and latest output time rules are explicit", async () => {
  const source = await readSources(systemListPath, systemEditorPath);
  const systemEditorSource = await readFile(systemEditorPath, "utf8");
  const timeInputSource = await readFile(timeInputPath, "utf8");

  assert.equal(
    PUSH_SYSTEMS.every((system) => system.importanceLevel === "normal"),
    true,
  );
  assert.equal(
    PUSH_SYSTEMS.every((system) => system.latestOutputTime === ""),
    true,
  );
  assert.equal(isValidLatestOutputTime("important", ""), true);
  assert.equal(isValidLatestOutputTime("important", "00:00"), true);
  assert.equal(isValidLatestOutputTime("important", "23:59"), true);
  assert.equal(isValidLatestOutputTime("important", "24:00"), false);
  assert.equal(isValidLatestOutputTime("important", "8:30"), false);
  assert.equal(normalizeLatestOutputTime("normal", "08:30"), "");
  assert.equal(normalizeLatestOutputTime("important", " 08:30 "), "08:30");
  assert.ok(
    source.includes('className={`sys-card${isImportant ? " important" : ""}`}'),
  );
  assert.match(source, /t\("system\.deadline"\)/);
  assert.match(systemEditorSource, /className="push-system-editor"/);
  assert.match(systemEditorSource, /<Input\s+type="time"\s+step=\{60\}/);
  assert.doesNotMatch(systemEditorSource, /<TimeInput/);
  assert.match(systemEditorSource, /disabled=\{form\.importanceLevel !== "important"\}/);
  assert.match(timeInputSource, /type="time"/);
  assert.match(timeInputSource, /step=\{step\}/);
});

test("push systems sort important entries first while preserving peer order", () => {
  const systems = [
    { id: "normal-a", importanceLevel: "normal" },
    { id: "important-a", importanceLevel: "important" },
    { id: "unknown" },
    { id: "important-b", importanceLevel: "important" },
    { id: "normal-b", importanceLevel: "normal" },
  ];

  assert.deepEqual(
    systems
      .slice()
      .sort(comparePushSystemImportance)
      .map((system) => system.id),
    ["important-a", "important-b", "normal-a", "unknown", "normal-b"],
  );
});

test("push system list marks important rows with a label and semantic background class", async () => {
  const source = await readFile(systemListPath, "utf8");

  assert.match(
    source,
    /className=\{isImportant \? "sys-row-important" : undefined\}/,
  );
  assert.match(
    source,
    /\{isImportant \? <span className="tag tag-danger">\{t\("system\.important"\)\}<\/span> : null\}/,
  );
});

test("push sidebar filters systems by importance with counts and a clearable selection", async () => {
  const source = await readSources(defaultsPath, pushHookPath, pushSidebarPath);

  assert.match(source, /importanceLevel: null/);
  assert.match(source, /title=\{t\("system\.importance"\)\}/);
  assert.match(source, /\{ value: "important", label: t\("system\.important"\) \}/);
  assert.match(source, /\{ value: "normal", label: t\("system\.normal"\) \}/);
  assert.match(source, /pushFacets\.importanceLevel\[item\.value\] \|\| 0/);
  assert.match(
    source,
    /importanceLevel: pushFilter\.importanceLevel \|\| undefined/,
  );
  assert.match(
    source,
    /prev\.importanceLevel === item\.value \? null : item\.value/,
  );
});

test("push importance filter is restored only from supported URL values", async () => {
  const source = await readFile(locationPath, "utf8");

  assert.match(
    source,
    /readAllowedNullable\(\s*searchParams\.get\("importanceLevel"\),\s*\["important", "normal"\],\s*DEFAULT_PUSH_FILTER\.importanceLevel,\s*\)/,
  );
});

test("push importance filter is persisted in the URL", async () => {
  const source = await readFile(locationPath, "utf8");

  assert.match(
    source,
    /if \(pushFilter\.importanceLevel\) params\.set\("importanceLevel", pushFilter\.importanceLevel\)/,
  );
});

test("push system ids allow a numeric prefix without relaxing other ids", async () => {
  const source = await readSources(constantsPath, utilsPath);

  assert.match(source, /const SYSTEM_ID_RE = \/\^\[A-Za-z0-9_\]\+\$\//);
  assert.match(source, /const ID_RE = \/\^\[A-Za-z_\]\[A-Za-z0-9_\]\*\$\//);
  assert.match(source, /t\("validation\.idFormat"\)/);
  assert.doesNotMatch(
    source,
    /系统编号只允许字母、数字和下划线，且不能以数字开头。/,
  );
});

test("push compatibility entrypoint exports all five public components", async () => {
  const source = await readFile(pagePath, "utf8");

  for (const component of [
    "PushSystemList",
    "PushJobList",
    "PushJobDetail",
    "SystemEditor",
    "JobEditor",
  ]) {
    assert.match(source, new RegExp(`export \\{ ${component} \\} from`));
  }
});

test("push utilities preserve frequency formatting and validation", () => {
  assert.equal(formatFreq({ freqType: "T+1", freq: "" }), "T+1");
  assert.equal(formatFreq({ freqType: "每月", freq: "LAST" }), "每月末");
  assert.equal(formatFreq({ freqType: "每周", freq: "1" }), "每周一");

  const validSystem = {
    id: "1_CORE",
    name: "核心系统",
    abbr: "CORE",
    host: "192.0.2.1",
    port: "22",
    importanceLevel: "normal",
    latestOutputTime: "",
  };
  assert.deepEqual(validateSystem(validSystem, [], ""), []);
  const invalidSystemErrors = validateSystem({ ...validSystem, id: "CORE-ID" }, [], "");
  const [invalidSystemError] = invalidSystemErrors;
  assert.ok(invalidSystemError);
  assert.match(invalidSystemError, /字母、数字和下划线/);

  const validJob = {
    cn: "客户推送",
    sourceFileName: "customer.csv",
    freqType: "T+1",
    freq: "",
  };
  const validField = {
    _key: "field-1",
    name: "customer_id",
    cn: "客户编号",
    meaning: "客户编号",
    src: "DWM",
    type: "string",
  };
  assert.deepEqual(validateJob(validJob, [validField]), {
    errors: [],
    fieldErrors: {},
    formFields: {},
  });
  assert.equal(
    validateJob(validJob, [{ ...validField, cn: "" }]).errors.length,
    1,
  );
});

test("push job validation exposes safe keyed errors and caller-owned labels", () => {
  const fields = [
    { _key: "job-row-1", name: "customer_id", cn: "", meaning: "", src: "DWM", type: "string" },
    { _key: "job-row-2", name: "customer_id", cn: "客户编号", meaning: "", src: "DWM", type: "string" },
  ];
  const validation = validateJob(
    { cn: " ", sourceFileName: " ", freqType: "每周", freq: "" },
    fields,
  );

  assert.deepEqual(validation.formFields, {
    cn: "作业名称不能为空。",
    sourceFileName: "湖仓来源文件名不能为空。",
    freq: "请选择「星期几」。",
    "fields.job-row-1.cn": "请输入字段中文名。",
    "fields.job-row-2.name": "字段名重复，请保持唯一。",
  });
  assert.deepEqual(validation.fieldErrors, {
    "job-row-1": { cn: true },
    "job-row-2": { name: true },
  });
  assert.equal(getJobFormFieldLabel("freq", fields, "每周"), "星期几");
  assert.equal(getJobFormFieldLabel("fields.job-row-2.name", fields, "每周"), "字段2字段名");
  assert.equal(getJobFormFieldLabel("fields.unknown.name", fields, "每周"), "表单字段");
});

test("English schedules format built-in parameters and preserve configured codes", () => {
  const t = i18n.getFixedT("en-US", "push");
  assert.equal(formatFreq({ freqType: "每周", freq: "1" }, t), "Every Monday");
  assert.equal(formatFreq({ freqType: "准实时", freq: "30" }, t), "Every 30 minutes");
  assert.equal(formatFreq({ freqType: "每月", freq: "LAST" }, t), "Last day of each month");
  assert.equal(formatFreq({ freqType: "每月", freq: "02" }, t), "Day 02 of each month");
  for (const configured of ["租户季报", "constructor"]) {
    assert.equal(formatFreq({ freqType: configured, freq: "02" }, t), configured);
  }
});

test("push failures render the current language while retaining server diagnostics", () => {
  const en = i18n.getFixedT("en-US", "push");
  const zh = i18n.getFixedT("zh-CN", "push");
  const timeout = new RemoteDiagnosticError({ code: "timeout", timeoutMs: 2000 });
  assert.match(pushErrorMessage(timeout, "error.list", en), /timed out after 2 s/);
  assert.match(pushErrorMessage(timeout, "error.list", zh), /2秒/);
  assert.equal(pushErrorMessage(undefined, "error.detail", en), "Could not load downstream system details.");
  const diagnostic = new Error("下游推送系统加载失败。");
  assert.equal(pushErrorMessage(diagnostic, "error.list", en), diagnostic.message);
});
