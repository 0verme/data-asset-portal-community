import { useTranslation } from "react-i18next";
import { useState, type CSSProperties } from "react";

import type { PublicPushJob, PublicPushSystem } from "../../api/push.ts";
import { getSystemBadgeText } from "../../utils/push.ts";
import { EmptyState, MetaItem, RowActions, StatusBadge, WideTableScroll } from "../common/index.ts";
import { Highlight, Icon } from "../ui.tsx";
import { Button, Input, TablePagination } from "../../ui/index.ts";
import { ProtocolTag } from "./PushSystemList.tsx";
import { PUSH_JOB_TABLE_COLUMNS, type PushJobTableColumn, type PushJobTableColumnKey, type PushJobTableValues, getPushJobTableValues } from "./pushJobTable.ts";
import { isRenameJob } from "./pushUtils.ts";

function renderPushJobCell(
  columnKey: PushJobTableColumnKey,
  job: PublicPushJob,
  values: PushJobTableValues,
  query: string,
  canEdit: boolean,
  onEditJob: (jobId: string) => void,
) {
  switch (columnKey) {
    case "job":
      return (
        <div className="job-row-name">
          <Button type="button" variant="tertiary" className="jn push-open"><Highlight text={values.job.name} q={query} /></Button>
          <span className="jf">
            <Highlight text={values.job.sourceFileName} q={query} />
            {isRenameJob(job) ? ` → ${values.job.targetFileName}` : ""}
          </span>
        </div>
      );
    case "frequency":
      return <span className="freq-cell"><Icon name="clock" size={13} color="var(--ink-3)" />{values.frequency}</span>;
    case "status":
      return <StatusBadge on={job.enabled} />;
    case "action":
      return <RowActions onEdit={canEdit ? () => onEditJob(job.id) : undefined} />;
    default:
      return null;
  }
}

type TextAlign = NonNullable<CSSProperties["textAlign"]>;

function isTextAlign(value: string | undefined): value is TextAlign {
  return value === "left" || value === "right" || value === "center" || value === "justify";
}

function getColumnStyle(column: PushJobTableColumn): CSSProperties {
  const style: CSSProperties = {};
  if (column.width !== undefined) style.width = column.width;
  if (isTextAlign(column.align)) style.textAlign = column.align;
  return style;
}

export interface PushJobListProps {
  system: PublicPushSystem;
  page: number;
  pageSize: number;
  total: number;
  onPageChange: (page: number) => void;
  onPageSizeChange: (size: number) => void;
  query: string;
  onSearch: (term: string) => void;
  onBack: () => void;
  onOpen: (jobId: string) => void;
  onEditSystem?: (() => void) | undefined;
  onNewJob?: (() => void) | undefined;
  onEditJob?: ((jobId: string) => void) | undefined;
  canEdit?: boolean | undefined;
}

