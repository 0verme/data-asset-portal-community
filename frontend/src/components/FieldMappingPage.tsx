// Copyright 2025 Jearhe
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

import "./standardsWorkspace.css";
import type { CatalogId } from "../utils/catalogId.ts";
import { mappingErrorMessage } from "./fieldMapping/mappingErrorMessage.ts";
import type { TFunction } from "i18next";
import { Trans, useTranslation } from "react-i18next";
import { useEffect, useMemo, useRef, useState, type ChangeEvent, type Dispatch, type ReactNode, type SetStateAction } from "react";

import {
  FIELD_MAPPING_DEFAULT_PAGE_SIZE,
  FIELD_MAPPING_PAGE_SIZE_OPTIONS,
  getFieldMappingSourceSystems,
  matchesMappingSource,
  getFieldMappingStats,
  getFieldMappings,
  exportFieldMappingCsv,
  getFieldMappingMockExportRows,
  getFieldMappingTables,
  fieldMappingTableIdentityKey,
  type EnrichedFieldMappingRow,
  type FieldMappingQueryParams,
  type FieldMappingStats as FieldMappingStatsData,
  type FieldMappingTableSummary,
} from "../api/fieldMapping.ts";
import { normalizeRemoteReadinessItem } from "../api/moduleReadiness.ts";
import type { ModuleReadinessResult } from "./sidebar/common/moduleReadiness.ts";
import { API_MODE } from "../config/apiMode.ts";
import { MappingInspection, MappingInspectionTrigger } from "./fieldMapping/MappingInspection.tsx";
import { MappingReferences } from "./fieldMapping/MappingReferences.tsx";
import {
  fieldMappingLoadModeValue,
  formatFieldMappingLoadMode,
  hasConfiguredFieldMappingValue,
  isFieldMappingLoadModeKey,
  LOAD_MODE_META,
} from "../api/fieldMappingModel.ts";
import { DEFAULT_MAPPING_ROUTE } from "../config/defaults.ts";
import type { MappingRoute } from "../routing/types.ts";
import { ActionErrorBanner, EmptyState } from "./common/index.ts";
import { FieldMappingFilters, FieldMappingStats } from "./fieldMapping/FieldMappingControls.tsx";
import {
  FieldMappingWideTable,
  type HeaderMeasurement,
} from "./fieldMapping/FieldMappingWideTable.tsx";
import {
  DEFAULT_FILTERS,
  DIMENSION_TABS,
  RULE_TAGS,
  areFieldMappingFiltersEqual,
  buildFieldMappingRequestFilters,
  buildLinkedFilters,
  compareValues,
  downloadCsv,
  downloadCsvContent,
  isLinkedRoute,
  formatSystemLabel,
  getRouteSourceSystemId,
  mappingSourceRoute,
  isTransformRule,
  sortMarker,
  type FieldMappingFilters as FieldMappingFilterState,
  type FieldMappingSort,
} from "./fieldMapping/fieldMappingUtils.ts";
import type { FieldMappingStatsStatus } from "./fieldMapping/fieldMappingStatsState.ts";
import { Icon } from "./ui.tsx";
import { nextTableSort } from "../utils/tableSort.ts";
import { Button, DropdownMenu, TablePagination } from "../ui/index.ts";

type MappingTab = "table" | "field";

type MappingRow = EnrichedFieldMappingRow | FieldMappingTableSummary;
type MappingCellValue = string | number | null | undefined;
type FieldColumnKey =
  | "srcSystem"
  | "srcTable"
  | "srcField"
  | "srcType"
  | "srcComment"
  | "__arrow"
  | "targetLayer"
  | "targetTable"
  | "loadMode"
  | "targetField"
  | "mappingRule";
type FieldBusinessColumnKey = Exclude<FieldColumnKey, "__arrow">;
type TableColumnKey =
  | "srcSystem"
  | "srcTable"
  | "srcTableCn"
  | "targetLayer"
  | "targetTable"
  | "loadMode"
  | "__actions"
  | "mappedCount"
  | "emptyCommentRate";
type MappingColumnKey = FieldColumnKey | TableColumnKey;
type FieldMappingSortState = Omit<FieldMappingSort, "key"> & { key: MappingColumnKey | "" };

interface MappingColumn {
  key: MappingColumnKey;
  csvLabel: string;
  align?: "right" | undefined;
  sortable?: boolean | undefined;
  width?: number | undefined;
}

interface FieldColumn extends MappingColumn {
  key: FieldColumnKey;
  group: "source" | "arrow" | "target";
  cellClassName?: string | undefined;
  title?: ((row: EnrichedFieldMappingRow, t: TFunction<"fieldMapping">) => string) | undefined;
}

interface TableColumn extends MappingColumn {
  key: TableColumnKey;
}

interface MappingTableHeaderProps {
  tab: MappingTab;
  fieldColumns: readonly FieldColumn[];
  orderedTableColumns: readonly TableColumn[];
  sort: FieldMappingSortState;
  onSort: (key: MappingColumnKey) => void;
}

