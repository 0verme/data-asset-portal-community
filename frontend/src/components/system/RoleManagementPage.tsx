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

import { AdminDirectoryFilter } from "./AdminDirectoryFilter.tsx";
import { Trans, useTranslation } from "react-i18next";
import { useLayoutEffect, useMemo, useRef, useState, type Dispatch, type SetStateAction } from "react";

import { isPublicPermission } from "../../auth/permissions.ts";
import type {
  SystemPermissionItem,
  SystemRoleItem,
} from "../../api/systemRoles.ts";
import type {
  RoleFormData,
  RoleFormFieldError,
} from "../../hooks/useRoleModule.ts";
import {
  confirmDeleteAction,
  DangerZone,
  EmptyState,
  FormSection,
  RowActions,
  StatusBadge,
  BinaryStatusToggle,
  WideTableScroll,
} from "../common/index.ts";
import { Highlight, Icon } from "../ui.tsx";
import { Button, FormErrorSummary, FormField, focusFirstFormError, Input, TablePagination, Textarea } from "../../ui/index.ts";
import { formFieldErrorEntries } from "../../utils/formFieldErrorMapping.ts";

const ROLE_FORM_ID = "system-role-form";

function requestRoleDeletion(
  role: SystemRoleItem,
  onDelete: (role: SystemRoleItem) => void | Promise<unknown>,
): Promise<boolean> {
  const name = role.name || role.roleCode;
  return confirmDeleteAction({
    renderCopy: (t) => ({
      title: t("adminDirectory.role.delete"),
      content: t("adminDirectory.role.deleteConfirm", { name }),
      details: [
        t("adminDirectory.role.builtinCheck"),
        t("adminDirectory.role.unassignCheck"),
      ],
      confirmKeywordLabel: t("adminDirectory.role.deleteKeyword"),
    }),
    confirmKeyword: role.roleCode,
    onConfirm: () => onDelete(role),
  });
}

function normalizeStatus(value: string | boolean): string {
  return typeof value === "boolean" ? (value ? "enabled" : "disabled") : value;
}

export interface RoleFormProps {
  form: RoleFormData;
  setForm: Dispatch<SetStateAction<RoleFormData>>;
  permissions: readonly SystemPermissionItem[];
  errors?: readonly RoleFormFieldError[] | undefined;
  focusRevision?: number | undefined;
  onFieldChange?: ((field: string) => void) | undefined;
  mode?: "new" | "edit" | undefined;
  initial?: SystemRoleItem | null | undefined;
  onDelete?: ((role: SystemRoleItem) => void | Promise<unknown>) | undefined;
}

