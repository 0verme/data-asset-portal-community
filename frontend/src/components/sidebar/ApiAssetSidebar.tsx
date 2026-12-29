import { useTranslation } from "react-i18next";
import type { Dispatch, SetStateAction } from "react";
import { Button, Input } from "../../ui/index.ts";
import { ApiSystemPager } from "../common/ApiSystemPager.tsx";

import type { UseApiAssetModuleResult } from "../../hooks/useApiAssetModule.ts";
import type { ApiAssetFilter } from "../../routing/types.ts";
import { SidebarActionGroup } from "./common/SidebarActionGroup.tsx";
import { SidebarFilterGroup } from "./common/SidebarFilterGroup.tsx";
import { StatusFilterGroup } from "./common/StatusFilterGroup.tsx";

type RequireLogin = (action: () => void, permission?: string) => boolean;

type FacetOption = {
  value: string;
  count: number;
  label: string;
  abbreviation?: string;
};

export interface ApiAssetSidebarProps {
  apiAsset: UseApiAssetModuleResult;
  filter: ApiAssetFilter;
  setFilter: Dispatch<SetStateAction<ApiAssetFilter>>;
  requireLogin: RequireLogin;
  canEdit?: boolean | undefined;
}

export function ApiAssetSidebar({
  apiAsset,
  filter,
  setFilter,
  requireLogin,
  canEdit = false,
}: ApiAssetSidebarProps) {
  const { t } = useTranslation("apiAsset");
  const isInitialLoading = Boolean(apiAsset.loading) && apiAsset.globalTotal === 0;
  const choices = apiAsset.systemFilter;
  const group = (
    title: string,
    key: keyof ApiAssetFilter,
    allLabel: string,
    items: readonly FacetOption[],
  ) => (
    <SidebarFilterGroup
      title={title}
      controls={key === "downstreamSystemId" && (
        <div className="api-system-filter">
          <Input type="search" aria-label={t("sidebar.search")} placeholder={t("sidebar.placeholder")}
            value={choices.keyword} onChange={(event) => choices.search(event.target.value)} />
          <ApiSystemPager compact choices={choices} />
        </div>
      )}
      loading={isInitialLoading}
      allOption={{
        key: `all-${String(key)}`,
        label: allLabel,
        count: apiAsset.globalTotal,
        active:
          filter[key] === null ||
          filter[key] === undefined ||
          filter[key] === "",
        onClick: () => setFilter((previous) => ({ ...previous, [key]: null })),
      }}
      items={items.map(({ value, count, label, abbreviation }) => ({
        key: value,
        label: key === "downstreamSystemId" ? (
          <span className="api-system-name">
            <span title={label}>{label}</span>
            {abbreviation && <small title={abbreviation}>{abbreviation}</small>}
          </span>
        ) : label,
        count,
        active: String(filter[key]) === String(value),
        onClick: () =>
          setFilter((previous) => ({
            ...previous,
            [key]: previous[key] === value ? null : value,
          })),
      }))}
    />
  );

  return (
    <>
      {apiAsset.error && (
        <Button size="sm" type="button" variant="tertiary" onClick={apiAsset.load}>
          {t("sidebar.retry")}
        </Button>
      )}
      {group(
        t("fields.method"),
        "method",
        t("sidebar.methods"),
        Object.entries(apiAsset.facets.method)
          .sort()
          .map(([value, count]) => ({ value, count, label: value })),
      )}
      {group(
        t("sidebar.system"),
        "downstreamSystemId",
        t("sidebar.systems"),
        choices.items.map((system) => ({
          value: String(system.id),
          count: system.count ?? 0,
          label: system.name,
          abbreviation: system.short_name,
        })),
      )}
      <StatusFilterGroup
        value={filter.status}
        onChange={(status) =>
          setFilter((previous) => ({ ...previous, status }))
        }
        totalCount={apiAsset.globalTotal}
        enabledCount={apiAsset.facets.status["enabled"] || 0}
        disabledCount={apiAsset.facets.status["disabled"] || 0}
        allValue={null}
      />
      <SidebarActionGroup
        actions={
          canEdit
            ? [
                {
                  key: "create-api",
                  label: t("editor.create"),
                  onClick: () => requireLogin(apiAsset.create),
                },
              ]
            : []
        }
      />
    </>
  );
}
