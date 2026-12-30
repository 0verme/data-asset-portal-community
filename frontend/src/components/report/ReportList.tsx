import { Trans, useTranslation } from "react-i18next";
import type { TFunction } from "i18next";
import type { EnrichedReportItem } from "../../hooks/useReportModule.ts";
import { CardGridView, EmptyState, GroupView, RowActions, StatusBadge, ViewModeSwitcher, WideTableScroll } from "../common/index.ts";
import type { ViewMode } from "../common/ViewModeSwitcher.tsx";
import { Highlight, Icon } from "../ui.tsx";
import { Button } from "../../ui/index.ts";

function relationCountLabel(t: TFunction<"report">, active: number, unknown: number, status: string | undefined): string {
  if (status === "unconfigured") return t("references.unconfigured");
  if (active === 0 && unknown > 0) return t("references.unknown", { unknown });
  return unknown > 0 ? t("references.withUnknown", { active, unknown }) : String(active);
}

interface ReportCardLayoutProps {
  reports: readonly EnrichedReportItem[];
  query: string;
  onView: (code: string, buttonId?: string) => void;
  onEdit: (code: string) => void;
  canEdit: boolean;
}

function ReportCardLayout({ reports, query, onView, onEdit, canEdit }: ReportCardLayoutProps) {
  const { t } = useTranslation("report");
  return <CardGridView
    icon="file" titleButton
    items={reports}
    getKey={(item) => item.code}
    onItemClick={(item) => onView(item.code)}
    renderBadges={(item) => <><span className="tag tag-neutral">{item.type || t("list.uncategorized")}</span><StatusBadge status={item.status} /></>}
    renderTitle={(item) => <Highlight text={item.name} q={query} />}
    renderSubtitle={(item) => <Highlight text={item.code} q={query} />}
    renderDesc={(item) => item.purpose || t("list.noPurpose")}
    renderFootLeft={(item) => <span className="t-owner">{item.ownerDept || t("list.noDepartment")}</span>}
    renderFootMeta={(item) => <>
      <span className="m">
        <Icon name="table" size={13} />
        <Trans t={t} i18nKey="references.tableCount" components={{ b: <b /> }}
          values={{ summary: relationCountLabel(t, item.relatedTableCount, item.relatedTableUnknownCount, item.relatedTablesStatus) }} />
      </span>
      <span className="m">
        <Icon name="info" size={13} />
        <Trans t={t} i18nKey="references.indicatorCount" components={{ b: <b /> }}
          values={{ summary: relationCountLabel(t, item.relatedIndicatorCount, item.relatedIndicatorUnknownCount, item.relatedIndicatorsStatus) }} />
      </span>
    </>}
    renderFootActions={(item) => (
      <RowActions
        viewButtonId={`report-card-view-${encodeURIComponent(item.code)}`}
        onView={(event) => onView(item.code, event.currentTarget.id)}
        onEdit={canEdit ? () => onEdit(item.code) : undefined}
      />
    )}
  />;
}

interface ReportGroupLayoutProps {
  reports: readonly EnrichedReportItem[];
  query: string;
  onView: (code: string) => void;
}

function ReportGroupLayout({ reports, query, onView }: ReportGroupLayoutProps) {
  const { t } = useTranslation("report");
  return <GroupView
    nameButton
    items={reports}
    getKey={(item) => item.code}
    onItemClick={(item) => onView(item.code)}
    groupBy={(item) => item.type || ""}
    renderGroupLabel={(type) => <span className="tag tag-neutral">{type || t("list.uncategorized")}</span>}
    renderGroupCount={(count) => t("list.groupCount", { count })}
    renderCardName={(item) => <Highlight text={item.code} q={query} />}
    renderCardBody={(item) => <><span><Highlight text={item.name} q={query} /></span><span className="gc-owner">{item.ownerDept || t("list.noDepartment")}</span></>}
  />;
}

export interface ReportListProps {
  reports: readonly EnrichedReportItem[];
  total?: number | undefined;
  query: string;
  view: ViewMode;
  onChangeView: (view: ViewMode) => void;
  onView: (code: string, buttonId?: string) => void;
  onEdit: (code: string) => void;
  onNew: () => void;
  canEdit?: boolean | undefined;
}

