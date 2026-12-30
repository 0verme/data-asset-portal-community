import { useTranslation } from "react-i18next";
import { useLayoutEffect, useMemo, useRef, type Dispatch, type SetStateAction } from "react";

import type { MenuItem } from "../../data/menus.ts";
import type { MenuFormData, SystemFormFieldError } from "../../hooks/useSystemModule.ts";
import { BinaryStatusToggle, confirmDeleteAction, DangerZone, FormSection } from "../common/index.ts";
import { Icon } from "../ui.tsx";
import { MENU_ICON_OPTIONS } from "./constants.ts";
import { Checkbox, FormErrorSummary, FormField, focusFirstFormError, Input, Select, Textarea } from "../../ui/index.ts";
import { formFieldErrorEntries } from "../../utils/formFieldErrorMapping.ts";

const MENU_FORM_ID = "system-menu-form";

function normalizeStatus(value: string | boolean): string {
  return typeof value === "boolean" ? (value ? "enabled" : "disabled") : value;
}

export interface MenuFormProps {
  form: MenuFormData;
  setForm: Dispatch<SetStateAction<MenuFormData>>;
  errors?: readonly SystemFormFieldError[] | undefined;
  focusRevision?: number | undefined;
  onFieldChange?: ((field: string) => void) | undefined;
  mode?: "new" | "edit" | undefined;
  initial?: MenuItem | null | undefined;
  onDelete?: ((menu: MenuItem) => void) | undefined;
}

export function MenuForm({
  form,
  setForm,
  errors = [],
  focusRevision = 0,
  onFieldChange,
  mode = "new",
  initial = null,
  onDelete,
}: MenuFormProps) {
  const { t } = useTranslation("common");
  const fieldLabels: Readonly<Record<string, string>> = {
    code: t("adminDirectory.menu.code"),
    name: t("adminDirectory.menu.name"),
    icon: t("adminDirectory.menu.icon"),
    path: t("adminDirectory.menu.path"),
    order: t("adminDirectory.menu.orderNumber"),
    status: t("adminDirectory.status"),
    adminOnly: t("adminDirectory.menu.visibility"),
    desc: t("adminDirectory.description"),
  };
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
    <div id={MENU_FORM_ID} ref={formRef}>
      <FormErrorSummary
        formId={MENU_FORM_ID}
        errors={fieldErrors}
        getFieldLabel={(field) => fieldLabels[field] || t("adminDirectory.form")}
      />
      <FormSection title={t("adminDirectory.menu.info")}>
        <div className="form-grid">
          <FormField className="fl" formId={MENU_FORM_ID} name="code" label={t("adminDirectory.menu.code")} error={fieldErrors["code"]}>
            <Input aria-label={t("adminDirectory.menu.code")} className={`inp mono${fieldErrors["code"] ? " invalid" : ""}`} value={form.code} onChange={(event) => {
              clearField("code");
              setForm((prev) => ({ ...prev, code: event.target.value }));
            }} placeholder={t("adminDirectory.menu.codeExample")} />
          </FormField>
          <FormField className="fl" formId={MENU_FORM_ID} name="name" label={t("adminDirectory.menu.name")} error={fieldErrors["name"]}>
            <Input aria-label={t("adminDirectory.menu.name")} className={`inp${fieldErrors["name"] ? " invalid" : ""}`} value={form.name} onChange={(event) => {
              clearField("name");
              setForm((prev) => ({ ...prev, name: event.target.value }));
            }} placeholder={t("adminDirectory.menu.nameExample")} />
          </FormField>
          <FormField className="fl" formId={MENU_FORM_ID} name="icon" label={t("adminDirectory.menu.icon")} error={fieldErrors["icon"]}>
            <div className="admin-menu-icon">
              <span aria-hidden><Icon name={form.icon || "grid"} size={18} /></span>
              <Select<string> aria-label={t("adminDirectory.menu.icon")} className="inp" items={MENU_ICON_OPTIONS.map((item) => ({ label: t(`adminDirectory.menu.icons.${item.value}`, { defaultValue: item.name }), value: item.value }))} value={form.icon || null} onValueChange={(value) => {
                clearField("icon");
                setForm((prev) => ({ ...prev, icon: value || "" }));
              }} />
            </div>
          </FormField>
          <FormField className="fl" formId={MENU_FORM_ID} name="path" label={t("adminDirectory.menu.path")} error={fieldErrors["path"]}>
            <Input aria-label={t("adminDirectory.menu.path")} className={`inp mono${fieldErrors["path"] ? " invalid" : ""}`} value={form.path} onChange={(event) => {
              clearField("path");
              setForm((prev) => ({ ...prev, path: event.target.value }));
            }} placeholder={t("adminDirectory.menu.pathExample")} />
          </FormField>
          <FormField className="fl" formId={MENU_FORM_ID} name="order" label={t("adminDirectory.menu.orderNumber")} error={fieldErrors["order"]}>
            <Input aria-label={t("adminDirectory.menu.orderNumber")} className={`inp mono${fieldErrors["order"] ? " invalid" : ""}`} value={form.order} onChange={(event) => {
              clearField("order");
              setForm((prev) => ({ ...prev, order: event.target.value }));
            }} placeholder={t("adminDirectory.menu.orderHint")} />
          </FormField>
          <FormField className="fl" formId={MENU_FORM_ID} name="status" label={t("adminDirectory.status")} error={fieldErrors["status"]}>
            <div role="group" aria-label={t("adminDirectory.status")}>
              <BinaryStatusToggle mode="status" value={form.status} className="system-status-seg" onChange={(value) => {
                clearField("status");
                setForm((prev) => ({ ...prev, status: normalizeStatus(value) }));
              }} />
            </div>
          </FormField>
          <FormField className="fl full" formId={MENU_FORM_ID} name="adminOnly" label={t("adminDirectory.menu.visibility")} error={fieldErrors["adminOnly"]}>
            <Checkbox label={t("adminDirectory.menu.adminOnlyHint")} checked={form.adminOnly} onCheckedChange={(checked) => {
              clearField("adminOnly");
              setForm((prev) => ({ ...prev, adminOnly: checked }));
            }} />
          </FormField>
          <FormField className="fl full" formId={MENU_FORM_ID} name="desc" label={t("adminDirectory.description")} error={fieldErrors["desc"]}>
            <Textarea aria-label={t("adminDirectory.description")} className="ta" value={form.desc} onChange={(event) => {
              clearField("desc");
              setForm((prev) => ({ ...prev, desc: event.target.value }));
            }} placeholder={t("adminDirectory.menu.descHint")} />
          </FormField>
        </div>
      </FormSection>

      {isEdit && initial ? (
        <DangerZone
          description={t("adminDirectory.menu.deleteHint")}
          actions={[
            {
              key: "delete-menu",
              label: t("adminDirectory.menu.delete"),
              icon: "trash",
              danger: true,
              onClick: async () => {
                if (await confirmDeleteAction({
                  renderCopy: (t) => ({
                    content: t("adminDirectory.menu.deleteImpact"),
                    details: [
                      t("adminDirectory.menu.deleteCheck"),
                      t("adminDirectory.deleteReason"),
                    ],
                    confirmKeywordLabel: t("adminDirectory.menu.deleteKeyword"),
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
