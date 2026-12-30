import { useTranslation } from "react-i18next";
import { useState } from "react";

import { decimalMappingSource, getFieldMappingSourceSystems } from "../../api/fieldMapping.ts";
import { usePagedOptions, type OptionQuery } from "../../hooks/usePagedOptions.ts";
import type { MappingRoute } from "../../routing/types.ts";
import { Button, IconButton, Input } from "../../ui/index.ts";
import { Icon } from "../ui.tsx";
import { mappingErrorMessage } from "../fieldMapping/mappingErrorMessage.ts";
import { formatSystemLabel, getRouteSourceSystemId, mappingSourceRoute } from "../fieldMapping/fieldMappingUtils.ts";

interface MappingSidebarProps {
  catalogAccessReady: boolean;
  route: MappingRoute;
  onSelect: (id: string, label: string) => void;
  setRoute: (value: MappingRoute | ((current: MappingRoute) => MappingRoute)) => void;
}

async function loadSources({ keyword, page, pageSize }: OptionQuery, signal: AbortSignal) {
  const result = await getFieldMappingSourceSystems({ page, pageSize, keyword: keyword.trim() }, signal);
  return { ...result, selected: null };
}

export function MappingSidebar({ catalogAccessReady, route, setRoute, onSelect }: MappingSidebarProps) {
  const { t } = useTranslation("fieldMapping");
  const [expanded, setExpanded] = useState(true);
  // Route changes only affect the highlighted row, never the page of choices.
  const options = usePagedOptions({
    active: catalogAccessReady, load: loadSources, identify: item => String(item.sourceSystemId), selectedId: "",
  });
  const { items, keyword, page, lastPages: pages, lastTotal: total, loading, error: loadError } = options;
  const selectedSourceSystemId = getRouteSourceSystemId(route);
  const selectedKey = decimalMappingSource(selectedSourceSystemId, !!route.sourceSystemPk);
  const selectSourceSystem = (sourceSystemId: string, label = "") => {
    onSelect(sourceSystemId, label);
    setRoute((current) => {
      const selected = mappingSourceRoute(sourceSystemId);
      const hasRouteTableFilter = Boolean(current.sourceTable || current.dwfTable || String(current.tablePk ?? ""));
      if (getRouteSourceSystemId(current) === sourceSystemId
          && (current.sourceSystemPk ?? "") === selected.sourceSystemPk && !hasRouteTableFilter) return current;
      return {
        ...current,
        ...selected,
        upstreamSystemId: "",
        // A table-detail deep link is narrower than the navigator selection.
        // Keep the visible table-name conditions in the query form, but remove
        // route-only identity constraints when changing the source system.
        sourceTable: "",
        dwfTable: "",
        tablePk: "",
      };
    });
  };

  return (
    <section className="mapping-sidebar side-group" aria-label={t("sidebar.title")}>
      <div className="mapping-sidebar-heading">
        <div className="side-title">{t("sidebar.title")}</div>
        <button
          className="mapping-sidebar-toggle"
          type="button"
          aria-label={expanded ? t("sidebar.collapse") : t("sidebar.expand")}
          aria-expanded={expanded}
          onClick={() => setExpanded((current) => !current)}
        >
          <Icon name="chevron" size={14} />
        </button>
      </div>
      {expanded ? (
        <>
          <Input
            aria-label={t("sidebar.search")}
            className="mapping-sidebar-search"
            type="search"
            value={keyword}
            onChange={(event) => options.search(event.target.value)}
            placeholder={t("sidebar.placeholder")}
          />
          <nav className="mapping-system-list" aria-label={t("sidebar.list")}>
            <button
              className={`side-item mapping-system-item${selectedSourceSystemId ? "" : " active"}`}
              type="button"
              aria-label={t("sidebar.all")}
              data-sidebar-dismiss
              aria-pressed={!selectedSourceSystemId}
              onClick={() => selectSourceSystem("")}
            >
              <span className="mapping-system-name">{t("sidebar.all")}</span>
            </button>
            {!catalogAccessReady ? (
              <div className="mapping-system-state" role="status">{t("sidebar.waiting")}</div>
            ) : loading ? (
              <div className="mapping-system-state" role="status">{t("sidebar.loading")}</div>
            ) : loadError ? (
              <div className="mapping-system-state mapping-system-error" role="alert">
                <div>
                  <span>{t("sidebar.error")}</span>
                  {loadError.message && <div>{mappingErrorMessage(loadError, t)}</div>}
                </div>
                <Button
                  className="mapping-system-retry"
                  variant="tertiary"
                  size="sm"
                  type="button"
                  onClick={options.retry}
                >
                  {t("sidebar.retry")}
                </Button>
              </div>
            ) : items.length === 0 ? (
              <div className="mapping-system-state" role="status">{keyword.trim() ? t("sidebar.noMatch") : t("sidebar.empty")}</div>
            ) : items.map((system) => {
              const sourceSystemId = String(system.sourceSystemId);
              const code = system.systemCode?.trim();
              const name = system.name.trim() || code;
              const label = formatSystemLabel(system);
              const selected = selectedKey === sourceSystemId;
              return (
                <button
                  key={sourceSystemId}
                  className={`side-item mapping-system-item${selected ? " active" : ""}`}
                  type="button"
                  aria-label={label}
                  data-sidebar-dismiss
                  aria-pressed={selected}
                  title={label}
                  onClick={() => selectSourceSystem(sourceSystemId, label)}
                >
                  <span className="mapping-system-name" title={name}>{name}</span>
                  {code ? <span className="mapping-system-code">{code}</span> : null}
                </button>
              );
            })}
          </nav>
          {pages > 1 && (
            <div className="mapping-system-pages">
              <IconButton variant="tertiary" size="sm" type="button" aria-label={t("sidebar.previous")}
                icon={<Icon name="chevron" size={15} />} aria-disabled={loading || page <= 1}
                onClick={() => { if (!loading && page > 1) options.setPage(page - 1); }} />
              <span role="status">{t("sidebar.page", { page, pages, total })}</span>
              <IconButton variant="tertiary" size="sm" type="button" aria-label={t("sidebar.next")}
                icon={<Icon name="chevron" size={15} />} aria-disabled={loading || page >= pages}
                onClick={() => { if (!loading && page < pages) options.setPage(page + 1); }} />
            </div>
          )}
        </>
      ) : null}
    </section>
  );
}
