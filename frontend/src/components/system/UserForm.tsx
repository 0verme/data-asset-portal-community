import { useTranslation } from "react-i18next";
import { useLayoutEffect, useMemo, useRef, type Dispatch, type SetStateAction } from "react";

import type { MockSystemUser } from "../../data/systemUsers.ts";
import type { RoleFormData } from "../../hooks/useRoleModule.ts";
import type { UserFormData, SystemFormFieldError } from "../../hooks/useSystemModule.ts";
import { BinaryStatusToggle, confirmDeleteAction, DangerZone, FormSection } from "../common/index.ts";
import { FormErrorSummary, FormField, focusFirstFormError } from "../../ui/index.ts";
import { Input, Select, Textarea } from "../../ui/index.ts";
import { formFieldErrorEntries } from "../../utils/formFieldErrorMapping.ts";

const USER_FORM_ID = "system-user-form";

function normalizeStatus(value: string | boolean): string {
  return typeof value === "boolean" ? (value ? "enabled" : "disabled") : value;
}

type UserRoleOption = Pick<RoleFormData, "roleCode" | "name"> & { enabled?: string | undefined };

export interface UserFormProps {
  form: UserFormData;
  setForm: Dispatch<SetStateAction<UserFormData>>;
  roles?: readonly UserRoleOption[] | undefined;
  errors?: readonly SystemFormFieldError[] | undefined;
  focusRevision?: number | undefined;
  onFieldChange?: ((field: string) => void) | undefined;
  mode?: "new" | "edit" | undefined;
  initial?: MockSystemUser | null | undefined;
  onDelete?: ((user: MockSystemUser) => void) | undefined;
}

export function UserForm({
  form,
  setForm,
  roles = [],
  errors = [],
  focusRevision = 0,
  onFieldChange,
  mode = "new",
  initial = null,
  onDelete,
}: UserFormProps) {
  const { t } = useTranslation("common");
  const fieldLabels: Readonly<Record<string, string>> = {
    username: t("adminDirectory.username"),
    displayName: t("adminDirectory.displayName"),
    email: t("adminDirectory.email"),
    status: t("adminDirectory.accountStatus"),
    role: t("adminDirectory.accountRole"),
    remark: t("adminDirectory.remark"),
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
  const roleOptions: readonly UserRoleOption[] = roles.length ? roles : [
    { roleCode: "admin", name: t("adminDirectory.user.admin") },
    { roleCode: "maintainer", name: t("adminDirectory.user.maintainer") },
  ];

  return (
    <div id={USER_FORM_ID} ref={formRef}>
      <FormErrorSummary
        formId={USER_FORM_ID}
        errors={fieldErrors}
        getFieldLabel={(field) => fieldLabels[field] || t("adminDirectory.form")}
      />
      <FormSection title={t("adminDirectory.basicInfo")}>
        <div className="form-grid">
          <FormField
            className="fl"
            formId={USER_FORM_ID}
            name="username"
            label={t("adminDirectory.username")}
            error={fieldErrors["username"]}
            description={!isEdit ? t("adminDirectory.user.passwordHint") : undefined}
          >
            <Input
              aria-label={t("adminDirectory.username")}
              className={`inp mono${fieldErrors["username"] ? " invalid" : ""}`}
              value={form.username}
              maxLength={64}
              onChange={(event) => {
                clearField("username");
                setForm((prev) => ({ ...prev, username: event.target.value }));
              }}
              placeholder={t("adminDirectory.user.usernameExample")}
            />
          </FormField>
          <FormField className="fl" formId={USER_FORM_ID} name="displayName" label={t("adminDirectory.displayName")} error={fieldErrors["displayName"]}>
            <Input
              aria-label={t("adminDirectory.displayName")}
              className={`inp${fieldErrors["displayName"] ? " invalid" : ""}`}
              value={form.displayName}
              onChange={(event) => {
                clearField("displayName");
                setForm((prev) => ({ ...prev, displayName: event.target.value }));
              }}
              placeholder={t("adminDirectory.user.nameExample")}
            />
          </FormField>
          <FormField className="fl" formId={USER_FORM_ID} name="email" label={t("adminDirectory.email")} error={fieldErrors["email"]}>
            <Input
              aria-label={t("adminDirectory.email")}
              className={`inp${fieldErrors["email"] ? " invalid" : ""}`}
              value={form.email}
              onChange={(event) => {
                clearField("email");
                setForm((prev) => ({ ...prev, email: event.target.value }));
              }}
              placeholder={t("adminDirectory.user.emailExample")}
            />
          </FormField>
          <FormField className="fl" formId={USER_FORM_ID} name="status" label={t("adminDirectory.accountStatus")} error={fieldErrors["status"]}>
            <div role="group" aria-label={t("adminDirectory.accountStatus")}>
              <BinaryStatusToggle mode="status" value={form.status} className="system-status-seg" onChange={(value) => {
                clearField("status");
                setForm((prev) => ({ ...prev, status: normalizeStatus(value) }));
              }} />
            </div>
          </FormField>
          <FormField className="fl" formId={USER_FORM_ID} name="role" label={t("adminDirectory.accountRole")} error={fieldErrors["role"]}>
            <Select<string>
              aria-label={t("adminDirectory.accountRole")}
              className="sel"
              items={roleOptions.filter((role) => role.enabled !== "disabled").map((role) => ({ label: role.name || role.roleCode, value: role.roleCode }))}
              value={form.role || null}
              onValueChange={(value) => {
                clearField("role");
                setForm((prev) => ({ ...prev, role: value || "" }));
              }}
            />
          </FormField>
          <FormField className="fl full" formId={USER_FORM_ID} name="remark" label={t("adminDirectory.remark")} error={fieldErrors["remark"]}>
            <Textarea
              aria-label={t("adminDirectory.remark")}
              className="ta"
              value={form.remark}
              onChange={(event) => {
                clearField("remark");
                setForm((prev) => ({ ...prev, remark: event.target.value }));
              }}
              placeholder={t("adminDirectory.user.remarkHint")}
            />
          </FormField>
        </div>
      </FormSection>

      {isEdit && initial ? (
        <DangerZone
          description={t("adminDirectory.user.deleteHint")}
          actions={[
            {
              key: "delete-user",
              label: t("adminDirectory.user.delete"),
              icon: "trash",
              danger: true,
              onClick: async () => {
                if (await confirmDeleteAction({
                  name: initial.displayName || initial.username,
                  typeLabel: t("adminDirectory.user.type"),
                  impact: t("adminDirectory.user.deleteImpact"),
                  consequences: [
                    t("adminDirectory.user.deleteCheck"),
                    t("adminDirectory.deleteReason"),
                  ],
                  confirmKeyword: initial.username || "",
                  confirmKeywordLabel: t("adminDirectory.user.deleteKeyword"),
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
