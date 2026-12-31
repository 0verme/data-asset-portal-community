import { AssetPin } from "./app/SessionLibrary.tsx";
import { ChartBar } from "@phosphor-icons/react";
import { MetricDefinitionCompare } from "./MetricDefinitionCompare.tsx";
import "./metricMaintenance.css";
import type { TFunction } from "i18next";
import { Trans, useTranslation } from "react-i18next";
import type { IndicatorSummary } from "../api/indicator.ts";
import type { IndicatorDimensionOption, MockIndicatorItem } from "../data/indicators.ts";
import {
  findIndicatorDimensionOption,
  indicatorDimensionCodeLabel,
  indicatorDimensionLabel,
} from "../data/indicatorDimensions.ts";
import type { IndicatorFilter } from "../routing/types.ts";
import { warehouseReferencePath } from "../utils/catalogId.ts";
import { formatDate, formatDateTime } from "../utils/date.ts";
import { ActionErrorBanner, CardGridView, EmptyState, GroupView, RowActions, StatusBadge, ViewModeSwitcher, WideTableScroll } from "./common/index.ts";
import type { ViewMode } from "./common/ViewModeSwitcher.tsx";
import { Highlight, Icon, initial } from "./ui.tsx";
import { Button } from "../ui/index.ts";
import { useDetailDrawer } from "./common/useDetailDrawer.ts";

function isPresent(value: unknown): boolean {
  return value !== undefined && value !== null && String(value).trim() !== "";
}

function displayValue(value: unknown): string {
  return isPresent(value) ? String(value) : "-";
}

function DimensionBadge({
  dimension,
  dimensionOptions,
}: {
  dimension: string;
  dimensionOptions: readonly IndicatorDimensionOption[];
}) {
  const { t } = useTranslation("indicator");
  const option = findIndicatorDimensionOption(dimensionOptions, dimension);
  // Unknown codes fall back to their own code instead of being hidden as "-".
  const label = option?.label || (dimension ? indicatorDimensionLabel(dimension) : t("list.unassigned"));
  const code = option?.code || indicatorDimensionCodeLabel(dimension);
  return (
    <span className="tag tag-neutral">
      <span className="indicator-dim-code">{code}</span>
      {label}
    </span>
  );
}

interface DetailItemProps {
  label: string;
  value?: unknown;
  type?: "text" | "mono";
  full?: boolean;
  fallback?: boolean;
}

function DetailItem({ label, value, type = "text", full = false, fallback = false }: DetailItemProps) {
  if (!fallback && !isPresent(value)) return null;
  return (
    <div className={`indicator-detail-item${full ? " full" : ""}`}>
      <div className="indicator-detail-label">{label}</div>
      <div className={`indicator-detail-value${type === "mono" ? " mono" : ""}`}>{displayValue(value)}</div>
    </div>
  );
}

interface AdditionalField {
  key: string;
  label: string;
  value: string;
}

function getAdditionalFields(indicator: MockIndicatorItem, t: TFunction<"indicator">): AdditionalField[] {
  const knownKeys = new Set([
    "id",
    "name",
    "meaning",
    "resultTableName",
    "resultFieldName",
    "sourceAssetId",
    "sourceAssetName",
    "sourceAssetQualifiedName",
    "resultFieldId",
    "sources",
    "sourceRelationsStatus",
    "sourceCount",
    "sourceUnknownCount",
    "aggregation",
    "semanticState",
    "dimension",
    "caliber",
    "caliberFormula",
    "caliberSql",
    "path",
    "status",
    "registrar",
    "registeredAt",
  ]);
  const labelMap: Record<string, string> = {
    englishName: t("fields.englishName"),
    enName: t("fields.englishName"),
    tags: t("fields.tags"),
    tag: t("fields.tags"),
    source: t("fields.source"),
    sourceSystem: t("fields.sourceSystem"),
    remark: t("fields.remarks"),
    remarks: t("fields.remarks"),
    createdAt: t("fields.createdAt"),
    updatedAt: t("fields.updatedAt"),
  };

  return Object.entries(indicator)
    .filter(([key, value]) => !knownKeys.has(key) && isPresent(value))
    .map(([key, value]) => ({
      key,
      label: Object.hasOwn(labelMap, key) ? labelMap[key]! : key,
      value: Array.isArray(value)
        ? value.join(t("detail.listSeparator"))
        : key === "createdAt" || key === "updatedAt"
          ? formatDateTime(value)
          : String(value),
    }));
}

