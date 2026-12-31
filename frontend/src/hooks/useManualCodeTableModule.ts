import { useCatalogDetail, useCatalogPage, useCatalogVisit } from './useCatalogPage.ts';
import { registration, type Registration } from '../api/manualGovernance.ts';
import { API_MODE } from '../config/apiMode.ts';
import { useCallback, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  createManualCodeTable,
  deleteManualCodeTable,
  createManualCodeValue,
  deleteManualCodeValue,
  exportManualCodeTablesCsv,
  getManualCodeValue,
  getManualCodeValuePage,
  getManualCodeTables,
  getManualCodeTablePage,
  updateManualCodeTable,
  updateManualCodeTableStatus,
  updateManualCodeValue,
  updateManualCodeValueStatus,
} from '../api/manualCodeTables.ts';
import type { ManualCodeTablePage, ManualCodeValue } from '../api/manualCodeTables.ts';
import type { MockManualCodeTable } from '../data/manualCodeTables.ts';
import { getBinaryStatusValue, toast } from '../components/common/index.ts';
import { downloadCsvRows, downloadCsvContent } from '../utils/csv.ts';
import { i18n } from '../i18n/index.ts';
import { manualCodeTableErrorMessage, manualApiFormIssues, type ManualCodeTableFormFieldError } from '../utils/manualCodeTableErrors.ts';
import { MANUAL_CODE_TABLE_STYLES } from '../utils/manualCodeTableOptions.ts';

const t = i18n.getFixedT(null, 'dictionary');

export interface StatusMetaItem {
  label: string;
  className: string;
  [key: string]: unknown;
}

export const MANUAL_CODE_TABLE_STATUS_META: Readonly<Record<string, StatusMetaItem>> = Object.freeze({
  enabled: { label: '启用', className: 'st-on' },
  disabled: { label: '禁用', className: 'st-off' },
});

export interface ManualCodeTableFormData {
  tableCode: string;
  tableName: string;
  style: string;
  owner: string;
  status: string;
  remark: string;
}

const EMPTY_FORM: ManualCodeTableFormData = {
  tableCode: '',
  tableName: '',
  style: '',
  owner: '',
  status: 'enabled',
  remark: '',
};

const EMPTY_CODE_VALUE_FORM: ManualCodeValueFormData = {
  code: '',
  label: '',
  description: '',
  status: 'enabled',
};

export interface ManualCodeTableModalState {
  open: boolean;
  mode: 'new' | 'edit';
  initial: MockManualCodeTable | null;
  busy: boolean;
}

export interface ManualCodeValueFormData {
  code: string;
  label: string;
  description: string;
  status: string;
}

export interface ManualCodeValueFormModalState {
  open: boolean;
  mode: 'new' | 'edit';
  initial: ManualCodeValue | null;
  busy: boolean;
}

export interface UseManualCodeTableModuleProps {
  owner: string;
  governance?: boolean;
  active?: boolean | undefined;
  query?: string | undefined;
  requireLogin: (action: () => void, permission?: string) => boolean;
}

