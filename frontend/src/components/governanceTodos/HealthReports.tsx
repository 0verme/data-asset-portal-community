import { useCallback, useLayoutEffect } from "react";
import { useTranslation } from "react-i18next";
import {
  getHealthReport, getHealthReports, type HealthReport, type HealthReportDetail, type ReportQuery,
} from "../../api/governanceTodos.ts";
import { useTodoResource } from "../../hooks/useTodoResource.ts";
import type { TodoDestination } from "../../routing/todoAssetTarget.ts";
import { Badge, Button, Dialog, EmptyState, ErrorState, IconButton, Input, TablePagination } from "../../ui/index.ts";
import { Icon } from "../ui.tsx";
import { HealthAssetLink, HealthRule, HealthTime } from "./HealthDisplay.tsx";
import "./healthReports.css";

export interface ReportSelection extends ReportQuery {
  reportId?: string;
}

interface ReportProps {
  selection: ReportSelection;
  onChange: (selection: ReportSelection) => void;
  onClose: () => void;
  onUnavailable: () => void;
  onOpenTodo: (id: string) => void;
  onOpenAsset: (asset: TodoDestination) => void;
}

function Severity({ level }: { level: HealthReport["severity"] }) {
  const { t } = useTranslation("governanceTodos");
  const tones = { error: "danger", warning: "warning", unknown: "neutral", none: "neutral" } as const;
  return <Badge tone={tones[level]}>{t(`reports.severity.${level}`)}</Badge>;
}

function ReportList({ selection, onChange, onUnavailable }: Pick<ReportProps, "selection" | "onChange" | "onUnavailable">) {
  const { t } = useTranslation("governanceTodos");
  const load = useCallback((signal: AbortSignal) => getHealthReports(selection, signal), [selection]);
  const { data, loading, error, reload } = useTodoResource(load, onUnavailable, selection.q ? 180 : 0);
  useLayoutEffect(() => {
    if (!data) return;
    const page = Math.max(1, Math.ceil(data.total / data.pageSize));
    if (data.page > page) onChange({ ...selection, page });
  }, [data, onChange, selection]);
  return <>
    <div className="todo-row report-tools">
      <Input type="search" maxLength={200} placeholder={t("reports.search")} aria-label={t("reports.search")}
        value={selection.q ?? ""} onChange={event => onChange({ ...selection, page: 1, q: event.target.value })} />
      {(selection.todoId || selection.bindingId) &&
        <Button size="sm" onClick={() => onChange({})}>{t("reports.all")}</Button>}
      <IconButton aria-label={t("action.refresh")} icon={<Icon name="refresh" />} disabled={loading} onClick={reload} />
    </div>
    {loading && <span role="status">{t("detail.loading")}</span>}
    {error && <ErrorState title={t("problem.load")} desc={t(`problem.${error}`)} onRetry={reload} />}
    {data && (data.items.length ? <>
      <ul className="health-report-list">
        {data.items.map(report => <li key={report.id}>
          <div>
            <button type="button" className="todo-link"
              onClick={() => onChange({ ...selection, reportId: report.id })}>{report.title}</button>
            <small>{t(`source.${report.source}`)} · {report.catalogId} · <HealthTime value={report.checkedAt} /></small>
          </div>
          <div className="todo-row">
            <small>{t("reports.summary", { checked: report.checkedCount, issues: report.issueCount })}</small>
            <Severity level={report.severity} />
          </div>
        </li>)}
      </ul>
      <TablePagination ariaLabel={t("reports.title")} page={data.page} pageSize={data.pageSize} total={data.total}
        onPageChange={page => onChange({ ...selection, page })}
        onPageSizeChange={pageSize => onChange({ ...selection, page: 1, pageSize })} />
    </> : <EmptyState title={t("reports.empty")} />)}
  </>;
}

const counts = ["checked", "affected", "issues", "sampled", "unknown", "excluded"] as const;

function Coverage({ rows }: { rows: HealthReportDetail["coverage"] }) {
  const { t } = useTranslation("governanceTodos");
  const checked = rows.filter(row => row.status !== "not_checked" && row.status !== "unauthorized");
  return <section>
    <h3>{t("reports.scope")}</h3>
    <p>{t("reports.scopeHint")}</p>
    {checked.length > 0 && <table className="report-coverage" aria-label={t("reports.scope")}>
      <thead><tr>
        <th scope="col">{t("reports.area")}</th>
        <th scope="col">{t("fields.status")}</th>
        {counts.map(key => <th scope="col" key={key}>{t(`reports.counts.${key}`)}</th>)}
      </tr></thead>
      <tbody>{checked.map(row => <tr key={row.module}>
        <th scope="row">{t(`reports.module.${row.module}`)}</th>
        <td><Badge tone={row.status === "checked" ? "info" : row.status === "partial" ? "warning" : "neutral"}>
          {t(`reports.status.${row.status}`)}
        </Badge></td>
        {counts.map(key => <td key={key} data-label={t(`reports.counts.${key}`)}>{row[key] ?? "—"}</td>)}
      </tr>)}</tbody>
    </table>}
    {(["not_checked", "unauthorized"] as const).map(status => {
      const modules = rows.filter(row => row.status === status).map(row => t(`reports.module.${row.module}`));
      return modules.length > 0 && <p key={status} className="report-unchecked">
        <Badge tone="neutral">{t(`reports.status.${status}`)}</Badge> {modules.join(" · ")}
      </p>;
    })}
  </section>;
}