export interface MetricDetailDrawerProps {
  indicator: MockIndicatorItem | null;
  open: boolean;
  onClose: () => void;
  dimensionOptions: readonly IndicatorDimensionOption[];
}

export function MetricDetailDrawer({ indicator, open, onClose, dimensionOptions }: MetricDetailDrawerProps) {
  const { t } = useTranslation("indicator");
  const drawer = useDetailDrawer(open && !!indicator, onClose);
  if (!open || !indicator) return null;
  const additionalFields = getAdditionalFields(indicator, t);
  const sourceStatus = indicator.sourceRelationsStatus || (indicator.sources?.length ? "configured" : "unconfigured");
  const sourceStatusLabel = ["configured", "unconfigured", "partial", "unknown"].includes(sourceStatus)
    ? t(`catalog.indicator.sourceStatus.${sourceStatus}`, { ns: "common" })
    : indicator.sourceRelationsStatus;
  const lifecycle = indicator.semanticState || "candidate";
  const lifecycleLabels = {
    candidate: t("catalog.indicator.lifecycle.candidate", { ns: "common" }),
    certified: t("catalog.indicator.lifecycle.certified", { ns: "common" }),
    deprecated: t("catalog.indicator.lifecycle.deprecated", { ns: "common" }),
  };

  return (
    <div className="indicator-detail-shell" role="presentation" onMouseDown={(event) => {
      event.preventDefault();
      onClose();
    }}>
      <aside
        {...drawer}
        className="indicator-detail-drawer metric-detail"
        role="dialog"
        aria-modal="true"
        aria-labelledby="indicator-detail-title"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="indicator-detail-head">
          <div>
            <div className="editor-title">
              <Icon name="eye" size={20} color="var(--ink-2)" />
              <h2 id="indicator-detail-title">{t("detail.title")}</h2>
            </div>
            <div className="editor-sub">{t("detail.subtitle")}</div>
          </div>
          <div className="metric-detail-actions">
            <Button className="btn" variant="secondary" type="button" onClick={onClose} aria-label={t("detail.closeLabel")}>
              <Icon name="close" size={14} />{t("detail.close")}
            </Button>
          </div>
        </div>

        <div className="indicator-detail-body" tabIndex={0} role="region" aria-labelledby="indicator-detail-title">
          <div className="form-card">
            <AssetPin kind="indicator" code={indicator.id} title={indicator.name} />
            <h3><Icon name="hash" size={14} />{t("section.basic")}</h3>
            <div className="indicator-detail-grid">
              <DetailItem label={t("fields.id")} value={indicator.id} type="mono" />
              <DetailItem label={t("fields.name")} value={indicator.name} />
              <DetailItem label={t("fields.registrar")} value={indicator.registrar} />
              <DetailItem label={t("fields.registeredAt")} value={formatDate(indicator.registeredAt)} type="mono" />
            </div>
          </div>

          <div className="form-card">
            <h3><Icon name="layers" size={14} />{t("section.dimensionStatus")}</h3>
            <div className="indicator-detail-grid">
              <div className="indicator-detail-item">
                <div className="indicator-detail-label">{t("fields.dimension")}</div>
                <div className="indicator-detail-value"><DimensionBadge dimension={indicator.dimension} dimensionOptions={dimensionOptions} /></div>
              </div>
              <div className="indicator-detail-item">
                <div className="indicator-detail-label">{t("fields.status")}</div>
                <div className="indicator-detail-value"><StatusBadge status={indicator.status} /></div>
              </div>
              <DetailItem label={t("fields.lifecycle")} value={Object.hasOwn(lifecycleLabels, lifecycle) ? lifecycleLabels[lifecycle as keyof typeof lifecycleLabels] : lifecycle} />
            </div>
          </div>

          <div className="form-card">
            <h3><Icon name="info" size={14} />{t("section.definition")}</h3>
            <div className="indicator-detail-grid">
              <DetailItem label={t("fields.meaning")} value={indicator.meaning} full fallback />
              <div className="indicator-detail-item full">
                <div className="indicator-detail-label">{t("detail.sources")}</div>
                <div className="indicator-detail-value">
                  <div>{indicator.sourceUnknownCount ? t("source.statusCount", { status: sourceStatusLabel, number: indicator.sourceUnknownCount }) : sourceStatusLabel}</div>
                  {(indicator.sources || []).map((source, index) => {
                    const label = [source.qualifiedName || [source.schemaName, source.tableName].filter(Boolean).join("."), source.fieldName].filter(Boolean).join(" · ") || t("source.unknown");
                    const href = source.availability === "available"
                      ? warehouseReferencePath(source.tableName, source.assetId, source.fieldId)
                      : null;
                    return (
                      <div key={`${source.relationId || source.assetId || "unknown"}-${source.fieldId || "table"}-${index}`}>
                        {href ? <a href={href} className="crumb-link" style={{ color: "var(--ink)", textDecoration: "underline" }}>{label}</a> : <span>{t("source.relationUnknown", { name: label })}</span>}
                      </div>
                    );
                  })}
                  {!indicator.sources?.length ? <span>—</span> : null}
                </div>
              </div>
              {!indicator.sources?.length ? <DetailItem label={t("detail.snapshot")} value={[indicator.resultTableName, indicator.resultFieldName].filter(Boolean).join(" · ")} type="mono" fallback /> : null}
              <DetailItem label={t("fields.aggregation")} value={indicator.aggregation} type="mono" fallback />
              <DetailItem label={t("fields.definition")} value={indicator.caliber} fallback />
              <DetailItem label={t("fields.formula")} value={indicator.caliberFormula} type="mono" full fallback />
              <DetailItem label={t("fields.sql")} value={indicator.caliberSql} type="mono" full fallback />
              <DetailItem label={t("fields.path")} value={indicator.path} type="mono" full fallback />
            </div>
          </div>

          {additionalFields.length ? (
            <div className="form-card">
              <h3><Icon name="book" size={14} />{t("section.additional")}</h3>
              <div className="indicator-detail-grid">
                {additionalFields.map((field) => (
                  <DetailItem
                    key={field.key}
                    label={field.label}
                    value={field.value}
                    full={field.value.length > 42}
                  />
                ))}
              </div>
            </div>
          ) : null}
        </div>

        <div className="indicator-detail-foot">
          <Button className="btn" variant="secondary" type="button" onClick={onClose}>
            <Icon name="close" size={14} />{t("detail.close")}
          </Button>
        </div>
      </aside>
    </div>
  );
}

