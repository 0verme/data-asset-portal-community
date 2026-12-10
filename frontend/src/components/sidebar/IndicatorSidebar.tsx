import { useTranslation } from "react-i18next";
import type { Dispatch, SetStateAction } from "react";

import { DEFAULT_INDICATOR_ROUTE } from "../../config/defaults.ts";
import type { UseIndicatorModuleResult } from "../../hooks/useIndicatorModule.ts";
import type { IndicatorFilter, IndicatorRoute } from "../../routing/types.ts";
import { SidebarActionGroup } from "./common/SidebarActionGroup.tsx";
import { SidebarFilterGroup } from "./common/SidebarFilterGroup.tsx";
import { StatusFilterGroup } from "./common/StatusFilterGroup.tsx";

export interface IndicatorSidebarProps {
  indicator: UseIndicatorModuleResult;
  indicatorFilter: IndicatorFilter;
  setIndicatorFilter: Dispatch<SetStateAction<IndicatorFilter>>;
  setIndicatorRoute: (route: IndicatorRoute) => void;
  canEdit?: boolean | undefined;
}

export function IndicatorSidebar({
  indicator,
  indicatorFilter,
  setIndicatorFilter,
  setIndicatorRoute,
  canEdit = false,
}: IndicatorSidebarProps) {
  const { t } = useTranslation("indicator");
  const { indicatorCount, indicatorFacets, indicatorDimensions, indicatorCreate, indicatorLoading } = indicator;
  const isInitialLoading = Boolean(indicatorLoading) && indicatorCount === 0;

  return (
    <>
      <SidebarFilterGroup
        title={t("fields.dimension")}
        loading={isInitialLoading}
        allOption={{
          key: "all",
          label: t("sidebar.all"),
          count: indicatorCount,
          active: indicatorFilter.dimension === "all",
          onClick: () => {
            setIndicatorFilter((prev) => ({ ...prev, dimension: "all" }));
            setIndicatorRoute(DEFAULT_INDICATOR_ROUTE);
          },
        }}
        items={indicatorDimensions.map((item) => ({
          key: item.value || "__unassigned__",
          active: indicatorFilter.dimension === item.value,
          onClick: () => {
            setIndicatorFilter((prev) => ({
              ...prev,
              dimension: item.value,
            }));
            setIndicatorRoute(DEFAULT_INDICATOR_ROUTE);
          },
          content: (
            <>
              <span className="badge-layer">{item.code}</span>
              {item.label}
              <span className={isInitialLoading ? "count count-skeleton" : "count"}>
                {isInitialLoading ? "…" : indicatorFacets.dimension[item.value] || 0}
              </span>
            </>
          ),
        }))}
      />

      <StatusFilterGroup
        value={indicatorFilter.status}
        allValue="all"
        totalCount={indicatorCount}
        enabledCount={indicatorFacets.status["enabled"] || 0}
        disabledCount={indicatorFacets.status["disabled"] || 0}
        loading={isInitialLoading}
        onChange={(status) => {
          setIndicatorFilter((prev) => ({ ...prev, status: status || "all" }));
          setIndicatorRoute(DEFAULT_INDICATOR_ROUTE);
        }}
      />

      <SidebarActionGroup
        actions={
          canEdit
            ? [
                {
                  key: "create-indicator",
                  label: t("editor.create"),
                  onClick: indicatorCreate,
                },
              ]
            : []
        }
      />
    </>
  );
}
