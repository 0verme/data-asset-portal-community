import { useTranslation } from "react-i18next";
import { VITE_API_MODE } from "../../config/apiMode.ts";
import React from "react";

import { getTableReferencePage, getDomains } from "../../api/assets.ts";
import { getIndicatorReferencePage } from "../../api/indicator.ts";
import { isRedactedReference } from "../../api/referenceOptions.ts";
import {
  getMockReportOptionRows, getReportOptions, getReportPeoplePage, getReportCaliberPage, getReportDelayPage,
  type RemoteReportOptions,
} from "../../api/report.ts";
import { useReferencePage } from "../../hooks/useReferencePage.ts";
import { ReportHistory } from "./ReportHistory.tsx";
import type { MockReportItem, RelatedIndicatorSummary, RelatedTableSummary } from "../../data/reports.ts";
import { buildReportOptionSets } from "../../config/reportOptions.ts";
import { getLegacyAwareOptions, normalizeDictOptions, optionsFromValues, type OptionInputItem } from "../../utils/optionUtils.ts";
import { reportLoadMessage } from "./reportMessages.ts";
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

function visibleValues(values: string[]) {
  return values.filter(value => !isRedactedReference(value));
}

/** Stable picker key: same-name assets stay distinguishable via assetId. */
function tableReferenceKey(item: RelatedTableSummary): string {
  const assetId = item.assetId;
  return assetId != null
    ? `asset:${assetId}`
    : `table:${String(item.tableName || "")}`;
}

