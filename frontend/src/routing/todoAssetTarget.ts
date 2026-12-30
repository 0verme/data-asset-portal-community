import type { HealthAsset, TodoAsset } from "../api/governanceTodos.ts";
import { DEFAULT_MAPPING_ROUTE } from "../config/defaults.ts";
import type { ModuleNavigationTarget } from "../hooks/useNavigationController.ts";

// A mapping PK can open a filtered table list, but it is not a P1 asset input.
export type TodoDestination = TodoAsset | { assetType: "mapping"; assetId: string; name: string };

const routeTypes: Partial<Record<HealthAsset["module"], TodoDestination["assetType"]>> = {
  dwm: "table", lineage: "table", indicator: "indicator", report: "report", apiAsset: "api", mapping: "mapping",
};

export function healthDestination({ module, assetId, name }: HealthAsset): TodoDestination | null {
  const assetType = routeTypes[module];
  return assetType ? { assetType, assetId, name } : null;
}

export function todoAssetTarget(asset: TodoDestination): ModuleNavigationTarget {
  const { assetId, assetType } = asset;
  switch (assetType) {
    case "table":
      return { module: "dwm", assetId: Number(assetId), assetName: asset.name };
    case "indicator":
      return { module: "indicator", indicatorRoute: { page: "view", id: assetId } };
    case "report":
      return { module: "report", reportRoute: { page: "view", code: assetId } };
    case "api":
      return { module: "apiAsset", apiAssetRoute: { page: "view", code: assetId } };
    case "mapping":
      return { module: "mapping", mappingRoute: { ...DEFAULT_MAPPING_ROUTE, tablePk: assetId } };
  }
}