export function RoleForm({
  form,
  setForm,
  permissions,
  errors = [],
  focusRevision = 0,
  onFieldChange,
  mode = "new",
  initial = null,
  onDelete,
}: RoleFormProps) {
  const { t } = useTranslation("common");
  const todoPermissions = new Map([
    ["governance_todo:read", t("adminDirectory.role.todoPermissions.read")],
    ["governance_todo:write", t("adminDirectory.role.todoPermissions.write")],
    ["governance_todo:delete:write", t("adminDirectory.role.todoPermissions.delete")],
    ["governance_todo:batch:write", t("adminDirectory.role.todoPermissions.batch")],
    ["governance_todo:export:read", t("adminDirectory.role.todoPermissions.export")],
  ]);
  const fieldLabels: Readonly<Record<string, string>> = {
    roleCode: t("adminDirectory.role.code"),
    name: t("adminDirectory.role.name"),
    enabled: t("adminDirectory.role.status"),
    description: t("adminDirectory.role.description"),
    permissionCodes: t("adminDirectory.role.additional"),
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
  const assignablePermissions = permissions.filter(
    (permission) => !isPublicPermission(permission.code),
  );
  const assignableCodes = new Set(
    assignablePermissions.map((permission) => permission.code),
  );
  const selected = new Set(
    (form.permissionCodes || []).filter((code) => assignableCodes.has(code)),
  );
  const [permissionQuery, setPermissionQuery] = useState("");
  const [selectedOnly, setSelectedOnly] = useState(false);
  const needle = permissionQuery.trim().toLowerCase();
  const visiblePermissions = assignablePermissions.filter((permission) =>
    (!selectedOnly || selected.has(permission.code)) &&
    (!needle || [permission.code, permission.name, todoPermissions.get(permission.code)]
      .some((text) => text?.toLowerCase().includes(needle))),
  );
  const togglePermission = (code: string) => {
    clearField("permissionCodes");
    setForm((previous) => {
      const current = new Set(
        (previous.permissionCodes || []).filter(
          (permission) => !isPublicPermission(permission),
        ),
      );
      if (current.has(code)) current.delete(code);
      else current.add(code);
      return { ...previous, permissionCodes: [...current].sort() };
    });
  };

  return (
    <div id={ROLE_FORM_ID} ref={formRef}>
      <FormErrorSummary
        formId={ROLE_FORM_ID}
        errors={fieldErrors}
        getFieldLabel={(field) => fieldLabels[field] || t("adminDirectory.form")}
      />
      <FormSection title={t("adminDirectory.role.info")}>
        <div className="form-grid">
          <FormField
            className="fl"
            formId={ROLE_FORM_ID}
            name="roleCode"
            label={t("adminDirectory.role.code")}
            error={fieldErrors["roleCode"]}
            description={!isEdit ? t("adminDirectory.role.codeHint") : undefined}
          >
            <Input
              aria-label={t("adminDirectory.role.code")}
              className={`inp mono${fieldErrors["roleCode"] ? " invalid" : ""}`}
              value={form.roleCode}
              disabled={isEdit}
              maxLength={64}
              onChange={(event) => {
                clearField("roleCode");
                setForm((previous) => ({ ...previous, roleCode: event.target.value }));
              }}
              placeholder={t("adminDirectory.role.codeExample")}
            />
          </FormField>
          <FormField className="fl" formId={ROLE_FORM_ID} name="name" label={t("adminDirectory.role.name")} error={fieldErrors["name"]}>
            <Input
              aria-label={t("adminDirectory.role.name")}
              className={`inp${fieldErrors["name"] ? " invalid" : ""}`}
              value={form.name}
              disabled={Boolean(initial?.builtin)}
              maxLength={128}
              onChange={(event) => {
                clearField("name");
                setForm((previous) => ({ ...previous, name: event.target.value }));
              }}
              placeholder={t("adminDirectory.role.nameExample")}
            />
          </FormField>
          <FormField className="fl" formId={ROLE_FORM_ID} name="enabled" label={t("adminDirectory.role.status")} error={fieldErrors["enabled"]}>
            <div role="group" aria-label={t("adminDirectory.role.status")}>
              <BinaryStatusToggle
                mode="status"
                value={form.enabled}
                disabled={Boolean(initial?.builtin)}
                className="system-status-seg"
                onChange={(value) => {
                  clearField("enabled");
                  setForm((previous) => ({ ...previous, enabled: normalizeStatus(value) }));
                }}
              />
            </div>
          </FormField>
          <FormField className="fl full" formId={ROLE_FORM_ID} name="description" label={t("adminDirectory.role.description")} error={fieldErrors["description"]}>
            <Textarea
              aria-label={t("adminDirectory.role.description")}
              className="ta"
              value={form.description}
              disabled={Boolean(initial?.builtin)}
              maxLength={2000}
              onChange={(event) => {
                clearField("description");
                setForm((previous) => ({ ...previous, description: event.target.value }));
              }}
              placeholder={t("adminDirectory.role.descHint")}
            />
          </FormField>
        </div>
      </FormSection>

      <FormSection title={t("adminDirectory.role.selected", { number: selected.size })}>
        <p className="form-hint">
          {t("adminDirectory.role.publicHint")}
        </p>
        <div className="admin-permission-filter">
          <AdminDirectoryFilter label={t("adminDirectory.role.permissionSearch")} value={permissionQuery} onChange={setPermissionQuery} />
          <Button variant="secondary" type="button" aria-pressed={selectedOnly} onClick={() => setSelectedOnly(value => !value)}>
            <Icon name={selectedOnly ? "check" : "filter"} size={14} />{t("adminDirectory.role.selectedOnly")}
          </Button>
        </div>
        <FormField className="fl full" formId={ROLE_FORM_ID} name="permissionCodes" label={t("adminDirectory.role.additional")} error={fieldErrors["permissionCodes"]}>
          <div className="role-permission-grid" role="group" aria-label={t("adminDirectory.role.additional")}>
            {!visiblePermissions.length && <span className="admin-filter-empty" role="status">{t("adminDirectory.role.noMatch")}</span>}
            {visiblePermissions.map((permission) => (
              <label className="role-permission-option" key={permission.code}>
                <input
                  type="checkbox"
                  checked={selected.has(permission.code)}
                  disabled={Boolean(initial?.builtin)}
                  onChange={() => togglePermission(permission.code)}
                />
                <span>
                  <b>{todoPermissions.get(permission.code) || permission.name || permission.code || t("adminDirectory.role.unknownPermission")}</b>
                  <small className="mono">{permission.code}</small>
                </span>
              </label>
            ))}
          </div>
        </FormField>
      </FormSection>

      {isEdit && initial && !initial.builtin ? (
        <DangerZone
          description={t("adminDirectory.role.deleteHint")}
          actions={[
            {
              key: "delete-role",
              label: t("adminDirectory.role.delete"),
              icon: "trash",
              danger: true,
              onClick: () =>
                requestRoleDeletion(initial, onDelete || (() => undefined)),
            },
          ]}
        />
      ) : null}
    </div>
  );
}

export interface RoleManagementPageProps {
  roles: readonly SystemRoleItem[];
  total: number;
  page: number;
  pageSize: number;
  onPageChange: (page: number) => void;
  onPageSizeChange: (pageSize: number) => void;
  permissions?: readonly SystemPermissionItem[] | undefined;
  query: string;
  canEdit: boolean;
  onNew: () => void;
  onEdit: (role: SystemRoleItem) => void;
  onDelete: (role?: SystemRoleItem | null) => void | Promise<unknown>;
  deletingRoleCode?: string | undefined;
}

export function RoleManagementPage({
  roles,
  permissions = [],
  total,
  page,
  pageSize,
  onPageChange,
  onPageSizeChange,
  query,
  canEdit,
  onNew,
  onEdit,
  onDelete,
  deletingRoleCode = "",
}: RoleManagementPageProps) {
  const { t } = useTranslation("common");
  const names = new Map(permissions.map(permission => [permission.code, permission.name]));
  const normalizedQuery = query.trim().toLowerCase();
  const filteredRoles = roles.filter((role) =>
    [role.roleCode, role.name, role.description].some((value) =>
      String(value || "")
        .toLowerCase()
        .includes(normalizedQuery),
    ),
  );

  return (
    <div className="system-page admin-directory-page">
      <div className="page-head">
        <div>
          <div className="page-title">
            <span className="pt-code">{t("adminDirectory.role.pageCode")}</span>{t("adminDirectory.role.title")}
          </div>
          <div className="page-sub">
            <Trans t={t} i18nKey="adminDirectory.role.total" count={total} components={{ b: <b /> }} />
            {query ? t("adminDirectory.matching", { query }) : null}
          </div>
        </div>
        {canEdit ? (
          <div className="head-actions">
            <Button className="btn primary" variant="primary" type="button" onClick={onNew}>
              <Icon name="plus" size={15} />
              {t("adminDirectory.role.new")}
            </Button>
          </div>
        ) : null}
      </div>

      {!filteredRoles.length ? (
        <EmptyState
          title={t("adminDirectory.role.empty")}
          desc={t("adminDirectory.role.emptyHint")}
          actionText={canEdit ? t("adminDirectory.role.new") : ""}
          onAction={canEdit ? onNew : undefined}
        />
      ) : (
        <div className="tbl-wrap">
          <WideTableScroll ariaLabel={t("adminDirectory.role.table")} className="system-roles-wide-scroll">
            <table className="dt mobile-card-table system-roles-table">
            <thead>
              <tr>
                <th>{t("adminDirectory.role.type")}</th>
                <th>{t("adminDirectory.type")}</th>
                <th>{t("adminDirectory.status")}</th>
                <th>{t("adminDirectory.role.permissions")}</th>
                <th>{t("adminDirectory.role.users")}</th>
                <th>{t("adminDirectory.description")}</th>
                {canEdit && <th style={{ width: 180, textAlign: "right" }}>{t("adminDirectory.actions")}</th>}
              </tr>
            </thead>
            <tbody>
              {filteredRoles.map((role) => (
                <tr key={role.roleCode}>
                  <td data-label={t("adminDirectory.role.type")}>
                    <div className="system-user-name">
                      <Highlight text={role.name || role.roleCode} q={query} />
                    </div>
                    <div className="system-user-sub mono">
                      <Highlight text={role.roleCode} q={query} />
                    </div>
                  </td>
                  <td data-label={t("adminDirectory.type")}>
                    <span className="admin-kind" data-builtin={role.builtin}>{role.builtin ? t("adminDirectory.role.builtin") : t("adminDirectory.role.custom")}</span>
                  </td>
                  <td data-label={t("adminDirectory.status")}>
                    <StatusBadge
                      status={role.enabled}
                    />
                  </td>
                  <td data-label={t("adminDirectory.role.permissions")}>
                    {role.permissionCodes?.length ? (
                      <details className="admin-grants">
                        <summary>{t("adminDirectory.role.permissionCount", { count: role.permissionCodes.length })}</summary>
                        <ul>{role.permissionCodes.map((code) => (
                          <li key={code}>
                            {names.get(code) && names.get(code) !== code ? <span>{names.get(code)}</span> : null}
                            <code>{code}</code>
                          </li>
                        ))}</ul>
                      </details>
                    ) : t("adminDirectory.role.permissionCount", { count: 0 })}
                  </td>
                  <td data-label={t("adminDirectory.role.users")}>{t("adminDirectory.role.userCount", { count: role.userCount || 0 })}</td>
                  <td data-label={t("adminDirectory.description")}>
                    <span className="system-line-clamp">
                      <Highlight text={role.description || "-"} q={query} />
                    </span>
                  </td>
                  {canEdit && <td
                    data-label=""
                    className="mobile-card-actions"
                    style={{ textAlign: "right" }}
                  >
                    <RowActions
                      disabled={deletingRoleCode === role.roleCode}
                      onEdit={
                        canEdit && !role.builtin
                          ? () => onEdit(role)
                          : undefined
                      }
                      extraActions={
                        canEdit && !role.builtin
                          ? [
                              {
                                key: "delete-role",
                                label: t("adminDirectory.delete"),
                                icon: "trash",
                                danger: true,
                                onClick: () =>
                                  requestRoleDeletion(role, onDelete),
                              },
                            ]
                          : []
                      }
                    />
                  </td>}
                </tr>
              ))}
            </tbody>
            </table>
          </WideTableScroll>
        </div>
      )}
      <TablePagination
        ariaLabel={t("adminDirectory.role.pagination")}
        page={page}
        pageSize={pageSize}
        total={total}
        onPageChange={onPageChange}
        onPageSizeChange={onPageSizeChange}
      />
    </div>
  );
}
