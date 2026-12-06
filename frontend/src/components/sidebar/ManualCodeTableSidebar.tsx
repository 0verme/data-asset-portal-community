import { kinds } from "../../api/manualGovernance.ts";
import type { UseManualCodeTableModuleResult } from "../../hooks/useManualCodeTableModule.ts";
import { MANUAL_CODE_TABLE_STYLES } from "../../hooks/useManualCodeTableModule.ts";
import { SidebarActionGroup } from "./common/SidebarActionGroup.tsx";
import { SidebarFilterGroup } from "./common/SidebarFilterGroup.tsx";
import { StatusFilterGroup } from "./common/StatusFilterGroup.tsx";

export interface ManualCodeTableSidebarProps {
  module: UseManualCodeTableModuleResult;
  canEdit: boolean;
  physical: boolean;
  canExport: boolean;
}

export function ManualCodeTableSidebar({
  module,
  canEdit,
  physical,
  canExport,
}: ManualCodeTableSidebarProps) {
  const categories = physical ? Object.entries({...kinds, LEGACY:"历史码表"}).map(([value,label]) => ({value,label})) : MANUAL_CODE_TABLE_STYLES;
  const facets = module.facets;
  const isInitialLoading = Boolean(module.loading) && facets.styleTotal === 0;
  return (
    <>
      <SidebarFilterGroup
        title={physical ? "治理分类" : "码表样式"}
        loading={isInitialLoading}
        allOption={{
          key: "all",
          label: "全部码表",
          count: facets.styleTotal,
          active: !module.styleFilter,
          onClick: () => module.setStyleFilter(""),
        }}
        items={[
          ...categories.map((style) => ({
            key: style.value,
            label: style.label,
            count: facets.styles[style.value],
            active: module.styleFilter === style.value,
            onClick: () => module.setStyleFilter(style.value),
          })),
        ]}
      />
      <StatusFilterGroup
        value={module.statusFilter}
        allValue=""
        totalCount={facets.statusTotal}
        enabledCount={facets.statuses.enabled}
        disabledCount={facets.statuses.disabled}
        loading={isInitialLoading}
        onChange={(status) => module.setStatusFilter(status || "")}
      />
      <SidebarActionGroup
        actions={[
          canEdit
            ? { key: "new", label: physical ? "登记物理资产" : "新增码值表", onClick: module.openNew }
            : null,
          canExport
            ? { key: "export", label: "导出表名清单", onClick: module.exportCsv }
            : null,
        ].filter((action): action is NonNullable<typeof action> =>
          Boolean(action),
        )}
      />
    </>
  );
}
