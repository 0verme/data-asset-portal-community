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

import React from 'react';
import { useTranslation } from 'react-i18next';
import {
  createRole,
  deleteRole,
  getRoleAssignablePermissions,
  getRoles,
  getRolesPage,
  updateRole,
  type SystemPermissionItem,
  type SystemRoleItem,
} from '../api/systemRoles.ts';
import { toast } from '../components/common/index.ts';
import { getErrorMessage } from '../utils/ui.ts';
import { systemEntryErrorMessage } from '../components/system/systemEntryError.ts';
import { clearSystemIssue, presentSystemIssues, systemApiIssues, systemClientIssue, type SystemFormIssue } from '../components/system/systemFormCopy.ts';
import { normalizeRolePermissionCodes } from '../auth/permissions.ts';

export interface RoleFormData {
  roleCode: string;
  name: string;
  description: string;
  enabled: string;
  permissionCodes: readonly string[];
}

const DEFAULT_FORM: RoleFormData = {
  roleCode: '',
  name: '',
  description: '',
  enabled: 'enabled',
  permissionCodes: [],
};

export interface RoleFormFieldError {
  field: string;
  message: string;
}

export interface RoleModalState {
  open: boolean;
  mode: 'new' | 'edit';
  initial: SystemRoleItem | null;
  busy: boolean;
}

export interface UseRoleModuleProps {
  active?: boolean | undefined;
  paged?: boolean | undefined;
  query?: string | undefined;
  requireLogin: (action: () => void, permission?: string) => boolean;
  actionIntent?: string | undefined;
  onActionHandled?: (() => void) | undefined;
}

export interface UseRoleModuleResult {
  loading: boolean;
  error: string;
  roles: SystemRoleItem[];
  pageRoles: SystemRoleItem[];
  total: number;
  page: number;
  pageSize: number;
  setPage: React.Dispatch<React.SetStateAction<number>>;
  setPageSize: React.Dispatch<React.SetStateAction<number>>;
  permissions: SystemPermissionItem[];
  modal: RoleModalState;
  setModal: React.Dispatch<React.SetStateAction<RoleModalState>>;
  form: RoleFormData;
  setForm: React.Dispatch<React.SetStateAction<RoleFormData>>;
  errors: RoleFormFieldError[];
  errorFocusRevision: number;
  clearFieldError: (field: string) => void;
  deletingRoleCode: string;
  load: () => Promise<void>;
  openNew: () => void;
  openEdit: (role: SystemRoleItem) => void;
  submit: () => Promise<void>;
  remove: (role?: SystemRoleItem | null) => Promise<void>;
}