export function PushJobList({
  system,
  page, pageSize, total, onPageChange, onPageSizeChange,
  query,
  onSearch,
  onBack,
  onOpen,
  onEditSystem,
  onNewJob,
  onEditJob = () => undefined,
  canEdit = false,
}: PushJobListProps) {
  const { t } = useTranslation(["push", "common"]);
  const badgeText = getSystemBadgeText(system.abbr);
  const jobs = system.jobs;
  const [draft, setDraft] = useState(query);
  const searchLabel = t("job.search");

  return (
    <div className="push-jobs">
      <div className="crumb">
        <button type="button" className="crumb-link" onClick={onBack}>{t("system.list")}</button>
        <span className="sep"><Icon name="chevron" size={13} /></span>
        <span className="cur">{system.id}</span>
      </div>

      <div className="detail-head">
        <div className="dh-top">
          <div className="push-head-main">
            <div className="sys-logo xl" title={system.abbr || ""}>{badgeText}</div>
            <div>
              <div className="dh-title">
                <span className="push-title">{system.name}</span>
                {system.importanceLevel === "important" ? <span className="tag tag-danger">{t("system.important")}</span> : null}
                <StatusBadge status={system.status} />
              </div>
              <div className="dh-desc" style={{ marginTop: 8 }}>{system.desc}</div>
            </div>
          </div>
          <div className="dh-actions">
            {canEdit && onEditSystem ? <Button className="btn" variant="secondary" type="button" onClick={onEditSystem}><Icon name="edit" size={15} />{t("system.edit")}</Button> : null}
          </div>
        </div>
        <div className="dh-meta">
          <MetaItem label={t("system.protocol")} value={<ProtocolTag protocol={system.protocol} />} />
          {getSystemText(system, "downstreamContact") ? <MetaItem label={t("system.downstreamContact")} value={getSystemText(system, "downstreamContact")} /> : null}
          {getSystemText(system, "dataDeveloperContact") ? <MetaItem label={t("system.dataDeveloperContact")} value={getSystemText(system, "dataDeveloperContact")} /> : null}
          <MetaItem label={t("system.businessDept")} value={system.dept || "—"} />
          {system.importanceLevel === "important" ? (
            <MetaItem label={t("system.deadline")} value={system.latestOutputTime || t("system.unconfigured")} />
          ) : null}
        </div>
      </div>

      <div className="page-head" style={{ marginBottom: 16 }}>
        <div className="page-title push-subtitle">
          <Icon name="upload" size={19} color="var(--ink-2)" />
          {t("job.list")}
          <span className="sub-count">{t("job.total", { count: total })}</span>
        </div>
        {canEdit && onNewJob ? <Button className="btn primary" variant="primary" type="button" onClick={onNewJob}><Icon name="plus" size={15} />{t("job.create")}</Button> : null}
      </div>

      <form
        className="push-job-filter"
        role="search"
        aria-label={searchLabel}
        onSubmit={(event) => { event.preventDefault(); onSearch(draft); }}
      >
        <Input
          type="search"
          aria-label={searchLabel}
          placeholder={searchLabel}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
        />
        <Button variant="secondary" type="submit">{t("common:action.search")}</Button>
        {query || draft ? (
          <Button variant="secondary" type="button" onClick={() => { setDraft(""); onSearch(""); }}>
            {t("common:action.clear")}
          </Button>
        ) : null}
      </form>
      {!jobs.length ? (
        <EmptyState title={t("job.empty")} desc={t("job.emptyHint")} />
      ) : (
        <div className="tbl-wrap">
          <WideTableScroll ariaLabel={t("job.table")} className="push-jobs-wide-scroll">
            <table className="dt mobile-card-table push-job-table push-jobs-wide-table">
            <thead>
              <tr>
                {PUSH_JOB_TABLE_COLUMNS.map((column) => (
                  <th key={column.key} style={getColumnStyle(column)}>{t(column.label)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => {
                const values = getPushJobTableValues(job);
                return (
                  <tr key={job.id} onClick={() => onOpen(job.id)}>
                    {PUSH_JOB_TABLE_COLUMNS.map((column) => (
                      <td
                        key={`${job.id}-${column.key}`}
                        data-label={column.mobileLabel && t(column.mobileLabel)}
                        className={column.className}
                        style={isTextAlign(column.align) ? { textAlign: column.align } : undefined}
                        onClick={column.key === "action" ? (event) => event.stopPropagation() : undefined}
                      >
                        {renderPushJobCell(column.key, job, values, query, canEdit, onEditJob)}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
            </table>
          </WideTableScroll>
        </div>
      )}
      <TablePagination
        ariaLabel={t("job.list")}
        page={page}
        pageSize={pageSize}
        total={total}
        onPageChange={onPageChange}
        onPageSizeChange={onPageSizeChange}
      />
    </div>
  );
}

function getSystemText(
  system: PublicPushSystem,
  key: "downstreamContact" | "dataDeveloperContact",
): string {
  return system[key] || "";
}
