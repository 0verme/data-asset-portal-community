import { useTranslation } from "react-i18next";
import { manualCodeTableOptions } from "../../utils/manualCodeTableOptions.ts";
import type { UseManualCodeTableModuleResult } from "../../hooks/useManualCodeTableModule.ts";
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
  const { t } = useTranslation("dictionary");
  const { kinds, styles } = manualCodeTableOptions(t);
  const categories = physical ? kinds : styles;
  const facets = module.facets;
  const isInitialLoading = Boolean(module.loading) && facets.styleTotal === 0;
  return (
    <>
      <SidebarFilterGroup
        title={physical ? t("manualCodeTable.sidebar.kind") : t("manualCodeTable.sidebar.style")}
        loading={isInitialLoading}
        allOption={{
          key: "all",
          label: t("manualCodeTable.sidebar.all"),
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
            ? { key: "new", label: physical ? t("manualCodeTable.list.register") : t("manualCodeTable.list.new"), onClick: module.openNew }
            : null,
          canExport
            ? { key: "export", label: t("manualCodeTable.sidebar.export"), onClick: module.exportCsv }
            : null,
        ].filter((action): action is NonNullable<typeof action> =>
          Boolean(action),
        )}
      />
    </>
  );
}