export function ReportList({ reports, total = reports.length, query, view, onChangeView, onView, onEdit, onNew, canEdit = false }: ReportListProps) {
  const { t } = useTranslation("report");
  return (
    <div className="indicator-page">
      <div className="page-head">
        <div>
          <div className="page-title"><span className="pt-code">{t("list.badge")}</span>{t("list.title")}</div>
          <div className="page-sub">
            <Trans t={t} i18nKey="list.count" count={total} components={{ b: <b /> }} />{query ? t("list.match", { query }) : null}
          </div>
        </div>
        <div className="head-actions"><ViewModeSwitcher value={view} onChange={onChangeView} />{canEdit ? <Button className="btn primary" variant="primary" type="button" onClick={onNew}><Icon name="plus" size={15} />{t("list.add")}</Button> : null}</div>
      </div>

      {!reports.length ? <EmptyState title={query ? t("list.noMatch") : t("list.empty")} /> : view === "list" ? <div className="tbl-wrap indicator-tbl">
        <WideTableScroll ariaLabel={t("list.table")} className="report-wide-scroll">
          <table className="dt mobile-card-table report-wide-table">
          <thead>
            <tr>
              <th style={{ width: 150 }}>{t("field.code")}</th>
              <th>{t("list.namePurpose")}</th>
              <th style={{ width: 120 }}>{t("list.type")}</th>
              <th style={{ width: 120 }}>{t("field.department")}</th>
              <th style={{ width: 92 }}>{t("field.status")}</th>
              <th style={{ width: 130 }}>{t("section.references")}</th>
              <th style={{ width: 190, textAlign: "right" }}>{t("list.actions")}</th>
            </tr>
          </thead>
          <tbody>
            {reports.map((item) => (
              <tr key={item.code}>
                <td data-label="">
                  <button id={`report-code-${encodeURIComponent(item.code)}`} className="indicator-summary-btn" type="button"
                    onClick={(event) => onView(item.code, event.currentTarget.id)}>
                    <span className="indicator-id mono"><Highlight text={item.code} q={query} /></span>
                  </button>
                </td>
                <td data-label={t("list.mobileNamePurpose")}>
                  <button id={`report-name-${encodeURIComponent(item.code)}`} className="indicator-summary-btn" type="button"
                    onClick={(event) => onView(item.code, event.currentTarget.id)}>
                    <span className="indicator-name"><Highlight text={item.name} q={query} /></span>
                    <span className="indicator-meaning"><Highlight text={item.purpose || t("list.noPurpose")} q={query} /></span>
                  </button>
                </td>
                <td data-label={t("list.type")}>{item.type}</td>
                <td data-label={t("field.department")}>{item.ownerDept}</td>
                <td data-label={t("field.status")}><StatusBadge status={item.status} /></td>
                <td data-label={t("section.references")} className="mono indicator-date">
                  <div>
                    <Trans t={t} i18nKey="references.tableCount" components={{ b: <span /> }}
                      values={{ summary: relationCountLabel(t, item.relatedTableCount, item.relatedTableUnknownCount, item.relatedTablesStatus) }} />
                    {" / "}
                    <Trans t={t} i18nKey="references.indicatorCount" components={{ b: <span /> }}
                      values={{ summary: relationCountLabel(t, item.relatedIndicatorCount, item.relatedIndicatorUnknownCount, item.relatedIndicatorsStatus) }} />
                  </div>
                </td>
                <td data-label="" className="mobile-card-actions" style={{ textAlign: "right" }}>
                  <RowActions
                    viewButtonId={`report-view-${encodeURIComponent(item.code)}`}
                    onView={(event) => onView(item.code, event.currentTarget.id)}
                    onEdit={canEdit ? () => onEdit(item.code) : undefined}
                  />
                </td>
              </tr>
            ))}
          </tbody>
          </table>
        </WideTableScroll>
      </div> : view === "card" ? <ReportCardLayout reports={reports} query={query} onView={onView} onEdit={onEdit} canEdit={canEdit} /> : <ReportGroupLayout reports={reports} query={query} onView={onView} />}
    </div>
  );
}
