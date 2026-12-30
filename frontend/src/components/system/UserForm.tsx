import { useTranslation } from "react-i18next";
import { useLayoutEffect, useMemo, useRef, type Dispatch, type SetStateAction } from "react";

import type { MockSystemUser } from "../../data/systemUsers.ts";
import { getRoleOptions, type RoleOption } from "../../api/systemRoles.ts";
import { usePagedOptions } from "../../hooks/usePagedOptions.ts";
import type { UserFormData, SystemFormFieldError } from "../../hooks/useSystemModule.ts";
import { BinaryStatusToggle, confirmDeleteAction, DangerZone, FormSection } from "../common/index.ts";
import { Button, FormErrorSummary, FormField, focusFirstFormError } from "../../ui/index.ts";
import { Input, Select, Textarea } from "../../ui/index.ts";
import { formFieldErrorEntries } from "../../utils/formFieldErrorMapping.ts";

const USER_FORM_ID = "system-user-form";

function normalizeStatus(value: string | boolean): string {
  return typeof value === "boolean" ? (value ? "enabled" : "disabled") : value;
}

export interface UserFormProps {
  form: UserFormData;
  setForm: Dispatch<SetStateAction<UserFormData>>;
  canViewRoles: boolean;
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
  canViewRoles,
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
  const choices = usePagedOptions({
    active: canViewRoles, selectedId: form.role, load: getRoleOptions, identify: role => role.roleCode,
  });
  const roleOptions: readonly RoleOption[] = canViewRoles ? choices.items : [
    { roleCode: "admin", name: t("adminDirectory.user.admin"), enabled: "enabled" },
    { roleCode: "maintainer", name: t("adminDirectory.user.maintainer"), enabled: "enabled" },
  ];
  const retired = choices.chosen?.enabled === "disabled" ? choices.chosen : null;
  const { page, pages, total, loading, failed } = choices;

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
          {canViewRoles && (
            <div className="user-role-search">
              <FormField className="fl" formId={USER_FORM_ID} name="roleQuery" label={t("adminDirectory.user.searchRoles")}>
                <Input type="search" className="inp" aria-label={t("adminDirectory.user.searchRoles")}
                  value={choices.keyword} onChange={event => choices.search(event.target.value)}
                  placeholder={t("adminDirectory.user.roleSearchHint")} />
              </FormField>
              {failed ? (
                <div className="user-role-page" role="alert">
                  <span>{t("adminDirectory.user.roleLoadFailed")}</span>
                  <Button type="button" variant="tertiary" size="sm" onClick={choices.retry}>{t("action.retry")}</Button>
                </div>
              ) : (
                <div className="user-role-page">
                  {pages > 1 && <Button type="button" variant="tertiary" size="sm" disabled={page <= 1}
                    aria-label={t("adminDirectory.user.previousRoles")} onClick={() => choices.setPage(page - 1)}>
                    {t("pagination.previous")}
                  </Button>}
                  <span role="status">{loading ? t("action.loading") : total
                    ? t("adminDirectory.user.rolePage", { page, pages, total })
                    : t("adminDirectory.user.noRoles")}</span>
                  {pages > 1 && <Button type="button" variant="tertiary" size="sm" disabled={page >= pages}
                    aria-label={t("adminDirectory.user.nextRoles")} onClick={() => choices.setPage(page + 1)}>
                    {t("pagination.next")}
                  </Button>}
                </div>
              )}
            </div>
          )}
          <FormField className="fl" formId={USER_FORM_ID} name="role" label={t("adminDirectory.accountRole")} error={fieldErrors["role"]}>
            <Select<string>
              aria-label={t("adminDirectory.accountRole")}
              className="sel"
              items={roleOptions.filter((role) => role.enabled !== "disabled").map((role) => ({ label: role.name || role.roleCode, value: role.roleCode }))}
              disabled={loading || failed || (canViewRoles && !total)}
              {...(retired ? { placeholder: t("adminDirectory.user.retiredRole", { name: retired.name || retired.roleCode }) } : {})}
              value={retired ? null : form.role || null}
              onValueChange={(value) => {
                // Paging the menu can remove a mounted option. A role is
                // required, so only an explicit choice may change the form.
                if (!value) return;
                clearField("role");
                setForm((prev) => ({ ...prev, role: value }));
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
                  renderCopy: (t) => ({
                    content: t("adminDirectory.user.deleteImpact"),
                    details: [
                      t("adminDirectory.user.deleteCheck"),
                      t("adminDirectory.deleteReason"),
                    ],
                    confirmKeywordLabel: t("adminDirectory.user.deleteKeyword"),
                  }),
                  confirmKeyword: initial.username || "",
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
