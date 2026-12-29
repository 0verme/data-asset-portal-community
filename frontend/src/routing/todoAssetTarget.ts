import type { TodoAsset } from "../api/governanceTodos.ts";
import type { ModuleNavigationTarget } from "../hooks/useNavigationController.ts";

export function todoAssetTarget(asset: TodoAsset): ModuleNavigationTarget {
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
  }
}