function withReferenceKey(item: RelatedTableSummary): RelatedTableSummary {
  return { ...item, refKey: tableReferenceKey(item) };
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
  const { t } = useTranslation("report");
  const fieldLabels: Readonly<Record<string, string>> = {
    code: t("field.code"),
    name: t("field.name"),
    type: t("field.type"),
    domain: t("field.domain"),
    ownerDept: t("field.department"),
    ownerName: t("field.owner"),
    statPeriod: t("field.period"),
    statCaliber: t("field.caliber"),
    effectiveDate: t("field.effective"),
    expireDate: t("field.expire"),
  };
  const isEdit = mode === "edit";
  const isRemoteMode = VITE_API_MODE === "remote";
  const [form, setForm] = React.useState<ReportFormData>(() => createFormState(initial));
  const [touched, setTouched] = React.useState(false);
  const formRef = React.useRef<HTMLDivElement>(null);
  const lifecycleDetailsRef = React.useRef<HTMLDetailsElement>(null);
  const [validationFocusRequest, setValidationFocusRequest] = React.useState(0);
  const handledFocusRequestRef = React.useRef(0);
  // Loading and error messages outside the lists can also move a button mid-click.
  const actionAnchor = React.useRef<{ button: HTMLElement; main: HTMLElement; top: number } | null>(null);
  const rememberAction = React.useCallback(() => {
    const button = formRef.current?.querySelector<HTMLElement>(".fab-actions button:is(:active, :focus-visible)");
    const main = button?.closest("main");
    if (!button || !main) return;
    const bounds = button.getBoundingClientRect();
    const viewport = main.getBoundingClientRect();
    if (bounds.top >= viewport.top && bounds.bottom <= viewport.bottom) {
      actionAnchor.current = { button, main, top: bounds.top };
    }
  }, []);
  const tables = useReferencePage(getTableReferencePage, rememberAction);
  const indicators = useReferencePage(getIndicatorReferencePage, rememberAction);
  const people = useReferencePage(getReportPeoplePage, rememberAction);
  const calibers = useReferencePage(getReportCaliberPage, rememberAction);
  const delays = useReferencePage(getReportDelayPage, rememberAction);
  const [history, setHistory] = React.useState<"ownerName" | "maintainerName" | "statCaliber" | "dataDelay" | null>(null);
  const [domainRetry, setDomainRetry] = React.useState(0);
  const [domainLoading, setDomainLoading] = React.useState(true);
  const [domainError, setDomainError] = React.useState<{ error: unknown } | null>(null);
  const [domains, setDomains] = React.useState<string[]>([]);
  const [optionsRetry, setOptionsRetry] = React.useState(0);
  const [reportItems] = React.useState(() => isRemoteMode ? [] : getMockReportOptionRows());
  const [remoteReportOptions, setRemoteReportOptions] = React.useState<RemoteReportOptions | undefined>();
  const reportOptionSets = React.useMemo(
    () => buildReportOptionSets(reportItems, remoteReportOptions),
    [reportItems, remoteReportOptions],
  );
  const [reportOptionsLoading, setReportOptionsLoading] = React.useState(isRemoteMode);
  const [reportOptionsErrorCause, setReportOptionsError] = React.useState<{ error: unknown } | null>(null);
  const reportOptionsError = reportOptionsErrorCause && reportLoadMessage(reportOptionsErrorCause.error, "options", t);
  // Use dictionary entries immediately. Only declare an empty list once historical values have settled too.
  const historyLoading = calibers.loading || delays.loading;
  const showEmptyOptions = isRemoteMode && !reportOptionsLoading && !reportOptionsError && !historyLoading;
  const {
    reportTypes: reportTypeOptions,
    periods: periodOptions,
    statCalibers,
    dataDelays,
    departments: departmentOptions,
  } = reportOptionSets;
  const statCaliberOptions = optionsFromValues([...statCalibers, ...visibleValues(calibers.items)]);
  const dataDelayOptions = optionsFromValues([...dataDelays, ...visibleValues(delays.items)]);
  const initialSnapshotRef = React.useRef(JSON.stringify(form));
  const isDirty = initialSnapshotRef.current !== JSON.stringify(form);

  React.useLayoutEffect(() => {
    const anchor = actionAnchor.current;
    actionAnchor.current = null;
    if (!anchor) return;
    const shift = anchor.button.getBoundingClientRect().top - anchor.top;
    if (Math.abs(shift) >= 1) anchor.main.scrollTop += shift;
  }, [domainLoading, reportOptionsLoading, tables.loading, indicators.loading, people.loading, calibers.loading, delays.loading]);

  React.useEffect(() => {
    const nextForm = createFormState(initial);
    setForm(nextForm);
    setTouched(false);
    initialSnapshotRef.current = JSON.stringify(nextForm);
  }, [initial]);

  React.useEffect(() => {
    let cancelled = false;

    setDomainLoading(true);
    setDomainError(null);
    void getDomains().then(items => {
      if (!cancelled) setDomains(items.map(item => item.name).filter(Boolean));
    }).catch((error: unknown) => {
      if (!cancelled) setDomainError({ error });
    }).finally(() => {
      if (!cancelled) {
        rememberAction();
        setDomainLoading(false);
      }
    });
    return () => { cancelled = true; };
  }, [domainRetry, rememberAction]);

  React.useEffect(() => {
    let cancelled = false;
    setReportOptionsLoading(isRemoteMode);
    setReportOptionsError(null);
    if (isRemoteMode) {
      // Load the authority independently: a slow/empty history page cannot delay
      // or erase valid server candidates, and the completion order is irrelevant.
      void getReportOptions().then((options) => {
        if (!cancelled) setRemoteReportOptions(options);
      }).catch((error: unknown) => {
        if (!cancelled) {
          setRemoteReportOptions(undefined);
          setReportOptionsError({ error });
        }
      }).finally(() => {
        if (!cancelled) {
          rememberAction();
          setReportOptionsLoading(false);
        }
      });
    } else {
      setRemoteReportOptions(undefined);
      setReportOptionsLoading(false);
    }
    return () => {
      cancelled = true;
    };
  }, [isRemoteMode, optionsRetry, rememberAction]);

  const errors: FormFieldErrors = React.useMemo(
    () => mergeFormFieldErrors(serverFieldErrors, touched ? validateReportForm(form, t) : {}),
    [form, serverFieldErrors, touched, t],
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

  const setOwner = (ownerName: string) =>
    setValues({ ownerName, ...(form.maintainerSameAsOwner ? { maintainerName: ownerName } : {}) });

  // Only an explicit history search sends a keyword. Unsaved free text must
  // stay out of GET URLs and must not change another field's suggestions.
  const historyPicker = (
    field: NonNullable<typeof history>, label: string, page: typeof people,
    onChoose: (value: string) => void, showError = true,
  ) => (
    <ReportHistory label={label} page={page} disabled={saveBusy} open={history === field}
      showError={showError} onChoose={onChoose} onToggle={open => {
        if (open && page.keyword) page.setKeyword("");
        setHistory(open ? field : null);
      }} />
  );

  const selectedTableReferences = React.useMemo(
    () => form.relatedTables.map(withReferenceKey),
    [form.relatedTables],
  );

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
    const nextErrors = validateReportForm(form, t);
    setTouched(true);
    if (saveBusy) return;
    if (Object.keys(nextErrors).length) {
      setValidationFocusRequest((request) => request + 1);
      return;
    }

    void onSave({
      code: initial && initial.code === form.code ? initial.code : form.code.trim().toUpperCase(),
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
          { label: t("list.title"), onClick: onCancel },
          { label: isEdit ? t("editor.edit") : t("list.add") },
        ]}
        icon={isEdit ? "edit" : "plus"}
        title={isEdit ? t("editor.edit") : t("list.add")}
        subtitle={isEdit ? form.code : t("editor.description")}
      />

      <FormErrorSummary
        formId={REPORT_FORM_ID}
        errors={errors}
        getFieldLabel={(field) => fieldLabels[field] || t("editor.field")}
        onBeforeFocus={(field) => {
          if (field === "effectiveDate" || field === "expireDate") {
            if (lifecycleDetailsRef.current) lifecycleDetailsRef.current.open = true;
          }
        }}
      />
      {reportOptionsError ? (
        <div className="match-hint" role="alert" style={{ color: "var(--danger)" }}>
          {t("options.loadError")}{` ${reportOptionsError} `}
          <button className="btn" type="button" onClick={() => setOptionsRetry(revision => revision + 1)}>
            {t("options.retry")}
          </button>
        </div>
      ) : null}
      {reportOptionsLoading ? <div className="match-hint" role="status">{t("options.loading")}</div> : null}

      <div className="form-card">
        <h3><Icon name="hash" size={14} />{t("section.basic")}</h3>
        <div className="form-grid">
          <FormField className="fl" formId={REPORT_FORM_ID} name="code" label={t("field.code")} error={errors["code"]}>
            <Input aria-label={t("field.code")} className={`inp mono${errors["code"] ? " invalid" : ""}`} value={form.code} onChange={(event) => setValue("code", event.target.value)} placeholder={t("editor.codeExample")} />
          </FormField>
          <FormField className="fl" formId={REPORT_FORM_ID} name="name" label={t("field.name")} error={errors["name"]}>
            <Input aria-label={t("field.name")} className={`inp${errors["name"] ? " invalid" : ""}`} value={form.name} onChange={(event) => setValue("name", event.target.value)} placeholder={t("editor.nameExample")} />
          </FormField>
          <div className="fl">
            <label>{t("field.alias")}</label>
            <Input aria-label={t("field.alias")} className="inp" value={form.alias} onChange={(event) => setValue("alias", event.target.value)} placeholder={t("editor.aliasExample")} />
          </div>
          <div className="fl">
            <FormField formId={REPORT_FORM_ID} name="type" label={t("field.type")} error={errors["type"]}>
              <Select<string>
                aria-label={t("field.type")}
                className={`sel${errors["type"] ? " invalid" : ""}`}
                placeholder={t("editor.chooseType")}
                items={[{ label: t("editor.chooseType"), value: "" }, ...getLegacyAwareOptions(normalizeDictOptions(reportTypeOptions), form.type).map((item) => ({ label: item.name, value: item.value }))]}
                value={form.type || ""}
                onValueChange={(value) => setValue("type", value || "")}
              />
            </FormField>
            {showEmptyOptions && reportTypeOptions.length === 0 ? (
              <div className="match-hint" role="status">{t("options.typesMissing")}</div>
            ) : null}
          </div>
          <div className="fl">
            <label>{t("field.status")}</label>
            <BinaryStatusToggle mode="status" value={form.status} onChange={(value) => setValue("status", normalizeStatus(value))} />
          </div>
        </div>
      </div>

      <div className="form-card">
        <h3><Icon name="user" size={14} />{t("section.business")}</h3>
        <div className="form-grid">
          <div className="fl">
            <FormField formId={REPORT_FORM_ID} name="domain" label={t("field.domain")} error={errors["domain"]}>
              <Select<string>
                aria-label={t("field.domain")}
                className={`sel${errors["domain"] ? " invalid" : ""}`}
                placeholder={t("editor.chooseDomain")}
                items={[{ label: t("editor.chooseDomain"), value: "" }, ...[...new Set([...domains, ...(form.domain ? [form.domain] : [])])].map((name) => ({ label: name, value: name }))]}
                value={form.domain || ""}
                onValueChange={(value) => setValue("domain", value || "")}
              />
            </FormField>
            {domainError && (
              <div className="match-hint" role="alert">
                {reportLoadMessage(domainError.error, "references", t)}{" "}
                <button className="btn" type="button" onClick={() => setDomainRetry(value => value + 1)}>{t("references.retry")}</button>
              </div>
            )}
          </div>
          <div className="fl">
            <FormField formId={REPORT_FORM_ID} name="ownerDept" label={t("field.department")} error={errors["ownerDept"]}>
              <Select<string>
                aria-label={t("field.department")}
                className={`sel${errors["ownerDept"] ? " invalid" : ""}`}
                placeholder={t("editor.chooseDepartment")}
                items={[{ label: t("editor.chooseDepartment"), value: "" }, ...getLegacyAwareOptions(normalizeDictOptions(departmentOptions), form.ownerDept).map((item) => ({ label: item.name, value: item.value }))]}
                value={form.ownerDept || ""}
                onValueChange={(value) => setValue("ownerDept", value || "")}
              />
            </FormField>
            {showEmptyOptions && departmentOptions.length === 0 ? (
              <div className="match-hint" role="status">{t("options.departmentsMissing")}</div>
            ) : null}
          </div>
          <div className="fl">
            <FormField formId={REPORT_FORM_ID} name="ownerName" label={t("field.owner")} error={errors["ownerName"]}>
              <Input aria-label={t("field.owner")}
                className={`inp${errors["ownerName"] ? " invalid" : ""}`} list="report-person-options" value={form.ownerName}
                onChange={event => setOwner(event.target.value)}
                placeholder={t("editor.searchOwner")} />
            </FormField>
            {historyPicker("ownerName", t("field.owner"), people, setOwner, history !== "maintainerName")}
          </div>
          <div className="fl">
            <Checkbox
              label={t("editor.differentMaintainer")}
              checked={!form.maintainerSameAsOwner}
              onCheckedChange={checked => {
                if (history === "maintainerName") setHistory(null);
                setValues({ maintainerSameAsOwner: !checked, maintainerName: checked ? form.maintainerName : form.ownerName });
              }}
            />
            {!form.maintainerSameAsOwner ? (
              <>
                <Input aria-label={t("field.maintainer")} className="inp" list="report-person-options" value={form.maintainerName}
                  onChange={event => setValue("maintainerName", event.target.value)}
                  placeholder={t("editor.searchMaintainer")} />
                {historyPicker("maintainerName", t("field.maintainer"), people, value => setValue("maintainerName", value), history === "maintainerName")}
              </>
            ) : <div className="match-hint">{t("editor.sameMaintainer")}</div>}
          </div>
        </div>
      </div>

      <div className="form-card">
        <h3><Icon name="book" size={14} />{t("field.caliber")}</h3>
        <div className="form-grid">
          <div className="fl">
            <label>{t("field.object")}</label>
            <Input aria-label={t("field.object")} className="inp" value={form.statObject} onChange={(event) => setValue("statObject", event.target.value)} placeholder={t("editor.objectExample")} />
          </div>
          <div className="fl">
            <FormField formId={REPORT_FORM_ID} name="statPeriod" label={t("field.period")} error={errors["statPeriod"]}>
              <Select<string>
                aria-label={t("field.period")}
                className={`sel${errors["statPeriod"] ? " invalid" : ""}`}
                placeholder={t("editor.choosePeriod")}
                items={[{ label: t("editor.choosePeriod"), value: "" }, ...getLegacyAwareOptions(normalizeDictOptions(periodOptions), form.statPeriod).map((item) => ({ label: item.name, value: item.value }))]}
                value={form.statPeriod || ""}
                onValueChange={(value) => setValue("statPeriod", value || "")}
              />
            </FormField>
            {showEmptyOptions && periodOptions.length === 0 ? (
              <div className="match-hint" role="status">{t("options.periodsMissing")}</div>
            ) : null}
          </div>
          <div className="fl full">
            <FormField formId={REPORT_FORM_ID} name="statCaliber" label={t("field.caliber")} error={errors["statCaliber"]}>
              <DictInput value={form.statCaliber} onChange={value => setValue("statCaliber", value)} options={statCaliberOptions} listId="report-stat-caliber-options" invalid={Boolean(errors["statCaliber"])} placeholder={t("editor.chooseCaliber")} />
            </FormField>
            {historyPicker("statCaliber", t("field.caliber"), calibers, value => setValue("statCaliber", value))}
            {showEmptyOptions && !calibers.error && !calibers.keyword && statCaliberOptions.length === 0 ? (
              <div className="match-hint" role="status">{t("options.calibersMissing")}</div>
            ) : null}
          </div>
          <details className="fl full">
            <summary>{t("section.settings")}</summary>
            <div className="form-grid" style={{ marginTop: 12 }}>
              <div className="fl">
                <label>{t("editor.delayOptional")}</label>
                <DictInput value={form.dataDelay} onChange={value => setValue("dataDelay", value)}
                  options={dataDelayOptions} listId="report-data-delay-options" placeholder={t("editor.chooseDelay")} />
                {historyPicker("dataDelay", t("field.delay"), delays, value => setValue("dataDelay", value))}
                {showEmptyOptions && !delays.error && !delays.keyword && dataDelayOptions.length === 0 ? (
                  <div className="match-hint" role="status">{t("options.delaysMissing")}</div>
                ) : null}
              </div>
              <div className="fl full"><label>{t("editor.scopeOptional")}</label><Input aria-label={t("editor.scopeOptional")} className="inp" value={form.businessScopeTags} onChange={(event) => setValue("businessScopeTags", event.target.value)} placeholder={t("editor.scopeExample")} /></div>
            </div>
          </details>
        </div>
      </div>

      <div className="form-card">
        <h3><Icon name="info" size={14} />{t("section.additional")}</h3>
        <div className="form-grid">
          <div className="fl full"><label>{t("field.purpose")}</label><Textarea aria-label={t("field.purpose")} className="ta" value={form.purpose} onChange={(event) => setValue("purpose", event.target.value)} placeholder={t("editor.purposeHint")} /></div>
          <div className="fl full"><label>{t("field.filter")}</label><Textarea aria-label={t("field.filter")} className="ta" value={form.filterCondition} onChange={(event) => setValue("filterCondition", event.target.value)} placeholder={t("editor.filterHint")} /></div>
          <div className="fl full"><label>{t("field.rules")}</label><Textarea aria-label={t("field.rules")} className="ta" value={form.specialRule} onChange={(event) => setValue("specialRule", event.target.value)} placeholder={t("editor.rulesHint")} /></div>
          <div className="fl full"><label>{t("field.remark")}</label><Textarea aria-label={t("field.remark")} className="ta" value={form.remark} onChange={(event) => setValue("remark", event.target.value)} placeholder={t("editor.remarkHint")} /></div>
        </div>
      </div>

      <details
        ref={lifecycleDetailsRef}
        className="form-card"
        onToggle={(event) => {
          if (hasLifecycleErrors && !event.currentTarget.open) event.currentTarget.open = true;
        }}
      >
        <summary><Icon name="calendar" size={14} />{t("section.lifecycle")}</summary>
        <div className="form-grid" style={{ marginTop: 16 }}>
          <FormField className="fl" formId={REPORT_FORM_ID} name="effectiveDate" label={t("editor.effectiveOptional")} error={errors["effectiveDate"]}>
            <Input aria-label={t("editor.effectiveOptional")} type="date" className={`inp mono${errors["effectiveDate"] ? " invalid" : ""}`} value={form.effectiveDate} onChange={(event) => setValue("effectiveDate", event.target.value)} />
          </FormField>
          <FormField className="fl" formId={REPORT_FORM_ID} name="expireDate" label={t("editor.expireOptional")} error={errors["expireDate"]}>
            <Input aria-label={t("editor.expireOptional")} type="date" className={`inp mono${errors["expireDate"] ? " invalid" : ""}`} value={form.expireDate} min={form.effectiveDate || undefined} onChange={(event) => setValue("expireDate", event.target.value)} />
          </FormField>
        </div>
      </details>

      <datalist id="report-person-options">{visibleValues(people.items).map((name) => <option key={name} value={name} />)}</datalist>

      <div className="form-card">
        <h3><Icon name="link" size={14} />{t("section.references")}</h3>
        {historyLoading && <div className="match-hint" role="status">{t("references.loading")}</div>}
        <div className="report-picker-grid" aria-busy={tables.loading || indicators.loading}>
          <AssetReferencePicker<RelatedTableSummary>
            title={t("references.tables")}
            searchValue={tables.keyword} onSearchChange={tables.setKeyword}
            candidates={tables.items.map(item => withReferenceKey({ ...item }))} pagination={tables}
            disabled={saveBusy} formatError={error => reportLoadMessage(error, "references", t)} retryLabel={t("references.retry")}
            selectedItems={selectedTableReferences}
            itemKey="refKey"
            titleKey="tableName" captionKey="qualifiedName"
            subtitleBuilder={(item) => [item.qualifiedName || item.schemaName || `#${item.assetId}`, item.layer, item.domain, item.tableCn].filter(Boolean).join(" / ")}
            onAdd={addRelatedTable}
            onRemove={removeRelatedTable}
            emptyText={t("references.noTables")}
          />
          <AssetReferencePicker<RelatedIndicatorSummary>
            title={t("references.indicators")}
            searchValue={indicators.keyword} onSearchChange={indicators.setKeyword}
            candidates={indicators.items.map(item => ({ ...item }))} pagination={indicators}
            disabled={saveBusy} formatError={error => reportLoadMessage(error, "references", t)} retryLabel={t("references.retry")}
            selectedItems={form.relatedIndicators}
            itemKey="indicatorId"
            titleKey="indicatorId" captionKey="indicatorName"
            subtitleBuilder={(item) => [item.indicatorName, item.path, item.dimension].filter(Boolean).join(" / ")}
            onAdd={addRelatedIndicator}
            onRemove={removeRelatedIndicator}
            emptyText={t("references.noIndicators")}
          />
        </div>
      </div>

      <FormActionBar
        note={isEdit ? t("editor.editNote") : t("editor.createNote")}
        onCancel={onCancel}
        onSave={submit}
        saving={saveBusy}
        isDirty={isDirty}
        saveText={isEdit ? t("editor.save") : t("editor.create")}
      />
      {isEdit && initial ? (
        <DangerZone
          description={t("delete.warning")}
          actions={[
            {
              key: "delete-report",
              label: t("delete.action"),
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