export interface UseManualCodeTableModuleResult {
  readinessRevision: number;
  items: MockManualCodeTable[];
  filteredItems: MockManualCodeTable[];
  total: number;
  stats: ManualCodeTablePage['stats'];
  facets: ManualCodeTablePage['facets'];
  page: number;
  pageSize: number;
  setPage: React.Dispatch<React.SetStateAction<number>>;
  setPageSize: React.Dispatch<React.SetStateAction<number>>;
  loading: boolean;
  error: { cause: unknown } | null;
  load: () => Promise<void>;
  afterRegistrationWrite: () => Promise<void>;
  registrationRevision: number;
  registrationDetail: ReturnType<typeof useCatalogDetail<Registration>>;
  expandCodeItems: boolean;
  requestCodeItems: () => void;
  styleFilter: string;
  setStyleFilter: React.Dispatch<React.SetStateAction<string>>;
  statusFilter: string;
  setStatusFilter: React.Dispatch<React.SetStateAction<string>>;
  formModal: ManualCodeTableModalState;
  form: ManualCodeTableFormData;
  setForm: React.Dispatch<React.SetStateAction<ManualCodeTableFormData>>;
  formErrors: ManualCodeTableFormFieldError[];
  errorFocusRevision: number;
  clearFieldError: (field: string) => void;
  openNew: () => void;
  openEdit: (item: MockManualCodeTable) => void;
  closeForm: () => void;
  submit: () => Promise<void>;
  detailItem: MockManualCodeTable | null;
  setDetailItem: React.Dispatch<React.SetStateAction<MockManualCodeTable | null>>;
  openDetail: (item: MockManualCodeTable) => void;
  closeDetail: () => void;
  codeItems: ManualCodeValue[];
  codeItemTotal: number;
  codeItemGroupTotal: number;
  codeItemPage: number;
  codeItemPageSize: number;
  setCodeItemPage: React.Dispatch<React.SetStateAction<number>>;
  setCodeItemPageSize: React.Dispatch<React.SetStateAction<number>>;
  codeItemLoading: boolean;
  codeItemError: { cause: unknown } | null;
  codeItemQuery: string;
  setCodeItemQuery: React.Dispatch<React.SetStateAction<string>>;
  codeItemStatus: string;
  setCodeItemStatus: React.Dispatch<React.SetStateAction<string>>;
  loadCodeItems: () => Promise<void>;
  codeItemDetail: ManualCodeValue | null;
  setCodeItemDetail: React.Dispatch<React.SetStateAction<ManualCodeValue | null>>;
  openCodeItemDetail: (item: ManualCodeValue) => Promise<void>;
  codeItemFormModal: ManualCodeValueFormModalState;
  codeItemForm: ManualCodeValueFormData;
  setCodeItemForm: React.Dispatch<React.SetStateAction<ManualCodeValueFormData>>;
  codeItemFormErrors: ManualCodeTableFormFieldError[];
  codeItemErrorFocusRevision: number;
  clearCodeItemFormError: (field: string) => void;
  openNewCodeItem: () => void;
  openEditCodeItem: (item: ManualCodeValue) => void;
  closeCodeItemForm: () => void;
  submitCodeItem: () => Promise<void>;
  changeCodeItemStatus: (item: ManualCodeValue, status: string) => void;
  removeCodeItem: (item: ManualCodeValue) => void;
  changeStatus: (item: MockManualCodeTable, status: string) => void;
  remove: (item: MockManualCodeTable) => void;
  exportCsv: () => Promise<void>;
}