interface IndicatorFilterChip {
  key: "dimension" | "status" | "query";
  label: string;
}

function buildFilterChips(
  filter: IndicatorFilter,
  query: string,
  dimensionOptions: readonly IndicatorDimensionOption[],
  t: TFunction<"indicator">,
): IndicatorFilterChip[] {
  const chips: IndicatorFilterChip[] = [];
  const dimensionMeta = findIndicatorDimensionOption(dimensionOptions, filter.dimension);

  if (filter.dimension !== null) {
    const label = dimensionMeta?.label || (filter.dimension ? indicatorDimensionLabel(filter.dimension) : t("list.unassigned"));
    chips.push({ key: "dimension", label: t("list.dimensionFilter", { value: label }) });
  }
  if (filter.status && filter.status !== "all") {
    const value = filter.status === "enabled" || filter.status === "disabled"
      ? t(`shared.${filter.status}`, { ns: "common" })
      : filter.status;
    chips.push({ key: "status", label: t("list.statusFilter", { value }) });
  }
  if (query) {
    chips.push({ key: "query", label: t("list.searchFilter", { value: query }) });
  }
  return chips;
}

interface IndicatorFilterBarProps {
  filter: IndicatorFilter;
  query: string;
  dimensionOptions: readonly IndicatorDimensionOption[];
  onClearDimension: () => void;
  onClearStatus: () => void;
  onClearQuery: () => void;
  onReset: () => void;
}