type Finding = HealthReportDetail["findings"][number];
const kinds = ["catalog_record", "approved_fields", "public_audit", "summary"] as const;

function FindingRow({ item, onChange, onOpenAsset, onOpenTodo }:
  Pick<ReportProps, "onChange" | "onOpenAsset" | "onOpenTodo"> & { item: Finding }) {
  const { t } = useTranslation("governanceTodos");
  const { asset, ruleCode, severity, impact, todo } = item;
  const kind = kinds.find(option => option === item.evidenceKind);
  return <article className="report-finding">
    <div className="todo-row">
      {severity && <Severity level={severity} />}
      <h4>{ruleCode ? <HealthRule code={ruleCode} module={asset.module} /> : t("reports.observation")}</h4>
      {ruleCode && <small>{t("reports.occurrences", { number: item.count })}</small>}
    </div>
    <div className="todo-row">
      <HealthAssetLink asset={asset} onOpen={onOpenAsset} />
      <Button size="sm" variant="tertiary" onClick={() => onChange({ bindingId: asset.bindingId })}>
        {t("reports.assetHistory")}
      </Button>
    </div>
    <dl>
      <div><dt>{t("reports.evidence")}</dt><dd>
        {kind ? t(`reports.kind.${kind}`) : item.evidenceKind}
        {item.missingFields.length > 0 && <> · {t("reports.missing")} <code>{item.missingFields.join(", ")}</code></>}
      </dd></div>
      <div><dt>{t("reports.impact")}</dt><dd>
        {t(`reports.boundary.${impact.coverage}`)}
        {impact.downstreamCount !== null && <> · {t("reports.downstream", { number: impact.downstreamCount })}</>}
        {impact.truncated && <> · <Badge tone="warning">{t("reports.truncated")}</Badge></>}
        {impact.snapshotId && <small>{t("reports.snapshot")} <code>{impact.snapshotId}</code></small>}
      </dd></div>
      <div><dt>{t("reports.advice")}</dt><dd>{item.recommendation || t("detail.noValue")}</dd></div>
      {todo && <div><dt>{t("title")}</dt><dd className="todo-row">
        <Badge tone={todo.deleted ? "danger" : "neutral"}>
          {todo.deleted ? t("detail.deleted") : t(`status.${todo.status}`)}
        </Badge>
        <Button size="sm" onClick={() => onOpenTodo(todo.id)}>{t("reports.openTodo")}<Icon name="arrow" size={14} /></Button>
      </dd></div>}
    </dl>
  </article>;
}

function ReportDetail({ reportId, onChange, onUnavailable, onOpenTodo, onOpenAsset, selection }:
  Omit<ReportProps, "onClose"> & { reportId: string }) {
  const { t } = useTranslation("governanceTodos");
  const load = useCallback((signal: AbortSignal) => getHealthReport(reportId, signal), [reportId]);
  const { data, loading, error, reload } = useTodoResource(load, onUnavailable);
  return <>
    <div className="todo-row report-tools">
      <Button size="sm" onClick={() => onChange(selection)}>{t("reports.back")}</Button>
      <IconButton aria-label={t("action.refresh")} icon={<Icon name="refresh" />} disabled={loading} onClick={reload} />
    </div>
    {loading && <span role="status">{t("detail.loading")}</span>}
    {error && <ErrorState title={t("problem.load")} desc={t(`problem.${error}`)} onRetry={reload} />}
    {data && <>
      <header>
        <div className="todo-row"><Severity level={data.severity} />
          <small>{t(`source.${data.source}`)} · {t("reports.checkedAt")} <HealthTime value={data.checkedAt} /></small>
        </div>
        <h2>{data.title}</h2>
        <p>{data.summary}</p>
        <dl className="todo-facts">
          <div><dt>{t("reports.catalog")}</dt><dd>{data.catalogId}</dd></div>
          <div><dt>{t("reports.policy")}</dt><dd>{data.policyRevision}</dd></div>
          <div><dt>{t("reports.results")}</dt><dd>
            {t("reports.summary", { checked: data.checkedCount, issues: data.issueCount })}
          </dd></div>
        </dl>
      </header>
      <Coverage rows={data.coverage} />
      <h3>{t("reports.findings")}</h3>
      {data.findings.map(item => <FindingRow key={item.position} item={item} onChange={onChange}
        onOpenTodo={onOpenTodo} onOpenAsset={onOpenAsset} />)}
    </>}
  </>;
}

export function HealthReports({ selection, onClose, ...actions }: ReportProps) {
  const { t } = useTranslation("governanceTodos");
  const { reportId, ...filters } = selection;
  const title = reportId ? "reports.detail" : filters.todoId ? "reports.todoHistory"
    : filters.bindingId ? "reports.assetHistory" : "reports.title";
  return <Dialog open size="xl" title={t(title)} className="todo-modal health-reports"
    onOpenChange={open => !open && onClose()}
    titleAction={<IconButton variant="tertiary" aria-label={t("action.close")} icon={<Icon name="close" />} onClick={onClose} />}>
    <div className="todo-detail" key={reportId ?? "list"}>
      {reportId ? <ReportDetail reportId={reportId} selection={filters} {...actions} /> :
        <ReportList selection={selection} onChange={actions.onChange} onUnavailable={actions.onUnavailable} />}
    </div>
  </Dialog>;
}
