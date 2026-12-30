import { useTranslation } from "react-i18next";
import type { ReactNode } from "react";

import type { MockReportItem, RelatedIndicatorSource, RelatedIndicatorSummary, RelatedTableSummary } from "../../data/reports.ts";
import { positiveCatalogId } from "../../utils/catalogId.ts";
import { formatDate, formatDateTime } from "../../utils/date.ts";
import { RowActions, StatusBadge } from "../common/index.ts";
import { Icon } from "../ui.tsx";
import { Button } from "../../ui/index.ts";
import { useDetailDrawer } from "../common/useDetailDrawer.ts";

interface MetaItemProps {
  label: string;
  value: ReactNode;
  mono?: boolean | undefined;
}

function MetaItem({ label, value, mono = false }: MetaItemProps) {
  return (
    <div className="indicator-detail-item">
      <div className="indicator-detail-label">{label}</div>
      <div className={`indicator-detail-value${mono ? " mono" : ""}`}>{value || "-"}</div>
    </div>
  );
}

function referenceText(value: unknown): string {
  return String(value ?? "");
}

function warehouseLink(item: RelatedTableSummary | RelatedIndicatorSource, field?: unknown) {
  const assetId = positiveCatalogId(item.assetId);
  const fieldId = positiveCatalogId(field);
  if (item.availability === "unknown" || !item.tableName || !assetId || (field != null && !fieldId)) return null;
  return `/data-warehouse/${encodeURIComponent(item.tableName)}?assetId=${assetId}${fieldId ? `&fieldId=${fieldId}` : ""}`;
}

interface ReferenceChipsProps<T extends Record<string, unknown>> {
  items: readonly T[];
  itemKey: keyof T;
  labelKey: keyof T;
  mono?: boolean | undefined;
  empty?: string | undefined;
  onRemove?: ((key: string) => void) | undefined;
  getHref?: ((item: T) => string | null) | undefined;
}

function ReferenceChips<T extends Record<string, unknown>>({
  items,
  itemKey,
  labelKey,
  mono = false,
  empty,
  onRemove,
  getHref,
}: ReferenceChipsProps<T>) {
  const { t } = useTranslation("report");
  if (!items.length) {
    return <div className="report-ref-empty">{empty ?? t("references.empty")}</div>;
  }

  return (
    <div className="report-ref-chip-list">
      {items.map((item) => {
        const key = referenceText(item[itemKey]);
        const label = referenceText(item[labelKey]);
        const href = getHref?.(item);
        return (
          <span key={key} className={`tag tag-neutral${mono ? " mono" : ""}`}>
            {href ? <a className="report-ref-chip-text" href={href} style={{ color: "var(--ink)", textDecoration: "underline" }}>{label}</a> : <span className="report-ref-chip-text">{label}</span>}
            {onRemove ? (
              <button
                type="button"
                className="report-ref-chip-remove"
                onClick={() => onRemove(key)}
                aria-label={t("references.remove", { label })}
              >
                <Icon name="close" size={11} />
              </button>
            ) : null}
          </span>
        );
      })}
    </div>
  );
}

export interface ReportDetailDrawerProps {
  report: MockReportItem | null;
  open: boolean;
  onClose: () => void;
  onEdit: (code: string) => void;
  onDelete: (code: string) => void | Promise<unknown>;
  canEdit?: boolean | undefined;
}

