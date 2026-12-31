import type { TFunction } from "i18next";

export const operationLogOptionKeys = {
  "数据仓库": "operationLogUi.warehouse",
  "指标维护": "operationLogUi.indicators",
  "字段映射": "operationLogUi.mapping",
  "上游卸数": "operationLogUi.upstream",
  "下游推送": "operationLogUi.push",
  "词根管理": "operationLogUi.dictionary",
  "报表资产": "operationLogUi.reports",
  "API 资产": "operationLogUi.api",
  "血缘分析": "operationLogUi.lineage",
  "查询": "operationLogUi.query",
  "新增": "operationLogUi.create",
  "编辑": "operationLogUi.edit",
  "启用": "operationLogUi.enable",
  "禁用": "operationLogUi.disable",
  "导出": "operationLogUi.export",
  "导入": "operationLogUi.import",
} as const;

export function operationLogStatusLabel(t: TFunction<"common">, status: string, fallback = status): string {
  if (status === "success") return t("operationLogUi.success");
  if (status === "failure" || status === "failed" || status === "fail") return t("operationLogUi.failed");
  return fallback || "-";
}
