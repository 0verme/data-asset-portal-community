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
import { i18n } from "../i18n/index.ts";
import type { TFunction } from "i18next";
import { RemoteDiagnosticError } from "../api/http.ts";
import { remoteDiagnosticMessage } from "../utils/remoteDiagnosticMessage.ts";
import { VITE_API_MODE } from "../config/apiMode.ts";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  deletePushJob,
  deletePushSystem,
  getPushDetail,
  getPushJobPage,
  savePushSystemMetadata,
  getPushSystemPage,
  getPushNavigation,
  type PushNavigation,
  type PushSystemPage,
  savePushJob,
  savePushSystem,
  type PublicPushSystem,
  type PublicPushJob,
} from '../api/push.ts';
import type { PushSystemItem, PushJobItem } from '../data/pushSystems.ts';
import {
  DEFAULT_PUSH_FILTER,
  DEFAULT_PUSH_VIEW,
} from '../config/defaults.ts';
import {
  clearModuleNavigationState,
  getModuleListRoute,
  getPushInterfaceDetailRoute,
  getPushInterfaceEditRoute,
  getPushSystemDetailRoute,
  getPushSystemEditRoute,
} from '../routing/navigation.ts';
import {
  DEFAULT_AUTH_OPTIONS,
  DEFAULT_DELIMITER_OPTIONS,
  DEFAULT_ENCODING_OPTIONS,
  DEFAULT_FREQ_TYPE_OPTIONS,
  DEFAULT_PROTOCOL_OPTIONS,
} from '../components/push/pushConstants.ts';
import { UPSTREAM_DEPT_OPTIONS } from '../data/commonCodes.ts';
import { normalizeDictOptions, type DictOption } from '../utils/optionUtils.ts';
import { getErrorMessage, scrollMainToTop } from '../utils/ui.ts';
import type { PushFilter, PushRoute } from '../routing/types.ts';

type PushErrorKey = `error.${"list" | "detail" | "options" | "saveSystem" | "deleteSystem" | "saveJob" | "deleteJob"}`;

export function pushErrorMessage(cause: unknown, fallback: PushErrorKey, t: TFunction<"push">): string {
  if (cause instanceof RemoteDiagnosticError) {
    const payload = "payload" in cause ? cause.payload : undefined;
    return getErrorMessage({ payload }, remoteDiagnosticMessage(cause, t));
  }
  return getErrorMessage(cause, t(fallback));
}

function fallbackOptions(values: readonly unknown[]): DictOption[] {
  const normalizedValues = values.filter(
    (value): value is string | Record<string, unknown> =>
      typeof value === 'string' || (typeof value === 'object' && value !== null),
  );
  const seen = new Set<string>();
  return normalizeDictOptions(normalizedValues).filter((item) => {
    if (seen.has(item.value)) return false;
    seen.add(item.value);
    return true;
  });
}

export interface PushFacets {
  status: Record<string, number>;
  protocol: Record<string, number>;
  dept: Record<string, number>;
  importanceLevel: Record<string, number>;
}

export interface UsePushModuleProps {
  active?: boolean | undefined;
  query: string;
  setQuery: (query: string) => void;
  pushRoute: PushRoute;
  setPushRoute: (route: PushRoute) => void;
  initialView?: string | undefined;
  initialFilter?: PushFilter | undefined;
  canEdit: boolean;
  requireLogin?: ((action: () => void, permission?: string) => boolean) | undefined;
  runProtectedMutation: (
    task: () => Promise<unknown>,
    fallbackMessage?: string | ((error: unknown) => string),
    permission?: string,
  ) => Promise<boolean>;
}

