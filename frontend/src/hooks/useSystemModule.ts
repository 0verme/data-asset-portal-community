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
  createParamDict,
  deleteParamDict,
  getParamDictCategories,
  getParamDictPage,
  updateParamDict,
  updateParamDictStatus,
  type ParamDictCategoryWithCount,
  type ParamDictItemWithCategoryName,
} from '../api/paramDicts.ts';
import {
  createUser,
  deleteUser,
  getUserPage,
  resetUserPassword,
  updateUser,
  updateUserStatus,
} from '../api/systemUsers.ts';
import type { MockSystemUser } from '../data/systemUsers.ts';
import {
  createMenu,
  deleteMenu,
  getMenuPage,
  moveMenu,
  updateMenu,
  updateMenuStatus,
  type MenuPayload,
} from '../api/menus.ts';
import type { MenuItem } from '../data/menus.ts';
import { getErrorMessage } from '../utils/ui.ts';
import { systemEntryErrorMessage } from '../components/system/systemEntryError.ts';
import { clearSystemIssue, presentSystemIssues, systemApiIssues, systemClientIssue, type SystemFormIssue } from '../components/system/systemFormCopy.ts';
import { toast } from '../components/common/index.ts';
import { DEFAULT_MENU_FORM, DEFAULT_PARAM_FORM, DEFAULT_USER_FORM } from '../components/system/constants.ts';

export interface UserFormData {
  username: string;
  displayName: string;
  status: string;
  role: string;
  email: string;
  remark: string;
}

export interface ParamFormData {
  categoryCode: string;
  code: string;
  name: string;
  value: string;
  status: string;
  desc: string;
}

export interface MenuFormData {
  code: string;
  name: string;
  icon: string;
  path: string;
  order: string | number;
  navPlacement: string;
  adminOnly: boolean;
  status: string;
  desc: string;
}

export interface SystemFormFieldError {
  field: string;
  message: string;
}

export interface SystemModalState<T> {
  open: boolean;
  mode: 'new' | 'edit';
  initial: T | null;
  busy: boolean;
}

export interface UseSystemModuleProps {
  page?: string | undefined;
  query?: string | undefined;
  requireLogin: (action: () => void, permission?: string) => boolean;
  actionIntent?: string | undefined;
  onActionHandled?: (() => void) | undefined;
}

export interface UseSystemModuleResult {
  loading: boolean;
  error: string;
  users: MockSystemUser[];
  usersTotal: number;
  userPage: number;
  userPageSize: number;
  setUserPage: React.Dispatch<React.SetStateAction<number>>;
  setUserPageSize: React.Dispatch<React.SetStateAction<number>>;
  categories: ParamDictCategoryWithCount[];
  items: ParamDictItemWithCategoryName[];
  itemsTotal: number;
  itemPage: number;
  itemPageSize: number;
  setItemPage: React.Dispatch<React.SetStateAction<number>>;
  setItemPageSize: React.Dispatch<React.SetStateAction<number>>;
  menus: MenuItem[];
  menusTotal: number;
  menuPage: number;
  menuPageSize: number;
  setMenuPage: React.Dispatch<React.SetStateAction<number>>;
  setMenuPageSize: React.Dispatch<React.SetStateAction<number>>;
  selectedCategoryCode: string;
  pickCategory: (categoryCode: string) => void;
  userModal: SystemModalState<MockSystemUser>;
  setUserModal: React.Dispatch<React.SetStateAction<SystemModalState<MockSystemUser>>>;
  paramModal: SystemModalState<ParamDictItemWithCategoryName>;
  setParamModal: React.Dispatch<React.SetStateAction<SystemModalState<ParamDictItemWithCategoryName>>>;
  menuModal: SystemModalState<MenuItem>;
  setMenuModal: React.Dispatch<React.SetStateAction<SystemModalState<MenuItem>>>;
  userForm: UserFormData;
  setUserForm: React.Dispatch<React.SetStateAction<UserFormData>>;
  paramForm: ParamFormData;
  setParamForm: React.Dispatch<React.SetStateAction<ParamFormData>>;
  menuForm: MenuFormData;
  setMenuForm: React.Dispatch<React.SetStateAction<MenuFormData>>;
  userErrors: SystemFormFieldError[];
  paramErrors: SystemFormFieldError[];
  menuErrors: SystemFormFieldError[];
  userErrorFocusRevision: number;
  paramErrorFocusRevision: number;
  menuErrorFocusRevision: number;
  clearUserFieldError: (field: string) => void;
  clearParamFieldError: (field: string) => void;
  clearMenuFieldError: (field: string) => void;
  loadAll: () => Promise<void>;
  openNewUser: () => void;
  openEditUser: (user: MockSystemUser) => void;
  openNewParam: () => void;
  openEditParam: (item: ParamDictItemWithCategoryName) => void;
  openNewMenu: () => void;
  openEditMenu: (menu: MenuItem) => void;
  handleSubmitUser: () => Promise<void>;
  handleSubmitParam: () => Promise<void>;
  handleSubmitMenu: () => Promise<void>;
  handleResetPassword: (user: MockSystemUser) => void;
  handleChangeUserStatus: (user: MockSystemUser, status: string) => void;
  handleChangeParamStatus: (item: ParamDictItemWithCategoryName, status: string) => void;
  handleChangeMenuStatus: (menu: MenuItem, status: string) => void;
  handleMoveMenu: (menu: MenuItem, direction: 'up' | 'down') => void;
  handleDeleteUser: (user: MockSystemUser) => void;
  handleDeleteParam: (item: ParamDictItemWithCategoryName) => void;
  handleDeleteMenu: (menu: MenuItem) => void;
}

