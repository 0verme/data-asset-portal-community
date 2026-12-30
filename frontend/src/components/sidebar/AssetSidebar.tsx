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

import type { UseAssetModuleResult } from "../../hooks/useAssetModule.ts";
import { useTranslation } from "react-i18next";
import type { AssetRoute } from "../../routing/types.ts";
import { getWarehouseDomainLabel, getWarehouseLayerLabel } from "../warehouseLabels.ts";
import { SidebarActionGroup } from "./common/SidebarActionGroup.tsx";
import { AssetSidebarFilterGroup, type AssetSidebarFilterItem } from "./asset/AssetSidebarFilterGroup.tsx";
import { buildSidebarFacetItems } from "./common/buildSidebarFacetItems.ts";

export interface AssetSidebarProps {
  asset: UseAssetModuleResult;
  route: AssetRoute;
  canEdit?: boolean | undefined;
}

export function AssetSidebar({ asset, route, canEdit = false }: AssetSidebarProps) {
  const { t } = useTranslation("warehouse");
  const {
    domain,
    homeLoading,
    homeError,
    setDomain,
    selectedLayer,
    setSelectedLayer,
    assetGoList,
    assetCreate,
    domainCounts,
    layerCounts,
    visibleDomains,
    visibleLayers,
  } = asset;
  const layerItems: AssetSidebarFilterItem[] = buildSidebarFacetItems({
    options: visibleLayers,
    selectedValue: selectedLayer,
    getValue: (layer) => layer.code,
    getCount: (layer) => homeLoading || homeError ? "—" : layer.count || 0,
    onSelect: (nextValue) => {
      setSelectedLayer(nextValue);
      assetGoList();
    },
    renderContent: ({ option, count }) => (
      <>
        <span className="asset-sidebar-filter-layer-label">
          <span className="layer-code">{option.code}</span>
          <span className="layer-cn">{getWarehouseLayerLabel(option.code, option.cn, t)}</span>
        </span>
        <span className="count">{count}</span>
      </>
    ),
  }).map((item) => {
    const layer = visibleLayers.find((option) => option.code === item.key);
    return {
      ...item,
      tooltip: layer
        ? `${layer.code} ${getWarehouseLayerLabel(layer.code, layer.cn, t)}`
        : undefined,
    };
  });
  const domainItems: AssetSidebarFilterItem[] = buildSidebarFacetItems({
    options: visibleDomains,
    selectedValue: domain,
    getValue: (item) => item,
    getCount: (item) => homeLoading || homeError ? "—" : domainCounts[item] || 0,
    getLabel: (item) => getWarehouseDomainLabel(item, t),
    onSelect: (nextValue) => {
      setDomain(nextValue);
      assetGoList();
    },
  }).map((item) => ({
    ...item,
    tooltip: typeof item.label === "string" && item.label.length > 6 ? item.label : undefined,
  }));

  const showCreateInSidebar = canEdit && (
    route.page !== "home" || homeLoading || Boolean(homeError)
  );

  return (
    <div className="warehouse-sidebar">
      <AssetSidebarFilterGroup
        title={t("filterLayers")}
        allOption={{
          key: "all-layers",
          label: t("allLayers"),
          count: homeLoading || homeError ? "—" : Object.values(layerCounts).reduce(
            (total, count) => total + count,
            0,
          ),
          active: !selectedLayer,
          onClick: () => {
            setSelectedLayer(null);
            assetGoList();
          },
        }}
        items={layerItems}
      />

      <AssetSidebarFilterGroup
        title={t("filterDomains")}
        allOption={{
          key: "all-domains",
          label: t("allDomains"),
          count: homeLoading || homeError ? "—" : Object.values(domainCounts).reduce(
            (total, count) => total + count,
            0,
          ),
          active: !domain,
          onClick: () => {
            setDomain(null);
            assetGoList();
          },
        }}
        items={domainItems}
      />

      <SidebarActionGroup
        actions={
          showCreateInSidebar
            ? [
                {
                  key: "create-asset",
                  label: t("addTable"),
                  onClick: assetCreate,
                },
              ]
            : []
        }
      />
    </div>
  );
}
