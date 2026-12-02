import { VITE_API_MODE } from "../../config/apiMode.ts";
import React from "react";

import { getAssetTables, getDomains, type AssetTableItem } from "../../api/assets.ts";
import { getIndicatorList } from "../../api/indicator.ts";
import { getReportList, getReportOptions, type RemoteReportOptions } from "../../api/report.ts";
import type { MockIndicatorItem } from "../../data/indicators.ts";
import type { MockReportItem, RelatedIndicatorSummary, RelatedTableSummary } from "../../data/reports.ts";
import { buildReportOptionSets } from "../../config/reportOptions.ts";
import { getLegacyAwareOptions, normalizeDictOptions, type OptionInputItem } from "../../utils/optionUtils.ts";
import { getErrorMessage } from "../../utils/ui.ts";
import { AssetReferencePicker, BinaryStatusToggle, DangerZone, FormActionBar, PageHeader } from "../common/index.ts";
import { Icon } from "../ui.tsx";
import {
  Checkbox,
  FormErrorSummary,
  FormField,
  focusFirstFormError,
  mergeFormFieldErrors,
  Input,
  Select,
  Textarea,
  type FormFieldErrors,
} from "../../ui/index.ts";
import { validateReportForm } from "./reportFormErrors.ts";

const REPORT_FORM_ID = "report-editor-form";
const REPORT_FIELD_LABELS: Readonly<Record<string, string>> = {
  code: "报表编码",
  name: "报表名称",
  type: "报表类型",
  domain: "主题域",
  ownerDept: "归属部门",
  ownerName: "负责人",
  statPeriod: "统计周期",
  statCaliber: "统计口径",
  effectiveDate: "生效日期",
  expireDate: "失效日期",
};

interface ReportFormData {
  code: string;
  name: string;
  alias: string;
  type: string;
  domain: string;
  freq: string;
  statPeriod: string;
  statCaliber: string;
  dataDelay: string;
  status: string;
  effectiveDate: string;
  expireDate: string;
  purpose: string;
  statObject: string;
  businessScopeTags: string;
  filterCondition: string;
  specialRule: string;
  ownerDept: string;
  ownerName: string;
  maintainerName: string;
  maintainerSameAsOwner: boolean;
  relatedTables: RelatedTableSummary[];
  relatedIndicators: RelatedIndicatorSummary[];
  remark: string;
}

function createDefaultForm(): ReportFormData {
  return {
    code: "",
    name: "",
    alias: "",
    type: "",
    domain: "",
    freq: "",
    statPeriod: "",
    statCaliber: "",
    dataDelay: "",
    status: "enabled",
    effectiveDate: "",
    expireDate: "",
    purpose: "",
    statObject: "",
    businessScopeTags: "",
    filterCondition: "",
    specialRule: "",
    ownerDept: "",
    ownerName: "",
    maintainerName: "",
    maintainerSameAsOwner: true,
    relatedTables: [],
    relatedIndicators: [],
    remark: "",
  };
}

function createFormState(initial: MockReportItem | null | undefined): ReportFormData {
  const statCaliber = initial?.statCaliber || initial?.dateCaliberOther || initial?.dateCaliber || initial?.timeCaliber || "";
  const dataDelay = initial?.dataDelay || initial?.dataTimelinessCustom || initial?.dataTimeliness || "";
  const maintainerName = initial?.maintainerName || initial?.ownerName || "";
  return {
    ...createDefaultForm(),
    code: initial?.code || "",
    name: initial?.name || "",
    alias: initial?.alias || "",
    type: initial?.type || "",
    domain: initial?.domain || "",
    freq: initial?.freq || "",
    statPeriod: initial?.statPeriod || "",
    statCaliber,
    dataDelay,
    status: initial?.status || "enabled",
    effectiveDate: initial?.effectiveDate || "",
    expireDate: initial?.expireDate || "",
    purpose: initial?.purpose || "",
    statObject: initial?.statObject || "",
    businessScopeTags: initial?.businessScopeTags || initial?.statScope || "",
    filterCondition: initial?.filterCondition || "",
    specialRule: initial?.specialRule || "",
    ownerDept: initial?.ownerDept || "",
    ownerName: initial?.ownerName || "",
    maintainerName,
    maintainerSameAsOwner: !initial?.maintainerName || initial.maintainerName === initial.ownerName,
    relatedTables: Array.isArray(initial?.relatedTables) ? initial.relatedTables : [],
    relatedIndicators: Array.isArray(initial?.relatedIndicators) ? initial.relatedIndicators : [],
    remark: initial?.remark || "",
  };
}

