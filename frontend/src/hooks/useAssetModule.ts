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

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  deleteAssetTable,
  getAssetDDL,
  getAssetDetail,
  getAssetTablePage,
  getDomains,
  getLayers,
  saveAssetTable,
  type AssetIdentity,
  type AssetTableItem,
  type AssetTableField,
  type DomainCountItem,
  type LayerCountItem,
} from '../api/assets.ts';
import { i18n } from '../i18n/index.ts';
import { DOMAIN_ORDER, LAYER_OPTIONS } from '../config/assets.ts';
import {
  DEFAULT_DETAIL_TAB,
  DEFAULT_LAYOUT,
} from '../config/defaults.ts';
import {
  clearModuleNavigationState,
  getModuleDetailRoute,
  getModuleEditRoute,
  getModuleListRoute,
  MODULE_META,
  pushModuleNavigationState,
} from '../routing/navigation.ts';
import { useSmartBack } from './useSmartBack.ts';
import { getAssetLayerValue } from '../utils/assetFilters.ts';
import { getErrorMessage, scrollMainToTop } from '../utils/ui.ts';
import type { DDLNormalizedResult } from '../utils/ddlDialect.ts';
import type { AssetRoute } from '../routing/types.ts';

const ASSET_DEFAULT_PAGE_SIZE = 20;

export interface AssetNavigationSnapshot {
  route: AssetRoute;
  query: string;
  layout: string;
  domain: string | null;
  selectedLayer: string | null;
  detailTab: string;
}

export interface UseAssetModuleProps {
  viewerKey: string;
  active?: boolean | undefined;
  query: string;
  setQuery: (query: string) => void;
  route: AssetRoute;
  setRoute: (route: AssetRoute) => void;
  initialLayout?: string | undefined;
  initialDomain?: string | null | undefined;
  initialSelectedLayer?: string | null | undefined;
  initialDetailTab?: string | undefined;
  requireLogin: (action: () => void, permission?: string) => boolean;
  runProtectedMutation: (
    task: () => Promise<unknown>,
    fallbackMessage?: string,
    permission?: string,
  ) => Promise<boolean>;
}

export interface ActiveLayerCountItem extends LayerCountItem {
  active: boolean;
}

export interface UseAssetModuleResult {
  tables: AssetTableItem[];
  domains: DomainCountItem[];
  layers: LayerCountItem[];
  homeLoading: boolean;
  homeError: string;
  page: number;
  pageSize: number;
  pageCount: number;
  setPage: React.Dispatch<React.SetStateAction<number>>;
  setPageSize: React.Dispatch<React.SetStateAction<number>>;
  totalTables: number;
  loadHomeData: () => Promise<void>;
  detailAsset: AssetTableItem | null;
  detailFields: AssetTableField[];
  detailDDL: DDLNormalizedResult;
  detailLoading: boolean;
  detailError: string;
  loadDetailData: (identity: AssetIdentity) => Promise<void>;
  layout: string;
  setLayout: React.Dispatch<React.SetStateAction<string>>;
  domain: string | null;
  setDomain: React.Dispatch<React.SetStateAction<string | null>>;
  selectedLayer: string | null;
  setSelectedLayer: React.Dispatch<React.SetStateAction<string | null>>;
  detailTab: string;
  setDetailTab: (tab: string) => void;
  assetBack: () => void;
  assetOpen: (table: AssetTableItem | string) => void;
  assetGoList: () => void;
  assetGoDetail: (tableName: string, assetId?: number | null) => void;
  assetCreate: () => void;
  assetEdit: (tableName: string, assetId?: number | null) => void;
  handleSaveTable: (table: AssetTableItem, oldName?: string) => Promise<void>;
  handleDeleteTable: (tableName: string) => Promise<void>;
  resetAssetNavigation: () => void;
  setIncomplete: (enabled: boolean) => void;
  domainCounts: Record<string, number>;
  layerCounts: Record<string, number>;
  filteredTables: AssetTableItem[];
  visibleDomains: string[];
  visibleLayers: ActiveLayerCountItem[];
  editingAsset: AssetTableItem | null | undefined;
  existingNames: string[];
}

