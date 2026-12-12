const demoOrigin = 'https://data.overme.cn/';

export function demoLink(locale, path = '') {
  const url = new URL(path, demoOrigin);
  url.searchParams.set('lang', locale === 'en' ? 'en-US' : 'zh-CN');
  return url.href;
}

export const catalogDemoPaths = {
  warehouse: '/data-warehouse',
  search: '/?q=销售额',
  metric: '/indicator-maintenance/ORD00001',
  field: '/data-warehouse/DWS_TRADE_SALES_STAT_1D?assetId=22&fieldId=180',
  package: '/data-warehouse/DWD_FULFILLMENT_PACKAGE?assetId=8&fieldId=69',
  mapping: '/field-mapping?sourceSystemId=7&sourceTable=PACKAGE_INFO&tablePk=7&tab=field',
  report: '/report-assets/RPT_RETAIL_DAILY',
  lineage: '/lineage',
};

export const homeDemoPaths = {
  field: catalogDemoPaths.field,
  metric: '/indicator-maintenance/ORD00004',
  lineage: '/lineage?rootId=DWD_TRADE_ORDER&direction=downstream&depth=2',
};
