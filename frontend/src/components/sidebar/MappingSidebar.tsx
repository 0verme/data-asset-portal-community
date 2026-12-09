import { useTranslation } from "react-i18next";
import { useEffect, useMemo, useState } from "react";

import {
  getFieldMappingSourceSystems,
  type FieldMappingSourceSystemOption,
} from "../../api/fieldMapping.ts";
import type { MappingRoute } from "../../routing/types.ts";
import { Button, Input } from "../../ui/index.ts";
import { Icon } from "../ui.tsx";
import { mappingErrorMessage } from "../fieldMapping/mappingErrorMessage.ts";
import { formatSystemLabel, getRouteSourceSystemId } from "../fieldMapping/fieldMappingUtils.ts";

interface MappingSidebarProps {
  catalogAccessReady: boolean;
  route: MappingRoute;
  setRoute: (value: MappingRoute | ((current: MappingRoute) => MappingRoute)) => void;
}

function sourceSystemName(system: FieldMappingSourceSystemOption): string {
  return String(system.name || system.systemName || "").trim();
}

function sourceSystemCode(system: FieldMappingSourceSystemOption): string {
  return String(system.systemCode || system.systemAbbr || "").trim();
}

export function MappingSidebar({ catalogAccessReady, route, setRoute }: MappingSidebarProps) {
  const { t } = useTranslation("fieldMapping");
  const [sourceSystems, setSourceSystems] = useState<FieldMappingSourceSystemOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<Error | null>(null);
  const [retryVersion, setRetryVersion] = useState(0);
  const [search, setSearch] = useState("");
  const [expanded, setExpanded] = useState(true);

  useEffect(() => {
    let cancelled = false;
    if (!catalogAccessReady) {
      setSourceSystems([]);
      setLoading(false);
      setLoadError(null);
      return () => {
        cancelled = true;
      };
    }

    setLoading(true);
    setLoadError(null);

    async function loadSourceSystems(): Promise<void> {
      try {
        const items = await getFieldMappingSourceSystems();
        if (cancelled) return;
        setSourceSystems(items);
      } catch (error) {
        if (cancelled) return;
        setSourceSystems([]);
        setLoadError(error instanceof Error ? error : new Error());
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void loadSourceSystems();
    return () => {
      cancelled = true;
    };
  }, [catalogAccessReady, retryVersion]);

  const filteredSystems = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    if (!query) return sourceSystems;
    return sourceSystems.filter((system) => (
      `${sourceSystemName(system)} ${sourceSystemCode(system)}`
        .toLocaleLowerCase()
        .includes(query)
    ));
  }, [search, sourceSystems]);

  const selectedSourceSystemId = String(getRouteSourceSystemId(route) || "");
  const selectSourceSystem = (sourceSystemId: string) => {
    setRoute((current) => {
      const currentSourceSystemId = String(getRouteSourceSystemId(current) || "");
      const hasRouteTableFilter = Boolean(current.sourceTable || current.dwfTable || current.tablePk);
      if (currentSourceSystemId === sourceSystemId && !hasRouteTableFilter) return current;
      return {
        ...current,
        sourceSystemId,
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
            value={search}
            onChange={(event) => setSearch(event.target.value)}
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
                  onClick={() => setRetryVersion((current) => current + 1)}
                >
                  {t("sidebar.retry")}
                </Button>
              </div>
            ) : sourceSystems.length === 0 ? (
              <div className="mapping-system-state">{t("sidebar.empty")}</div>
            ) : filteredSystems.length === 0 ? (
              <div className="mapping-system-state">{t("sidebar.noMatch")}</div>
            ) : filteredSystems.map((system) => {
              const sourceSystemId = String(system.sourceSystemId ?? system.id ?? system.upstreamSystemId);
              const name = sourceSystemName(system) || sourceSystemCode(system);
              const code = sourceSystemCode(system);
              const label = formatSystemLabel(system);
              const selected = selectedSourceSystemId === sourceSystemId;
              return (
                <button
                  key={sourceSystemId}
                  className={`side-item mapping-system-item${selected ? " active" : ""}`}
                  type="button"
                  aria-label={label}
                  data-sidebar-dismiss
                  aria-pressed={selected}
                  title={label}
                  onClick={() => selectSourceSystem(sourceSystemId)}
                >
                  <span className="mapping-system-name" title={name}>{name}</span>
                  {code ? <span className="mapping-system-code">{code}</span> : null}
                </button>
              );
            })}
          </nav>
        </>
      ) : null}
    </section>
  );
}