export function useManualCodeTableModule({
  owner,
  governance = false,
  active,
  query,
  requireLogin,
}: UseManualCodeTableModuleProps): UseManualCodeTableModuleResult {
  const pendingEntry = useRef<{ id: string; controller: AbortController } | null>(null);
  const cancelEntryRead = useCallback(() => {
    pendingEntry.current?.controller.abort();
    pendingEntry.current = null;
  }, []);
  const scope = active ? JSON.stringify([owner, governance]) : null;
  const [readinessRevision, refreshReadiness] = useState(0);
  const { isCurrent: isActive, isSelected } = useCatalogVisit(scope);
  const [styleFilter, setStyleFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [formModal, setFormModal] = useState<ManualCodeTableModalState>({
    open: false,
    mode: 'new',
    initial: null,
    busy: false,
  });
  const [detailItem, setDetailItem] = useState<MockManualCodeTable | null>(null);
  const [entriesRequested, setEntriesRequested] = useState(false);
  const [registrationRevision, refreshRegistration] = useState(0);
  const [codeItemQuery, setCodeItemQuery] = useState('');
  const [codeItemStatus, setCodeItemStatus] = useState('');
  const [codeItemDetail, setCodeItemDetail] = useState<ManualCodeValue | null>(null);
  const [codeItemFormModal, setCodeItemFormModal] = useState<ManualCodeValueFormModalState>({
    open: false,
    mode: 'new',
    initial: null,
    busy: false,
  });
  const [codeItemForm, setCodeItemForm] = useState<ManualCodeValueFormData>(EMPTY_CODE_VALUE_FORM);
  const [codeItemFormErrors, setCodeItemFormErrors] = useState<ManualCodeTableFormFieldError[]>([]);
  const [codeItemErrorFocusRevision, setCodeItemErrorFocusRevision] = useState(0);
  const [form, setForm] = useState<ManualCodeTableFormData>(EMPTY_FORM);
  const [formErrors, setFormErrors] = useState<ManualCodeTableFormFieldError[]>([]);
  const [errorFocusRevision, setErrorFocusRevision] = useState(0);
  const submitInFlight = useRef(false);
  const codeItemSubmitInFlight = useRef(false);
  const clearFieldError = useCallback((field: string) => {
    setFormErrors((current) => current.filter(issue => issue.field !== field));
  }, []);
  const clearCodeItemFormError = useCallback((field: string) => {
    setCodeItemFormErrors((current) => current.filter(issue => issue.field !== field));
  }, []);

  const {
    data, loading, failure: error, page, pageSize, setPage, setPageSize, reload: load, reloadFirst,
  } = useCatalogPage(scope, JSON.stringify([query, styleFilter, statusFilter]), (page, size, signal) =>
    getManualCodeTablePage({
      keyword: query || '',
      style: styleFilter || undefined,
      status: statusFilter || undefined,
    }, page, size, governance, signal));
  const items = useMemo(() => data?.items.map(item => ({ ...item, status: getBinaryStatusValue(item.status) })) ?? [], [data]);
  const filteredItems = items;
  const total = data?.total ?? 0;
  const stats = data?.stats ?? { total: 0, enabled: 0, disabled: 0, styleCount: 0 };
  const facets = data?.facets ?? {
    styleTotal: 0, styles: {}, statusTotal: 0, statuses: { enabled: 0, disabled: 0 },
  };
  const tableId = detailItem?.id;
  const childScope = scope && tableId ? JSON.stringify([scope, tableId]) : null;
  // A write receipt can be an old replay, and the updated row can leave the
  // current filter. Resolve the binding once for the header, fields and history.
  const governed = governance && API_MODE === 'remote';
  const registrationDetail = useCatalogDetail(
    governed && childScope ? JSON.stringify([childScope, registrationRevision]) : null,
    async signal => {
      const { data } = await registration(tableId!, signal);
      if (String(data.tableId) !== tableId) throw new Error();
      return data;
    },
  );
  // An unavailable physical asset is still bound. Only open history by
  // default for unbound rows. Keep a visited page across collapse and retry.
  const expandCodeItems = governed
    ? registrationDetail.data?.bindingState === 'UNBOUND'
    : detailItem?.bindingState !== 'BOUND';
  const readEntries = entriesRequested || expandCodeItems;
  const { isCurrent: isTable, isSelected: hasTable } = useCatalogVisit(childScope);
  const { isCurrent: isForm } = useCatalogVisit(formModal.open ? JSON.stringify([scope, formModal.initial?.id]) : null);
  const { isCurrent: isEntry } = useCatalogVisit(codeItemDetail ? JSON.stringify([childScope, codeItemDetail.id]) : null);
  const { isCurrent: isEntryForm } = useCatalogVisit(codeItemFormModal.open ? JSON.stringify([childScope, codeItemFormModal.initial?.id]) : null);
  const {
    data: entries, loading: codeItemLoading, failure: codeItemError,
    page: codeItemPage, pageSize: codeItemPageSize, setPage: setCodeItemPage, setPageSize: setCodeItemPageSize,
    reload: loadCodeItems, reloadFirst: reloadFirstEntryPage,
  } = useCatalogPage(readEntries ? childScope : null, JSON.stringify([codeItemQuery, codeItemStatus]), (page, size, signal) =>
    getManualCodeValuePage(tableId || '', { keyword: codeItemQuery, status: codeItemStatus || undefined }, page, size, signal));
  const afterRegistrationWrite = async (): Promise<void> => {
    if (!isSelected()) return;
    if (governance && hasTable()) refreshRegistration(value => value + 1);
    refreshReadiness(value => value + 1);
    await load();
  };
  const codeItems = entries?.items ?? [];
  const codeItemTotal = entries?.total ?? 0;
  const codeItemGroupTotal = entries?.stats.total ?? 0;

  useLayoutEffect(() => {
    setDetailItem(null);
    setFormModal({ open: false, mode: 'new', initial: null, busy: false });
    setForm(EMPTY_FORM);
    setFormErrors([]);
    submitInFlight.current = false;
  }, [scope]);
  useLayoutEffect(() => {
    setCodeItemDetail(null);
    setCodeItemFormModal({ open: false, mode: 'new', initial: null, busy: false });
    setCodeItemForm(EMPTY_CODE_VALUE_FORM);
    setCodeItemFormErrors([]);
    codeItemSubmitInFlight.current = false;
    return cancelEntryRead;
  }, [childScope, cancelEntryRead]);
  useLayoutEffect(() => {
    setDetailItem(current => current ? items.find(item => item.id === current.id) ?? current : null);
  }, [items]);

  const openDetail = (item: MockManualCodeTable): void => {
    setEntriesRequested(false);
    setCodeItemQuery('');
    setCodeItemStatus('');
    setCodeItemDetail(null);
    setDetailItem(item);
  };

  const closeDetail = (): void => {
    cancelEntryRead();
    setDetailItem(null);
    setCodeItemDetail(null);
  };

  const openCodeItemDetail = async (item: ManualCodeValue): Promise<void> => {
    if (!detailItem) return;
    // An old GET started during a mutation must never be reused on reopen.
    cancelEntryRead();
    const request = { id: item.id, controller: new AbortController() };
    pendingEntry.current = request;
    try {
      const result = await getManualCodeValue(detailItem.id, item.id, request.controller.signal);
      if (isTable() && pendingEntry.current === request) setCodeItemDetail(result);
    } catch (nextError: unknown) {
      if (isTable() && pendingEntry.current === request) {
        toast.localized("error", () => manualCodeTableErrorMessage(nextError, 'entryDetail', t));
      }
    } finally {
      if (pendingEntry.current === request) pendingEntry.current = null;
    }
  };

  // A detail read may have started before a PATCH and still be in flight.
  // Apply the committed value only to that row, even if it left the filter.
  const applyEntryWrite = (id: string, saved: ManualCodeValue | null) => {
    if (!hasTable()) return;
    if (pendingEntry.current?.id === id) {
      cancelEntryRead();
      setCodeItemDetail(saved);
    } else {
      setCodeItemDetail(current => current?.id === id ? saved : current);
    }
  };

  const applyTableWrite = (id: string, saved: MockManualCodeTable | null) => {
    if (!isSelected()) return;
    setDetailItem(current => current?.id === id
      ? saved && { ...current, ...saved, status: getBinaryStatusValue(saved.status) }
      : current);
  };

  const openNew = (): void => {
    requireLogin(() => {
      setFormErrors([]);
      closeDetail();
      setForm(EMPTY_FORM);
      setFormModal({ open: true, mode: 'new', initial: null, busy: false });
    }, 'code_table:write');
  };

  const openEdit = (item: MockManualCodeTable): void => {
    requireLogin(() => {
      closeDetail();
      setFormErrors([]);
      setForm({
        tableCode: item.tableCode,
        tableName: item.tableName,
        style: item.style,
        owner: item.owner || '',
        status: item.status,
        remark: item.remark || '',
      });
      setFormModal({ open: true, mode: 'edit', initial: item, busy: false });
    }, 'code_table:write');
  };

  const closeForm = (): void => {
    if (isForm() && !formModal.busy) setFormModal({ open: false, mode: 'new', initial: null, busy: false });
  };

  const openNewCodeItem = (): void => {
    requireLogin(() => {
      cancelEntryRead();
      setCodeItemFormErrors([]);
      setCodeItemForm(EMPTY_CODE_VALUE_FORM);
      setCodeItemDetail(null);
      setCodeItemFormModal({ open: true, mode: 'new', initial: null, busy: false });
    }, 'code_table:write');
  };

  const openEditCodeItem = (item: ManualCodeValue): void => {
    requireLogin(() => {
      cancelEntryRead();
      setCodeItemFormErrors([]);
      setCodeItemDetail(null);
      setCodeItemForm({
        code: item.code,
        label: item.label,
        description: item.description || '',
        status: item.status,
      });
      setCodeItemFormModal({ open: true, mode: 'edit', initial: item, busy: false });
    }, 'code_table:write');
  };

  const closeCodeItemForm = (): void => {
    if (!codeItemFormModal.busy) {
      setCodeItemFormModal({ open: false, mode: 'new', initial: null, busy: false });
    }
  };

  const submitCodeItem = async (): Promise<void> => {
    if (!isEntryForm() || !detailItem || codeItemSubmitInFlight.current || codeItemFormModal.busy) return;
    const payload = {
      code: codeItemForm.code.trim().toUpperCase(),
      label: codeItemForm.label.trim(),
      description: codeItemForm.description.trim(),
      status: codeItemForm.status,
    };
    const errors: ManualCodeTableFormFieldError[] = [];
    if (!/^[A-Z][A-Z0-9_]{0,63}$/.test(payload.code)) {
      errors.push({ field: 'code', key: 'validation.entryCode' });
    }
    if (!payload.label) errors.push({ field: 'label', key: 'validation.entryName' });
    if (payload.label.length > 128) errors.push({ field: 'label', key: 'validation.entryNameLength' });
    if (payload.description.length > 512) errors.push({ field: 'description', key: 'validation.entryDescriptionLength' });
    if (!['enabled', 'disabled'].includes(payload.status)) errors.push({ field: 'status', key: 'validation.entryStatus' });
    if (errors.length) {
      setCodeItemFormErrors(errors);
      setCodeItemErrorFocusRevision((revision) => revision + 1);
      return;
    }
    codeItemSubmitInFlight.current = true;
    setCodeItemFormModal((current) => ({ ...current, busy: true }));
    try {
      if (codeItemFormModal.mode === 'edit' && codeItemFormModal.initial) {
        const updated = await updateManualCodeValue(detailItem.id, codeItemFormModal.initial.id, payload);
        applyEntryWrite(codeItemFormModal.initial.id, updated);
        if (hasTable()) await loadCodeItems();
      } else {
        await createManualCodeValue(detailItem.id, payload);
        if (hasTable()) await (isEntryForm() ? reloadFirstEntryPage() : loadCodeItems());
      }
      if (!isEntryForm()) return;
      setCodeItemFormModal({ open: false, mode: 'new', initial: null, busy: false });
      toast.localized("success", () => codeItemFormModal.mode === 'edit' ? t("manualCodeTable.feedback.entryUpdated") : t("manualCodeTable.feedback.entryCreated"));
    } catch (nextError: unknown) {
      if (!isEntryForm()) return;
      setCodeItemFormErrors(manualApiFormIssues(nextError, ['code', 'label', 'description', 'status']));
      setCodeItemErrorFocusRevision((revision) => revision + 1);
      setCodeItemFormModal((current) => ({ ...current, busy: false }));
    } finally {
      if (isEntryForm()) codeItemSubmitInFlight.current = false;
    }
  };

  const changeCodeItemStatus = (item: ManualCodeValue, status: string): void => {
    if (!detailItem) return;
    requireLogin(async () => {
      if (!isTable()) return;
      try {
        const updated = await updateManualCodeValueStatus(detailItem.id, item.id, status);
        applyEntryWrite(item.id, updated);
        if (!hasTable()) return;
        await loadCodeItems();
        if (!isTable()) return;
        toast.localized("success", () => t(status === "enabled" ? "manualCodeTable.feedback.enabled" : "manualCodeTable.feedback.disabled", { name: item.code }));
      } catch (nextError: unknown) {
        if (isTable()) toast.localized("error", () => manualCodeTableErrorMessage(nextError, 'entryStatus', t));
      }
    }, 'code_table:write');
  };

  const removeCodeItem = (item: ManualCodeValue): void => {
    if (!detailItem) return;
    requireLogin(async () => {
      if (!isEntry()) return;
      try {
        await deleteManualCodeValue(detailItem.id, item.id);
        if (!hasTable()) return;
        applyEntryWrite(item.id, null);
        await loadCodeItems();
        if (!isTable()) return;
        toast.localized("success", () => t("manualCodeTable.feedback.deleted", { name: item.code }));
      } catch (nextError: unknown) {
        if (isTable()) toast.localized("error", () => manualCodeTableErrorMessage(nextError, 'deleteEntry', t));
      }
    }, 'code_table:write');
  };

  const submit = async (): Promise<void> => {
    if (!isForm() || submitInFlight.current || formModal.busy) return;
    const payload = {
      tableCode: form.tableCode.trim().toUpperCase(),
      tableName: form.tableName.trim(),
      style: form.style,
      owner: form.owner.trim(),
      status: form.status,
      remark: form.remark.trim(),
    };
    const errors: ManualCodeTableFormFieldError[] = [];
    if (!/^[A-Z][A-Z0-9_]{1,63}$/.test(payload.tableCode)) {
      errors.push({
        field: 'tableCode',
        key: 'validation.code',
      });
    }
    if (!payload.tableName) errors.push({ field: 'tableName', key: 'validation.name' });
    if (!payload.style) errors.push({ field: 'style', key: 'form.chooseStyle' });
    if (errors.length) {
      setFormErrors(errors);
      setErrorFocusRevision((revision) => revision + 1);
      return;
    }
    submitInFlight.current = true;
    setFormModal((current) => ({ ...current, busy: true }));
    try {
      if (formModal.mode === 'edit' && formModal.initial) {
        const updated = await updateManualCodeTable(formModal.initial.id, payload);
        applyTableWrite(formModal.initial.id, updated);
        await afterRegistrationWrite();
      } else {
        await createManualCodeTable(payload);
        if (isSelected()) {
          refreshReadiness(value => value + 1);
          await (isForm() ? reloadFirst() : load());
        }
      }
      if (!isForm()) return;
      setFormModal({ open: false, mode: 'new', initial: null, busy: false });
      toast.localized("success", () => formModal.mode === 'edit' ? t("manualCodeTable.feedback.tableUpdated") : t("manualCodeTable.feedback.tableCreated"));
    } catch (nextError: unknown) {
      if (!isForm()) return;
      setFormErrors(manualApiFormIssues(nextError, ['tableCode', 'tableName', 'style', 'owner', 'status', 'remark']));
      setErrorFocusRevision((revision) => revision + 1);
      setFormModal((current) => ({ ...current, busy: false }));
    } finally {
      if (isForm()) submitInFlight.current = false;
    }
  };

  const changeStatus = (item: MockManualCodeTable, status: string): void => {
    requireLogin(async () => {
      if (!isActive()) return;
      try {
        const updated = await updateManualCodeTableStatus(item.id, status);
        applyTableWrite(item.id, updated);
        await afterRegistrationWrite();
        if (!isActive()) return;
        toast.localized("success", () => t(status === "enabled" ? "manualCodeTable.feedback.enabled" : "manualCodeTable.feedback.disabled", { name: item.tableName }));
      } catch (nextError: unknown) {
        if (isActive()) toast.localized("error", () => manualCodeTableErrorMessage(nextError, 'tableStatus', t));
      }
    }, 'code_table:write');
  };

  const remove = (item: MockManualCodeTable): void => {
    requireLogin(async () => {
      if (!isForm()) return;
      try {
        await deleteManualCodeTable(item.id);
        applyTableWrite(item.id, null);
        await afterRegistrationWrite();
        if (!isActive()) return;
        if (isForm()) setFormModal({ open: false, mode: 'new', initial: null, busy: false });
        toast.localized("success", () => t("manualCodeTable.feedback.deleted", { name: item.tableName }));
      } catch (nextError: unknown) {
        if (isForm()) toast.localized("error", () => manualCodeTableErrorMessage(nextError, 'deleteTable', t));
      }
    }, 'code_table:write');
  };

  const exportCsv = async (): Promise<void> => {
    try {
      const csv = await exportManualCodeTablesCsv({
        keyword: query || '',
        style: styleFilter,
        status: statusFilter,
      }, governance);
      if (!isActive()) return;
      if (csv !== null) {
        downloadCsvContent('手工码表清单.csv', csv);
        return;
      }

      const styleMap = Object.fromEntries(MANUAL_CODE_TABLE_STYLES.map((item) => [item.value, item.label]));
      const statusMap = Object.fromEntries(
        Object.entries(MANUAL_CODE_TABLE_STATUS_META).map(([key, value]) => [key, value.label]),
      );
      const exportItems = await getManualCodeTables({
        keyword: query || '',
        style: styleFilter,
        status: statusFilter,
      });
      if (!isActive()) return;
      const rows = [
        ['表编码', '表名称', '表样式', '负责人', '状态', '说明', '更新时间'],
        ...exportItems.map((item) => [
          item.tableCode,
          item.tableName,
          styleMap[item.style] || item.style,
          item.owner,
          statusMap[item.status] || item.status,
          item.remark,
          item.updatedAt,
        ]),
      ];
      downloadCsvRows('手工码值表清单.csv', rows);
    } catch (exportError: unknown) {
      if (isActive()) toast.localized("error", () => manualCodeTableErrorMessage(exportError, 'export', t));
    }
  };

  return {
    readinessRevision,
    items,
    filteredItems,
    total,
    stats,
    facets,
    page,
    pageSize,
    setPage,
    setPageSize,
    loading,
    error,
    load,
    afterRegistrationWrite,
    registrationRevision,
    registrationDetail,
    expandCodeItems,
    requestCodeItems: () => setEntriesRequested(true),
    styleFilter,
    setStyleFilter,
    statusFilter,
    setStatusFilter,
    formModal,
    form,
    setForm,
    formErrors,
    errorFocusRevision,
    clearFieldError,
    openNew,
    openEdit,
    closeForm,
    submit,
    detailItem,
    setDetailItem,
    openDetail,
    closeDetail,
    codeItems,
    codeItemTotal,
    codeItemGroupTotal,
    codeItemPage,
    codeItemPageSize,
    setCodeItemPage,
    setCodeItemPageSize,
    codeItemLoading,
    codeItemError,
    codeItemQuery,
    setCodeItemQuery,
    codeItemStatus,
    setCodeItemStatus,
    loadCodeItems,
    codeItemDetail,
    setCodeItemDetail,
    openCodeItemDetail,
    codeItemFormModal,
    codeItemForm,
    setCodeItemForm,
    codeItemFormErrors,
    codeItemErrorFocusRevision,
    clearCodeItemFormError,
    openNewCodeItem,
    openEditCodeItem,
    closeCodeItemForm,
    submitCodeItem,
    changeCodeItemStatus,
    removeCodeItem,
    changeStatus,
    remove,
    exportCsv,
  };
}