export function ReportDetailDrawer({ report, open, onClose, onEdit, onDelete, canEdit = false }: ReportDetailDrawerProps) {
  const { t } = useTranslation("report");
  const drawer = useDetailDrawer(open && !!report, onClose);
  const available = (active: number, unknown: number) => unknown
    ? t("references.availableWithUnknown", { active, unknown })
    : t("references.available", { active });
  if (!open || !report) return null;
  const tableStatus = report.relatedTablesStatus || ((report.relatedTables || []).length ? "configured" : "unconfigured");
  const indicatorStatus = report.relatedIndicatorsStatus || ((report.relatedIndicators || []).length ? "configured" : "unconfigured");
  const tableUnknownCount = Number(report.relatedTableUnknownCount || 0);
  const indicatorUnknownCount = Number(report.relatedIndicatorUnknownCount || 0);
  const tableSummary = tableStatus === "unconfigured" ? t("references.unconfigured") : available(report.relatedTableCount || 0, tableUnknownCount);
  const indicatorSummary = indicatorStatus === "unconfigured" ? t("references.unconfigured") : available(report.relatedIndicatorCount || 0, indicatorUnknownCount);

  return (
    <div className="indicator-detail-shell" role="presentation" onMouseDown={(event) => {
      event.preventDefault();
      onClose();
    }}>
      <aside
        {...drawer}
        className="indicator-detail-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby="report-detail-title"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="indicator-detail-head">
          <div>
            <div className="editor-title">
              <Icon name="file" size={20} color="var(--ink-2)" />
              <h2 id="report-detail-title">{t("detail.title")}</h2>
            </div>
            <div className="editor-sub">{report.code}</div>
          </div>
          <Button className="btn" variant="secondary" type="button" onClick={onClose}>
            <Icon name="close" size={14} />{t("detail.close")}
          </Button>
        </div>

        <div className="indicator-detail-body" tabIndex={0} role="region" aria-labelledby="report-detail-title">
          <div className="form-card">
            <h3><Icon name="info" size={14} />{t("section.basic")}</h3>
            <div className="indicator-detail-grid">
              <MetaItem label={t("field.name")} value={report.name} />
              <MetaItem label={t("field.alias")} value={report.alias} />
              <MetaItem label={t("field.type")} value={report.type} />
              <MetaItem label={t("field.period")} value={report.statPeriod || (report.legacyFreq ? t("detail.legacyPeriod", { value: report.legacyFreq }) : "")} />
              <MetaItem label={t("field.domain")} value={report.domain} />
              <MetaItem label={t("field.caliber")} value={report.statCaliber || report.dateCaliberOther || report.dateCaliber || report.legacyTimeCaliber} />
              <MetaItem label={t("field.delay")} value={report.dataDelay || report.dataTimelinessCustom || report.dataTimeliness || t("detail.notSet")} />
              <MetaItem label={t("field.status")} value={<StatusBadge status={report.status} />} />
              <MetaItem label={t("field.effective")} value={formatDate(report.effectiveDate)} mono />
              <MetaItem label={t("field.expire")} value={report.expireDate ? formatDate(report.expireDate) : t("detail.noExpiry")} mono />
            </div>
          </div>

          <div className="form-card">
            <h3><Icon name="book" size={14} />{t("field.caliber")}</h3>
            <div className="indicator-detail-grid">
              <MetaItem label={t("field.purpose")} value={report.purpose} />
              <MetaItem label={t("field.object")} value={report.statObject} />
              <MetaItem label={t("field.scope")} value={report.businessScopeTags || report.statScope} />
              <MetaItem label={t("field.filter")} value={report.filterCondition} mono />
              <MetaItem label={t("field.rules")} value={report.specialRule} />
            </div>
          </div>

          <div className="form-card">
            <h3><Icon name="link" size={14} />{t("section.references")}</h3>
            <div className="report-detail-section">
              <div className="report-detail-subtitle">{t("references.tableHeading", { summary: tableSummary })}</div>
              <ReferenceChips<RelatedTableSummary>
                items={(report.relatedTables || []).map((item) => ({
                  ...item,
                  refKey: item.assetId != null
                    ? `asset:${item.assetId}`
                    : `table:${String(item.tableName || "")}`,
                  displayName: item.qualifiedName || [item.schemaName, item.tableName].filter(Boolean).join(".")
                    || (item.assetId != null ? "#" + item.assetId : t("references.sourcesUnavailable")),
                }))}
                itemKey="refKey"
                labelKey="displayName"
                mono
                empty={tableStatus === "unconfigured" ? t("references.tablesUnconfigured") : t("references.tablesEmpty")}
                getHref={warehouseLink}
              />
            </div>
            <div className="report-detail-section">
              <div className="report-detail-subtitle">{t("references.indicatorHeading", { summary: indicatorSummary })}</div>
              <ReferenceChips<RelatedIndicatorSummary>
                items={report.relatedIndicators || []}
                itemKey="indicatorId"
                labelKey="indicatorId"
                mono
                empty={indicatorStatus === "unconfigured" ? t("references.indicatorsUnconfigured") : t("references.indicatorsEmpty")}
                getHref={(item) => item.availability === "unknown" || !item.indicatorId
                  ? null
                  : `/indicator-maintenance/${encodeURIComponent(item.indicatorId)}`}
              />
              {(report.relatedIndicators || []).map((indicator) => {
                const sources = indicator.sources || [];
                const sourceStatus = indicator.sourceRelationsStatus || (sources.length ? "configured" : "unconfigured");
                const sourceSummary = sourceStatus === "unconfigured"
                  ? t("references.sourcesUnconfigured")
                  : available(indicator.sourceCount || 0, indicator.sourceUnknownCount || 0);
                const chips = sources.map((source, index) => ({
                  ...source,
                  refKey: source.relationId != null
                    ? `source:${source.relationId}`
                    : `source:${source.assetId || "?"}:${source.fieldId || index}`,
                  displayName: [source.qualifiedName || source.tableName, source.fieldName].filter(Boolean).join("."),
                }));
                return (
                  <div className="report-detail-section" key={indicator.indicatorId}>
                    <div className="report-detail-subtitle">{t("references.sourceHeading", { id: indicator.indicatorId, summary: sourceSummary })}</div>
                    <ReferenceChips<RelatedIndicatorSource & { refKey: string; displayName: string }>
                      items={chips}
                      itemKey="refKey"
                      labelKey="displayName"
                      mono
                      empty={sourceStatus === "unconfigured" ? t("references.sourcesEmpty") : t("references.sourcesUnavailable")}
                      getHref={(item) => warehouseLink(item, item.fieldId)}
                    />
                  </div>
                );
              })}
            </div>
          </div>

          <div className="form-card">
            <h3><Icon name="user" size={14} />{t("section.ownership")}</h3>
            <div className="indicator-detail-grid">
              <MetaItem label={t("field.department")} value={report.ownerDept} />
              <MetaItem label={t("field.owner")} value={report.ownerName} />
              <MetaItem label={t("field.maintainer")} value={report.maintainerName} />
              <MetaItem label={t("field.remark")} value={report.remark} />
              <MetaItem label={t("field.updatedBy")} value={report.updatedBy} />
              <MetaItem label={t("field.updatedAt")} value={formatDateTime(report.updatedAt)} mono />
            </div>
          </div>
        </div>

        {canEdit ? <div className="indicator-detail-foot">
          <RowActions onEdit={() => onEdit(report.code)} />
          <Button className="btn ghost-danger" variant="danger" type="button" onClick={(event) => {
            // WebKit can activate the button without focusing the confirmation opener.
            event.currentTarget.focus({ preventScroll: true });
            void onDelete(report.code);
          }}>
            <Icon name="trash" size={14} />{t("detail.delete")}
          </Button>
        </div> : null}
      </aside>
    </div>
  );
}