interface DictInputProps {
  value: string;
  onChange: (value: string) => void;
  options: readonly OptionInputItem[];
  listId: string;
  placeholder: string;
  invalid?: boolean | undefined;
  "aria-invalid"?: boolean | "false" | "true" | undefined;
}

function DictInput({ value, onChange, options, listId, placeholder, invalid = false, "aria-invalid": ariaInvalid }: DictInputProps) {
  const selectOptions = getLegacyAwareOptions(normalizeDictOptions(options), value);
  return <>
    <Input aria-label={placeholder} aria-invalid={ariaInvalid} className={`inp${invalid ? " invalid" : ""}`} list={listId} value={value} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} />
    <datalist id={listId}>{selectOptions.map((item) => <option key={item.value} value={item.value}>{item.name}</option>)}</datalist>
  </>;
}

function readText(item: AssetTableItem, key: string): string {
  const value = item[key];
  return typeof value === "string" ? value : "";
}

function normalizeTableCandidate(item: AssetTableItem): RelatedTableSummary {
  const assetId = Number(item.assetId);
  return {
    assetId: Number.isInteger(assetId) && assetId > 0 ? assetId : null,
    tableName: item.name,
    tableCn: readText(item, "labelCn") || readText(item, "cnName") || item.cn || item.desc || "",
    schemaName: readText(item, "schemaName") || readText(item, "schema_name") || readText(item, "schema") || "",
    qualifiedName: readText(item, "qualifiedName") || readText(item, "qualified_name") || "",
    domain: item.domain || "",
    layer: item.layer || item.dataLayer || item.schemaLayer || "",
  };
}

/** Stable picker key: same-name assets stay distinguishable via assetId. */
function tableReferenceKey(item: RelatedTableSummary): string {
  const assetId = Number(item.assetId);
  return Number.isInteger(assetId) && assetId > 0
    ? `asset:${assetId}`
    : `table:${String(item.tableName || "")}`;
}

function withReferenceKey(item: RelatedTableSummary): RelatedTableSummary {
  return { ...item, refKey: tableReferenceKey(item) };
}

function normalizeIndicatorCandidate(item: MockIndicatorItem): RelatedIndicatorSummary {
  return {
    indicatorId: item.id,
    indicatorName: item.name,
    dimension: item.dimension || "",
    path: item.path || "",
  };
}

function normalizeStatus(value: string | boolean): string {
  return typeof value === "boolean" ? (value ? "enabled" : "disabled") : value;
}

export interface ReportEditorProps {
  mode: "new" | "edit";
  initial: MockReportItem | null;
  onSave: (payload: MockReportItem) => void | Promise<unknown>;
  onCancel: () => void;
  onDelete: (reportCode: string) => void | Promise<unknown>;
  saveBusy?: boolean | undefined;
  serverFieldErrors?: FormFieldErrors | undefined;
  serverFieldErrorFocusRequest?: FormFieldErrors | null | undefined;
  onClearServerFieldError?: ((field: string) => void) | undefined;
}