function MappingTableHeader({
  tab,
  fieldColumns,
  orderedTableColumns,
  sort,
  onSort,
}: MappingTableHeaderProps) {
  const { t } = useTranslation("fieldMapping");
  const ariaSort = (key: MappingColumnKey) => sort.key === key
    ? sort.direction === "asc" ? "ascending" : "descending"
    : undefined;
  const fieldGroups = fieldColumns.reduce<Array<{ group: FieldColumn["group"]; columns: FieldColumn[] }>>((groups, column) => {
    const currentGroup = groups.at(-1);
    if (currentGroup?.group === column.group) {
      currentGroup.columns.push(column);
    } else {
      groups.push({ group: column.group, columns: [column] });
    }
    return groups;
  }, []);
  return (
    <thead>
      {tab === "field" ? (
        <tr className="fm-group-head">
          {fieldGroups.map(({ group, columns }) => group === "arrow" ? columns.map((column) => (
            <th key={column.key} rowSpan={2} className="fm-arrow-col" aria-label={t("cells.mappingDirection")}></th>
          )) : (
            <th
              key={`${group}-${columns[0]?.key ?? "empty"}`}
              colSpan={columns.length}
              className={group === "source" ? "fm-group-source" : "fm-group-target"}
            >
              {t(`groups.${group}`)}
            </th>
          ))}
        </tr>
      ) : null}
      <tr>
        {tab === "field" ? fieldColumns.filter(isFieldBusinessColumn).map((column) => (
          <th
            key={column.key}
            aria-sort={ariaSort(column.key)}
            onClick={column.sortable === false ? undefined : () => onSort(column.key)}
          >
            <span>{t(`columns.${column.key}`)}{column.sortable === false ? "" : sortMarker(sort, column.key)}</span>
          </th>
        )) : orderedTableColumns.map((column) => (
          <th
            key={column.key}
            aria-sort={ariaSort(column.key)}
            className={column.align === "right" ? "is-right" : ""}
            onClick={column.sortable === false ? undefined : () => onSort(column.key)}
          >
            <span>{t(`columns.${column.key}`)}{column.sortable === false ? "" : sortMarker(sort, column.key)}</span>
          </th>
        ))}
      </tr>
    </thead>
  );
}

function MappingCellText({ value, className = "" }: { value: string; className?: string }) {
  return (
    <span className={`fm-cell-ellipsis ${className}`.trim()} title={value}>
      {value}
    </span>
  );
}

function renderLoadMode(value: unknown, t: TFunction<"fieldMapping">) {
  const mode = fieldMappingLoadModeValue(value);
  if (isFieldMappingLoadModeKey(mode)) {
    return <span className={`tag ${LOAD_MODE_META[mode].tone}`}>{t(`loadModes.${mode}`)}</span>;
  }
  return (
    <span className="fm-empty" title={mode ? t("cells.unknownModeTitle", { mode }) : undefined}>
      {mode ? t("cells.unknownMode", { mode }) : t("cells.notSet")}
    </span>
  );
}

function renderFieldCell(row: EnrichedFieldMappingRow, key: FieldColumnKey, t: TFunction<"fieldMapping">): ReactNode {
  switch (key) {
    case "srcSystem": {
      const systemLabel = formatSystemLabel(row);
      return (
        <span className="fm-system" title={systemLabel}>
          <span className="fm-dot" aria-hidden="true"></span>
          <span className="fm-cell-ellipsis">{systemLabel}</span>
        </span>
      );
    }
    case "srcTable":
      return <MappingCellText value={String(row.srcTable || "")} className="mono" />;
    case "srcField":
      return <MappingCellText value={String(row.srcField || "")} className="mono" />;
    case "srcType":
      return <MappingCellText value={String(row.srcType || "")} className="mono" />;
    case "srcComment":
      return row.srcComment
        ? <MappingCellText value={row.srcComment} />
        : <span className="fm-empty">{t("cells.notFilled")}</span>;
    case "__arrow":
      return (
        <span
          className={isTransformRule(row.mappingRule || "") ? "fm-arrow is-transform" : "fm-arrow"}
          title={isTransformRule(row.mappingRule || "") ? t("cells.transformRequired", { rule: row.mappingRule }) : t("cells.directMapping")}
        >
          →
        </span>
      );
    case "targetLayer":
      return <MappingCellText value={String(row.targetLayer || "-")} className="mono" />;
    case "targetTable":
      return <MappingCellText value={String(row.targetTable || "")} className="mono" />;
    case "loadMode":
      return renderLoadMode(row.loadMode, t);
    case "targetField":
      return hasConfiguredFieldMappingValue(row.targetField)
        ? <MappingCellText value={String(row.targetField || "").trim()} className="mono" />
        : <span className="fm-empty">{t("cells.pending")}</span>;
    case "mappingRule":
      return (
        <span className={`tag ${RULE_TAGS[row.mappingRule || ""] || "tag-neutral"}`} title={row.mappingRule}>
          {row.mappingRule}
        </span>
      );
  }
  const exhaustive: never = key;
  return exhaustive;
}

const FIELD_COLUMNS: readonly FieldColumn[] = [
  { key: "srcSystem", csvLabel: "源系统", width: 260, group: "source" },
  { key: "srcTable", csvLabel: "源系统表", width: 240, group: "source", cellClassName: "mono fm-cell-ellipsis-cell", title: (row) => String(row.srcTable || "") },
  { key: "srcField", csvLabel: "源字段", width: 180, group: "source", cellClassName: "mono fm-cell-ellipsis-cell", title: (row) => String(row.srcField || "") },
  { key: "srcType", csvLabel: "字段类型", width: 120, group: "source", cellClassName: "fm-muted mono fm-cell-ellipsis-cell", title: (row) => String(row.srcType || "") },
  { key: "srcComment", csvLabel: "字段注释", width: 280, group: "source", cellClassName: "fm-cell-ellipsis-cell", title: (row, t) => row.srcComment || t("cells.notFilled") },
  { key: "__arrow", csvLabel: "", width: 48, group: "arrow", sortable: false, cellClassName: "fm-arrow-cell" },
  { key: "targetLayer", csvLabel: "目标层", width: 90, group: "target", cellClassName: "mono fm-cell-ellipsis-cell", title: (row) => row.targetLayer || "-" },
  { key: "targetTable", csvLabel: "目标表", width: 280, group: "target", cellClassName: "mono fm-cell-ellipsis-cell", title: (row) => String(row.targetTable || "") },
  { key: "loadMode", csvLabel: "入仓方式", width: 110, group: "target" },
  { key: "targetField", csvLabel: "目标字段", width: 180, group: "target", cellClassName: "mono fm-cell-ellipsis-cell", title: (row, t) => row.targetField || t("cells.pending") },
  { key: "mappingRule", csvLabel: "映射规则", width: 180, group: "target" },
];

