// Copyright 2025 Jearhe
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

import { useTranslation } from "react-i18next";
import { i18n } from "../../i18n/index.ts";
import React from "react";
import { Icon } from "../ui.tsx";
import { Button, IconButton, Input, Select, Textarea } from "../../ui/index.ts";
import type { PublicUpstreamSystem } from "../../api/upstream.ts";
import { canonicalTimes } from "../../data/unloadSchedule.ts";
import { activeSchedule, scheduleDraft, type ScheduleDraft } from "./scheduleDraft.ts";
import { UnloadScheduleEditor } from "./UnloadScheduleEditor.tsx";
import type { MockUpstreamSystem } from "../../data/upstreamSystems.ts";
import {
  normalizeBinaryStatusOptions,
  type BinaryStatusOption,
} from "../common/status.ts";
import {
  ActionErrorBanner,
  BinaryStatusToggle,
  DangerZone,
  ConfirmDialog,
  FormActionBar,
  PageHeader,
  TimeInput,
  toast,
} from "../common/index.ts";
import {
  getLegacyAwareOptions,
  isLegacyDictValue,
  normalizeDictOptions,
  normalizeDictValue,
  type OptionInputItem,
} from "../../utils/optionUtils.ts";
import { optionLabel } from "../../utils/ui.ts";

import type { UpstreamFieldKey } from "./upstreamFieldContract.ts";
import {
  formatUpstreamFieldError,
  getUpstreamErrorSummary,
  mergeUpstreamFieldErrors,
  scrollToFirstUpstreamError,
  validateUpstreamForm,
  type UpstreamFormError,
} from "./upstreamFormErrors.ts";

export type UpstreamEditorMode = "new" | "edit";
export type UpstreamEditorInitial =
  | Partial<MockUpstreamSystem>
  | PublicUpstreamSystem
  | null
  | undefined;

export interface UpstreamEditorProps {
  mode: UpstreamEditorMode;
  initial?: UpstreamEditorInitial;
  dbTypeOptions?: readonly OptionInputItem[] | undefined;
  deptOptions?: readonly OptionInputItem[] | undefined;
  statusOptions?: readonly BinaryStatusOption[] | undefined;
  onSave: (
    system: MockUpstreamSystem,
    oldId?: string,
  ) => void | Promise<unknown>;
  onCancel: () => void;
  onBackToList: () => void;
  onBackToDetail?: (() => void) | undefined;
  onDelete?: (() => void | Promise<unknown>) | undefined;
  saveError?: string | undefined;
  saveFieldErrors?: readonly UpstreamFormError[] | undefined;
  onClearSaveError?: ((field?: string) => void) | undefined;
}

type EditorState = Omit<MockUpstreamSystem, "unloadInterval"> & { draft: ScheduleDraft };

function createDefaultForm(
  initial: UpstreamEditorInitial,
  defaultDbType: string,
  defaultStatus: string,
  dbTypeOptions: readonly OptionInputItem[],
  deptOptions: readonly OptionInputItem[],
): EditorState {
  return {
    upstreamSystemId: initial?.upstreamSystemId ?? 0,
    id: initial?.id ?? "",
    abbr: initial?.abbr ?? "",
    name: initial?.name ?? "",
    dbType: normalizeDictValue(
      dbTypeOptions,
      initial?.dbType ?? defaultDbType,
    ),
    host: initial?.host ?? "",
    db: initial?.db ?? "",
    schema: initial?.schema ?? "",
    draft: scheduleDraft(initial?.unloadInterval),
    unloadTimes: initial?.unloadInterval ? [""] : Array.isArray(initial?.unloadTimes)
      ? [...initial.unloadTimes]
      : ["02:00"],
    status: initial?.status ?? defaultStatus,
    owner: initial?.owner ?? "",
    dept: normalizeDictValue(deptOptions, initial?.dept ?? ""),
    desc: initial?.desc ?? "",
  };
}