export function useAssetModule({
  active,
  viewerKey,
  query,
  setQuery,
  route,
  setRoute,
  initialLayout = DEFAULT_LAYOUT,
  initialDomain = null,
  initialSelectedLayer = null,
  initialDetailTab = DEFAULT_DETAIL_TAB,
  requireLogin,
  runProtectedMutation,
}: UseAssetModuleProps): UseAssetModuleResult {
  const [tables, setTables] = useState<AssetTableItem[]>([]);
  const [domains, setDomains] = useState<DomainCountItem[]>([]);
  const [layers, setLayers] = useState<LayerCountItem[]>([]);
  const [homeLoading, setHomeLoading] = useState(false);
  const [homeError, setHomeError] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(ASSET_DEFAULT_PAGE_SIZE);
  const [totalTables, setTotalTables] = useState(0);
  const homeRequestRef = useRef(0);
  const facetCacheRef = useRef(new Map<string, Promise<[DomainCountItem[], LayerCountItem[]]>>());

  const [detail, setDetail] = useState<{ viewer: string; item: AssetTableItem } | null>(null);
  const detailAsset = detail?.viewer === viewerKey ? detail.item : null;
  const [detailFields, setDetailFields] = useState<AssetTableField[]>([]);
  const [detailDDL, setDetailDDL] = useState<DDLNormalizedResult>({
    ddl: '',
    ddlDialect: 'postgresql',
    ddlDialectLabel: 'PostgreSQL SQL',
  });
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState('');

  const [layout, setLayout] = useState(initialLayout);
  const [domain, setDomain] = useState(initialDomain);
  const [selectedLayer, setSelectedLayer] = useState(initialSelectedLayer);
  const [detailTab, setDetailTab] = useState(initialDetailTab);

  const buildNavigationSnapshot = useCallback(
    (): AssetNavigationSnapshot => ({
      route,
      query,
      layout,
      domain,
      selectedLayer,
      detailTab,
    }),
    [detailTab, domain, layout, query, route, selectedLayer],
  );

  const restoreNavigationSnapshot = useCallback(
    (snapshot: AssetNavigationSnapshot) => {
      setQuery(snapshot?.query || '');
      setLayout(snapshot?.layout || DEFAULT_LAYOUT);
      setDomain(snapshot?.domain || null);
      setSelectedLayer(snapshot?.selectedLayer || null);
      setDetailTab(snapshot?.detailTab || DEFAULT_DETAIL_TAB);
      setRoute(snapshot?.route || (MODULE_META.dwm.defaultRoute as AssetRoute));
      scrollMainToTop();
    },
    [setQuery, setRoute],
  );

  useEffect(() => {
    setLayout(initialLayout || DEFAULT_LAYOUT);
  }, [initialLayout]);

  useEffect(() => {
    setDomain(initialDomain || null);
  }, [initialDomain]);

  useEffect(() => {
    setSelectedLayer(initialSelectedLayer || null);
  }, [initialSelectedLayer]);

  useEffect(() => {
    setDetailTab(initialDetailTab || DEFAULT_DETAIL_TAB);
  }, [initialDetailTab]);

  const loadHomeData = useCallback(async (): Promise<void> => {
    const requestId = ++homeRequestRef.current;
    setHomeLoading(true);
    setHomeError('');
    try {
      const facetKey = JSON.stringify([selectedLayer || '', domain || '']);
      if (!facetCacheRef.current.has(facetKey)) {
        const facetPromise = Promise.all([
          getDomains({ layer: selectedLayer || undefined }),
          getLayers({ domain: domain || undefined }),
        ]).catch((error: unknown) => {
          facetCacheRef.current.delete(facetKey);
          throw error;
        });
        facetCacheRef.current.set(facetKey, facetPromise);
      }
      const facetCached = facetCacheRef.current.get(facetKey);
      const [tablePage, [domainList, layerList]] = await Promise.all([
        getAssetTablePage({
          readiness: route.readiness,
          page,
          pageSize,
          keyword: query.trim() || undefined,
          domain: domain || undefined,
          layer: selectedLayer || undefined,
        }),
        facetCached || Promise.all([getDomains(), getLayers()]),
      ]);
      if (requestId !== homeRequestRef.current) return;
      setTables(tablePage.items);
      setTotalTables(tablePage.total);
      if (tablePage.pageSize !== pageSize) setPageSize(tablePage.pageSize);
      const lastPage = Math.max(1, Math.ceil(tablePage.total / tablePage.pageSize));
      const normalizedPage = Math.min(tablePage.page, lastPage);
      if (normalizedPage !== page) setPage(normalizedPage);
      setDomains(domainList);
      setLayers(layerList);
    } catch (error: unknown) {
      if (requestId !== homeRequestRef.current) return;
      setHomeError(getErrorMessage(error, i18n.t('listErrorTitle', { ns: 'warehouse' })));
    } finally {
      if (requestId === homeRequestRef.current) setHomeLoading(false);
    }
  }, [domain, page, pageSize, query, selectedLayer, route.readiness]);

  const detailRequestRef = useRef(0);
  const loadDetailData = useCallback(async (identity: AssetIdentity): Promise<void> => {
    const requestId = ++detailRequestRef.current;
    setDetailLoading(true);
    setDetailError('');
    try {
      const [asset, ddlData] = await Promise.all([getAssetDetail(identity), getAssetDDL(identity)]);
      if (requestId !== detailRequestRef.current) return;
      setDetail({ viewer: viewerKey, item: asset });
      setDetailFields(asset.fields || []);
      setDetailDDL(ddlData);
    } catch (error: unknown) {
      if (requestId !== detailRequestRef.current) return;
      setDetail(null);
      setDetailFields([]);
      setDetailDDL({
        ddl: '',
        ddlDialect: 'postgresql',
        ddlDialectLabel: 'PostgreSQL SQL',
      });
      setDetailError(getErrorMessage(error, i18n.t('detailErrorTitle', { ns: 'warehouse' })));
    } finally {
      if (requestId === detailRequestRef.current) setDetailLoading(false);
    }
  }, [viewerKey]);

  useEffect(() => {
    setPage(1);
  }, [domain, query, selectedLayer, route.readiness]);

  useLayoutEffect(() => {
    if (!active) return undefined;
    setHomeLoading(true);
    setHomeError('');
    const timer = setTimeout(loadHomeData, query.trim() ? 250 : 0);
    return () => {
      clearTimeout(timer);
      homeRequestRef.current += 1;
    };
  }, [active, loadHomeData, query]);

  useLayoutEffect(() => {
    if (active && (route.page === 'detail' || route.page === 'edit') && (route.table || route.assetId)) {
      loadDetailData({ assetId: route.assetId, tableName: route.table });
    } else {
      setDetail(null);
      setDetailFields([]);
      setDetailDDL({
        ddl: '',
        ddlDialect: 'postgresql',
        ddlDialectLabel: 'PostgreSQL SQL',
      });
      setDetailError('');
      setDetailLoading(false);
    }
    return () => { detailRequestRef.current += 1; };
  }, [active, route.page, route.assetId, route.table, loadDetailData]);

  // Carry the originating queue through edit, save and detail. Only list URLs serialize it.
  const navigateAsset = useCallback((next: AssetRoute) => {
    setRoute(route.readiness ? { ...next, readiness: route.readiness } : next);
  }, [route.readiness, setRoute]);

  const assetBack = useSmartBack<AssetNavigationSnapshot>({
    moduleKey: 'dwm',
    onRestore: restoreNavigationSnapshot,
    onFallback: () => {
      if (!route.readiness) setQuery('');
      navigateAsset(getModuleListRoute('dwm') as AssetRoute);
      scrollMainToTop();
    },
  });

  const assetOpen = (table: AssetTableItem | string): void => {
    const tableName = typeof table === 'string' ? table : table.name;
    const assetId = typeof table === 'string' ? null : table.assetId ?? null;
    pushModuleNavigationState('dwm', buildNavigationSnapshot());
    setDetailTab(DEFAULT_DETAIL_TAB);
    navigateAsset(getModuleDetailRoute('dwm', tableName, assetId) as AssetRoute);
    scrollMainToTop();
  };

  const assetGoList = useCallback((): void => {
    clearModuleNavigationState('dwm');
    navigateAsset(getModuleListRoute('dwm') as AssetRoute);
    scrollMainToTop();
  }, [navigateAsset]);

  const assetGoDetail = useCallback(
    (tableName: string, assetId?: number | null): void => {
      if (!tableName && !assetId) {
        navigateAsset(getModuleListRoute('dwm') as AssetRoute);
        scrollMainToTop();
        return;
      }
      setDetailTab(DEFAULT_DETAIL_TAB);
      navigateAsset(getModuleDetailRoute('dwm', tableName, assetId ?? null) as AssetRoute);
      scrollMainToTop();
    },
    [navigateAsset],
  );

  const assetCreate = (): void => {
    requireLogin(() => {
      pushModuleNavigationState('dwm', buildNavigationSnapshot());
      navigateAsset(getModuleEditRoute('dwm') as AssetRoute);
      scrollMainToTop();
    }, 'asset:write');
  };

  const assetEdit = (tableName: string, assetId?: number | null): void => {
    requireLogin(() => {
      if (route.page === 'home' && route.readiness) pushModuleNavigationState('dwm', buildNavigationSnapshot());
      navigateAsset(getModuleEditRoute('dwm', tableName, assetId ?? null) as AssetRoute);
      scrollMainToTop();
    }, 'asset:write');
  };

  const handleSaveTable = async (table: AssetTableItem, oldName?: string): Promise<void> => {
    await runProtectedMutation(
      async () => {
        const saved = await saveAssetTable(table, {
          assetId: route.assetId ?? table.assetId,
          tableName: oldName,
        });
        facetCacheRef.current.clear();
        await loadHomeData();
        navigateAsset(getModuleDetailRoute('dwm', saved.name, saved.assetId) as AssetRoute);
        setDetailTab(DEFAULT_DETAIL_TAB);
        scrollMainToTop();
      },
      i18n.t('saveFailed', { ns: 'warehouse' }),
      'asset:write',
    );
  };

  const handleDeleteTable = async (tableName: string): Promise<void> => {
    await runProtectedMutation(
      async () => {
        await deleteAssetTable({ assetId: route.assetId, tableName });
        facetCacheRef.current.clear();
        await loadHomeData();
        clearModuleNavigationState('dwm');
        if (!route.readiness) setQuery('');
        navigateAsset(getModuleListRoute('dwm') as AssetRoute);
        scrollMainToTop();
      },
      i18n.t('deleteFailed', { ns: 'warehouse' }),
      'asset:write',
    );
  };

  const resetAssetNavigation = useCallback((): void => {
    clearModuleNavigationState('dwm');
    setQuery('');
    setRoute(getModuleListRoute('dwm') as AssetRoute);
    setLayout(DEFAULT_LAYOUT);
    setDomain(null);
    setSelectedLayer(null);
    setDetailTab(DEFAULT_DETAIL_TAB);
  }, [setQuery, setRoute]);

  const domainCounts = useMemo<Record<string, number>>(
    () =>
      domains.reduce<Record<string, number>>((acc, item) => {
        const name = item.name || '';
        acc[name] = Number(item.count) || 0;
        return acc;
      }, {}),
    [domains],
  );

  const layerCounts = useMemo<Record<string, number>>(
    () =>
      layers.reduce<Record<string, number>>((acc, item) => {
        const layer = getAssetLayerValue(item) || item.code;
        if (!layer) return acc;
        acc[layer] = Number(item.count) || 0;
        return acc;
      }, {}),
    [layers],
  );

  const filteredTables = tables;

  const visibleDomains = useMemo<string[]>(() => {
    const domainNames = domains.map((item) => item.name);
    const allNames = new Set([...DOMAIN_ORDER, ...domainNames]);
    return [...allNames].filter((name) => domainCounts[name]);
  }, [domains, domainCounts]);

  const visibleLayers = useMemo<ActiveLayerCountItem[]>(() => {
    const sourceLayers = layers.length
      ? layers.map((item) => ({
          ...item,
          code: getAssetLayerValue(item) || item.code,
        }))
      : LAYER_OPTIONS.map((layer) => ({ ...layer, count: 0 }));

    return sourceLayers.map((item) => ({
      ...item,
      active: selectedLayer === item.code,
      count: layerCounts[item.code] || item.count || 0,
    }));
  }, [layers, layerCounts, selectedLayer]);

  const editingAsset = useMemo(() => {
    if (route.page !== 'edit') return null;
    if (route.assetId != null) {
      if (detailAsset && detailAsset.assetId === route.assetId) return detailAsset;
      const byId = tables.find((table) => table.assetId === route.assetId);
      if (byId) return byId;
    }
    if (!route.table) return null;
    return detailAsset?.name === route.table
      ? detailAsset
      : tables.find((table) => table.name === route.table);
  }, [route, tables, detailAsset]);

  const existingNames = useMemo(() => tables.map((table) => table.name), [tables]);

  return {
    tables,
    domains,
    layers,
    homeLoading,
    homeError,
    page,
    pageSize,
    pageCount: Math.max(1, Math.ceil(totalTables / pageSize)),
    setPage,
    setPageSize,
    totalTables,
    loadHomeData,
    detailAsset,
    detailFields,
    detailDDL,
    detailLoading,
    detailError,
    loadDetailData,
    layout,
    setLayout,
    domain,
    setDomain,
    selectedLayer,
    setSelectedLayer,
    detailTab: route.page === 'detail' && route.fieldId != null ? DEFAULT_DETAIL_TAB : detailTab,
    setDetailTab: (tab) => {
      if (route.page === 'detail' && route.fieldId != null && tab !== DEFAULT_DETAIL_TAB) {
        setRoute({ ...route, fieldId: null });
      }
      setDetailTab(tab);
    },
    assetBack,
    assetOpen,
    assetGoList,
    assetGoDetail,
    assetCreate,
    assetEdit,
    handleSaveTable,
    handleDeleteTable,
    resetAssetNavigation,
    setIncomplete(enabled) {
      clearModuleNavigationState('dwm');
      if (enabled) {
        setQuery('');
        setDomain(null);
        setSelectedLayer(null);
      }
      setPage(1);
      setRoute({ ...getModuleListRoute('dwm') as AssetRoute, readiness: enabled ? 'incomplete' : undefined });
      scrollMainToTop();
    },
    domainCounts,
    layerCounts,
    filteredTables,
    visibleDomains,
    visibleLayers,
    editingAsset,
    existingNames,
  };
}