type FieldBusinessColumn = FieldColumn & { key: FieldBusinessColumnKey };

function isFieldBusinessColumn(column: FieldColumn): column is FieldBusinessColumn {
  return column.key !== "__arrow";
}

const FIELD_CSV_COLUMNS = FIELD_COLUMNS.filter(isFieldBusinessColumn);

function readMappingValue(row: MappingRow, key: MappingColumnKey): MappingCellValue {
  if (!Object.prototype.hasOwnProperty.call(row, key)) return undefined;
  // SAFETY: dynamic keys are restricted to MappingColumn values, and both row contracts expose string/number cells.
  return (row as unknown as Record<string, MappingCellValue>)[key];
}

function sortMappingRows<T extends MappingRow>(rows: readonly T[], sort: FieldMappingSortState): T[] {
  const nextRows = [...rows];
  const sortKey = sort.key;
  if (!sortKey) return nextRows;
  nextRows.sort((left, right) => {
    const result = compareValues(readMappingValue(left, sortKey), readMappingValue(right, sortKey));
    return sort.direction === "asc" ? result : -result;
  });
  return nextRows;
}

function useSourceLabel(source: string, explicitPk: boolean, row: string, selected: string, loading: boolean) {
  const [lookup, setLookup] = useState<{ key: string; label: string | null } | null>(null);
  const key = JSON.stringify([source, explicitPk, selected]);
  if (lookup && lookup.key !== key) setLookup(null);
  const resolved = lookup?.key === key ? lookup.label : undefined;
  // Keep the latest observed name if later filters leave this source empty.
  const label = row || resolved || selected;
  const missing = !label && !loading && source !== "" && resolved === undefined;
  useEffect(() => {
    if (row && source && row !== resolved) {
      setLookup({ key, label: row });
      return;
    }
    if (!missing) return;
    const controller = new AbortController();
    const { signal } = controller;
    const target = explicitPk ? { sourceSystemPk: source } : { sourceSystemId: source };
    void getFieldMappingSourceSystems({ page: 1, pageSize: 1, ...target }, signal)
      .then(({ items }) => {
        if (!signal.aborted) setLookup({ key, label: formatSystemLabel(items[0]) });
      })
      .catch(() => {
        if (!signal.aborted) setLookup({ key, label: null });
      });
    return () => controller.abort();
  }, [missing, source, explicitPk, key, row, resolved]);
  return {
    label: source ? label : "",
    failed: !label && resolved === null,
    retry: () => setLookup(null),
  };
}

const NO_SORT: FieldMappingSortState = { key: "", direction: "asc" };

function pageOnlySort(tab: MappingTab, key: MappingColumnKey | "") {
  return tab === "table" || (API_MODE === "remote" && (key === "targetLayer" || key === "loadMode"));
}

export interface FieldMappingPageProps {
  selectedSource: { id: string; label: string } | null;
  reportReadiness: (value: ModuleReadinessResult | null) => void;
  keyword: string;
  route?: MappingRoute | undefined;
  setRoute: Dispatch<SetStateAction<MappingRoute>>;
  onBackToUpstream: () => void;
  canExport: boolean;
  canReadReferences: boolean;
  canWriteReferences: boolean;
}