function IndicatorFilterBar({ filter, query, dimensionOptions, onClearDimension, onClearStatus, onClearQuery, onReset }: IndicatorFilterBarProps) {
  const { t } = useTranslation("indicator");
  const chips = buildFilterChips(filter, query, dimensionOptions, t);

  if (!chips.length) return null;

  return (
    <div className="filter-bar">
      <span className="fb-label">{t("list.filters")}</span>
      {chips.map((item) => (
        <span key={item.key} className="chip-active">
          {item.label}
          <button
            type="button"
            onClick={
              item.key === "dimension"
                ? onClearDimension
                : item.key === "status"
                  ? onClearStatus
                  : onClearQuery
            }
          >
            <Icon name="close" size={12} />
          </button>
        </span>
      ))}
      <button className="clear-all" type="button" onClick={onReset}>{t("list.clearAll")}</button>
    </div>
  );
}

interface IndicatorTableProps {
  indicators: readonly IndicatorSummary[];
  query: string;
  dimensionOptions: readonly IndicatorDimensionOption[];
  pendingIds?: readonly string[] | undefined;
  canEdit: boolean;
  onView: (indicatorId: string, buttonId?: string) => void;
  onEdit: (indicatorId: string) => void;
  onToggleStatus: (indicator: IndicatorSummary) => void | Promise<unknown>;
}

function IndicatorTable({ indicators, query, dimensionOptions, pendingIds = [], canEdit, onView, onEdit, onToggleStatus }: IndicatorTableProps) {
  const { t } = useTranslation("indicator");
  if (!indicators.length) return <EmptyState title={t("list.empty")} desc={t("list.emptyHint")} />;

  return (
    <div className="tbl-wrap indicator-tbl">
      <WideTableScroll ariaLabel={t("list.table")} className="indicator-wide-scroll">
        <table className="dt mobile-card-table indicator-wide-table">
        <thead>
          <tr>
            <th style={{ width: 148 }}>{t("fields.id")}</th>
            <th>{t("list.nameMeaning")}</th>
            <th style={{ width: 140 }}>{t("list.dimension")}</th>
            <th style={{ width: 250 }}>{t("list.definitionPath")}</th>
            <th style={{ width: 96 }}>{t("fields.status")}</th>
            <th style={{ width: 96 }}>{t("fields.registrar")}</th>
            <th style={{ width: 118 }}>{t("fields.registeredAt")}</th>
            <th style={{ width: 220, textAlign: "right" }}>{t("list.actions")}</th>
          </tr>
        </thead>
        <tbody>
          {indicators.map((item) => {
            const pending = pendingIds.includes(item.id);
            return (
              <tr key={item.id}>
                <td data-label="">
                  <div className="indicator-id-cell">
                    <Icon name="hash" size={14} color="var(--ink-3)" />
                    <span className="indicator-id mono"><Highlight text={item.id} q={query} /></span>
                  </div>
                </td>
                <td data-label={t("fields.meaning")}>
                  <button id={`indicator-name-${encodeURIComponent(item.id)}`} className="indicator-summary-btn" type="button"
                    onClick={(event) => onView(item.id, event.currentTarget.id)}>
                    <span className="indicator-name"><Highlight text={item.name} q={query} /></span>
                    <span className="indicator-meaning"><Highlight text={item.meaning} q={query} /></span>
                  </button>
                </td>
                <td data-label={t("list.dimension")}><DimensionBadge dimension={item.dimension} dimensionOptions={dimensionOptions} /></td>
                <td data-label={t("list.shortDefinitionPath")}>
                  <div>
                    <div className="indicator-caliber"><Highlight text={displayValue(item.caliber)} q={query} /></div>
                    <div className="indicator-path mono"><Highlight text={displayValue(item.path)} q={query} /></div>
                  </div>
                </td>
                <td data-label={t("fields.status")}><StatusBadge status={item.status} /></td>
                <td data-label={t("fields.registrar")}>{item.registrar}</td>
                <td data-label={t("fields.registeredAt")} className="mono indicator-date">{formatDate(item.registeredAt)}</td>
                <td data-label="" className="mobile-card-actions" style={{ textAlign: "right" }}>
                  <RowActions
                    disabled={pending}
                    viewButtonId={`indicator-view-${encodeURIComponent(item.id)}`}
                    onView={(event) => onView(item.id, event.currentTarget.id)}
                    onEdit={canEdit ? () => onEdit(item.id) : undefined}
                    toggle={canEdit ? {
                      enabled: item.status === "enabled",
                      label: item.id,
                      onToggle: () => onToggleStatus(item),
                    } : undefined}
                  />
                </td>
              </tr>
            );
          })}
        </tbody>
        </table>
      </WideTableScroll>
    </div>
  );
}