export function useSystemModule({
  page,
  query = '',
  requireLogin,
  actionIntent,
  onActionHandled,
}: UseSystemModuleProps): UseSystemModuleResult {
  const currentPage = ['menus', 'param-dicts', 'roles'].includes(page || '') ? page : 'users';
  const [loading, setLoading] = React.useState(true);
  const { t, i18n } = useTranslation('common');
  const [error, setError] = React.useState<{ cause: unknown; fallback: 'systemManagement.loadDataFailed' | 'systemManagement.loadParametersFailed' } | null>(null);
  const [users, setUsers] = React.useState<MockSystemUser[]>([]);
  const [usersTotal, setUsersTotal] = React.useState(0);
  const [userPage, setUserPage] = React.useState(1);
  const [userPageSize, setUserPageSize] = React.useState(20);
  const [categories, setCategories] = React.useState<ParamDictCategoryWithCount[]>([]);
  const [items, setItems] = React.useState<ParamDictItemWithCategoryName[]>([]);
  const [itemsTotal, setItemsTotal] = React.useState(0);
  const [itemPage, setItemPage] = React.useState(1);
  const [itemPageSize, setItemPageSize] = React.useState(20);
  const [menus, setMenus] = React.useState<MenuItem[]>([]);
  const [menusTotal, setMenusTotal] = React.useState(0);
  const [menuPage, setMenuPage] = React.useState(1);
  const [menuPageSize, setMenuPageSize] = React.useState(20);
  const [selectedCategoryCode, setSelectedCategoryCode] = React.useState('');
  const selectedCategoryCodeRef = React.useRef('');

  const [userModal, setUserModal] = React.useState<SystemModalState<MockSystemUser>>({
    open: false,
    mode: 'new',
    initial: null,
    busy: false,
  });
  const [paramModal, setParamModal] = React.useState<SystemModalState<ParamDictItemWithCategoryName>>({
    open: false,
    mode: 'new',
    initial: null,
    busy: false,
  });
  const [menuModal, setMenuModal] = React.useState<SystemModalState<MenuItem>>({
    open: false,
    mode: 'new',
    initial: null,
    busy: false,
  });
  const [userForm, setUserForm] = React.useState<UserFormData>(DEFAULT_USER_FORM);
  const [paramForm, setParamForm] = React.useState<ParamFormData>(DEFAULT_PARAM_FORM);
  const [menuForm, setMenuForm] = React.useState<MenuFormData>(DEFAULT_MENU_FORM);
  const [userErrors, setUserErrors] = React.useState<SystemFormIssue[]>([]);
  const [paramErrors, setParamErrors] = React.useState<SystemFormIssue[]>([]);
  const [menuErrors, setMenuErrors] = React.useState<SystemFormIssue[]>([]);
  const [userErrorFocusRevision, setUserErrorFocusRevision] = React.useState(0);
  const [paramErrorFocusRevision, setParamErrorFocusRevision] = React.useState(0);
  const [menuErrorFocusRevision, setMenuErrorFocusRevision] = React.useState(0);
  const userSubmitInFlight = React.useRef(false);
  const paramSubmitInFlight = React.useRef(false);
  const menuSubmitInFlight = React.useRef(false);
  const clearUserFieldError = React.useCallback((field: string) => {
    setUserErrors((current) => clearSystemIssue(current, field));
  }, []);
  const clearParamFieldError = React.useCallback((field: string) => {
    setParamErrors((current) => clearSystemIssue(current, field));
  }, []);
  const clearMenuFieldError = React.useCallback((field: string) => {
    setMenuErrors((current) => clearSystemIssue(current, field));
  }, []);
  const usersRequestSeq = React.useRef(0);
  const menusRequestSeq = React.useRef(0);
  const itemsRequestSeq = React.useRef(0);
  const itemsLoadingKeyRef = React.useRef('');
  const loadedItemsKeyRef = React.useRef('');
  const pageRequestSeq = React.useRef(0);
  const categoriesReadySeq = React.useRef(-1);
  const previousQueryRef = React.useRef(query.trim());
  const queryRef = React.useRef(query);
  const itemPageRef = React.useRef(itemPage);
  const itemPageSizeRef = React.useRef(itemPageSize);
  const userPageRef = React.useRef(userPage);
  const userPageSizeRef = React.useRef(userPageSize);
  const menuPageRef = React.useRef(menuPage);
  const menuPageSizeRef = React.useRef(menuPageSize);

  const pickCategory = React.useCallback((categoryCode: string): void => {
    selectedCategoryCodeRef.current = categoryCode;
    loadedItemsKeyRef.current = '';
    setError(null);
    setItemPage(1);
    setSelectedCategoryCode(categoryCode);
  }, []);

  const guarded = React.useCallback(
    (action: () => void | Promise<void>, permission?: string) => {
      requireLogin(() => {
        void action();
      }, permission);
    },
    [requireLogin],
  );

  const loadUsers = React.useCallback(async (params: {
    keyword?: string;
    page?: number;
    pageSize?: number;
  } = {}): Promise<void> => {
    const keyword = params.keyword ?? query;
    const requestedPage = params.page ?? userPage;
    const requestedPageSize = params.pageSize ?? userPageSize;
    const requestSeq = ++usersRequestSeq.current;
    const result = await getUserPage({ keyword, page: requestedPage, pageSize: requestedPageSize });
    if (requestSeq !== usersRequestSeq.current) return;
    setUsers(result.items);
    setUsersTotal(result.total);
    const lastPage = Math.max(1, Math.ceil(result.total / result.pageSize));
    const resolvedPage = Math.min(requestedPage, lastPage);
    if (resolvedPage !== requestedPage) setUserPage(resolvedPage);
    if (result.pageSize !== requestedPageSize) setUserPageSize(result.pageSize);
  }, [query, userPage, userPageSize]);

  const loadMenus = React.useCallback(async (params: {
    keyword?: string;
    page?: number;
    pageSize?: number;
  } = {}): Promise<void> => {
    const keyword = params.keyword ?? query;
    const requestedPage = params.page ?? menuPage;
    const requestedPageSize = params.pageSize ?? menuPageSize;
    const requestSeq = ++menusRequestSeq.current;
    const result = await getMenuPage({ keyword, page: requestedPage, pageSize: requestedPageSize });
    if (requestSeq !== menusRequestSeq.current) return;
    setMenus(result.items);
    setMenusTotal(result.total);
    const lastPage = Math.max(1, Math.ceil(result.total / result.pageSize));
    const resolvedPage = Math.min(requestedPage, lastPage);
    if (resolvedPage !== requestedPage) setMenuPage(resolvedPage);
    if (result.pageSize !== requestedPageSize) setMenuPageSize(result.pageSize);
  }, [query, menuPage, menuPageSize]);

  const reloadUsersForCurrentView = React.useCallback(() => loadUsers({
    keyword: queryRef.current,
    page: userPageRef.current,
    pageSize: userPageSizeRef.current,
  }), [loadUsers]);

  const reloadMenusForCurrentView = React.useCallback(() => loadMenus({
    keyword: queryRef.current,
    page: menuPageRef.current,
    pageSize: menuPageSizeRef.current,
  }), [loadMenus]);

  const loadCategories = React.useCallback(async (parentRequestSeq = pageRequestSeq.current): Promise<string> => {
    const nextCategories = await getParamDictCategories();
    if (parentRequestSeq !== pageRequestSeq.current) return selectedCategoryCodeRef.current;
    setCategories(nextCategories);
    const currentCategoryCode = selectedCategoryCodeRef.current;
    const nextSelectedCategoryCode = currentCategoryCode && nextCategories.some((item) => item.code === currentCategoryCode)
      ? currentCategoryCode
      : nextCategories[0]?.code || '';
    selectedCategoryCodeRef.current = nextSelectedCategoryCode;
    setSelectedCategoryCode(nextSelectedCategoryCode);
    return nextSelectedCategoryCode;
  }, []);

  const loadItems = React.useCallback(async (
    categoryCode: string,
    parentRequestSeq = pageRequestSeq.current,
    params: { keyword?: string; page?: number; pageSize?: number } = {},
  ): Promise<void> => {
    const keyword = params.keyword ?? query;
    const requestedPage = params.page ?? itemPage;
    const requestedPageSize = params.pageSize ?? itemPageSize;
    const requestSeq = ++itemsRequestSeq.current;
    const requestKey = `${categoryCode}|${keyword.trim()}|${requestedPage}|${requestedPageSize}`;
    if (parentRequestSeq !== pageRequestSeq.current || requestSeq !== itemsRequestSeq.current) return;
    if (!categoryCode) {
      setItems([]);
      setItemsTotal(0);
      itemsLoadingKeyRef.current = '';
      loadedItemsKeyRef.current = '';
      return;
    }
    itemsLoadingKeyRef.current = requestKey;
    try {
      const result = await getParamDictPage(categoryCode, {
        keyword,
        page: requestedPage,
        pageSize: requestedPageSize,
      });
      if (requestSeq !== itemsRequestSeq.current || parentRequestSeq !== pageRequestSeq.current) return;
      setItems(result.items);
      setItemsTotal(result.total);
      const lastPage = Math.max(1, Math.ceil(result.total / result.pageSize));
      const resolvedPage = Math.min(requestedPage, lastPage);
      if (resolvedPage !== requestedPage) setItemPage(resolvedPage);
      if (result.pageSize !== requestedPageSize) setItemPageSize(result.pageSize);
      loadedItemsKeyRef.current = requestKey;
    } finally {
      if (requestSeq === itemsRequestSeq.current) itemsLoadingKeyRef.current = '';
    }
  }, [itemPage, itemPageSize, query]);

  const reloadCurrentItems = React.useCallback(async (): Promise<void> => {
    const categoryCode = selectedCategoryCodeRef.current;
    if (!categoryCode) {
      setItems([]);
      return;
    }
    await loadItems(categoryCode, pageRequestSeq.current, {
      keyword: queryRef.current,
      page: itemPageRef.current,
      pageSize: itemPageSizeRef.current,
    });
  }, [loadItems]);

  const loadAll = React.useCallback(async (): Promise<void> => {
    const requestSeq = ++pageRequestSeq.current;
    setLoading(true);
    setError(null);
    try {
      if (currentPage === "menus") {
        await loadMenus();
      } else if (currentPage === "param-dicts") {
        const categoryCode = await loadCategories(requestSeq);
        if (requestSeq !== pageRequestSeq.current) return;
        categoriesReadySeq.current = requestSeq;
        await loadItems(categoryCode, requestSeq);
      } else if (currentPage !== 'roles') {
        await loadUsers();
      }
    } catch (nextError: unknown) {
      if (requestSeq === pageRequestSeq.current) {
        setError({ cause: nextError, fallback: 'systemManagement.loadDataFailed' });
      }
    } finally {
      if (requestSeq === pageRequestSeq.current) setLoading(false);
    }
  }, [currentPage, loadCategories, loadItems, loadMenus, loadUsers]);

  React.useEffect(() => {
    selectedCategoryCodeRef.current = selectedCategoryCode;
  }, [selectedCategoryCode]);

  React.useEffect(() => {
    queryRef.current = query;
    itemPageRef.current = itemPage;
    itemPageSizeRef.current = itemPageSize;
    userPageRef.current = userPage;
    userPageSizeRef.current = userPageSize;
    menuPageRef.current = menuPage;
    menuPageSizeRef.current = menuPageSize;
  }, [itemPage, itemPageSize, menuPage, menuPageSize, query, userPage, userPageSize]);

  React.useEffect(() => {
    const nextQuery = query.trim();
    if (previousQueryRef.current === nextQuery) return;
    previousQueryRef.current = nextQuery;
    setUserPage(1);
    setMenuPage(1);
    setItemPage(1);
    loadedItemsKeyRef.current = '';
  }, [query]);

  React.useEffect(() => {
    loadAll();
    return () => {
      pageRequestSeq.current += 1;
    };
  }, [currentPage, loadAll]);

  React.useEffect(() => {
    if (currentPage !== "param-dicts" || !selectedCategoryCode) return;
    // On re-entry loadAll validates the remembered category and owns the first items request.
    if (categoriesReadySeq.current !== pageRequestSeq.current) return;
    const requestKey = `${selectedCategoryCode}|${query.trim()}|${itemPage}|${itemPageSize}`;
    if (loadedItemsKeyRef.current === requestKey) return;
    if (itemsLoadingKeyRef.current === requestKey) return;
    const parentRequestSeq = pageRequestSeq.current;
    loadItems(selectedCategoryCode, parentRequestSeq).catch((nextError: unknown) => {
      if (parentRequestSeq === pageRequestSeq.current && selectedCategoryCodeRef.current === selectedCategoryCode) {
        setError({ cause: nextError, fallback: 'systemManagement.loadParametersFailed' });
      }
    });
  }, [currentPage, itemPage, itemPageSize, loadItems, query, selectedCategoryCode]);

  const openNewMenu = React.useCallback(() => {
    guarded(() => {
      setMenuErrors([]);
      setMenuForm(DEFAULT_MENU_FORM);
      setMenuModal({ open: true, mode: 'new', initial: null, busy: false });
    }, 'system:menu:write');
  }, [guarded]);

  React.useEffect(() => {
    if (!actionIntent) return;
    if (actionIntent === 'new-user') {
      guarded(() => {
        setUserErrors([]);
        setUserForm(DEFAULT_USER_FORM);
        setUserModal({ open: true, mode: 'new', initial: null, busy: false });
      });
    }
    if (actionIntent === 'new-param') {
      guarded(() => {
        setParamErrors([]);
        setParamForm((prev) => ({
          ...DEFAULT_PARAM_FORM,
          categoryCode: categories.find((item) => item.code === selectedCategoryCode && !item.readOnlyReason)?.code
            || categories.find((item) => !item.readOnlyReason)?.code || prev.categoryCode,
        }));
        setParamModal({ open: true, mode: 'new', initial: null, busy: false });
      });
    }
    if (actionIntent === 'new-menu' && currentPage === 'menus') openNewMenu();
    onActionHandled?.();
  }, [actionIntent, categories, currentPage, guarded, onActionHandled, openNewMenu, selectedCategoryCode]);

  const openNewUser = (): void =>
    guarded(() => {
      setUserErrors([]);
      setUserForm(DEFAULT_USER_FORM);
      setUserModal({ open: true, mode: 'new', initial: null, busy: false });
    });

  const openEditUser = (user: MockSystemUser): void =>
    guarded(() => {
      setUserErrors([]);
      setUserForm({
        username: user.username || '',
        displayName: user.displayName || '',
        status: user.status || 'enabled',
        role: user.role || 'admin',
        email: user.email || '',
        remark: user.remark || '',
      });
      setUserModal({ open: true, mode: 'edit', initial: user, busy: false });
    });

  const openNewParam = (): void =>
    guarded(() => {
      setParamErrors([]);
      setParamForm({ ...DEFAULT_PARAM_FORM, categoryCode: selectedCategoryCode || categories[0]?.code || '' });
      setParamModal({ open: true, mode: 'new', initial: null, busy: false });
    });

  const openEditParam = (item: ParamDictItemWithCategoryName): void =>
    guarded(() => {
      setParamErrors([]);
      setParamForm({
        categoryCode: item.categoryCode || '',
        code: item.code || '',
        name: item.name || '',
        value: item.value || '',
        status: item.status || 'enabled',
        desc: item.desc || '',
      });
      setParamModal({ open: true, mode: 'edit', initial: item, busy: false });
    });

  const openEditMenu = (menu: MenuItem): void =>
    guarded(() => {
      setMenuErrors([]);
      setMenuForm({
        code: menu.code || '',
        name: menu.name || '',
        icon: menu.icon || 'grid',
        path: menu.path || '',
        order: menu.order === undefined || menu.order === null ? '' : String(menu.order),
        navPlacement: menu.navPlacement || 'more',
        adminOnly: Boolean(menu.adminOnly),
        status: menu.status || 'enabled',
        desc: menu.desc || '',
      });
      setMenuModal({ open: true, mode: 'edit', initial: menu, busy: false });
    }, 'system:menu:write');

  const validateUserForm = (): boolean => {
    const errors: SystemFormIssue[] = [];
    const username = userForm.username.trim();
    if (!username) errors.push(systemClientIssue('username', 'usernameRequired'));
    else if (username.length > 64) {
      errors.push(systemClientIssue('username', 'usernameLength'));
    } else if (/\p{Cc}/u.test(username)) {
      errors.push(systemClientIssue('username', 'usernameControls'));
    }
    if (!userForm.displayName.trim()) errors.push(systemClientIssue('displayName', 'displayNameRequired'));
    setUserErrors(errors);
    if (errors.length) setUserErrorFocusRevision((revision) => revision + 1);
    return !errors.length;
  };

  const validateParamForm = (): boolean => {
    const errors: SystemFormIssue[] = [];
    if (!paramForm.categoryCode.trim()) errors.push(systemClientIssue('categoryCode', 'categoryRequired'));
    if (!paramForm.code.trim()) errors.push(systemClientIssue('code', 'paramCodeRequired'));
    if (!paramForm.name.trim()) errors.push(systemClientIssue('name', 'paramNameRequired'));
    if (!paramForm.value.trim()) errors.push(systemClientIssue('value', 'paramValueRequired'));
    setParamErrors(errors);
    if (errors.length) setParamErrorFocusRevision((revision) => revision + 1);
    return !errors.length;
  };

  const validateMenuForm = (): boolean => {
    const errors: SystemFormIssue[] = [];
    if (!menuForm.code.trim()) errors.push(systemClientIssue('code', 'menuCodeRequired'));
    else if (!/^[a-zA-Z][a-zA-Z0-9_-]{1,31}$/.test(menuForm.code.trim())) {
      errors.push(systemClientIssue('code', 'menuCodeFormat'));
    }
    if (!menuForm.name.trim()) errors.push(systemClientIssue('name', 'menuNameRequired'));
    if (menuForm.order !== '' && !/^\d+$/.test(String(menuForm.order).trim())) {
      errors.push(systemClientIssue('order', 'orderInvalid'));
    }
    setMenuErrors(errors);
    if (errors.length) setMenuErrorFocusRevision((revision) => revision + 1);
    return !errors.length;
  };

  const handleSubmitUser = async (): Promise<void> => {
    if (userSubmitInFlight.current || userModal.busy) return;
    if (!validateUserForm()) return;
    userSubmitInFlight.current = true;
    setUserModal((prev) => ({ ...prev, busy: true }));
    try {
      const payload = {
        username: userForm.username.trim(),
        displayName: userForm.displayName.trim(),
        status: userForm.status,
        role: userForm.role,
        email: userForm.email.trim(),
        remark: userForm.remark.trim(),
      };
      if (userModal.mode === 'edit' && userModal.initial?.username) {
        await updateUser(userModal.initial.username, payload);
      } else {
        await createUser(payload);
      }
      await reloadUsersForCurrentView();
      setUserModal({ open: false, mode: 'new', initial: null, busy: false });
      setUserForm(DEFAULT_USER_FORM);
    } catch (nextError: unknown) {
      setUserErrors(systemApiIssues(nextError, ['username', 'displayName', 'status', 'role', 'email', 'remark']));
      setUserErrorFocusRevision((revision) => revision + 1);
      setUserModal((prev) => ({ ...prev, busy: false }));
    } finally {
      userSubmitInFlight.current = false;
    }
  };

  const handleSubmitParam = async (): Promise<void> => {
    if (paramSubmitInFlight.current || paramModal.busy) return;
    if (!validateParamForm()) return;
    paramSubmitInFlight.current = true;
    setParamModal((prev) => ({ ...prev, busy: true }));
    try {
      const payload = {
        categoryCode: paramForm.categoryCode.trim(),
        code: paramForm.code.trim().toUpperCase(),
        name: paramForm.name.trim(),
        value: paramForm.value.trim(),
        status: paramForm.status,
        desc: paramForm.desc.trim(),
      };
      if (paramModal.mode === 'edit' && paramModal.initial?.id) {
        await updateParamDict(paramModal.initial.id, payload);
      } else {
        await createParamDict(payload);
      }
      await loadCategories();
      if (payload.categoryCode !== selectedCategoryCode) {
        setSelectedCategoryCode(payload.categoryCode);
      } else {
        await reloadCurrentItems();
      }
      setParamModal({ open: false, mode: 'new', initial: null, busy: false });
      setParamForm(DEFAULT_PARAM_FORM);
    } catch (nextError: unknown) {
      setParamErrors(systemApiIssues(nextError, ['categoryCode', 'code', 'name', 'value', 'status', 'desc']));
      setParamErrorFocusRevision((revision) => revision + 1);
      setParamModal((prev) => ({ ...prev, busy: false }));
    } finally {
      paramSubmitInFlight.current = false;
    }
  };

  const handleSubmitMenu = async (): Promise<void> => {
    if (menuSubmitInFlight.current || menuModal.busy) return;
    if (!validateMenuForm()) return;
    menuSubmitInFlight.current = true;
    setMenuModal((prev) => ({ ...prev, busy: true }));
    try {
      const payload: MenuPayload = {
        code: menuForm.code.trim(),
        name: menuForm.name.trim(),
        icon: menuForm.icon,
        path: menuForm.path.trim(),
        navPlacement: menuForm.navPlacement,
        adminOnly: Boolean(menuForm.adminOnly),
        status: menuForm.status,
        desc: menuForm.desc.trim(),
      };
      if (menuForm.order !== '') payload.order = Number(String(menuForm.order).trim());
      if (menuModal.mode === 'edit' && menuModal.initial?.id) {
        await updateMenu(menuModal.initial.id, payload);
      } else {
        await createMenu(payload);
      }
      await reloadMenusForCurrentView();
      setMenuModal({ open: false, mode: 'new', initial: null, busy: false });
      setMenuForm(DEFAULT_MENU_FORM);
    } catch (nextError: unknown) {
      setMenuErrors(systemApiIssues(nextError, ['code', 'name', 'icon', 'path', 'order', 'adminOnly', 'status', 'desc']));
      setMenuErrorFocusRevision((revision) => revision + 1);
      setMenuModal((prev) => ({ ...prev, busy: false }));
    } finally {
      menuSubmitInFlight.current = false;
    }
  };

  const handleChangeMenuStatus = (menu: MenuItem, status: string): void =>
    guarded(async () => {
      try {
        await updateMenuStatus(menu.id, status);
        await reloadMenusForCurrentView();
      } catch (nextError: unknown) {
        toast.error(getErrorMessage(nextError, i18n.t('systemFeedback.actions.menuStatus')));
      }
    }, 'system:menu:write');

  const handleMoveMenu = (menu: MenuItem, direction: 'up' | 'down'): void =>
    guarded(async () => {
      try {
        await moveMenu(menu.id, direction);
        await reloadMenusForCurrentView();
      } catch (nextError: unknown) {
        toast.error(getErrorMessage(nextError, i18n.t('systemFeedback.actions.menuOrder')));
      }
    }, 'system:menu:write');

  // MenuForm 已核对菜单编码。删除返回时，用户可能已切换到另一份草稿。
  const handleDeleteMenu = (menu: MenuItem): void =>
    guarded(async () => {
      try {
        await deleteMenu(menu.id);
      } catch (nextError: unknown) {
        toast.error(getErrorMessage(nextError, i18n.t('systemFeedback.actions.menuDelete')));
        return;
      }
      setMenuModal((current) => current.mode === 'edit' && current.initial?.id === menu.id
        ? { open: false, mode: 'new', initial: null, busy: false }
        : current);
      setMenus((current) => current.filter((item) => item.id !== menu.id));
      try {
        await reloadMenusForCurrentView();
      } catch {
        toast.error(i18n.t('systemFeedback.actions.menuDeletedRefreshFailed'));
      }
    }, 'system:menu:write');

  const handleResetPassword = (user: MockSystemUser): void =>
    guarded(async () => {
      try {
        await resetUserPassword(user.username);
        toast.success(i18n.t('systemFeedback.actions.passwordResetDone'));
      } catch (nextError: unknown) {
        toast.error(getErrorMessage(nextError, i18n.t('systemFeedback.actions.passwordReset')));
      }
    });

  const handleChangeUserStatus = (user: MockSystemUser, status: string): void =>
    guarded(async () => {
      try {
        await updateUserStatus(user.username, status);
        await reloadUsersForCurrentView();
      } catch (nextError: unknown) {
        toast.error(getErrorMessage(nextError, i18n.t('systemFeedback.actions.userStatus')));
      }
    });

  const handleChangeParamStatus = (item: ParamDictItemWithCategoryName, status: string): void =>
    guarded(async () => {
      try {
        await updateParamDictStatus(item.id, status);
        await loadCategories();
        await reloadCurrentItems();
      } catch (nextError: unknown) {
        toast.error(getErrorMessage(nextError, i18n.t('systemFeedback.actions.paramStatus')));
      }
    });

  const handleDeleteUser = (user: MockSystemUser): void =>
    guarded(async () => {
      try {
        await deleteUser(user.username);
        await reloadUsersForCurrentView();
      } catch (nextError: unknown) {
        toast.error(getErrorMessage(nextError, i18n.t('systemFeedback.actions.userDelete')));
      }
    });

  const handleDeleteParam = (item: ParamDictItemWithCategoryName): void =>
    guarded(async () => {
      try {
        await deleteParamDict(item.id);
        await loadCategories();
        await reloadCurrentItems();
      } catch (nextError: unknown) {
        toast.error(getErrorMessage(nextError, i18n.t('systemFeedback.actions.paramDelete')));
      }
    });

  return {
    loading,
    error: error ? systemEntryErrorMessage(error.cause, error.fallback, t) : '',
    users,
    usersTotal,
    userPage,
    userPageSize,
    setUserPage,
    setUserPageSize,
    categories,
    items,
    itemsTotal,
    itemPage,
    itemPageSize,
    setItemPage,
    setItemPageSize,
    menus,
    menusTotal,
    menuPage,
    menuPageSize,
    setMenuPage,
    setMenuPageSize,
    selectedCategoryCode,
    pickCategory,
    userModal,
    setUserModal,
    paramModal,
    setParamModal,
    menuModal,
    setMenuModal,
    userForm,
    setUserForm,
    paramForm,
    setParamForm,
    menuForm,
    setMenuForm,
    userErrors: presentSystemIssues(userErrors, t),
    paramErrors: presentSystemIssues(paramErrors, t),
    menuErrors: presentSystemIssues(menuErrors, t),
    userErrorFocusRevision,
    paramErrorFocusRevision,
    menuErrorFocusRevision,
    clearUserFieldError,
    clearParamFieldError,
    clearMenuFieldError,
    loadAll,
    openNewUser,
    openEditUser,
    openNewParam,
    openEditParam,
    openNewMenu,
    openEditMenu,
    handleSubmitUser,
    handleSubmitParam,
    handleSubmitMenu,
    handleResetPassword,
    handleChangeUserStatus,
    handleChangeParamStatus,
    handleChangeMenuStatus,
    handleMoveMenu,
    handleDeleteUser,
    handleDeleteParam,
    handleDeleteMenu,
  };
}
