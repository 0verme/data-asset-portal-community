import type { ParseKeys, TFunction } from "i18next";

// Display adapters only: navigation and matching keep the original response.
export type KeywordSearchFailure = "signIn" | "denied" | "timeout" | "proxy" | "failed" | "databaseConfig" | "databaseUnavailable" | "databaseQuery";

const dataSourceFailures = new Map<string, KeywordSearchFailure>([
  ["数据库配置文件不存在", "databaseConfig"],
  ["数据库服务暂不可用，请稍后重试", "databaseUnavailable"],
  ["数据库查询失败", "databaseQuery"],
  ["搜索服务暂不可用，请稍后重试", "failed"],
  ["部分搜索模块暂时不可用，请重试。", "failed"],
  ["搜索模块暂时不可用，请稍后重试。", "failed"],
]);

export function keywordDataSourceFailure(message: string): KeywordSearchFailure | undefined {
  return dataSourceFailures.get(message);
}
const typeKeys = new Map<string, ParseKeys<"common">>([
  ["资产", "portalSearch.scopes.asset"], ["系统", "portalSearch.scopes.system"],
  ["字段", "portalSearch.scopes.field"], ["词根", "portalSearch.scopes.root"],
  ["指标", "portalSearch.scopes.indicator"], ["报表", "portalSearch.scopes.report"],
  ["API", "portalSearch.scopes.api"], ["下游推送", "portalSearch.scopes.downstream"],
  ["码值表", "portalSearch.scopes.codeTable"], ["手工码表管理", "portalSearch.results.manualCodeTables"],
]);

export function searchTypeLabel(label: string, t: TFunction<"common">): string {
  const key = typeKeys.get(label);
  return key ? t(key) : label;
}

// These labels identify static match criteria in the existing API, not their values.
const matchKeys = new Map<string, ParseKeys<"common">>([
  ["字段", "portalSearch.results.labels.field"],
  ["资产表", "portalSearch.results.labels.table"],
  ["资产中文名", "portalSearch.results.labels.tableNameZh"],
  ["主题域", "portalSearch.results.labels.domain"],
  ["主题域编码", "portalSearch.results.labels.domainCode"],
  ["分层", "portalSearch.results.labels.layer"],
  ["负责人", "portalSearch.results.labels.owner"],
  ["描述", "portalSearch.results.labels.description"],
  ["粒度", "portalSearch.results.labels.grain"],
  ["周期", "portalSearch.results.labels.cycle"],
  ["别名扩展", "portalSearch.results.labels.alias"],
  ["同义词扩展", "portalSearch.results.labels.synonym"],
  ["系统简称", "portalSearch.results.labels.systemAbbr"], ["系统名称", "portalSearch.results.labels.systemName"],
  ["系统编码", "portalSearch.results.labels.systemCode"], ["归属部门", "portalSearch.results.labels.department"],
  ["系统描述", "portalSearch.results.labels.systemDescription"], ["主机", "portalSearch.results.labels.host"],
  ["数据库", "portalSearch.results.labels.database"], ["源字段", "portalSearch.results.labels.sourceField"],
  ["字段注释", "portalSearch.results.labels.fieldComment"], ["源表", "portalSearch.results.labels.sourceTable"],
  ["源表中文名", "portalSearch.results.labels.sourceTableZh"], ["目标字段", "portalSearch.results.labels.targetField"],
  ["目标表", "portalSearch.results.labels.targetTable"], ["源系统", "portalSearch.results.labels.sourceSystem"],
  ["源系统编码", "portalSearch.results.labels.sourceSystemCode"], ["词根缩写", "portalSearch.results.labels.rootAbbr"],
  ["英文名", "portalSearch.results.labels.nameEn"], ["中文名", "portalSearch.results.labels.nameZh"],
  ["分类", "portalSearch.results.labels.category"], ["说明", "portalSearch.results.labels.notes"],
  ["指标ID", "portalSearch.results.labels.metricId"], ["指标名称", "portalSearch.results.labels.metricName"],
  ["业务含义", "portalSearch.results.labels.meaning"], ["结果表", "portalSearch.results.labels.resultTable"],
  ["结果字段", "portalSearch.results.labels.resultField"], ["口径", "portalSearch.results.labels.definition"],
  ["口径公式", "portalSearch.results.labels.formula"], ["口径SQL", "portalSearch.results.labels.definitionSql"],
  ["来源表/字段", "portalSearch.results.labels.metricSource"], ["路径", "portalSearch.results.labels.path"],
  ["维护人", "portalSearch.results.labels.maintainer"], ["联系人", "portalSearch.results.labels.contact"],
  ["作业名称", "portalSearch.results.labels.jobName"], ["作业编码", "portalSearch.results.labels.jobCode"],
  ["源路径", "portalSearch.results.labels.sourcePath"], ["源文件名", "portalSearch.results.labels.sourceFile"],
  ["目标路径", "portalSearch.results.labels.targetPath"], ["目标文件名", "portalSearch.results.labels.targetFile"],
  ["作业描述", "portalSearch.results.labels.jobDescription"], ["报表编码", "portalSearch.results.labels.reportCode"],
  ["报表名称", "portalSearch.results.labels.reportName"], ["报表别名", "portalSearch.results.labels.reportAlias"],
  ["报表类型", "portalSearch.results.labels.reportType"], ["用途", "portalSearch.results.labels.purpose"],
  ["API编码", "portalSearch.results.labels.apiCode"], ["API名称", "portalSearch.results.labels.apiName"],
  ["方法", "portalSearch.results.labels.method"], ["表编码", "portalSearch.results.labels.tableCode"],
  ["表名称", "portalSearch.results.labels.tableName"], ["样式", "portalSearch.results.labels.style"],
]);

export function keywordMatchLabel(label: string, t: TFunction<"common">): string {
  const key = matchKeys.get(label);
  return key ? t(key) : label;
}
