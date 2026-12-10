import { useTranslation } from "react-i18next";
import { useLayoutEffect, useMemo, useRef, type Dispatch, type SetStateAction } from "react";

import type {
  ParamDictCategoryWithCount,
  ParamDictItemWithCategoryName,
} from "../../api/paramDicts.ts";
import type {
  ParamFormData,
  SystemFormFieldError,
} from "../../hooks/useSystemModule.ts";
import {
  BinaryStatusToggle,
  confirmDeleteAction,
  DangerZone,
  FormSection,
} from "../common/index.ts";
import { FormErrorSummary, FormField, focusFirstFormError, Input, Select, Textarea } from "../../ui/index.ts";
import { formFieldErrorEntries } from "../../utils/formFieldErrorMapping.ts";

const PARAM_FORM_ID = "system-param-form";
function normalizeStatus(value: string | boolean): string {
  return typeof value === "boolean" ? (value ? "enabled" : "disabled") : value;
}

export interface ParamFormProps {
  form: ParamFormData;
  categories: readonly ParamDictCategoryWithCount[];
  setForm: Dispatch<SetStateAction<ParamFormData>>;
  errors?: readonly SystemFormFieldError[] | undefined;
  focusRevision?: number | undefined;
  onFieldChange?: ((field: string) => void) | undefined;
  mode?: "new" | "edit" | undefined;
  initial?: ParamDictItemWithCategoryName | null | undefined;
  onDelete?: ((item: ParamDictItemWithCategoryName) => void) | undefined;
}

export function ParamForm({
  form,
  categories,
  setForm,
  errors = [],
  focusRevision = 0,
  onFieldChange,
  mode = "new",
  initial = null,
  onDelete,
}: ParamFormProps) {
  const { t } = useTranslation("common", { keyPrefix: "systemParameters" });
  const fieldLabels = new Map([
    ["categoryCode", t("fields.categoryCode")],
    ["code", t("fields.code")],
    ["name", t("fields.name")],
    ["value", t("fields.value")],
    ["status", t("fields.status")],
    ["desc", t("fields.desc")],
  ]);
  const isEdit = mode === "edit";
  const fieldErrors = useMemo(() => formFieldErrorEntries(errors), [errors]);
  const formRef = useRef<HTMLDivElement>(null);
  const previousFocusRevision = useRef(focusRevision);
  useLayoutEffect(() => {
    if (previousFocusRevision.current === focusRevision) return;
    previousFocusRevision.current = focusRevision;
    focusFirstFormError(formRef.current, fieldErrors, "auto");
  }, [fieldErrors, focusRevision]);
  const clearField = (field: string) => onFieldChange?.(field);

  return (
    <div id={PARAM_FORM_ID} ref={formRef}>
      <FormErrorSummary
        formId={PARAM_FORM_ID}
        errors={fieldErrors}
        getFieldLabel={(field) => fieldLabels.get(field) || t("form.fallbackLabel")}
      />
      <FormSection title={t("form.section")}>
        <div className="form-grid">
          <FormField className="fl" formId={PARAM_FORM_ID} name="categoryCode" label={t("fields.categoryCode")} error={fieldErrors["categoryCode"]}>
            <Select<string>
              aria-label={t("fields.categoryCode")}
              className={`inp${fieldErrors["categoryCode"] ? " invalid" : ""}`}
              placeholder={t("form.selectCategory")}
              items={[{ label: t("form.selectCategory"), value: "" }, ...categories
                .filter((item) => !item.readOnlyReason && (!isEdit || item.configured !== false))
                .map((item) => ({ label: item.name, value: item.code }))]}
              value={form.categoryCode || ""}
              onValueChange={(value) => {
                clearField("categoryCode");
                setForm((prev) => ({ ...prev, categoryCode: value || "" }));
              }}
            />
          </FormField>
          <FormField className="fl" formId={PARAM_FORM_ID} name="code" label={t("fields.code")} error={fieldErrors["code"]}>
            <Input
              aria-label={t("fields.code")}
              className={`inp mono${fieldErrors["code"] ? " invalid" : ""}`}
              value={form.code}
              readOnly={isEdit}
              onChange={(event) => {
                clearField("code");
                setForm((prev) => ({ ...prev, code: event.target.value }));
              }}
              placeholder={t("form.codeHint")}
            />
          </FormField>
          <FormField className="fl" formId={PARAM_FORM_ID} name="name" label={t("fields.name")} error={fieldErrors["name"]}>
            <Input aria-label={t("fields.name")} className={`inp${fieldErrors["name"] ? " invalid" : ""}`} value={form.name} onChange={(event) => {
              clearField("name");
              setForm((prev) => ({ ...prev, name: event.target.value }));
            }} placeholder={t("form.nameHint")} />
          </FormField>
          <FormField className="fl" formId={PARAM_FORM_ID} name="value" label={t("fields.value")} error={fieldErrors["value"]}>
            <Input aria-label={t("fields.value")} className={`inp mono${fieldErrors["value"] ? " invalid" : ""}`} value={form.value} onChange={(event) => {
              clearField("value");
              setForm((prev) => ({ ...prev, value: event.target.value }));
            }} placeholder={t("form.valueHint")} />
          </FormField>
          <FormField className="fl full" formId={PARAM_FORM_ID} name="status" label={t("fields.status")} error={fieldErrors["status"]}>
            <div role="group" aria-label={t("fields.status")}>
              <BinaryStatusToggle mode="status" value={form.status} className="system-status-seg" onChange={(value) => {
                clearField("status");
                setForm((prev) => ({ ...prev, status: normalizeStatus(value) }));
              }} />
            </div>
          </FormField>
          <FormField className="fl full" formId={PARAM_FORM_ID} name="desc" label={t("fields.desc")} error={fieldErrors["desc"]}>
            <Textarea aria-label={t("fields.desc")} className="ta" value={form.desc} onChange={(event) => {
              clearField("desc");
              setForm((prev) => ({ ...prev, desc: event.target.value }));
            }} placeholder={t("form.descHint")} />
          </FormField>
        </div>
      </FormSection>

      {isEdit && initial ? (
        <DangerZone
          description={t("deletion.description")}
          actions={[
            {
              key: "delete-param",
              label: t("deletion.action"),
              icon: "trash",
              danger: true,
              onClick: async () => {
                if (await confirmDeleteAction({
                  renderCopy: (t) => ({
                    content: t("systemParameters.deletion.impact"),
                    details: [
                      t("systemParameters.deletion.dependencies"),
                      t("systemParameters.deletion.reason"),
                    ],
                    confirmKeywordLabel: t("systemParameters.deletion.confirmCode"),
                  }),
                  confirmKeyword: initial.code || "",
                })) {
                  onDelete?.(initial);
                }
              },
            },
          ]}
        />
      ) : null}
    </div>
  );
}