export function useRoleModule({
  active,
  paged = false,
  query = '',
  requireLogin,
  actionIntent,
  onActionHandled,
}: UseRoleModuleProps): UseRoleModuleResult {
  const [loading, setLoading] = React.useState(false);
  const { t, i18n } = useTranslation('common');
  const [error, setError] = React.useState<{ cause: unknown } | null>(null);
  const [roles, setRoles] = React.useState<SystemRoleItem[]>([]);
  const [pageRoles, setPageRoles] = React.useState<SystemRoleItem[]>([]);
  const [total, setTotal] = React.useState(0);
  const [page, setPage] = React.useState(1);
  const [pageSize, setPageSize] = React.useState(20);
  const [permissions, setPermissions] = React.useState<SystemPermissionItem[]>([]);
  const [modal, setModal] = React.useState<RoleModalState>({
    open: false,
    mode: 'new',
    initial: null,
    busy: false,
  });
  const [form, setForm] = React.useState<RoleFormData>(DEFAULT_FORM);
  const [errors, setErrors] = React.useState<SystemFormIssue[]>([]);
  const [errorFocusRevision, setErrorFocusRevision] = React.useState(0);
  const submitInFlight = React.useRef(false);
  const clearFieldError = React.useCallback((field: string) => {
    setErrors((current) => clearSystemIssue(current, field));
  }, []);
  const [deletingRoleCode, setDeletingRoleCode] = React.useState('');
  const requestSeq = React.useRef(0);
  const deletingRoleCodes = React.useRef(new Set<string>());
  const previousQueryRef = React.useRef(query.trim());
  const queryRef = React.useRef(query);
  const pageRef = React.useRef(page);
  const pageSizeRef = React.useRef(pageSize);

  React.useEffect(() => {
    queryRef.current = query;
    pageRef.current = page;
    pageSizeRef.current = pageSize;
  }, [page, pageSize, query]);

  const load = React.useCallback(async (): Promise<void> => {
    const requestedQuery = queryRef.current;
    const requestedPage = pageRef.current;
    const requestedPageSize = pageSizeRef.current;
    const requestId = ++requestSeq.current;
    setLoading(true);
    setError(null);
    try {
      const [roleResult, nextPermissions] = await Promise.all([
        paged
          ? getRolesPage({ keyword: requestedQuery, page: requestedPage, pageSize: requestedPageSize })
          : getRoles(),
        getRoleAssignablePermissions(),
      ]);
      if (requestId !== requestSeq.current) return;
      if (paged) {
        setPageRoles('items' in roleResult ? roleResult.items : []);
        setTotal('items' in roleResult ? roleResult.total : 0);
        const resultPageSize = 'items' in roleResult ? roleResult.pageSize : requestedPageSize;
        const resultTotal = 'items' in roleResult ? roleResult.total : 0;
        const lastPage = Math.max(1, Math.ceil(resultTotal / resultPageSize));
        const resolvedPage = Math.min(requestedPage, lastPage);
        if (resolvedPage !== requestedPage) setPage(resolvedPage);
        if ('items' in roleResult && roleResult.pageSize !== requestedPageSize) setPageSize(roleResult.pageSize);
        setRoles([]);
      } else {
        setRoles(roleResult as SystemRoleItem[]);
        setPageRoles([]);
        setTotal(0);
      }
      setPermissions(nextPermissions);
    } catch (nextError: unknown) {
      if (requestId === requestSeq.current) setError({ cause: nextError });
    } finally {
      if (requestId === requestSeq.current) setLoading(false);
    }
  }, [paged]);

  React.useEffect(() => {
    if (!active) return undefined;
    const nextQuery = query.trim();
    const queryChanged = previousQueryRef.current !== nextQuery;
    previousQueryRef.current = nextQuery;
    if (paged && queryChanged && page !== 1) {
      setPage(1);
      return undefined;
    }
    load();
    return () => {
      requestSeq.current += 1;
    };
  }, [active, load, page, pageSize, paged, query]);

  const openNew = React.useCallback((): void => {
    requireLogin(() => {
      setErrors([]);
      setForm(DEFAULT_FORM);
      setModal({ open: true, mode: 'new', initial: null, busy: false });
    }, 'system:role:write');
  }, [requireLogin]);

  const openEdit = React.useCallback(
    (role: SystemRoleItem): void => {
      requireLogin(() => {
        setErrors([]);
        setForm({
          roleCode: role.roleCode || '',
          name: role.name || '',
          description: role.description || '',
          enabled: role.enabled || 'enabled',
          permissionCodes: normalizeRolePermissionCodes(role.permissionCodes),
        });
        setModal({ open: true, mode: 'edit', initial: role, busy: false });
      }, 'system:role:write');
    },
    [requireLogin],
  );

  React.useEffect(() => {
    if (actionIntent !== 'new-role') return undefined;
    openNew();
    onActionHandled?.();
    return undefined;
  }, [actionIntent, onActionHandled, openNew]);

  const validate = React.useCallback((): boolean => {
    const nextErrors: SystemFormIssue[] = [];
    if (!form.roleCode.trim()) nextErrors.push(systemClientIssue('roleCode', 'roleCodeRequired'));
    else if (!/^[a-z][a-z0-9_-]{0,63}$/.test(form.roleCode.trim())) {
      nextErrors.push(systemClientIssue('roleCode', 'roleCodeFormat'));
    }
    if (!form.name.trim()) nextErrors.push(systemClientIssue('name', 'roleNameRequired'));
    setErrors(nextErrors);
    if (nextErrors.length) setErrorFocusRevision((revision) => revision + 1);
    return !nextErrors.length;
  }, [form]);

  const submit = React.useCallback(async (): Promise<void> => {
    if (submitInFlight.current || modal.busy) return;
    if (!validate()) return;
    submitInFlight.current = true;
    setModal((previous) => ({ ...previous, busy: true }));
    try {
      const payload = {
        roleCode: form.roleCode.trim(),
        name: form.name.trim(),
        description: form.description.trim(),
        enabled: form.enabled,
        permissionCodes: normalizeRolePermissionCodes(form.permissionCodes),
      };
      if (modal.mode === 'edit' && modal.initial) {
        await updateRole(modal.initial.roleCode, payload);
      } else {
        await createRole(payload);
      }
      await load();
      setModal({ open: false, mode: 'new', initial: null, busy: false });
      setForm(DEFAULT_FORM);
    } catch (nextError: unknown) {
      setErrors(systemApiIssues(nextError, ['roleCode', 'name', 'description', 'enabled', 'permissionCodes']));
      setErrorFocusRevision((revision) => revision + 1);
      setModal((previous) => ({ ...previous, busy: false }));
    } finally {
      submitInFlight.current = false;
    }
  }, [form, load, modal, validate]);

  const remove = React.useCallback(
    async (role?: SystemRoleItem | null): Promise<void> => {
      const code = String(role?.roleCode || '').trim().toLowerCase();
      if (!code || deletingRoleCodes.current.has(code)) return;
      deletingRoleCodes.current.add(code);
      setDeletingRoleCode(code);
      setModal((previous) => ({ ...previous, busy: true }));
      try {
        await deleteRole(code);
        setRoles((current) => current.filter((item) => item.roleCode !== code));
        await load();
        setModal({ open: false, mode: 'new', initial: null, busy: false });
        setForm(DEFAULT_FORM);
        toast.success(i18n.t('adminDirectory.role.deleted', { name: role?.name || code }));
      } catch (nextError: unknown) {
        toast.error(getErrorMessage(nextError, i18n.t('adminDirectory.role.deleteFailed')));
        setModal((previous) => ({ ...previous, busy: false }));
        throw nextError;
      } finally {
        deletingRoleCodes.current.delete(code);
        setDeletingRoleCode((current) => (current === code ? '' : current));
      }
    },
    [i18n, load],
  );

  return {
    loading,
    error: error ? systemEntryErrorMessage(error.cause, 'systemManagement.loadRolePermissionsFailed', t) : '',
    roles,
    pageRoles,
    total,
    page,
    pageSize,
    setPage,
    setPageSize,
    permissions,
    modal,
    setModal,
    form,
    setForm,
    errors: presentSystemIssues(errors, t),
    errorFocusRevision,
    clearFieldError,
    deletingRoleCode,
    load,
    openNew,
    openEdit,
    submit,
    remove,
  };
}