interface IndicatorCardLayoutProps {
  indicators: readonly IndicatorSummary[];
  query: string;
  dimensionOptions: readonly IndicatorDimensionOption[];
  onView: (indicatorId: string) => void;
}

function IndicatorCardLayout({ indicators, query, dimensionOptions, onView }: IndicatorCardLayoutProps) {
  return (
    <CardGridView
      icon="columns" titleButton
      items={indicators}
      getKey={(item) => item.id}
      onItemClick={(item) => onView(item.id)}
      renderBadges={(item) => (
        <>
          <DimensionBadge dimension={item.dimension} dimensionOptions={dimensionOptions} />
          <StatusBadge status={item.status} />
        </>
      )}
      renderTitle={(item) => <Highlight text={item.name} q={query} />}
      renderSubtitle={(item) => <Highlight text={item.id} q={query} />}
      renderDesc={(item) => item.meaning}
      renderFootLeft={(item) => (
        <div className="t-owner" style={{ fontSize: 12.5 }}>
          <span className="mini-av" style={{ width: 22, height: 22 }}>{initial(item.registrar)}</span>
          <span style={{ color: "var(--ink-2)" }}>{item.registrar}</span>
        </div>
      )}
      renderFootMeta={(item) => (
        <span className="m"><Icon name="info" size={13} />{displayValue(item.caliber)}</span>
      )}
    />
  );
}

interface IndicatorGroupLayoutProps {
  indicators: readonly IndicatorSummary[];
  query: string;
  dimensionOptions: readonly IndicatorDimensionOption[];
  onView: (indicatorId: string) => void;
}

function IndicatorGroupLayout({ indicators, query, dimensionOptions, onView }: IndicatorGroupLayoutProps) {
  const { t } = useTranslation("indicator");
  return (
    <GroupView
      nameButton
      items={indicators}
      getKey={(item) => item.id}
      onItemClick={(item) => onView(item.id)}
      groupBy={(item) => item.dimension}
      groupOrder={dimensionOptions.map((item) => item.value)}
      renderGroupLabel={(dimension) => (
        <DimensionBadge dimension={dimension} dimensionOptions={dimensionOptions} />
      )}
      renderGroupCount={(count) => t("list.count", { count })}
      renderCardName={(item) => <Highlight text={item.id} q={query} />}
      renderCardBody={(item) => (
        <>
          <span><Highlight text={item.name} q={query} /></span>
          <span className="gc-owner">{item.registrar} · {displayValue(item.caliber)}</span>
        </>
      )}
    />
  );
}

