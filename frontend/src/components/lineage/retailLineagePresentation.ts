// Presentation metadata for the public synthetic programs, not aliases for lookup or identity.
const retailProgramsEn: Readonly<Record<string, string>> = {
  FIXTURE_BUILD_DWD_FULFILLMENT_PACKAGE: "Build shipment details",
  FIXTURE_BUILD_DWD_INVENTORY_STOCK: "Build warehouse and store inventory details",
  FIXTURE_BUILD_DWD_MARKETING_INTERACTION: "Build campaign interaction details",
  FIXTURE_BUILD_DWD_MEMBER_PROFILE: "Build member profile details",
  FIXTURE_BUILD_DWD_PRODUCT_SKU: "Build product SKU details",
  FIXTURE_BUILD_DWD_SERVICE_RETURN: "Build return request details",
  FIXTURE_BUILD_DWD_STORE_POS_ORDER: "Build store POS receipt details",
  FIXTURE_BUILD_DWD_TRADE_ORDER: "Build unified order details",
  FIXTURE_BUILD_DWD_TRADE_ORDER_ITEM: "Build order item details",
  FIXTURE_BUILD_DWM_FULFILLMENT_DELIVERY_1D: "Prepare daily delivery timeliness statistics",
  FIXTURE_BUILD_DWM_INVENTORY_STOCK_SNAP_DD: "Prepare daily inventory snapshots",
  FIXTURE_BUILD_DWM_MARKETING_CAMPAIGN_1D: "Prepare daily campaign statistics",
  FIXTURE_BUILD_DWM_MEMBER_ACTIVITY_STAT_1D: "Prepare daily member activity statistics",
  FIXTURE_BUILD_DWM_PRODUCT_SKU_DETAIL_DI: "Prepare intermediate SKU details",
  FIXTURE_BUILD_DWM_SERVICE_AFTER_SALE_1D: "Prepare daily after-sales statistics",
  FIXTURE_BUILD_DWM_STORE_DAILY_STAT_1D: "Prepare daily store performance statistics",
  FIXTURE_BUILD_DWM_TRADE_ORDER_DETAIL_DI: "Prepare intermediate retail order details",
  FIXTURE_BUILD_DWS_FULFILLMENT_DELIVERY_STAT_1D: "Publish daily delivery timeliness statistics",
  FIXTURE_BUILD_DWS_FULFILLMENT_ROUTE_EVENT_DI: "Publish daily shipment tracking events",
  FIXTURE_BUILD_DWS_INVENTORY_STOCK_SNAP_DD: "Publish daily inventory snapshots",
  FIXTURE_BUILD_DWS_MARKETING_CONVERSION_STAT_1D: "Publish daily marketing conversion statistics",
  FIXTURE_BUILD_DWS_MEMBER_ACTIVITY_STAT_1D: "Publish daily member activity statistics",
  FIXTURE_BUILD_DWS_MEMBER_PROFILE_FULL_DD: "Publish full daily member profiles",
  FIXTURE_BUILD_DWS_PRODUCT_LISTING_STATUS_DD: "Publish daily product listing status",
  FIXTURE_BUILD_DWS_PRODUCT_SKU_DETAIL_DI: "Publish daily SKU detail updates",
  FIXTURE_BUILD_DWS_SERVICE_RETURN_REQUEST_DI: "Publish daily return requests",
  FIXTURE_BUILD_DWS_SERVICE_REVIEW_DI: "Publish daily product reviews",
  FIXTURE_BUILD_DWS_STORE_TARGET_PROGRESS_1D: "Publish daily store target progress",
  FIXTURE_BUILD_DWS_TRADE_ORDER_DETAIL_DI: "Publish daily retail order updates",
  FIXTURE_BUILD_DWS_TRADE_SALES_STAT_1D: "Publish daily omnichannel sales totals",
  FIXTURE_AUDIT_EMPTY: "Check for an empty order extract",
  FIXTURE_AUDIT_DYNAMIC: "Check a dynamic order export target",
  FIXTURE_AUDIT_CYCLE: "Check order processing for circular dependencies",
  FIXTURE_AUDIT_MULTI: "Check a multi-target order load",
};

const auditProgramsZh: Readonly<Record<string, string>> = {
  FIXTURE_BUILD_DWD_MEMBER_PROFILE: "演示加工 · 会员档案明细",
  FIXTURE_BUILD_DWD_TRADE_ORDER: "演示加工 · 统一订单明细",
  FIXTURE_AUDIT_EMPTY: "检查订单提取的空结果",
  FIXTURE_AUDIT_DYNAMIC: "检查订单导出的动态目标",
  FIXTURE_AUDIT_CYCLE: "检查订单加工的循环依赖",
  FIXTURE_AUDIT_MULTI: "检查多目标订单装载",
};

export function isRetailDemoScope(environment: unknown, sourceProfile: unknown) {
  return environment === "RETAIL_DEMO" && sourceProfile === "retail-fixture";
}

export function retailProgramDisplayName(program: string, language: string, fallback?: string) {
  const chinese = language.startsWith("zh");
  const names = chinese ? auditProgramsZh : retailProgramsEn;
  return (chinese && fallback) || (Object.hasOwn(names, program) ? names[program] : undefined) || fallback;
}