export function ReportEditor({
  mode,
  initial,
  onSave,
  onCancel,
  onDelete,
  saveBusy = false,
  serverFieldErrors = {},
  serverFieldErrorFocusRequest = null,
  onClearServerFieldError,
}: ReportEditorProps) {
  const isEdit = mode === "edit";
  const isRemoteMode = VITE_API_MODE === "remote";
  const [form, setForm] = React.useState<ReportFormData>(() => createFormState(initial));
  const [touched, setTouched] = React.useState(false);
  const formRef = React.useRef<HTMLDivElement>(null);
  const lifecycleDetailsRef = React.useRef<HTMLDetailsElement>(null);
  const [validationFocusRequest, setValidationFocusRequest] = React.useState(0);
  const handledFocusRequestRef = React.useRef(0);
  const [tableSearch, setTableSearch] = React.useState("");
  const [indicatorSearch, setIndicatorSearch] = React.useState("");
  const [tableCandidates, setTableCandidates] = React.useState<RelatedTableSummary[]>([]);
  const [indicatorCandidates, setIndicatorCandidates] = React.useState<RelatedIndicatorSummary[]>([]);
  const [refLoading, setRefLoading] = React.useState(false);
  const [refError, setRefError] = React.useState("");
  const [referenceRetryRevision, setReferenceRetryRevision] = React.useState(0);
  const [domains, setDomains] = React.useState<string[]>([]);
  const [people, setPeople] = React.useState<string[]>([]);
  const [reportItems, setReportItems] = React.useState<MockReportItem[]>([]);
  const [remoteReportOptions, setRemoteReportOptions] = React.useState<RemoteReportOptions | undefined>();
  const reportOptionSets = React.useMemo(
    () => buildReportOptionSets(reportItems, remoteReportOptions),
    [reportItems, remoteReportOptions],
  );
  const [reportOptionsLoading, setReportOptionsLoading] = React.useState(isRemoteMode);
  const [reportOptionsError, setReportOptionsError] = React.useState("");
  const {
    reportTypes: reportTypeOptions,
    periods: periodOptions,
    statCalibers: statCaliberOptions,
    dataDelays: dataDelayOptions,
    departments: departmentOptions,
  } = reportOptionSets;
  const initialSnapshotRef = React.useRef(JSON.stringify(form));
  const isDirty = initialSnapshotRef.current !== JSON.stringify(form);

  React.useEffect(() => {
    const nextForm = createFormState(initial);
    setForm(nextForm);
    setTouched(false);
    initialSnapshotRef.current = JSON.stringify(nextForm);
  }, [initial]);

  React.useEffect(() => {
    let cancelled = false;

    setRefLoading(true);
    setRefError("");
    setReportOptionsLoading(isRemoteMode);
    setReportOptionsError("");

    void Promise.all([
      getAssetTables(),
      getIndicatorList(),
      getDomains(),
      getReportList(),
    ] as const).then(([loadedTables, indicators, domainItems, loadedReports]) => {
      if (cancelled) return;
      const tables = Array.isArray(loadedTables) ? loadedTables : [];
      const reports = Array.isArray(loadedReports) ? loadedReports : [];
      setReportItems(reports);
      setTableCandidates(tables.map(normalizeTableCandidate));
      setIndicatorCandidates((Array.isArray(indicators) ? indicators : []).map(normalizeIndicatorCandidate));
      setDomains((Array.isArray(domainItems) ? domainItems : []).map((item) => item.name).filter(Boolean));
      const peopleValues = [
        ...reports.flatMap((item) => [item.ownerName, item.maintainerName]),
        ...tables.map((item) => item.owner),
      ].filter((item): item is string => Boolean(item && item.trim()));
      setPeople([...new Set(peopleValues)].sort((a, b) => a.localeCompare(b, "zh-CN")));
    }).catch((error: unknown) => {
      if (!cancelled) setRefError(getErrorMessage(error, "关联资产加载失败。"));
    }).finally(() => {
      if (!cancelled) setRefLoading(false);
    });

    if (isRemoteMode) {
      // Load the authority independently: a slow/empty report list cannot delay
      // or erase valid server candidates, and the completion order is irrelevant.
      void getReportOptions().then((options) => {
        if (!cancelled) setRemoteReportOptions(options);
      }).catch((error: unknown) => {
        if (!cancelled) {
          setRemoteReportOptions(undefined);
          setReportOptionsError(getErrorMessage(error, "请检查权限、网络或服务后重试。"));
        }
      }).finally(() => {
        if (!cancelled) setReportOptionsLoading(false);
      });
    } else {
      setRemoteReportOptions(undefined);
      setReportOptionsLoading(false);
    }
    return () => {
      cancelled = true;
    };
  }, [isRemoteMode, referenceRetryRevision]);

  const errors: FormFieldErrors = React.useMemo(
    () => mergeFormFieldErrors(serverFieldErrors, touched ? validateReportForm(form) : {}),
    [form, serverFieldErrors, touched],
  );
  const hasLifecycleErrors = Boolean(errors["effectiveDate"] || errors["expireDate"]);

  React.useLayoutEffect(() => {
    if (!validationFocusRequest || handledFocusRequestRef.current === validationFocusRequest) return;
    handledFocusRequestRef.current = validationFocusRequest;

    let firstInvalidField = "";
    for (const marker of formRef.current?.querySelectorAll<HTMLElement>("[data-form-field]") ?? []) {
      const field = marker.getAttribute("data-form-field");
      if (field && errors[field]) {
        firstInvalidField = field;
        break;
      }
    }
    if (firstInvalidField === "effectiveDate" || firstInvalidField === "expireDate") {
      if (lifecycleDetailsRef.current) lifecycleDetailsRef.current.open = true;
    }
    focusFirstFormError(formRef.current, errors, "auto");
  }, [errors, validationFocusRequest]);

  React.useLayoutEffect(() => {
    if (!serverFieldErrorFocusRequest) return;
    if (serverFieldErrorFocusRequest["effectiveDate"] || serverFieldErrorFocusRequest["expireDate"]) {
      if (lifecycleDetailsRef.current) lifecycleDetailsRef.current.open = true;
    }
    focusFirstFormError(formRef.current, serverFieldErrorFocusRequest, "smooth");
  }, [serverFieldErrorFocusRequest]);

  const setValues = (nextValues: Partial<ReportFormData>) => {
    Object.keys(nextValues).forEach((field) => onClearServerFieldError?.(field));
    setForm((prev) => ({ ...prev, ...nextValues }));
  };

  const setValue = <K extends keyof ReportFormData>(key: K, value: ReportFormData[K]) => {
    setValues({ [key]: value });
  };

  const tableOptions = React.useMemo(() => {
    const keyword = tableSearch.trim().toLowerCase();
    const selected = new Set(form.relatedTables.map(tableReferenceKey));
    return tableCandidates.map(withReferenceKey).filter((item) => {
      if (selected.has(tableReferenceKey(item))) return false;
      if (!keyword) return true;
      return [item.tableName, item.schemaName, item.qualifiedName, item.tableCn, item.domain, item.layer]
        .some((value) => String(value || "").toLowerCase().includes(keyword));
    }).slice(0, 20);
  }, [form.relatedTables, tableCandidates, tableSearch]);

  const selectedTableReferences = React.useMemo(
    () => form.relatedTables.map(withReferenceKey),
    [form.relatedTables],
  );

  const indicatorOptions = React.useMemo(() => {
    const keyword = indicatorSearch.trim().toLowerCase();
    const selected = new Set(form.relatedIndicators.map((item) => item.indicatorId));
    return indicatorCandidates.filter((item) => {
      if (selected.has(item.indicatorId)) return false;
      if (!keyword) return true;
      return [item.indicatorId, item.indicatorName, item.path, item.dimension]
        .some((value) => String(value || "").toLowerCase().includes(keyword));
    }).slice(0, 20);
  }, [form.relatedIndicators, indicatorCandidates, indicatorSearch]);

  const addRelatedTable = (item: RelatedTableSummary) => {
    setValues({ relatedTables: [...form.relatedTables, withReferenceKey(item)] });
  };

  const removeRelatedTable = (referenceKey: string) => {
    setValues({ relatedTables: form.relatedTables.filter((item) => tableReferenceKey(item) !== referenceKey) });
  };

  const addRelatedIndicator = (item: RelatedIndicatorSummary) => {
    setValues({ relatedIndicators: [...form.relatedIndicators, item] });
  };

  const removeRelatedIndicator = (indicatorId: string) => {
    setValues({ relatedIndicators: form.relatedIndicators.filter((item) => item.indicatorId !== indicatorId) });
  };

  const submit = () => {
    const nextErrors = validateReportForm(form);
    setTouched(true);
    if (saveBusy) return;
    if (Object.keys(nextErrors).length) {
      setValidationFocusRequest((request) => request + 1);
      return;
    }

    void onSave({
      code: form.code.trim().toUpperCase(),
      name: form.name.trim(),
      alias: form.alias.trim(),
      type: form.type.trim(),
      domain: form.domain.trim(),
      freq: form.freq.trim(),
      statPeriod: form.statPeriod.trim(),
      dateCaliber: form.statCaliber.trim(),
      dateCaliberOther: "",
      dataTimeliness: form.dataDelay.trim(),
      dataTimelinessCustom: "",
      statCaliber: form.statCaliber.trim(),
      dataDelay: form.dataDelay.trim(),
      businessScopeTags: form.businessScopeTags.trim(),
      status: form.status,
      effectiveDate: form.effectiveDate.trim(),
      expireDate: form.expireDate.trim(),
      purpose: form.purpose.trim(),
      statObject: form.statObject.trim(),
      statScope: form.businessScopeTags.trim(),
      timeCaliber: form.statCaliber.trim(),
      filterCondition: form.filterCondition.trim(),
      specialRule: form.specialRule.trim(),
      ownerDept: form.ownerDept.trim(),
      ownerName: form.ownerName.trim(),
      maintainerName: form.maintainerSameAsOwner ? form.ownerName.trim() : form.maintainerName.trim(),
      relatedTables: form.relatedTables,
      relatedIndicators: form.relatedIndicators,
      remark: form.remark.trim(),
      updatedBy: initial?.updatedBy || "",
      updatedAt: initial?.updatedAt || "",
    });
  };

  return (
    <div id={REPORT_FORM_ID} ref={formRef}>
      <PageHeader
        breadcrumbs={[
          { label: "报表资产", onClick: onCancel },
          { label: isEdit ? "编辑报表" : "新增报表" },
        ]}
        icon={isEdit ? "edit" : "plus"}
        title={isEdit ? "编辑报表" : "新增报表"}
        subtitle={isEdit ? form.code : "登记新的报表台账并维护归属信息和关联引用。"}
      />

      <FormErrorSummary
        formId={REPORT_FORM_ID}
        errors={errors}
        getFieldLabel={(field) => REPORT_FIELD_LABELS[field] || "表单字段"}
        onBeforeFocus={(field) => {
          if (field === "effectiveDate" || field === "expireDate") {
            if (lifecycleDetailsRef.current) lifecycleDetailsRef.current.open = true;
          }
        }}
      />
      {reportOptionsError ? (
        <div className="match-hint" role="alert" style={{ color: "var(--danger)" }}>
          报表候选加载失败；当前不会使用本地演示候选。{` ${reportOptionsError} `}
          <button className="btn" type="button" onClick={() => setReferenceRetryRevision((revision) => revision + 1)}>
            重试加载报表候选
          </button>
        </div>
      ) : null}
      {reportOptionsLoading ? <div className="match-hint" role="status">正在加载服务端报表候选…</div> : null}

      <div className="form-card">
        <h3><Icon name="hash" size={14} />基本信息</h3>
        <div className="form-grid">
          <FormField className="fl" formId={REPORT_FORM_ID} name="code" label="报表编码" error={errors["code"]}>
            <Input aria-label="报表编码" className={`inp mono${errors["code"] ? " invalid" : ""}`} value={form.code} onChange={(event) => setValue("code", event.target.value)} placeholder="例如：RPT_PAY_DAILY" />
          </FormField>
          <FormField className="fl" formId={REPORT_FORM_ID} name="name" label="报表名称" error={errors["name"]}>
            <Input aria-label="报表名称" className={`inp${errors["name"] ? " invalid" : ""}`} value={form.name} onChange={(event) => setValue("name", event.target.value)} placeholder="例如：支付交易日报" />
          </FormField>
          <div className="fl">
            <label>报表别名</label>
            <Input aria-label="报表别名" className="inp" value={form.alias} onChange={(event) => setValue("alias", event.target.value)} placeholder="例如：支付日结报表" />
          </div>
          <FormField className="fl" formId={REPORT_FORM_ID} name="type" label="报表类型" error={errors["type"]}>
            <>
              <Select<string>
                aria-label="报表类型"
                aria-invalid={Boolean(errors["type"])}
                className={`sel${errors["type"] ? " invalid" : ""}`}
                placeholder="请选择报表类型"
                items={[{ label: "请选择报表类型", value: "" }, ...getLegacyAwareOptions(normalizeDictOptions(reportTypeOptions), form.type).map((item) => ({ label: item.name, value: item.value }))]}
                value={form.type || ""}
                onValueChange={(value) => setValue("type", value || "")}
              />
              {isRemoteMode && !reportOptionsLoading && !reportOptionsError && reportTypeOptions.length === 0 ? (
                <div className="match-hint" role="status">服务端尚未配置报表类型，请先维护 REPORT_TYPE 参数字典。</div>
              ) : null}
            </>
          </FormField>
          <div className="fl">
            <label>状态</label>
            <BinaryStatusToggle mode="status" value={form.status} onChange={(value) => setValue("status", normalizeStatus(value))} />
          </div>
        </div>
      </div>

      <div className="form-card">
        <h3><Icon name="user" size={14} />业务归属</h3>
        <div className="form-grid">
          <FormField className="fl" formId={REPORT_FORM_ID} name="domain" label="主题域" error={errors["domain"]}>
            <Select<string>
              aria-label="主题域"
              className={`sel${errors["domain"] ? " invalid" : ""}`}
              placeholder="请选择主题域"
              items={[{ label: "请选择主题域", value: "" }, ...[...new Set([...domains, ...(form.domain ? [form.domain] : [])])].map((name) => ({ label: name, value: name }))]}
              value={form.domain || ""}
              onValueChange={(value) => setValue("domain", value || "")}
            />
          </FormField>
          <FormField className="fl" formId={REPORT_FORM_ID} name="ownerDept" label="归属部门" error={errors["ownerDept"]}>
            <>
              <Select<string>
                aria-label="归属部门"
                aria-invalid={Boolean(errors["ownerDept"])}
                className={`sel${errors["ownerDept"] ? " invalid" : ""}`}
                placeholder="请选择归属部门"
                items={[{ label: "请选择归属部门", value: "" }, ...getLegacyAwareOptions(normalizeDictOptions(departmentOptions), form.ownerDept).map((item) => ({ label: item.name, value: item.value }))]}
                value={form.ownerDept || ""}
                onValueChange={(value) => setValue("ownerDept", value || "")}
              />
              {isRemoteMode && !reportOptionsLoading && !reportOptionsError && departmentOptions.length === 0 ? (
                <div className="match-hint" role="status">服务端尚未配置归属部门，请先维护 UPSTREAM_DEPT 参数字典。</div>
              ) : null}
            </>
          </FormField>
          <FormField className="fl" formId={REPORT_FORM_ID} name="ownerName" label="负责人" error={errors["ownerName"]}>
            <Input aria-label="负责人" className={`inp${errors["ownerName"] ? " invalid" : ""}`} list="report-person-options" value={form.ownerName} onChange={(event) => setValues({ ownerName: event.target.value, ...(form.maintainerSameAsOwner ? { maintainerName: event.target.value } : {}) })} placeholder="搜索已有负责人" />
          </FormField>
          <div className="fl">
            <Checkbox
              label="维护人不同"
              checked={!form.maintainerSameAsOwner}
              onCheckedChange={(checked) => setValues({ maintainerSameAsOwner: !checked, maintainerName: checked ? form.maintainerName : form.ownerName })}
            />
            {!form.maintainerSameAsOwner ? <Input aria-label="维护人" className="inp" list="report-person-options" value={form.maintainerName} onChange={(event) => setValue("maintainerName", event.target.value)} placeholder="搜索已有维护人" /> : <div className="match-hint">维护人同负责人</div>}
          </div>
        </div>
      </div>

      <div className="form-card">
        <h3><Icon name="book" size={14} />统计口径</h3>
        <div className="form-grid">
          <div className="fl">
            <label>统计对象</label>
            <Input aria-label="统计对象" className="inp" value={form.statObject} onChange={(event) => setValue("statObject", event.target.value)} placeholder="例如：全行支付交易" />
          </div>
          <FormField className="fl" formId={REPORT_FORM_ID} name="statPeriod" label="统计周期" error={errors["statPeriod"]}>
            <>
              <Select<string>
                aria-label="统计周期"
                aria-invalid={Boolean(errors["statPeriod"])}
                className={`sel${errors["statPeriod"] ? " invalid" : ""}`}
                placeholder="请选择统计周期"
                items={[{ label: "请选择统计周期", value: "" }, ...getLegacyAwareOptions(normalizeDictOptions(periodOptions), form.statPeriod).map((item) => ({ label: item.name, value: item.value }))]}
                value={form.statPeriod || ""}
                onValueChange={(value) => setValue("statPeriod", value || "")}
              />
              {isRemoteMode && !reportOptionsLoading && !reportOptionsError && periodOptions.length === 0 ? (
                <div className="match-hint" role="status">服务端尚未配置统计周期，请先维护 REPORT_STAT_PERIOD 参数字典。</div>
              ) : null}
            </>
          </FormField>
          <FormField className="fl full" formId={REPORT_FORM_ID} name="statCaliber" label="统计口径" error={errors["statCaliber"]}>
            <>
              <DictInput value={form.statCaliber} onChange={(value) => setValue("statCaliber", value)} options={statCaliberOptions} listId="report-stat-caliber-options" invalid={Boolean(errors["statCaliber"])} aria-invalid={Boolean(errors["statCaliber"])} placeholder="请选择或输入统计口径" />
              {isRemoteMode && !reportOptionsLoading && !reportOptionsError && statCaliberOptions.length === 0 ? (
                <div className="match-hint" role="status">服务端尚未配置统计口径候选；此字段仍可按实际业务规则输入。</div>
              ) : null}
            </>
          </FormField>
          <details className="fl full">
            <summary>更多设置（数据延迟、业务范围标签）</summary>
            <div className="form-grid" style={{ marginTop: 12 }}>
              <div className="fl"><label>数据延迟（选填）</label><DictInput value={form.dataDelay} onChange={(value) => setValue("dataDelay", value)} options={dataDelayOptions} listId="report-data-delay-options" placeholder="请选择或输入数据延迟" />{isRemoteMode && !reportOptionsLoading && !reportOptionsError && dataDelayOptions.length === 0 ? <div className="match-hint" role="status">服务端尚未配置数据时效候选；此字段可留空。</div> : null}</div>
              <div className="fl full"><label>业务范围标签（选填）</label><Input aria-label="业务范围标签（选填）" className="inp" value={form.businessScopeTags} onChange={(event) => setValue("businessScopeTags", event.target.value)} placeholder="例如：微信、支付宝、银联渠道" /></div>
            </div>
          </details>
        </div>
      </div>

      <div className="form-card">
        <h3><Icon name="info" size={14} />补充信息</h3>
        <div className="form-grid">
          <div className="fl full"><label>报表说明</label><Textarea aria-label="报表说明" className="ta" value={form.purpose} onChange={(event) => setValue("purpose", event.target.value)} placeholder="描述报表的业务用途和使用对象。" /></div>
          <div className="fl full"><label>过滤条件</label><Textarea aria-label="过滤条件" className="ta" value={form.filterCondition} onChange={(event) => setValue("filterCondition", event.target.value)} placeholder="补充取数过滤条件。" /></div>
          <div className="fl full"><label>特殊规则</label><Textarea aria-label="特殊规则" className="ta" value={form.specialRule} onChange={(event) => setValue("specialRule", event.target.value)} placeholder="补充特殊业务规则或统计说明。" /></div>
          <div className="fl full"><label>备注</label><Textarea aria-label="备注" className="ta" value={form.remark} onChange={(event) => setValue("remark", event.target.value)} placeholder="补充维护备注。" /></div>
        </div>
      </div>

      <details
        ref={lifecycleDetailsRef}
        className="form-card"
        onToggle={(event) => {
          if (hasLifecycleErrors && !event.currentTarget.open) event.currentTarget.open = true;
        }}
      >
        <summary><Icon name="calendar" size={14} />更多设置 / 生命周期</summary>
        <div className="form-grid" style={{ marginTop: 16 }}>
          <FormField className="fl" formId={REPORT_FORM_ID} name="effectiveDate" label="生效日期（选填）" error={errors["effectiveDate"]}>
            <Input aria-label="生效日期（选填）" type="date" className={`inp mono${errors["effectiveDate"] ? " invalid" : ""}`} value={form.effectiveDate} onChange={(event) => setValue("effectiveDate", event.target.value)} />
          </FormField>
          <FormField className="fl" formId={REPORT_FORM_ID} name="expireDate" label="失效日期（选填）" error={errors["expireDate"]}>
            <Input aria-label="失效日期（选填）" type="date" className={`inp mono${errors["expireDate"] ? " invalid" : ""}`} value={form.expireDate} min={form.effectiveDate || undefined} onChange={(event) => setValue("expireDate", event.target.value)} />
          </FormField>
        </div>
      </details>

      <datalist id="report-person-options">{people.map((name) => <option key={name} value={name} />)}</datalist>

      <div className="form-card">
        <h3><Icon name="link" size={14} />关联引用</h3>
        {refError ? (
          <div className="match-hint" role="alert" style={{ color: "var(--danger)" }}>
            {refError}{" "}
            <button className="btn" type="button" onClick={() => setReferenceRetryRevision((revision) => revision + 1)}>重试加载关联数据</button>
          </div>
        ) : null}
        {refLoading ? <div className="match-hint">正在加载可关联资产…</div> : null}
        <div className="report-picker-grid">
          <AssetReferencePicker
            title="关联表"
            searchValue={tableSearch}
            onSearchChange={setTableSearch}
            candidates={tableOptions}
            selectedItems={selectedTableReferences}
            itemKey="refKey"
            titleKey="tableName"
            subtitleBuilder={(item) => [item.qualifiedName || item.schemaName, item.layer, item.domain, item.tableCn].filter(Boolean).join(" / ")}
            onAdd={addRelatedTable}
            onRemove={removeRelatedTable}
            emptyText="未找到可添加的表"
          />
          <AssetReferencePicker
            title="关联指标"
            searchValue={indicatorSearch}
            onSearchChange={setIndicatorSearch}
            candidates={indicatorOptions}
            selectedItems={form.relatedIndicators}
            itemKey="indicatorId"
            titleKey="indicatorId"
            subtitleBuilder={(item) => [item.indicatorName, item.path].filter(Boolean).join(" / ")}
            onAdd={addRelatedIndicator}
            onRemove={removeRelatedIndicator}
            emptyText="未找到可添加的指标"
          />
        </div>
      </div>

      <FormActionBar
        note={isEdit ? "保存后会更新报表台账、归属信息和关联引用。" : "保存后会加入报表资产清单，可继续维护详情。"}
        onCancel={onCancel}
        onSave={submit}
        saving={saveBusy}
        isDirty={isDirty}
        saveText={isEdit ? "保存修改" : "创建报表"}
      />
      {isEdit && initial ? (
        <DangerZone
          description="删除报表后将无法恢复，相关历史引用仍会保留。若报表暂时不再使用，建议优先禁用。"
          actions={[
            {
              key: "delete-report",
              label: "删除报表",
              icon: "trash",
              danger: true,
              onClick: () => onDelete(initial.code),
            },
          ]}
        />
      ) : null}
    </div>
  );
}