export interface UsePushModuleResult {
  pushSystems: PublicPushSystem[];
  pushPage: number;
  pushPageSize: number;
  pushTotal: number;
  pushSystemCount: number;
  pushSort: string;
  setPushPage: React.Dispatch<React.SetStateAction<number>>;
  setPushPageSize: React.Dispatch<React.SetStateAction<number>>;
  setPushSort: React.Dispatch<React.SetStateAction<string>>;
  pushDetailLoading: boolean;
  jobPagination: {
    query: string;
    onSearch: (keyword: string) => void;
    page: number;
    pageSize: number;
    total: number;
    onPageChange: (page: number) => void;
    onPageSizeChange: (size: number) => void;
  };
  pushProtocolOptions: DictOption[];
  pushAuthOptions: DictOption[];
  pushDelimiterOptions: DictOption[];
  pushEncodingOptions: DictOption[];
  pushFreqTypeOptions: DictOption[];
  pushLoading: boolean;
  pushError: string;
  pushLoaded: boolean;
  loadPushData: () => Promise<void>;
  pushView: string;
  setPushView: React.Dispatch<React.SetStateAction<string>>;
  pushFilter: PushFilter;
  setPushFilter: React.Dispatch<React.SetStateAction<PushFilter>>;
  pushGoList: () => void;
  pushGoSystem: (systemId: string) => void;
  pushGoJob: (systemId: string, jobId: string) => void;
  pushGoSystemEdit: (systemId: string | null) => void;
  pushGoJobEdit: (systemId: string, jobId: string | null) => void;
  resetPushNavigation: () => void;
  pushOpenSystem: (systemId: string) => void;
  pushOpenJob: (systemId: string, jobId: string) => void;
  handleSavePushSystem: (system: PushSystemItem, oldId?: string) => Promise<void>;
  handleDeletePushSystem: (systemId: string) => Promise<void>;
  handleSavePushJob: (job: PushJobItem, oldId?: string) => Promise<void>;
  handleDeletePushJob: (jobId: string) => Promise<void>;
  filteredPushSystems: PublicPushSystem[];
  pushFacets: PushFacets;
  currentSystem: PublicPushSystem | null;
  currentJob: PublicPushJob | null;
  pushDepts: DictOption[];
  recentPushSystems: PublicPushSystem[];
  pushAdminDetail: PushSystemItem | null;
  pushAdminDetailLoading: boolean;
}