export function FieldMappingPage({
  reportReadiness,
  selectedSource,
  keyword,
  route = DEFAULT_MAPPING_ROUTE,
  setRoute,
  onBackToUpstream,
  canExport, canReadReferences, canWriteReferences,
}: FieldMappingPageProps) {
  const { t } = useTranslation("fieldMapping");
  const [inspectedRow, inspect] = useState<EnrichedFieldMappingRow | null>(null);
  const [selectedField, setSelectedField] = useState<CatalogId | null>(null);
  const routeFilters = useMemo(
    () => ({
      sourceSystemId: route.sourceSystemId,
      sourceSystemPk: route.sourceSystemPk,
      upstreamSystemId: route.upstreamSystemId,
      sourceTable: route.sourceTable,
      dwfTable: route.dwfTable,
      tablePk: route.tablePk,
    }),
    [route.sourceSystemId, route.sourceSystemPk, route.upstreamSystemId, route.sourceTable, route.dwfTable, route.tablePk],
  );
  const tab: MappingTab = route.tab === "field" ? "field" : "table";
  const initialFilters = isLinkedRoute(routeFilters)
    ? buildLinkedFilters(routeFilters, "")
    : DEFAULT_FILTERS;
  const [filterOpen, setFilterOpen] = useState(() => !window.matchMedia("(max-width: 767px)").matches);
  const [draftFilters, setDraftFilters] = useState<FieldMappingFilterState>(initialFilters);
  const [filters, setFilters] = useState<FieldMappingFilterState>(initialFilters);
  const [pageSize, setPageSize] = useState(FIELD_MAPPING_DEFAULT_PAGE_SIZE);
  const [page, setPage] = useState(1);
  const [tableOrder, setTableOrder] = useState(NO_SORT);
  const [fieldOrder, setFieldOrder] = useState(NO_SORT);
  const [fieldPageOrder, setFieldPageOrder] = useState(NO_SORT);
  const sort = tab === "table" ? tableOrder : fieldPageOrder.key ? fieldPageOrder : fieldOrder;
  const [stats, setStats] = useState<FieldMappingStatsData | null>(null);
  const [statsLoading, setStatsLoading] = useState(false);
  const [statsRequestKey, setStatsRequestKey] = useState("");
  const [statsError, setStatsError] = useState<Error | null>(null);
  const [statsRetryVersion, setStatsRetryVersion] = useState(0);
  const [fieldRows, setFieldRows] = useState<EnrichedFieldMappingRow[]>([]);
  const [fieldTotal, setFieldTotal] = useState(0);
  const [tableRows, setTableRows] = useState<FieldMappingTableSummary[]>([]);
  const [tableTotal, setTableTotal] = useState(0);
  const [listLoading, setListLoading] = useState(false);
  const [listRequestKey, setListRequestKey] = useState("");
  const [listError, setListError] = useState<Error | null>(null);
  const [listRetryVersion, setListRetryVersion] = useState(0);
  const [exportError, setExportError] = useState<Error | null>(null);
  const routeSourceSystemId = getRouteSourceSystemId(routeFilters);
  // Reconcile route-only constraints before starting either request. A passive
  // effect here sends one request with the previous table key and another without.
  const scope = JSON.stringify(routeFilters);
  const [previous, setPrevious] = useState({ scope, keyword, tab });
  if (previous.scope !== scope || previous.keyword !== keyword || previous.tab !== tab) {
    setPrevious({ scope, keyword, tab });
    setPage(1);
  }
  if (previous.scope !== scope) {
    const nextFilters = buildLinkedFilters(routeFilters);
    const mergeRouteFilters = (current: FieldMappingFilterState) => {
      const merged = {
        ...current,
        sourceSystemId: nextFilters.sourceSystemId,
        tablePk: nextFilters.tablePk,
        ...(nextFilters.srcTable ? { srcTable: nextFilters.srcTable } : {}),
        ...(nextFilters.targetTable ? { targetTable: nextFilters.targetTable } : {}),
      };
      return areFieldMappingFiltersEqual(current, merged) ? current : merged;
    };
    setDraftFilters(mergeRouteFilters);
    setFilters(mergeRouteFilters);
  }
  const requestFilters = useMemo(
    () => buildFieldMappingRequestFilters(filters, routeFilters),
    [filters, routeFilters],
  );
  const baseParams = useMemo<FieldMappingQueryParams>(
    () => ({
      ...requestFilters,
      ...(route.sourceSystemPk
        ? { sourceSystemPk: route.sourceSystemPk, sourceSystemId: "" }
        : { sourceSystemId: requestFilters.sourceSystemId ?? "" }),
      keyword: keyword || "",
    }),
    [requestFilters, route.sourceSystemPk, keyword],
  );
  const fieldSortKey = tab === "field" ? fieldOrder.key : "";
  const fieldSortDirection = tab === "field" ? fieldOrder.direction : "";
  const listParams = useMemo<FieldMappingQueryParams>(
    () => ({
      ...baseParams,
      page,
      pageSize,
      ...(fieldSortKey ? { sortKey: fieldSortKey, sortDirection: fieldSortDirection } : {}),
    }),
    [baseParams, page, pageSize, tab, fieldSortKey, fieldSortDirection],
  );
  const statsQueryKey = JSON.stringify(baseParams);
  const listQueryKey = JSON.stringify([tab, listParams]);

  // Global readiness belongs to this visit. Filters can supersede the cards
  // without discarding the in-flight global result or launching a second scan.
  const globalStats = useRef<ReturnType<typeof getFieldMappingStats> | null>(null);
  useEffect(() => () => { globalStats.current = null; }, [reportReadiness]);

  useEffect(() => {
    let cancelled = false;
    setStatsRequestKey(statsQueryKey);
    setStats(null);
    setStatsLoading(true);
    setStatsError(null);

    const global = !Object.values(baseParams).some(value => String(value ?? "").trim());
    const request = global
      ? globalStats.current ?? getFieldMappingStats(baseParams, true)
      : getFieldMappingStats(baseParams);
    if (global && !globalStats.current) {
      globalStats.current = request;
      const finish = (item?: unknown) => {
        if (globalStats.current !== request) return;
        globalStats.current = null;
        reportReadiness(item && typeof item === "object" && "moduleId" in item && item.moduleId === "mapping"
          ? normalizeRemoteReadinessItem("mapping", item) : null);
      };
      void request.then(result => finish(result.readiness), () => finish());
    } else if (!globalStats.current) {
      reportReadiness(null);
    }

    async function loadStats(): Promise<void> {
      try {
        const nextStats = await request;
        if (cancelled) return;
        setStats(nextStats);
      } catch (loadError: unknown) {
        if (cancelled) return;
        setStats(null);
        setStatsError(loadError instanceof Error ? loadError : new Error());
      } finally {
        if (!cancelled) setStatsLoading(false);
      }
    }

    void loadStats();
    return () => {
      cancelled = true;
    };
  }, [baseParams, statsQueryKey, statsRetryVersion, reportReadiness]);

  useEffect(() => {
    let cancelled = false;
    setListRequestKey(listQueryKey);
    setListLoading(true);
    setListError(null);
    if (tab === "field") {
      setFieldRows([]);
      setFieldTotal(0);
    } else {
      setTableRows([]);
      setTableTotal(0);
    }

    async function loadActiveList(): Promise<void> {
      try {
        if (tab === "field") {
          const nextRows = await getFieldMappings(listParams);
          if (cancelled) return;
          setFieldRows(nextRows.items);
          setFieldTotal(nextRows.total);
          if (nextRows.pageSize !== pageSize) setPageSize(nextRows.pageSize);
          const lastPage = Math.max(1, Math.ceil(nextRows.total / nextRows.pageSize));
          const normalizedPage = Math.min(nextRows.page, lastPage);
          if (normalizedPage !== page) setPage(normalizedPage);
        } else {
          const nextRows = await getFieldMappingTables(listParams);
          if (cancelled) return;
          setTableRows(nextRows.items);
          setTableTotal(nextRows.total);
          if (nextRows.pageSize !== pageSize) setPageSize(nextRows.pageSize);
          const lastPage = Math.max(1, Math.ceil(nextRows.total / nextRows.pageSize));
          const normalizedPage = Math.min(nextRows.page, lastPage);
          if (normalizedPage !== page) setPage(normalizedPage);
        }
      } catch (loadError: unknown) {
        if (cancelled) return;
        setListError(loadError instanceof Error ? loadError : new Error());
      } finally {
        if (!cancelled) setListLoading(false);
      }
    }

    void loadActiveList();
    return () => {
      cancelled = true;
    };
  }, [listParams, listQueryKey, pageSize, page, tab, listRetryVersion]);

  const hasTableKey = Boolean(String(route.tablePk ?? ""));
  const linkedView = Boolean(route.sourceTable || route.dwfTable || hasTableKey);
  const targetOnly = route.dwfTable && !route.sourceTable && !hasTableKey && !routeSourceSystemId;
  const currentStats = statsRequestKey === statsQueryKey ? stats : null;
  const currentStatsError = statsRequestKey === statsQueryKey ? statsError : null;
  const currentStatsLoading = statsLoading || statsRequestKey !== statsQueryKey;
  const displayStatCount = (value: number | undefined): number | string => {
    if (typeof value === "number") return value;
    return currentStatsLoading ? "…" : "—";
  };
  const dimensionTabCounts: Record<MappingTab, number | string> = {
    table: displayStatCount(currentStats?.sourceTableCount),
    field: displayStatCount(currentStats?.fieldCount),
  };
  const statsStatus: FieldMappingStatsStatus = currentStatsError
    ? "error"
    : currentStatsLoading
      ? "loading"
      : currentStats
        ? "ready"
        : "unknown";

  const sortedFieldRows = useMemo(
    () => fieldPageOrder.key ? sortMappingRows(fieldRows, fieldPageOrder) : fieldRows,
    [fieldRows, fieldPageOrder],
  );
  const sortedTableRows = useMemo(
    () => sortMappingRows(tableRows, tableOrder),
    [tableOrder, tableRows],
  );

  const listIsCurrent = listRequestKey === listQueryKey;
  const currentListLoading = listLoading || !listIsCurrent;
  const currentListError = listIsCurrent ? listError : null;
  const totalRows = listIsCurrent ? (tab === "field" ? fieldTotal : tableTotal) : 0;
  const fieldPageRows = tab === "field" && listIsCurrent ? sortedFieldRows : [];
  const tablePageRows = tab === "table" && listIsCurrent ? sortedTableRows : [];
  const firstRow = fieldPageRows[0] ?? tablePageRows[0];
  const explicitPk = !!route.sourceSystemPk;
  const rowMatches = firstRow && matchesMappingSource(
    routeSourceSystemId, firstRow.sourceSystemId ?? firstRow.upstreamSystemId, explicitPk,
  );
  const selected = selectedSource?.id === routeSourceSystemId && (explicitPk || !routeSourceSystemId.startsWith("-"));
  const currentSource = useSourceLabel(
    routeSourceSystemId, explicitPk, rowMatches ? formatSystemLabel(firstRow) : "",
    selected ? selectedSource.label : "", currentListLoading,
  );

  const tableColumns: TableColumn[] = [
    { key: "srcSystem", csvLabel: "源系统", width: 260 },
    { key: "srcTable", csvLabel: "源系统表", width: 240 },
    { key: "srcTableCn", csvLabel: "表中文名", width: 220 },
    { key: "targetLayer", csvLabel: "目标层", width: 90 },
    { key: "targetTable", csvLabel: "目标表", width: 370 },
    { key: "mappedCount", csvLabel: "已映射", align: "right", width: 100 },
    { key: "loadMode", csvLabel: "入仓方式", width: 110 },
    { key: "emptyCommentRate", csvLabel: "空注释率", align: "right", width: 140 },
    { key: "__actions", csvLabel: "", align: "right", sortable: false, width: 150 },
  ];
  // Keep complete CSV columns even when a redundant column is hidden in the table UI.
  const tableCsvColumns = tableColumns.filter((column) => column.key !== "__actions");
  const orderedTableColumnKeys: readonly TableColumnKey[] = [
    "srcSystem",
    "srcTable",
    "srcTableCn",
    "targetTable",
    "loadMode",
    "__actions",
    "mappedCount",
    "emptyCommentRate",
  ];
  const orderedTableColumns = orderedTableColumnKeys.map((key) => tableColumns.find((column) => column.key === key))
    .filter((column): column is TableColumn => Boolean(column));
  const sortableColumns = (tab === "field" ? FIELD_COLUMNS.filter(isFieldBusinessColumn) : orderedTableColumns)
    .filter((column) => column.sortable !== false);
  const sortedColumn = sortableColumns.find((column) => column.key === sort.key);
  const sortLabel = (key: Exclude<MappingColumnKey, "__arrow">, state: FieldMappingSortState) => {
    const pageOnly = pageOnlySort(tab, key);
    const column = t(`columns.${key}`);
    return t(`sort.${state.key ? state.direction : "clear"}`, {
      column: pageOnly ? t("sort.pageColumn", { column }) : column,
    });
  };

  const setDraftValue = (key: keyof FieldMappingFilterState) => (
    event: ChangeEvent<HTMLInputElement | HTMLSelectElement>,
  ) => {
    const value = event.target.value;
    setDraftFilters((current) => ({ ...current, [key]: value }));
  };

  const toggleSort = (key: MappingColumnKey) => {
    if (tab === "table") {
      setTableOrder(current => nextTableSort(current, key));
    } else if (pageOnlySort(tab, key)) {
      setFieldPageOrder(current => nextTableSort(current, key));
    } else {
      setPage(1);
      setFieldPageOrder(NO_SORT);
      setFieldOrder(nextTableSort(sort, key));
    }
  };

  const handleTabChange = (nextTab: MappingTab) => {
    setPage(1);
    setRoute((current) => ({ ...current, tab: nextTab }));
  };

  const handleResetFilters = () => {
    const nextFilters = DEFAULT_FILTERS;
    setDraftFilters(nextFilters);
    setFilters(nextFilters);
    setPageSize(FIELD_MAPPING_DEFAULT_PAGE_SIZE);
    setPage(1);
    if (isLinkedRoute(route)) {
      setRoute((current) => ({ ...DEFAULT_MAPPING_ROUTE, tab: current.tab || tab }));
    }
  };

  const handleClearLinkedFilters = () => {
    const nextFilters = DEFAULT_FILTERS;
    setDraftFilters(nextFilters);
    setFilters(nextFilters);
    setPageSize(FIELD_MAPPING_DEFAULT_PAGE_SIZE);
    setPage(1);
    setRoute((current) => ({ ...DEFAULT_MAPPING_ROUTE, tab: current.tab || tab }));
  };

  const handleViewFieldMapping = (row: FieldMappingTableSummary) => {
    // Keep explicit keys (including padded Unicode digits) distinct from
    // old technical IDs. Only infer the type for an unscoped table row.
    const source = routeSourceSystemId
      ? { sourceSystemId: route.sourceSystemId, sourceSystemPk: route.sourceSystemPk ?? "", upstreamSystemId: route.upstreamSystemId ?? "" }
      : mappingSourceRoute(row.sourceSystemId ?? row.upstreamSystemId);
    setRoute({
      tab: "field",
      ...source,
      sourceTable: row.srcTable || "",
      dwfTable: row.targetTable || "",
      tablePk: row.tablePk ?? "",
    });
  };

  const renderTableCell = (row: FieldMappingTableSummary, column: TableColumn) => {
    if (column.key === "srcSystem") {
      const systemLabel = formatSystemLabel(row);
      return (
        <span className="fm-system" title={systemLabel}>
          <span className="fm-dot" aria-hidden="true"></span>
          <span className="fm-cell-ellipsis">{systemLabel}</span>
        </span>
      );
    }
    if (column.key === "srcTable") return <MappingCellText value={row.srcTable} className="mono" />;
    if (column.key === "srcTableCn") return <MappingCellText value={row.srcTableCn} />;
    if (column.key === "targetTable") return <MappingCellText value={row.targetTable} className="mono" />;
    if (column.key === "loadMode") return renderLoadMode(row.loadMode, t);
    if (column.key === "__actions") {
      return (
        <Button className="btn" variant="secondary" type="button" onClick={() => handleViewFieldMapping(row)}>
          <Icon name="link" size={14} />
          {t("results.viewFieldMapping")}
        </Button>
      );
    }
    if (column.key === "mappedCount") return row.mappedCount;
    if (column.key === "emptyCommentRate") {
      return (
        <div className="fm-coverage">
          <span className="mono">{row.emptyCommentRate}%</span>
          <div className="fm-coverage-bar"><i style={{ width: `${100 - row.emptyCommentRate}%` }} /></div>
        </div>
      );
    }
    return readMappingValue(row, column.key) ?? "";
  };

  const displayCellValue = (row: MappingRow, column: MappingColumn): MappingCellValue => {
    if (column.key === "srcSystem") return formatSystemLabel(row);
    if (column.key === "loadMode") {
      const loadMode = readMappingValue(row, "loadMode");
      return formatFieldMappingLoadMode(loadMode);
    }
    return readMappingValue(row, column.key) ?? "";
  };

  const tableViewWidth = orderedTableColumns.reduce(
    (width, column) => width + (column.width ?? 160),
    0,
  );
  const fieldViewWidth = FIELD_COLUMNS.reduce(
    (width, column) => width + (column.width ?? 160),
    0,
  );
  const tableClassName = tab === "table" ? "is-table-view" : "is-field-view";
  const renderStickyHeader = ({ contentWidth, columnWidths }: HeaderMeasurement) => {
    const measuredWidth = Math.max(contentWidth, columnWidths.reduce((width, value) => width + value, 0));
    return (
      <table
        className={`fm-table ${tableClassName}`}
        style={{ width: measuredWidth, tableLayout: "fixed" }}
      >
        <colgroup>
          {columnWidths.map((width, index) => <col key={index} style={{ width, minWidth: width }} />)}
        </colgroup>
        <MappingTableHeader
          tab={tab}
          fieldColumns={FIELD_COLUMNS}
          orderedTableColumns={orderedTableColumns}
          sort={sort}
          onSort={toggleSort}
        />
      </table>
    );
  };

  const exportCurrentTab = async () => {
    setExportError(null);
    try {
      const exportOrder = tab === "field" ? fieldOrder : tableOrder;
      const exportParams = {
        ...baseParams,
        ...(exportOrder.key ? { sortKey: exportOrder.key, sortDirection: exportOrder.direction } : {}),
      };
      const csv = await exportFieldMappingCsv(tab, exportParams);
      if (csv !== null) {
        downloadCsvContent(
          tab === "field" ? "字段映射_字段视图.csv" : "字段映射_表视图.csv",
          csv,
        );
        return;
      }
      const mockRows = getFieldMappingMockExportRows(tab, exportParams);
      const exportRows = tab === "field" ? mockRows : sortMappingRows(mockRows, tableOrder);
      if (tab === "field") {
        downloadCsv("字段映射_字段视图.csv", [
          FIELD_CSV_COLUMNS.map((item) => item.csvLabel),
          ...exportRows.map((row) => FIELD_CSV_COLUMNS.map((item) => displayCellValue(row, item))),
        ]);
        return;
      }
      downloadCsv("字段映射_表视图.csv", [
        tableCsvColumns.map((item) => item.csvLabel),
        ...exportRows.map((row) => tableCsvColumns.map((item) => displayCellValue(row, item))),
      ]);
    } catch (exportError: unknown) {
      setExportError(exportError instanceof Error ? exportError : new Error());
    }
  };

  return (
    <div className="fm-page">
      <div className="page-head">
        <div>
          <div className="page-title"><Icon name="link" size={20} color="var(--ink-2)" />{t("page.title")}</div>
          <div className="page-sub">{t("page.subtitle")}</div>
        </div>
      </div>
      {exportError ? (
        <ActionErrorBanner message={t("exportError.prefix", { message: mappingErrorMessage(exportError, t) || t("exportError.retry") })} onClose={() => setExportError(null)} />
      ) : null}

      {linkedView || routeSourceSystemId ? (
        <section className="fm-context-bar">
          <div className="fm-context-copy">
            <div className="fm-context-title">{targetOnly
              ? t("context.targetFilter", { name: route.dwfTable })
              : t("context.currentOnly", { source: currentSource.label || t("context.defaultSource") })}</div>
            {linkedView && !targetOnly && <div className="fm-context-sub">
              {tab === "table"
                ? t("context.tableRedirect")
                : t("context.fieldRedirect")}
            </div>}
          </div>
          <div className="fm-context-actions">
            {currentSource.failed && <>
              <span role="alert">{t("context.lookupFailed")}</span>
              <Button className="btn" variant="secondary" type="button" onClick={currentSource.retry}>
                {t("sidebar.retry")}
              </Button>
            </>}
            {linkedView && !targetOnly && <Button className="btn" variant="secondary" type="button" onClick={onBackToUpstream}>
              <Icon name="chevron" size={14} />
              {t("context.back")}
            </Button>}
            <Button className="btn" variant="secondary" type="button" onClick={linkedView ? handleClearLinkedFilters
              : () => setRoute(current => ({ ...current, sourceSystemId: "", sourceSystemPk: "", upstreamSystemId: "" }))}>
              <Icon name="close" size={14} />
              {linkedView ? t("context.clear") : t("context.clearSource")}
            </Button>
          </div>
        </section>
      ) : null}

      <div aria-busy={currentStatsLoading}>
        <FieldMappingStats stats={currentStats} status={statsStatus} />
        {currentStatsError ? (
          <div className="fm-stats-error">
            <ActionErrorBanner title={t("results.statsError")} message={mappingErrorMessage(currentStatsError, t) || t("results.statsFailure")} />
            <Button
              className="btn"
              variant="secondary"
              type="button"
              onClick={() => setStatsRetryVersion((current) => current + 1)}
            >
              {t("results.retryStats")}
            </Button>
          </div>
        ) : null}
      </div>

      <FieldMappingFilters
        open={filterOpen}
        appliedFilters={filters}
        draftFilters={draftFilters}
        onToggle={() => setFilterOpen((current) => !current)}
        onChange={setDraftValue}
        onDiscard={() => setDraftFilters(filters)}
        onRemove={linkedView ? undefined : key => {
          setPage(1);
          setFilters(current => ({ ...current, [key]: "" }));
          // Preserve any unrelated staged edits when clearing an applied filter.
          setDraftFilters(current => ({ ...current, [key]: "" }));
        }}
        onReset={handleResetFilters}
        onApply={() => {
          setPage(1);
          setFilters(draftFilters);
          if (targetOnly && route.dwfTable !== draftFilters.targetTable) {
            setRoute(current => ({ ...current, dwfTable: draftFilters.targetTable }));
          }
        }}
      />

      <section className="fm-card">
        <div className="fm-result-head">
          <div className="fm-tabs">
            {DIMENSION_TABS.map((dimension) => (
              <button
                key={dimension}
                className={tab === dimension ? "active" : ""}
                type="button"
                onClick={() => handleTabChange(dimension)}
              >
                {t(`tabs.${dimension}`)}
                <span>{dimensionTabCounts[dimension]}</span>
              </button>
            ))}
          </div>
          <div className="fm-result-tools">
            <span>
              <Trans t={t} i18nKey="results.count" values={{ count: totalRows }} components={{ total: <b /> }} />
            </span>
            <DropdownMenu>
              <DropdownMenu.Trigger
                render={<Button type="button" className="btn" />}
                aria-label={sortedColumn ? `${t("sort.label")} ${sortLabel(sortedColumn.key, sort)}` : t("sort.label")}
              >
                {t("sort.label")}
                <span className="fm-sort-indicator" aria-hidden="true">
                  {sortedColumn ? sortMarker(sort, sortedColumn.key) : "↕"}
                </span>
              </DropdownMenu.Trigger>
              <DropdownMenu.Content className="fm-sort-menu" align="end" positionMethod="fixed">
                {sortableColumns.map(({ key }) => (
                  <DropdownMenu.Item key={key} onClick={() => toggleSort(key)}>
                    {sortLabel(key, nextTableSort(sort, key))}
                  </DropdownMenu.Item>
                ))}
              </DropdownMenu.Content>
            </DropdownMenu>
            {canExport ? <Button className="btn" variant="secondary" type="button" onClick={exportCurrentTab}>
              <Icon name="download" size={15} />
              {t("results.export")}
            </Button> : null}
          </div>
        </div>

        {currentListLoading ? (
          <div className="state-card" role="status" aria-live="polite">
            <div className="state-spinner" aria-hidden="true"></div>
            <h4>{tab === "field" ? t("results.loadingFields") : t("results.loadingTables")}</h4>
            <p>{t("results.loadingDescription")}</p>
          </div>
        ) : currentListError ? (
          <div className="state-card state-card-error" role="alert">
            <div className="ec"><Icon name="inbox" size={24} /></div>
            <h4>{tab === "field" ? t("results.fieldError") : t("results.tableError")}</h4>
            <p>{mappingErrorMessage(currentListError, t) || t("results.listFailure")}</p>
            <Button
              className="btn"
              variant="secondary"
              type="button"
              onClick={() => setListRetryVersion((current) => current + 1)}
            >
              {t("results.retryList")}
            </Button>
          </div>
        ) : !(tab === "field" ? fieldPageRows : tablePageRows).length ? (
          <EmptyState title={t("results.emptyTitle")} desc={t("results.emptyDescription")} />
        ) : (
          <>
            <FieldMappingWideTable renderStickyHeader={renderStickyHeader}>
              <table
                id="field-mapping-results-table"
                className={`fm-table ${tableClassName}`}
                data-source-column-count={FIELD_COLUMNS.filter((column) => column.group === "source").length}
                style={{
                  width: tab === "table" ? tableViewWidth : fieldViewWidth,
                  tableLayout: "fixed",
                }}
              >
                <colgroup>
                  {(tab === "table" ? orderedTableColumns : FIELD_COLUMNS).map((column) => (
                    <col key={column.key} style={{ width: column.width, minWidth: column.width }} />
                  ))}
                </colgroup>
                <MappingTableHeader
                  tab={tab}
                  fieldColumns={FIELD_COLUMNS}
                  orderedTableColumns={orderedTableColumns}
                  sort={sort}
                  onSort={toggleSort}
                />
                <tbody>
                  {tab === "field" ? fieldPageRows.map((row) => (
                    <tr key={`${row.tablePk ?? fieldMappingTableIdentityKey(row)}-${row.fieldPk ?? row.srcField}-${row.targetField || ""}`}>
                      {FIELD_COLUMNS.map((column) => (
                        <td
                          key={column.key}
                          aria-label={column.key === "srcField" ? row.srcField || t("cells.notFilled") : undefined}
                          className={column.cellClassName ?? ""}
                          title={column.title?.(row, t)}
                        >
                          {column.key === "srcField" ? (
                            <MappingInspectionTrigger field={row.srcField} onClick={() => inspect(row)}>
                              {renderFieldCell(row, column.key, t)}
                            </MappingInspectionTrigger>
                          ) : renderFieldCell(row, column.key, t)}
                          {column.key === "mappingRule" && API_MODE === "remote" && canReadReferences && row.fieldPk != null &&
                            <Button onClick={() => setSelectedField(row.fieldPk!)}>{t("results.references")}</Button>}
                        </td>
                      ))}
                    </tr>
                  )) : tablePageRows.map((row) => (
                    <tr key={row.tablePk ?? fieldMappingTableIdentityKey(row)}>
                      {orderedTableColumns.map((column) => (
                        <td
                          key={column.key}
                          className={[
                            column.key === "srcTable" || column.key === "targetTable" ? "mono" : "",
                            column.key === "mappedCount" ? "mono" : "",
                            column.align === "right" ? "is-right" : "",
                          ].filter(Boolean).join(" ")}
                        >
                          {renderTableCell(row, column)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </FieldMappingWideTable>

          </>
        )}
        {inspectedRow && fieldPageRows.includes(inspectedRow) && <MappingInspection
          row={inspectedRow} close={() => inspect(null)} loadMode={renderLoadMode(inspectedRow.loadMode, t)}
          references={API_MODE === "remote" && canReadReferences && inspectedRow.fieldPk != null ? () => {
            setSelectedField(inspectedRow.fieldPk ?? null);
            inspect(null);
          } : undefined}
        />}
        {selectedField != null && canReadReferences && <MappingReferences key={selectedField} field={selectedField} canWrite={canWriteReferences} close={() => setSelectedField(null)} />}
        <TablePagination
          ariaLabel={t("results.paginationLabel")}
          page={page}
          pageSize={pageSize}
          total={totalRows}
          pageSizeOptions={FIELD_MAPPING_PAGE_SIZE_OPTIONS}
          loading={currentListLoading}
          disabled={Boolean(currentListError) || !listIsCurrent}
          onPageChange={setPage}
          onPageSizeChange={(nextPageSize) => {
            setPage(1);
            setPageSize(nextPageSize);
          }}
        />
      </section>
    </div>
  );
}