export function UpstreamEditor({
  mode,
  initial,
  dbTypeOptions = [],
  deptOptions = [],
  statusOptions = [],
  onSave,
  onCancel,
  onBackToList,
  onBackToDetail,
  onDelete,
  saveError = "",
  saveFieldErrors = [],
  onClearSaveError,
}: UpstreamEditorProps) {
  const { t } = useTranslation("upstream");
  const [deleteOpen, setDeleteOpen] = React.useState(false);
  const isEdit = mode === "edit";
  const oldId = initial?.id || "";
  const normalizedStatusOptions = normalizeBinaryStatusOptions(statusOptions);
  const defaultStatus = normalizedStatusOptions[0]?.value || "enabled";
  const normalizedDbTypeOptions = normalizeDictOptions(dbTypeOptions);
  const defaultDbType = normalizedDbTypeOptions[0]?.value || "";
  const initialForm = React.useMemo(
    () =>
      createDefaultForm(
        initial,
        defaultDbType,
        defaultStatus,
        dbTypeOptions,
        deptOptions,
      ),
    [initial, defaultDbType, defaultStatus, dbTypeOptions, deptOptions],
  );
  const saveLockRef = React.useRef(false);
  const [saving, setSaving] = React.useState(false);
  const [state, setForm] = React.useState(() => initialForm);
  const { draft, ...fields } = state;
  const schedule = activeSchedule(draft, fields.unloadTimes);
  const form = { ...fields, ...schedule };
  const [touched, setTouched] = React.useState(false);
  const initialSnapshotRef = React.useRef(JSON.stringify(state));
  const previousSaveErrorCountRef = React.useRef(saveFieldErrors.length);
  const isDirty = initialSnapshotRef.current !== JSON.stringify(state);
  const sourceIdentity = `${mode}:${initial?.id || ''}`;
  const previousSourceIdentityRef = React.useRef(sourceIdentity);
  const previousInitialFormRef = React.useRef(initialForm);
  const unloadTimes = fields.unloadTimes;

  React.useEffect(() => {
    // A list metadata response may add global options after detail has loaded.
    // A dirty/pristine transition alone must not reset validation or the form.
    const sameSource = previousSourceIdentityRef.current === sourceIdentity;
    if (sameSource && previousInitialFormRef.current === initialForm) return;
    previousInitialFormRef.current = initialForm;
    if (sameSource && isDirty) return;
    previousSourceIdentityRef.current = sourceIdentity;
    setForm(initialForm);
    setTouched(false);
    saveLockRef.current = false;
    setSaving(false);
    initialSnapshotRef.current = JSON.stringify(initialForm);
  }, [initialForm, sourceIdentity, isDirty]);

  const validation = validateUpstreamForm(form);
  const clientErrors = touched ? validation : [];
  const fieldErrors = mergeUpstreamFieldErrors(clientErrors, saveFieldErrors);
  const getFieldError = (field: string): UpstreamFormError | undefined =>
    fieldErrors.find((item) => item.field === field);
  const fieldErrorId = (field: string): string =>
    `upstream-error-${field.replace(/[^a-zA-Z0-9_-]/g, "-")}`;
  const renderFieldError = (field: string): React.ReactNode => {
    const error = getFieldError(field);
    return error ? (
      <div id={fieldErrorId(field)} className="upstream-field-error" role="alert">
        {formatUpstreamFieldError(error, t)}
      </div>
    ) : null;
  };
  const errorSummary = [
    ...getUpstreamErrorSummary(fieldErrors, t),
    // Owner, database name, and schema have no inline error slot.
    ...fieldErrors.filter(({ field }) => !field || ["form", "owner", "db", "schema"].includes(field))
      .map(error => formatUpstreamFieldError(error, t)),
    ...(saveFieldErrors.length ? [] : [saveError]),
  ].filter(Boolean);

  React.useEffect(() => {
    const hadSaveErrors = previousSaveErrorCountRef.current > 0;
    previousSaveErrorCountRef.current = saveFieldErrors.length;
    if (!hadSaveErrors && saveFieldErrors.length) {
      scrollToFirstUpstreamError(saveFieldErrors);
    }
  }, [saveFieldErrors]);

  const dbTypeSelectOptions = normalizeDictOptions(
    getLegacyAwareOptions(dbTypeOptions, form.dbType),
  );
  const deptSelectOptions = normalizeDictOptions(
    getLegacyAwareOptions(deptOptions, form.dept),
  );
  const dbTypeLegacy = isLegacyDictValue(dbTypeOptions, form.dbType);
  const deptLegacy =
    Boolean(form.dept) && isLegacyDictValue(deptOptions, form.dept);
  const requiredLabel = (field: UpstreamFieldKey): React.ReactNode => (
    <>
      {t(`fields.${field}`)}
      <span className="upstream-required" aria-hidden="true">{t("editor.required")}</span>
    </>
  );

  const setValue = <K extends keyof EditorState>(
    key: K,
    value: EditorState[K],
  ): void => {
    if (saveError || saveFieldErrors.length) onClearSaveError?.(key);
    setForm((previous) => ({ ...previous, [key]: value }));
  };

  const setTime = (index: number, value: string): void => {
    if (saveError || saveFieldErrors.length) {
      onClearSaveError?.(`unloadTimes[${index}]`);
    }
    setForm((previous) => ({
      ...previous,
      unloadTimes: previous.unloadTimes.map((item, current) =>
        current === index ? value : item,
      ),
    }));
  };

  const save = async (): Promise<void> => {
    if (saving || saveLockRef.current) return;
    const nextErrors = validateUpstreamForm(form);
    setTouched(true);
    onClearSaveError?.();
    if (nextErrors.length) {
      scrollToFirstUpstreamError(nextErrors);
      toast.localized("error", () => i18n.t("upstream:error.invalidSave", { total: nextErrors.length }));
      return;
    }
    const normalizedAbbr = form.abbr.trim().toUpperCase();
    saveLockRef.current = true;
    setSaving(true);
    try {
      await onSave(
        {
          ...form,
          id: form.id.trim() || oldId,
          abbr: normalizedAbbr,
          name: form.name.trim(),
          dbType: normalizeDictValue(dbTypeOptions, form.dbType),
          host: form.host.trim(),
          db: form.db.trim(),
          schema: form.schema.trim(),
          unloadTimes: canonicalTimes(form.unloadTimes),
          status: form.status,
          owner: form.owner.trim() || "未指定",
          dept: normalizeDictValue(deptOptions, form.dept),
          desc: form.desc.trim() || "暂无说明",
        },
        oldId || undefined,
      );
    } finally {
      saveLockRef.current = false;
      setSaving(false);
    }
  };

  return (
    <div className="upstream-editor-page">
      <PageHeader
        back={{
          onClick: onCancel,
          text: isEdit ? t("shared.back", { ns: "common" }) : t("detail.back"),
        }}
        breadcrumbs={[
          { label: t("menus.upstream", { ns: "navigation" }), onClick: onBackToList },
          ...(isEdit ? [{ label: form.abbr || oldId, onClick: onBackToDetail }] : []),
          { label: isEdit ? t("editor.edit") : t("list.create") },
        ]}
        icon={isEdit ? "edit" : "plus"}
        title={isEdit ? t("editor.editTitle") : t("editor.createTitle")}
        subtitle={isEdit ? oldId : t("editor.subtitle")}
      />

      <ActionErrorBanner title={t("editor.failed")} messages={errorSummary} />

      <div className="form-card">
        <h3>
          <Icon name="server" size={14} />
          {t("editor.basic")}
        </h3>
        <div className="form-grid">
          <div className="fl upstream-field" data-form-field="id">
            <label>{requiredLabel("id")}</label>
            <Input
              aria-label={t("fields.id")}
              className={`inp mono${getFieldError("id") ? " invalid" : ""}`}
              value={form.id}
              onChange={(event) => setValue("id", event.target.value)}
              placeholder={t("editor.idExample")}
              data-form-control
              required
              aria-invalid={Boolean(getFieldError("id")) || undefined}
              aria-describedby={getFieldError("id") ? fieldErrorId("id") : undefined}
            />
            {renderFieldError("id")}
          </div>
          <div className="fl upstream-field" data-form-field="abbr">
            <label>{requiredLabel("abbr")}</label>
            <Input
              aria-label={t("fields.abbr")}
              className={`inp mono${getFieldError("abbr") ? " invalid" : ""}`}
              value={form.abbr}
              onChange={(event) => setValue("abbr", event.target.value)}
              placeholder={t("editor.abbrExample")}
              data-form-control
              required
              aria-invalid={Boolean(getFieldError("abbr")) || undefined}
              aria-describedby={getFieldError("abbr") ? fieldErrorId("abbr") : undefined}
            />
            {renderFieldError("abbr")}
          </div>
          <div className="fl upstream-field" data-form-field="name">
            <label>{requiredLabel("name")}</label>
            <Input
              aria-label={t("fields.name")}
              className={`inp${getFieldError("name") ? " invalid" : ""}`}
              value={form.name}
              onChange={(event) => setValue("name", event.target.value)}
              placeholder={t("editor.nameExample")}
              data-form-control
              required
              aria-invalid={Boolean(getFieldError("name")) || undefined}
              aria-describedby={getFieldError("name") ? fieldErrorId("name") : undefined}
            />
            {renderFieldError("name")}
          </div>
          <div className="fl upstream-field" data-form-field="dbType">
            <label>{requiredLabel("dbType")}</label>
            <Select<string>
              aria-label={t("fields.dbType")}
              className={`sel${getFieldError("dbType") ? " invalid" : ""}`}
              placeholder={t("editor.dbPrompt")}
              value={form.dbType || null}
              required
              onValueChange={(value) => setValue("dbType", value || "")}
              data-form-control
              aria-invalid={Boolean(getFieldError("dbType")) || undefined}
              aria-describedby={getFieldError("dbType") ? fieldErrorId("dbType") : undefined}
            >
              <Select.Option value="">{t("editor.dbPrompt")}</Select.Option>
              {dbTypeSelectOptions.map((item) => (
                <Select.Option key={item.value} value={item.value}>
                  {optionLabel(item)}
                </Select.Option>
              ))}
            </Select>
            {dbTypeLegacy && !getFieldError("dbType") ? (
              <div
                className="editor-sub"
                style={{ marginTop: 6, color: "var(--warn)" }}
              >
                {t("editor.legacy")}
              </div>
            ) : null}
            {renderFieldError("dbType")}
          </div>
          <div className="fl">
            <label>{t("fields.owner")}</label>
            <Input
              aria-label={t("fields.owner")}
              className="inp"
              value={form.owner}
              onChange={(event) => setValue("owner", event.target.value)}
              placeholder={t("editor.ownerExample")}
            />
          </div>
          <div className="fl upstream-field" data-form-field="dept">
            <label>{t("fields.dept")}</label>
            <Select<string>
              aria-label={t("fields.dept")}
              className={`sel${getFieldError("dept") ? " invalid" : ""}`}
              placeholder={t("editor.deptPrompt")}
              value={form.dept || null}
              onValueChange={(value) => setValue("dept", value || "")}
              data-form-control
              aria-invalid={Boolean(getFieldError("dept")) || undefined}
              aria-describedby={getFieldError("dept") ? fieldErrorId("dept") : undefined}
            >
              <Select.Option value="">{t("editor.deptPrompt")}</Select.Option>
              {deptSelectOptions.map((item) => (
                <Select.Option key={item.value} value={item.value}>
                  {optionLabel(item)}
                </Select.Option>
              ))}
            </Select>
            {deptLegacy && !getFieldError("dept") ? (
              <div
                className="editor-sub"
                style={{ marginTop: 6, color: "var(--warn)" }}
              >
                {t("editor.legacy")}
              </div>
            ) : null}
            {renderFieldError("dept")}
          </div>
          <div className="fl upstream-field" data-form-field="status">
            <label>{t("fields.status")}</label>
            <div data-form-control>
              <BinaryStatusToggle
                mode="status"
                value={form.status}
                options={normalizedStatusOptions}
                onChange={(value) =>
                  setValue(
                    "status",
                    typeof value === "boolean"
                      ? value
                        ? "enabled"
                        : "disabled"
                      : value,
                  )
                }
              />
            </div>
            {renderFieldError("status")}
          </div>
          <div className="fl full">
            <label>{t("fields.desc")}</label>
            <Textarea
              aria-label={t("fields.desc")}
              className="ta"
              value={form.desc}
              onChange={(event) => setValue("desc", event.target.value)}
              placeholder={t("editor.descriptionHint")}
            />
          </div>
        </div>
      </div>

      <div className="form-card">
        <h3>
          <Icon name="db" size={14} />
          {t("detail.connection")}
        </h3>
        <div className="form-grid">
          <div className="fl upstream-field" data-form-field="host">
            <label>{requiredLabel("host")}</label>
            <Input
              aria-label={t("fields.host")}
              className={`inp mono${getFieldError("host") ? " invalid" : ""}`}
              value={form.host}
              onChange={(event) => setValue("host", event.target.value)}
              placeholder={t("editor.hostExample")}
              data-form-control
              required
              aria-invalid={Boolean(getFieldError("host")) || undefined}
              aria-describedby={getFieldError("host") ? fieldErrorId("host") : undefined}
            />
            {renderFieldError("host")}
          </div>
          <div className="fl">
            <label>{t("fields.schema")}</label>
            <Input
              aria-label={t("fields.schema")}
              className="inp mono"
              value={form.schema}
              onChange={(event) => setValue("schema", event.target.value)}
              placeholder={t("editor.schemaExample")}
            />
          </div>
        </div>
      </div>

      <UnloadScheduleEditor
        draft={draft}
        schedule={schedule}
        errors={[...validation, ...saveFieldErrors]}
        onChange={patch => {
          onClearSaveError?.("unloadInterval");
          if ("interval" in patch) onClearSaveError?.("unloadTimes");
          setForm(previous => ({ ...previous, draft: { ...previous.draft, ...patch } }));
        }}
      >
        <div className="upstream-field" data-form-field="unloadTimes">
          <div className="time-rows">
            {unloadTimes.map((item, index) => {
              const timeError = getFieldError(`unloadTimes[${index}]`);
              return (
                <div
                  key={index}
                  className="time-row upstream-field"
                  data-form-field={`unloadTimes[${index}]`}
                >
                  <span className="tr-idx">{index + 1}</span>
                  <div className="upstream-time-control">
                    <TimeInput
                      value={item}
                      invalid={Boolean(timeError)}
                      onChange={(event) => setTime(index, event.target.value)}
                      aria-label={t("editor.time", { index: index + 1 })}
                      data-form-control
                      aria-required="true"
                      aria-invalid={Boolean(timeError) || undefined}
                      aria-describedby={
                        timeError
                          ? fieldErrorId(`unloadTimes[${index}]`)
                          : undefined
                      }
                    />
                    {renderFieldError(`unloadTimes[${index}]`)}
                  </div>
                  <IconButton
                    aria-label={t("editor.removeTime", { index: index + 1 })}
                    className="icon-btn danger"
                    disabled={unloadTimes.length === 1}
                    icon={<Icon name="trash" size={14} />}
                    onClick={() => {
                      onClearSaveError?.("unloadTimes");
                      setForm((previous) => ({
                        ...previous,
                        unloadTimes: previous.unloadTimes.filter(
                          (_, current) => current !== index,
                        ),
                      }));
                    }}
                    size="sm"
                    type="button"
                    variant="danger"
                  />
                </div>
              );
            })}
          </div>
          <Button
            className="add-field"
            size="sm"
            type="button"
            variant="tertiary"
            onClick={() => {
              onClearSaveError?.("unloadTimes");
              setForm((previous) => ({
                ...previous,
                unloadTimes: [...previous.unloadTimes, "00:00"],
              }));
            }}
          >
            <Icon name="plus" size={14} />
            {t("editor.addTime")}
          </Button>
          {renderFieldError("unloadTimes")}
        </div>
      </UnloadScheduleEditor>

      <FormActionBar
        note={
          isEdit ? t("editor.updateNote") : t("editor.createNote")
        }
        onCancel={onCancel}
        onSave={save}
        saving={saving}
        isDirty={isDirty}
      />
      {isEdit && onDelete ? (
        <>
          <DangerZone
            description={t("delete.warning")}
            actions={[
              {
                key: "delete-upstream",
                label: t("delete.action"),
                icon: "trash",
                danger: true,
                onClick: () => setDeleteOpen(true),
                hint: t("delete.hint"),
              },
            ]}
          />
          <ConfirmDialog
            open={deleteOpen}
            danger
            content={t("delete.impact")}
            details={[t("delete.check"), t("delete.blocked")]}
            confirmKeyword={oldId}
            confirmKeywordLabel={t("delete.keyword")}
            onCancel={() => setDeleteOpen(false)}
            onConfirm={() => {
              setDeleteOpen(false);
              return onDelete();
            }}
          />
        </>
      ) : null}
    </div>
  );
}