export function usePushModule({
  active,
  query,
  setQuery,
  pushRoute,
  setPushRoute,
  initialView = DEFAULT_PUSH_VIEW,
  initialFilter = DEFAULT_PUSH_FILTER,
  canEdit,
  requireLogin: _requireLogin,
  runProtectedMutation,
}: UsePushModuleProps): UsePushModuleResult {
  const { t } = useTranslation("push");
  const [pushSystems, setPushSystems] = useState<PublicPushSystem[]>([]);
  const [pushProtocolOptions, setPushProtocolOptions] = useState<DictOption[]>([]);
  const [pushAuthOptions, setPushAuthOptions] = useState<DictOption[]>([]);
  const [pushDelimiterOptions, setPushDelimiterOptions] = useState<DictOption[]>([]);
  const [pushEncodingOptions, setPushEncodingOptions] = useState<DictOption[]>([]);
  const [pushFreqTypeOptions, setPushFreqTypeOptions] = useState<DictOption[]>([]);
  const [pushDeptOptions, setPushDeptOptions] = useState<DictOption[]>([]);
  const [pushLoading, setPushLoading] = useState(false);
  const [pushError, setPushError] = useState<{ cause: unknown } | null>(null);
  const [pushListError, setPushListError] = useState<{ cause: unknown } | null>(null);
  const [detailReloadVersion, setDetailReloadVersion] = useState(0);
  const [listReloadVersion, setListReloadVersion] = useState(0);
  const [pushLoaded, setPushLoaded] = useState(false);
  const [pushView, setPushView] = useState(initialView);
  const [pushFilter, setPushFilter] = useState(initialFilter);
  const [recentSystems, setRecentSystems] = useState<string[]>([]);
  const [jobFilter, setJobFilter] = useState<{ key: string; value: string } | null>(null);
  const [jobPosition, setJobPosition] = useState({ key: '', page: 1, pageSize: 20 });
  const [detail, setDetail] = useState<{
    key: string; system: PublicPushSystem; admin: PushSystemItem | null; total: number;
  } | null>(null);
  const [pushPage, setPushPage] = useState(1);
  const [pushPageSize, setPushPageSize] = useState(20);
  const [pushSort, setPushSort] = useState('importanceLevel:asc');
  const [navigation, setNavigation] = useState<PushNavigation | null>(null);
  const [navigationVersion, setNavigationVersion] = useState(0);
  const [pushPageData, setPushPageData] = useState<PushSystemPage | null>(null);
  const [pushDetailLoading, setPushDetailLoading] = useState(false);
  const [recentSystemRecords, setRecentSystemRecords] = useState<PublicPushSystem[]>([]);
  const listSequence = useRef(0);
  const listLifetime = useRef<AbortController | null>(null);
  const pendingWrites = useRef(new Set<{ owners: (string | undefined)[]; done: Promise<unknown> }>());
  const detailSequence = useRef(0);
  const listKey = JSON.stringify([query, pushFilter.status, pushFilter.protocol, pushFilter.dept,
    pushFilter.importanceLevel, pushPage, pushPageSize, pushSort, canEdit]);
  const latestListKey = useRef(listKey);
  latestListKey.current = listKey;

  const loadPushData = useCallback(async (): Promise<void> => {
    const sequence = ++listSequence.current;
    setPushLoading(true);
    setPushListError(null);
    try {
      const result = await getPushSystemPage({
        includeSystemIds: false,
        keyword: query, status: pushFilter.status || undefined, protocol: pushFilter.protocol || undefined,
        dept: pushFilter.dept || undefined, importanceLevel: pushFilter.importanceLevel || undefined,
        page: pushPage, pageSize: pushPageSize, sortKey: pushSort.split(':')[0], sortDirection: pushSort.split(':')[1],
      }, listLifetime.current?.signal);
      if (sequence !== listSequence.current || latestListKey.current !== listKey) return;
      if (result.pageSize !== pushPageSize) setPushPageSize(result.pageSize);
      const lastPage = Math.max(1, Math.ceil(result.total / result.pageSize));
      if (pushPage > lastPage) { setPushPage(lastPage); return; }
      const protocolItems = fallbackOptions([...DEFAULT_PROTOCOL_OPTIONS, ...result.options.protocols]);
      const authItems = fallbackOptions(DEFAULT_AUTH_OPTIONS);
      const delimiterItems = fallbackOptions(DEFAULT_DELIMITER_OPTIONS);
      const encodingItems = fallbackOptions(DEFAULT_ENCODING_OPTIONS);
      const freqTypeItems = fallbackOptions([
        ...DEFAULT_FREQ_TYPE_OPTIONS,
        ...result.options.freqTypes,
      ]);
      const deptItems = fallbackOptions(VITE_API_MODE === 'mock' ? [...UPSTREAM_DEPT_OPTIONS, ...result.options.depts] : result.options.depts);
      setNavigation({ facets: result.facets, stats: result.stats });
      setPushPageData(result);
      setPushSystems(result.items);
      setPushProtocolOptions(protocolItems);
      setPushAuthOptions(authItems);
      setPushDelimiterOptions(delimiterItems);
      setPushEncodingOptions(encodingItems);
      setPushFreqTypeOptions(freqTypeItems);
      setPushDeptOptions(deptItems);
      setPushLoaded(true);
    } catch (error: unknown) {
      if (sequence === listSequence.current && latestListKey.current === listKey) {
        setPushListError({ cause: error });
      }
    } finally {
      if (sequence === listSequence.current && latestListKey.current === listKey) setPushLoading(false);
    }
  }, [query, pushFilter.status, pushFilter.protocol, pushFilter.dept, pushFilter.importanceLevel,
    pushPage, pushPageSize, pushSort, listKey]);
  const listPage = pushRoute.page === 'systems';
  const loadList = active && listPage;
  useLayoutEffect(() => {
    if (!loadList) return;
    // A list opened while a write was pending may still be in flight when
    // it commits. Never reuse that GET for the post-commit refresh.
    const controller = new AbortController();
    listLifetime.current = controller;
    return () => {
      listLifetime.current = null;
      controller.abort();
    };
  }, [loadList, listReloadVersion]);

  useLayoutEffect(() => {
    // Route and authorization can settle in the same commit. Do not issue
    // network requests from an effect already replaced during mount.
    const sequence = listSequence.current;
    if (!active) setNavigation(null);
    if (!active || loadList) setJobFilter(null);
    if (!loadList) setPushLoading(false);
    if (loadList) queueMicrotask(() => {
      if (sequence === listSequence.current) void loadPushData();
    });
    return () => { listSequence.current += 1; };
  }, [active, loadList, loadPushData, listReloadVersion]);

  useLayoutEffect(() => {
    if (!active || loadList || navigation) return;
    const controller = new AbortController();
    const { signal } = controller;
    queueMicrotask(() => {
      if (signal.aborted) return;
      void getPushNavigation(signal).then((result) => {
        if (signal.aborted) return;
        setNavigation(result);
        setPushProtocolOptions(fallbackOptions([...DEFAULT_PROTOCOL_OPTIONS, ...Object.keys(result.facets.protocol)]));
      }).catch(() => {
        // Sidebar failure must not block direct links. The system list
        // always fetches fresh facets and exposes its own retry action.
      });
    });
    return () => controller.abort();
  }, [active, loadList, navigation, navigationVersion]);

  useEffect(() => {
    setPushPage(1);
  }, [query, pushFilter.status, pushFilter.protocol, pushFilter.dept, pushFilter.importanceLevel, pushPageSize, pushSort]);

  const { sys, page: routePage, job } = pushRoute;
  // Track visits, including leaving and reopening the same editor. A late
  // write may invalidate the visible data, but must not replace another form.
  const screen = useRef<Pick<PushRoute, 'page' | 'sys' | 'job'> | null>(null);
  useLayoutEffect(() => {
    screen.current = active ? { page: routePage, sys, job } : null;
    return () => { screen.current = null; };
  }, [active, routePage, sys, job, canEdit]);

  const jobList = routePage === 'jobs';
  const editing = ['sysEdit', 'jobEdit', 'jobNew'].includes(routePage);
  const jobFilterKey = JSON.stringify([sys, query]);
  const jobKeyword = jobList ? (jobFilter?.key === jobFilterKey ? jobFilter.value : query.trim()) : '';
  const positionKey = JSON.stringify([sys, jobKeyword]);
  const jobPage = jobList && jobPosition.key === positionKey ? jobPosition.page : 1;
  const jobPageSize = jobPosition.pageSize;
  const admin = canEdit && ['sysEdit', 'jobEdit', 'fields'].includes(routePage);
  const jobId = routePage === 'jobEdit' || routePage === 'fields' ? job || undefined : undefined;
  // Opening the edit form must fetch fields committed since the read-only view.
  const detailId = active && routePage !== 'systems' ? sys : undefined;
  const detailKey = JSON.stringify([detailId, routePage, jobId, admin, canEdit, jobKeyword, jobPage, jobPageSize, detailReloadVersion]);

  useLayoutEffect(() => {
    const sequence = ++detailSequence.current;
    setDetail(null);
    setPushError(null);
    if (!detailId) {
      setPushDetailLoading(false);
      return;
    }
    const controller = new AbortController();
    const { signal } = controller;
    setPushDetailLoading(true);
    async function loadDetail(systemId: string) {
      try {
        if (editing) {
          // A reopened editor must not load the pre-commit fields and then
          // send them back as a full replacement on its next save.
          const pending = [...pendingWrites.current].filter(({ owners }) => owners.includes(systemId));
          if (pending.length) await Promise.allSettled(pending.map(({ done }) => done));
          if (signal.aborted) return;
        }
        let system: PublicPushSystem;
        let item: PushSystemItem | null = null;
        let total = 0;
        if (jobList) {
          const result = await getPushJobPage(systemId, jobPage, jobPageSize, jobKeyword, signal);
          if (sequence !== detailSequence.current) return;
          const size = result.pageSize;
          const page = Math.min(jobPage, Math.max(1, Math.ceil(result.total / size)));
          setJobPosition({ key: positionKey, page, pageSize: size });
          if (page !== jobPage || size !== jobPageSize) return;
          system = result;
          total = result.total;
        } else {
          const result = await getPushDetail(systemId, jobId, admin, signal);
          if (sequence !== detailSequence.current) return;
          system = result.system;
          item = result.admin;
        }
        setDetail({ key: detailKey, system, admin: item, total });
        setRecentSystemRecords((previous) => [
          { ...system, jobs: [] },
          ...previous.filter((entry) => entry.id !== system.id),
        ].slice(0, 6));
      } catch (error: unknown) {
        if (sequence === detailSequence.current) setPushError({ cause: error });
      } finally {
        if (sequence === detailSequence.current) setPushDetailLoading(false);
      }
    }
    queueMicrotask(() => {
      if (!signal.aborted) void loadDetail(detailId);
    });
    return () => {
      detailSequence.current += 1;
      controller.abort();
    };
  }, [detailId, editing, jobList, jobId, admin, jobPage, jobPageSize, jobKeyword, positionKey, detailKey]);

  useEffect(() => {
    setPushView(initialView || DEFAULT_PUSH_VIEW);
  }, [initialView]);

  useEffect(() => {
    setPushFilter(initialFilter || DEFAULT_PUSH_FILTER);
  }, [initialFilter]);

  const rememberSystem = (systemId: string): void => {
    setRecentSystems((prev) => [systemId, ...prev.filter((item) => item !== systemId)].slice(0, 6));
  };

  const pushGoList = useCallback((): void => {
    clearModuleNavigationState('push');
    setPushRoute(getModuleListRoute('push') as PushRoute);
    scrollMainToTop();
  }, [setPushRoute]);

  const pushGoSystem = useCallback(
    (systemId: string): void => {
      rememberSystem(systemId);
      setPushRoute(getPushSystemDetailRoute(systemId) as PushRoute);
      scrollMainToTop();
    },
    [setPushRoute],
  );

  const pushGoJob = useCallback(
    (systemId: string, jobId: string): void => {
      rememberSystem(systemId);
      setPushRoute(getPushInterfaceDetailRoute(systemId, jobId) as PushRoute);
      scrollMainToTop();
    },
    [setPushRoute],
  );

  const pushGoSystemEdit = useCallback(
    (systemId: string | null): void => {
      setPushRoute(getPushSystemEditRoute(systemId) as PushRoute);
      scrollMainToTop();
    },
    [setPushRoute],
  );

  const pushGoJobEdit = useCallback(
    (systemId: string, jobId: string | null): void => {
      setPushRoute(getPushInterfaceEditRoute(systemId, jobId) as PushRoute);
      scrollMainToTop();
    },
    [setPushRoute],
  );

  const resetPushNavigation = useCallback((): void => {
    clearModuleNavigationState('push');
    setQuery('');
    setPushView(DEFAULT_PUSH_VIEW);
    setPushFilter(DEFAULT_PUSH_FILTER);
    setPushRoute(getModuleListRoute('push') as PushRoute);
  }, [setPushRoute, setQuery]);

  const pushOpenSystem = (systemId: string): void => {
    pushGoSystem(systemId);
  };

  const pushOpenJob = (systemId: string, jobId: string): void => {
    pushGoJob(systemId, jobId);
  };

  async function trackWrite(done: Promise<unknown>, ...owners: (string | undefined)[]): Promise<void> {
    const entry = { owners, done };
    pendingWrites.current.add(entry);
    try {
      await done;
    } finally {
      pendingWrites.current.delete(entry);
    }
  }

  function canReturnAfterWrite(origin: typeof screen.current, ...affected: (string | undefined)[]): boolean {
    const current = screen.current;
    if (!current) return false;
    if (origin === current) return true;
    if (current.page === 'systems') setListReloadVersion((version) => version + 1);
    if (current.sys && affected.includes(current.sys) && ['jobs', 'fields'].includes(current.page)) {
      setDetailReloadVersion((version) => version + 1);
    }
    return false;
  }

  function invalidateNavigation(): void {
    setNavigation(null);
    setNavigationVersion((version) => version + 1);
  }

  const handleSavePushSystem = async (system: PushSystemItem, oldId?: string): Promise<void> => {
    const origin = screen.current;
    await runProtectedMutation(
      async () => {
        const write = oldId ? savePushSystemMetadata(system, oldId) : savePushSystem(system);
        await trackWrite(write, oldId, system.id);
        invalidateNavigation();
        if (!canReturnAfterWrite(origin, oldId, system.id)) return;
        clearModuleNavigationState('push');
        setPushRoute(getPushSystemDetailRoute(system.id) as PushRoute);
        rememberSystem(system.id);
        scrollMainToTop();
      },
      (error) => pushErrorMessage(error, "error.saveSystem", i18n.getFixedT(null, "push")),
      'push:write',
    );
  };

  const handleDeletePushSystem = async (systemId: string): Promise<void> => {
    const origin = screen.current;
    await runProtectedMutation(
      async () => {
        await trackWrite(deletePushSystem(systemId), systemId);
        invalidateNavigation();
        if (!canReturnAfterWrite(origin, systemId)) return;
        clearModuleNavigationState('push');
        setPushRoute(getModuleListRoute('push') as PushRoute);
        scrollMainToTop();
      },
      (error) => pushErrorMessage(error, "error.deleteSystem", i18n.getFixedT(null, "push")),
      'push:write',
    );
  };

  const handleSavePushJob = async (job: PushJobItem, oldId?: string): Promise<void> => {
    const systemId = pushRoute.sys;
    if (!systemId) return;
    const origin = screen.current;
    await runProtectedMutation(
      async () => {
        await trackWrite(savePushJob(systemId, job, oldId), systemId);
        if (!canReturnAfterWrite(origin, systemId)) return;
        clearModuleNavigationState('push');
        setPushRoute(getPushInterfaceDetailRoute(systemId, job.id) as PushRoute);
        scrollMainToTop();
      },
      (error) => pushErrorMessage(error, "error.saveJob", i18n.getFixedT(null, "push")),
      'push:write',
    );
  };

  const handleDeletePushJob = async (jobId: string): Promise<void> => {
    const systemId = pushRoute.sys;
    if (!systemId) return;
    const origin = screen.current;
    await runProtectedMutation(
      async () => {
        await trackWrite(deletePushJob(systemId, jobId), systemId);
        if (!canReturnAfterWrite(origin, systemId)) return;
        setPushRoute(getPushSystemDetailRoute(systemId) as PushRoute);
        scrollMainToTop();
      },
      (error) => pushErrorMessage(error, "error.deleteJob", i18n.getFixedT(null, "push")),
      'push:write',
    );
  };

  // Page membership must not determine detail access or global statistics.
  const filteredPushSystems = pushSystems;
  const pushFacets: PushFacets = navigation
    ? { dept: {}, ...navigation.facets }
    : { status: {}, protocol: {}, dept: {}, importanceLevel: {} };
  const current = detail?.key === detailKey && detail.system.id === sys ? detail : null;
  const currentSystem = current?.system ?? null;

  const currentJob = useMemo(() => {
    if (!currentSystem || !pushRoute.job) return null;
    return currentSystem.jobs.find((job) => job.id === pushRoute.job) || null;
  }, [currentSystem, pushRoute.job]);

  const pushDepts = useMemo(() => pushDeptOptions.filter((item) => item.value), [pushDeptOptions]);
  const recentPushSystems = useMemo(
    () =>
      recentSystems
        .map((id) => recentSystemRecords.find((system) => system.id === id))
        .filter((item): item is PublicPushSystem => Boolean(item)),
    [recentSystems, recentSystemRecords],
  );

  const failure = listPage ? pushListError : pushError;
  return {
    pushSystems,
    pushPage,
    pushPageSize,
    pushTotal: pushPageData?.total ?? 0,
    pushSystemCount: navigation?.stats.systemCount ?? 0,
    pushSort,
    setPushPage,
    setPushPageSize,
    setPushSort,
    pushDetailLoading,
    jobPagination: {
      query: jobKeyword,
      onSearch: (keyword) => {
        const value = keyword.trim();
        setJobFilter({ key: jobFilterKey, value });
        setJobPosition({ key: JSON.stringify([sys, value]), page: 1, pageSize: jobPageSize });
      },
      page: jobPage, pageSize: jobPageSize, total: current?.total ?? 0,
      onPageChange: (page) => setJobPosition({ key: positionKey, page, pageSize: jobPageSize }),
      onPageSizeChange: (pageSize) => setJobPosition({ key: positionKey, page: 1, pageSize }),
    },
    pushProtocolOptions,
    pushAuthOptions,
    pushDelimiterOptions,
    pushEncodingOptions,
    pushFreqTypeOptions,
    pushLoading,
    pushError: failure ? pushErrorMessage(failure.cause, listPage ? "error.list" : "error.detail", t) : "",
    pushLoaded,
    loadPushData: async () => {
      if (listPage) await loadPushData();
      else setDetailReloadVersion((version) => version + 1);
    },
    pushView,
    setPushView,
    pushFilter,
    setPushFilter,
    pushGoList,
    pushGoSystem,
    pushGoJob,
    pushGoSystemEdit,
    pushGoJobEdit,
    resetPushNavigation,
    pushOpenSystem,
    pushOpenJob,
    handleSavePushSystem,
    handleDeletePushSystem,
    handleSavePushJob,
    handleDeletePushJob,
    filteredPushSystems,
    pushFacets,
    currentSystem,
    currentJob,
    pushDepts,
    recentPushSystems,
    pushAdminDetail: admin ? current?.admin ?? null : null,
    pushAdminDetailLoading: admin && pushDetailLoading,
  };
}
