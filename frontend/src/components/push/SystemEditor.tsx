import { useTranslation } from "react-i18next";
import { VITE_API_MODE } from "../../config/apiMode.ts";
import React from "react";

import { pushSystemIdExists } from "../../api/push.ts";
import type { PushSystemItem } from "../../data/pushSystems.ts";
import { getLegacyAwareOptions, isLegacyDictValue, normalizeDictOptions, type OptionInputItem, type DictOption } from "../../utils/optionUtils.ts";
import { isValidLatestOutputTime, normalizeLatestOutputTime } from "../../utils/push.ts";
import { optionLabel } from "../../utils/ui.ts";
import { ActionErrorBanner, BinaryStatusToggle, ConfirmDialog, DangerZone, FormActionBar, PageHeader } from "../common/index.ts";
import {
  DEFAULT_AUTH_OPTIONS,
  DEFAULT_PROTOCOL_OPTIONS,
  DEFAULT_STATUS_OPTIONS,
  SYSTEM_ID_RE,
} from "./pushConstants.ts";
import { validateSystem, type PushSystemForm } from "./pushUtils.ts";
import { Icon } from "../ui.tsx";
import { Input, Select, Textarea } from "../../ui/index.ts";

type SystemFormData = PushSystemForm & {
  desc: string;
  protocol: string;
  account: string;
  auth: string;
  downstreamContact: string;
  dataDeveloperContact: string;
  dept: string;
  status: string;
};

function normalizeStatus(value: string | boolean): string {
  return typeof value === "boolean" ? (value ? "enabled" : "disabled") : value;
}

function normalizeSelectOptions(options: readonly OptionInputItem[], currentValue: string): DictOption[] {
  const normalized = normalizeDictOptions(options);
  return getLegacyAwareOptions(normalized, currentValue);
}

function createForm(initial: PushSystemItem | null, defaults: { protocol: string; auth: string; status: string }): SystemFormData {
  return {
    id: initial?.id || "",
    name: initial?.name || "",
    abbr: initial?.abbr || "",
    desc: initial?.desc || "",
    protocol: initial?.protocol || defaults.protocol,
    host: initial?.host || "",
    port: initial?.port || 22,
    account: initial?.account || "",
    auth: initial?.auth || defaults.auth,
    downstreamContact: initial?.downstreamContact || "",
    dataDeveloperContact: initial?.dataDeveloperContact || "",
    dept: initial?.dept || "",
    status: initial?.status || defaults.status,
    importanceLevel: initial?.importanceLevel || "normal",
    latestOutputTime: initial?.latestOutputTime || "",
  };
}

export interface SystemEditorProps {
  mode: "new" | "edit";
  initial?: PushSystemItem | null | undefined;
  depts?: readonly OptionInputItem[] | undefined;
  protocolOptions?: readonly OptionInputItem[] | undefined;
  authOptions?: readonly OptionInputItem[] | undefined;
  statusOptions?: readonly OptionInputItem[] | undefined;
  onSave: (system: PushSystemItem, oldId?: string) => void | Promise<unknown>;
  onCancel: () => void;
  onBackToList: () => void;
  onBackToDetail?: (() => void) | undefined;
  onDelete?: ((systemId: string) => void | Promise<unknown>) | undefined;
}