export interface IndicatorPageProps {
  indicators: readonly IndicatorSummary[];
  allIndicators: readonly IndicatorSummary[];
  total?: number | undefined;
  overallCount?: number | undefined;
  query: string;
  actionError: string;
  filter: IndicatorFilter;
  view: ViewMode;
  pendingIds: readonly string[];
  dimensionOptions: readonly IndicatorDimensionOption[];
  canEdit?: boolean | undefined;
  detailIndicator: MockIndicatorItem | null;
  onChangeView: (view: ViewMode) => void;
  onNew: () => void;
  onView: (indicatorId: string, buttonId?: string) => void;
  onCloseDetail: () => void;
  onEdit: (indicatorId: string) => void;
  onToggleStatus: (indicator: IndicatorSummary) => void | Promise<unknown>;
  onClearActionError: () => void;
  onClearDimension: () => void;
  onClearStatus: () => void;
  onClearQuery: () => void;
  onResetFilters: () => void;
}

export function IndicatorPage({
  indicators,
  allIndicators,
  total = indicators.length,
  overallCount = allIndicators.length,
  query,
  actionError,
  filter,
  view,
  pendingIds,
  dimensionOptions,
  canEdit = false,
  detailIndicator,
  onChangeView,
  onNew,
  onView,
  onCloseDetail,
  onEdit,
  onToggleStatus,
  onClearActionError,
  onClearDimension,
  onClearStatus,
  onClearQuery,
  onResetFilters,
}: IndicatorPageProps) {
  const { t } = useTranslation("indicator");
  const activeDimension = findIndicatorDimensionOption(dimensionOptions, filter.dimension);

  return (
    <div className="indicator-page" data-metric-page="">
      <div className="page-head">
        <div>
          <div className="page-title"><span className="pt-code"><ChartBar size={17} aria-hidden />{t("list.badge")}</span>{t("list.title")}</div>
          <div className="page-sub">
            <Trans t={t} i18nKey="list.summary" count={total} components={{ b: <b /> }} />
            {dimensionOptions.length ? <Trans t={t} i18nKey="list.dimensions" count={dimensionOptions.length} components={{ b: <b /> }} /> : null}
            {activeDimension ? <Trans t={t} i18nKey="list.currentDimension" values={{ value: activeDimension.label }} components={{ b: <b /> }} /> : null}
            {overallCount !== total ? <Trans t={t} i18nKey="list.total" values={{ value: overallCount }} components={{ b: <b /> }} /> : null}
          </div>
        </div>
        <div className="head-actions">
          <ViewModeSwitcher value={view} onChange={onChangeView} />
          {canEdit ? <Button className="btn primary" variant="primary" type="button" onClick={onNew}>
            <Icon name="plus" size={15} />{t("editor.create")}
          </Button> : null}
        </div>
      </div>

      <IndicatorFilterBar
        filter={filter}
        query={query}
        dimensionOptions={dimensionOptions}
        onClearDimension={onClearDimension}
        onClearStatus={onClearStatus}
        onClearQuery={onClearQuery}
        onReset={onResetFilters}
      />

      <MetricDefinitionCompare indicators={indicators} onView={onView} />
      <ActionErrorBanner message={actionError} onClose={onClearActionError} />

      {view === "list" ? (
        <IndicatorTable
          indicators={indicators}
          query={query}
          dimensionOptions={dimensionOptions}
          pendingIds={pendingIds}
          canEdit={canEdit}
          onView={onView}
          onEdit={onEdit}
          onToggleStatus={onToggleStatus}
        />
      ) : !indicators.length ? (
        <EmptyState title={t("list.empty")} desc={t("list.emptyHint")} />
      ) : view === "card" ? (
        <IndicatorCardLayout
          indicators={indicators}
          query={query}
          dimensionOptions={dimensionOptions}
          onView={onView}
        />
      ) : (
        <IndicatorGroupLayout
          indicators={indicators}
          query={query}
          dimensionOptions={dimensionOptions}
          onView={onView}
        />
      )}

      <MetricDetailDrawer
        open={Boolean(detailIndicator)}
        indicator={detailIndicator}
        dimensionOptions={dimensionOptions}
        onClose={onCloseDetail}
      />
    </div>
  );
}