export function SystemEditor({
  mode,
  initial = null,
  depts = [],
  protocolOptions = DEFAULT_PROTOCOL_OPTIONS,
  authOptions = DEFAULT_AUTH_OPTIONS,
  statusOptions = DEFAULT_STATUS_OPTIONS,
  onSave,
  onCancel,
  onBackToList,
  onBackToDetail,
  onDelete,
}: SystemEditorProps) {
  const { t } = useTranslation("push");
  const [deleteOpen, setDeleteOpen] = React.useState(false);
  const isEdit = mode === "edit";
  const normalizedProtocolOptions = normalizeDictOptions(protocolOptions);
  const normalizedAuthOptions = normalizeDictOptions(authOptions);
  const normalizedStatusOptions = normalizeDictOptions(statusOptions);
  const remoteApi = VITE_API_MODE === "remote";
  const defaultProtocol = normalizedProtocolOptions[0]?.value || (remoteApi ? "" : DEFAULT_PROTOCOL_OPTIONS[0] || "HTTP");
  const defaultAuth = normalizedAuthOptions[0]?.value || (remoteApi ? "" : DEFAULT_AUTH_OPTIONS[0] || "密钥认证");
  const defaultStatus = normalizedStatusOptions[0]?.value || "enabled";
  const defaults = { protocol: defaultProtocol, auth: defaultAuth, status: defaultStatus };
  const [form, setForm] = React.useState<SystemFormData>(() => createForm(initial, defaults));
  const [touched, setTouched] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [duplicateId, setDuplicateId] = React.useState("");
  const [checkFailed, setCheckFailed] = React.useState(false);
  const pendingCheck = React.useRef<AbortController | null>(null);
  const initialSnapshotRef = React.useRef(JSON.stringify(form));
  const isDirty = initialSnapshotRef.current !== JSON.stringify(form);
  const oldId = initial?.id || "";

  // Any draft edit invalidates the pending save, even if its ID is unchanged.
  React.useLayoutEffect(() => () => pendingCheck.current?.abort(), [form, oldId]);

  React.useEffect(() => {
    const nextForm = createForm(initial, defaults);
    const nextSnapshot = JSON.stringify(nextForm);
    if (nextSnapshot === initialSnapshotRef.current) return;
    setForm(nextForm);
    setDuplicateId("");
    setCheckFailed(false);
    setTouched(false);
    setSaving(false);
    initialSnapshotRef.current = nextSnapshot;
  }, [initial, defaultProtocol, defaultAuth, defaultStatus]);

  const errors = touched ? validateSystem(form, duplicateId ? [duplicateId] : [], oldId, t) : [];
  if (checkFailed) errors.push(t("validation.idCheckFailed"));
  const protocolSelectOptions = normalizeSelectOptions(protocolOptions, form.protocol);
  const authSelectOptions = normalizeSelectOptions(authOptions, form.auth);
  const deptSelectOptions = normalizeSelectOptions(depts, form.dept);
  const statusSelectOptions = normalizeDictOptions(statusOptions);
  const protocolLegacy = isLegacyDictValue(protocolOptions, form.protocol);
  const authLegacy = isLegacyDictValue(authOptions, form.auth);
  const deptLegacy = Boolean(form.dept) && isLegacyDictValue(depts, form.dept);
  const deleteInitial = isEdit ? initial : null;

  const setValue = <K extends keyof SystemFormData>(key: K, value: SystemFormData[K]) => {
    if (key === "id") {
      setDuplicateId("");
      setCheckFailed(false);
    }
    setForm((prev) => ({ ...prev, [key]: value }));
  };
  // The select emits null when a legacy option is removed after choosing
  // its replacement. These controls have no clear action.
  const setSelection = (key: "protocol" | "auth" | "dept", value: string | null) => {
    if (value !== null) setValue(key, value);
  };
  const setImportanceLevel = (value: string) => setForm((prev) => ({
    ...prev,
    importanceLevel: value,
    latestOutputTime: value === "normal" ? "" : prev.latestOutputTime,
  }));

  const save = async (): Promise<void> => {
    if (saving || pendingCheck.current) return;
    setTouched(true);
    setCheckFailed(false);
    setDuplicateId("");
    const id = form.id.trim();
    const errors = validateSystem(form, [], oldId, t);
    const checkId = id !== oldId && SYSTEM_ID_RE.test(id);
    if (!checkId && errors.length) return;

    setSaving(true);
    const request = new AbortController();
    pendingCheck.current = request;
    try {
      if (checkId) {
        let exists: boolean;
        try {
          exists = await pushSystemIdExists(id, oldId, request.signal);
        } catch {
          if (!request.signal.aborted) setCheckFailed(true);
          return;
        }
        if (request.signal.aborted) return;
        if (exists) setDuplicateId(id);
        if (exists || errors.length) return;
      }
      await onSave(
        {
          ...(initial || {}),
          ...form,
          id,
          name: form.name.trim(),
          abbr: form.abbr.trim().toUpperCase(),
          desc: form.desc.trim() || "暂无说明",
          host: form.host.trim(),
          port: Number(form.port),
          account: form.account.trim() || `dw_push_${form.abbr.trim().toLowerCase() || "sys"}`,
          downstreamContact: form.downstreamContact.trim(),
          dataDeveloperContact: form.dataDeveloperContact.trim(),
          dept: form.dept.trim(),
          latestOutputTime: normalizeLatestOutputTime(form.importanceLevel, form.latestOutputTime),
          jobs: initial?.jobs || [],
        },
        oldId || undefined,
      );
    } finally {
      pendingCheck.current = null;
      setSaving(false);
    }
  };

  return (
    <div className="push-system-editor">
      <PageHeader
        back={{ onClick: onCancel, text: isEdit ? t("nav.back") : t("nav.backPush") }}
        breadcrumbs={[
          { label: t("system.list"), onClick: onBackToList },
          ...(isEdit ? [{ label: oldId, onClick: onBackToDetail }] : []),
          { label: isEdit ? t("system.edit") : t("system.create") },
        ]}
        icon={isEdit ? "edit" : "plus"}
        title={isEdit ? t("system.editTitle") : t("system.newTitle")}
        subtitle={isEdit ? oldId : t("system.newHint")}
      />

      <ActionErrorBanner title={t("validation.summary")} messages={errors} />

      <div className="form-card">
        <h3><Icon name="server" size={14} />{t("system.basic")}</h3>
        <div className="form-grid">
          <div className="fl">
            <label>{t("system.name")}</label>
            <Input aria-label={t("system.name")} className={`inp${touched && !form.name.trim() ? " invalid" : ""}`} value={form.name} onChange={(event) => setValue("name", event.target.value)} placeholder={t("placeholder.systemName")} />
          </div>
          <div className="fl">
            <label>{t("system.id")}</label>
            <Input aria-label={t("system.id")} className={`inp mono${touched && (!form.id.trim() || !SYSTEM_ID_RE.test(form.id.trim())) ? " invalid" : ""}`} value={form.id} onChange={(event) => setValue("id", event.target.value)} placeholder={t("placeholder.systemId")} />
          </div>
          <div className="fl">
            <label>{t("system.abbr")}</label>
            <Input aria-label={t("system.abbr")} className={`inp mono${touched && !form.abbr.trim() ? " invalid" : ""}`} value={form.abbr} onChange={(event) => setValue("abbr", event.target.value)} placeholder={t("placeholder.abbr")} />
          </div>
          <div className="fl">
            <label>{t("system.dept")}</label>
            <Select<string>
              aria-label={t("system.dept")}
              className="sel"
              placeholder={t("system.selectDept")}
              items={[{ label: t("system.selectDept"), value: "" }, ...deptSelectOptions.map((dept) => ({ label: optionLabel(dept), value: dept.value }))]}
              value={form.dept || ""}
              onValueChange={(value) => setSelection("dept", value)}
            />
            {deptLegacy ? <div className="editor-sub" style={{ marginTop: 6, color: "var(--warn)" }}>{t("legacy.dept")}</div> : null}
          </div>
          <div className="fl">
            <label>{t("system.importance")}</label>
            <Select<string>
              aria-label={t("system.importance")}
              className="sel"
              items={[{ label: t("system.normal"), value: "normal" }, { label: t("system.important"), value: "important" }]}
              value={form.importanceLevel}
              onValueChange={(value) => setImportanceLevel(value || "normal")}
            />
          </div>
          <div className="fl">
            <label>{t("system.deadline")}</label>
            <Input
              type="time"
              step={60}
              className={`inp mono${touched && !isValidLatestOutputTime(form.importanceLevel, form.latestOutputTime) ? " invalid" : ""}`}
              value={form.latestOutputTime}
              onChange={(event) => setValue("latestOutputTime", event.target.value)}
              aria-invalid={touched && !isValidLatestOutputTime(form.importanceLevel, form.latestOutputTime) || undefined}
              disabled={form.importanceLevel !== "important"}
              aria-label={t("system.deadline")}
              aria-describedby="latest-output-time-hint"
            />
            <div id="latest-output-time-hint" className="editor-sub">
              {form.importanceLevel === "important" ? t("system.timeHint") : t("system.timeDisabled")}
            </div>
          </div>
          <div className="fl full">
            <label>{t("system.desc")}</label>
            <Textarea aria-label={t("system.desc")} className="ta" value={form.desc} onChange={(event) => setValue("desc", event.target.value)} placeholder={t("placeholder.systemDesc")} />
          </div>
        </div>
      </div>

      <div className="form-card">
        <h3><Icon name="push" size={14} />{t("system.connection")}</h3>
        <div className="form-grid">
          <div className="fl">
            <label>{t("system.protocol")}</label>
            <Select<string>
              aria-label={t("system.protocol")}
              className="sel"
              items={protocolSelectOptions.map((item) => ({ label: optionLabel(item), value: item.value }))}
              value={form.protocol || null}
              onValueChange={(value) => setSelection("protocol", value)}
            />
            {protocolLegacy ? <div className="editor-sub" style={{ marginTop: 6, color: "var(--warn)" }}>{t("legacy.protocol")}</div> : null}
          </div>
          <div className="fl">
            <label>{t("system.auth")}</label>
            <Select<string>
              aria-label={t("system.auth")}
              className="sel"
              items={authSelectOptions.map((item) => ({ label: optionLabel(item), value: item.value }))}
              value={form.auth || null}
              onValueChange={(value) => setSelection("auth", value)}
            />
            {authLegacy ? <div className="editor-sub" style={{ marginTop: 6, color: "var(--warn)" }}>{t("legacy.auth")}</div> : null}
          </div>
          <div className="fl">
            <label>{t("system.host")}</label>
            <Input aria-label={t("system.host")} className={`inp mono${touched && !form.host.trim() ? " invalid" : ""}`} value={form.host} onChange={(event) => setValue("host", event.target.value)} placeholder={t("placeholder.host")} />
          </div>
          <div className="fl">
            <label>{t("system.port")}</label>
            <Input aria-label={t("system.port")} className={`inp mono${touched && (!String(form.port).trim() || Number.isNaN(Number(form.port))) ? " invalid" : ""}`} value={form.port} onChange={(event) => setValue("port", event.target.value)} placeholder={t("placeholder.port")} />
          </div>
          <div className="fl">
            <label>{t("system.account")}</label>
            <Input aria-label={t("system.account")} className="inp mono" value={form.account} onChange={(event) => setValue("account", event.target.value)} placeholder={t("placeholder.account")} />
          </div>
          <div className="fl">
            <label>{t("system.downstreamContact")}</label>
            <Input aria-label={t("system.downstreamContact")} className="inp" value={form.downstreamContact} onChange={(event) => setValue("downstreamContact", event.target.value)} placeholder={t("placeholder.contact")} />
          </div>
          <div className="fl">
            <label>{t("system.dataDeveloperContact")}</label>
            <Input aria-label={t("system.dataDeveloperContact")} className="inp" value={form.dataDeveloperContact} onChange={(event) => setValue("dataDeveloperContact", event.target.value)} placeholder={t("placeholder.contact")} />
          </div>
          <div className="fl">
            <label>{t("system.status")}</label>
            <BinaryStatusToggle
              mode="status"
              value={form.status}
              options={statusSelectOptions}
              onChange={(value) => setValue("status", normalizeStatus(value))}
            />
          </div>
        </div>
      </div>

      <FormActionBar
        note={isEdit ? t("system.editNote") : t("system.createNote")}
        onCancel={onCancel}
        onSave={save}
        saving={saving}
        isDirty={isDirty}
      />
      {deleteInitial ? (
        <DangerZone
          description={t("system.deleteWarning")}
          actions={[
            {
              key: "delete-push-system",
              label: t("system.delete"),
              icon: "trash",
              danger: true,
              onClick: () => setDeleteOpen(true),
            },
          ]}
        />
      ) : null}
      {deleteInitial ? (
        <ConfirmDialog
          open={deleteOpen}
          danger
          content={t("system.impact", { total: deleteInitial.jobCount ?? deleteInitial.jobs.length })}
          details={[t("system.checkHistory"), t("system.rejection")]}
          confirmKeyword={oldId}
          confirmKeywordLabel={t("system.confirmId")}
          onCancel={() => setDeleteOpen(false)}
          onConfirm={() => {
            setDeleteOpen(false);
            return onDelete?.(oldId);
          }}
        />
      ) : null}
    </div>
  );
}
