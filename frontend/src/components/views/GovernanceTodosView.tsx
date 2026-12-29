import { useCallback, useLayoutEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  exportTodos, getTodos, type Todo, type TodoList, type TodoQuery,
} from "../../api/governanceTodos.ts";
import { useTodoMutation, useTodoResource } from "../../hooks/useTodoResource.ts";
import type { TodoDestination } from "../../routing/todoAssetTarget.ts";
import {
  Badge, Button, Checkbox, EmptyState, ErrorState, IconButton, LoadingState, Select, TablePagination, Tabs, toast,
} from "../../ui/index.ts";
import { formatDateTime } from "../../utils/date.ts";
import { WideTableScroll } from "../common/index.ts";
import { HealthReports, type ReportSelection } from "../governanceTodos/HealthReports.tsx";
import { assetTypes, priorities, sorts, statuses, views, type TodoAccess } from "../governanceTodos/model.ts";
import { PriorityBadge, StatusBadge, TodoDetail } from "../governanceTodos/TodoDetail.tsx";
import { TodoBatchDialog, TodoEditor } from "../governanceTodos/TodoEditor.tsx";
import { AssigneePicker } from "../governanceTodos/TodoPickers.tsx";
import { Highlight, Icon } from "../ui.tsx";
import "../governanceTodos/todos.css";

interface ViewProps extends TodoAccess {
  canReadReports: boolean;
  query: string;
  setQuery: (q: string) => void;
  onOpenAsset: (asset: TodoDestination) => void;
}

type Filters = Required<TodoQuery>;
const defaults: Filters = {
  q: "", status: "", assignee: "", unassigned: false, priority: "", assetType: "", view: "all",
  sort: "updatedAt", order: "desc", page: 1, pageSize: 20,
};

interface ToolbarProps {
  filters: Filters;
  update: (patch: TodoQuery) => void;
  reset: () => void;
  onUnavailable: () => void;
}

function Toolbar({ filters, update, reset, onUnavailable }: ToolbarProps) {
  const { t } = useTranslation("governanceTodos");
  const asc = filters.order === "asc";
  return (
    <div className="todo-row todo-filters">
      <Select<Filters["status"]> value={filters.status} aria-label={t("fields.status")}
        items={[{ value: "", label: t("list.status") }, ...statuses.map(value => ({ value, label: t(`status.${value}`) }))]}
        onValueChange={value => update({ status: value ?? "" })} />
      <Select<Filters["priority"]> value={filters.priority} aria-label={t("fields.priority")}
        items={[{ value: "", label: t("list.priority") }, ...priorities.map(value => ({ value, label: t(`priority.${value}`) }))]}
        onValueChange={value => update({ priority: value ?? "" })} />
      <AssigneePicker filter onUnavailable={onUnavailable} value={filters.unassigned ? null : filters.assignee}
        onChange={value => update({ assignee: value ?? "", unassigned: value === null })} />
      <Select<Filters["assetType"]> value={filters.assetType} aria-label={t("fields.assetType")}
        items={[{ value: "", label: t("list.assetType") }, ...assetTypes.map(value => ({ value, label: t(`assetType.${value}`) }))]}
        onValueChange={value => update({ assetType: value ?? "" })} />
      <Button variant="tertiary" size="sm" onClick={reset}>{t("action.reset")}</Button>
      <div className="todo-sort">
        <Select<Filters["sort"]> value={filters.sort} aria-label={t("list.sort")}
          items={sorts.map(value => ({ value, label: t("list.sortBy", { label: t(`fields.${value}`) }) }))}
          onValueChange={value => value && update({ sort: value })} />
        <IconButton icon={<Icon name={asc ? "up" : "down"} />} aria-label={t(asc ? "list.desc" : "list.asc")}
          onClick={() => update({ order: asc ? "desc" : "asc" })} />
      </div>
    </div>
  );
}

interface RowsProps {
  data: TodoList;
  filters: Filters;
  access: TodoAccess;
  open: (id: string, edit: boolean) => void;
  onUnavailable: () => void;
  refresh: () => void;
}

function TodoRows({ data, filters, access, open, onUnavailable, refresh }: RowsProps) {
  const { t } = useTranslation("governanceTodos");
  const [selection, setSelection] = useState<string[]>([]);
  const [batch, setBatch] = useState(false);
  const canSelect = access.canBatch && access.canEdit && filters.view !== "deleted";
  const selected = data.items.filter(item => selection.includes(item.id));
  return (
    <>
      {canSelect && <div className="todo-row todo-selection">
        <Checkbox label={t("list.selectAll")} checked={selected.length === data.items.length}
          indeterminate={selected.length > 0 && selected.length < data.items.length}
          onCheckedChange={checked => setSelection(checked ? data.items.map(item => item.id) : [])} />
        <Button size="sm" disabled={!selected.length} onClick={() => setBatch(true)}>{t("action.batch")}</Button>
        {selected.length > 0 && <span>{t("list.selected", { number: selected.length })}</span>}
      </div>}
      <div className="tbl-wrap">
        <WideTableScroll ariaLabel={t("title")}>
          <table className="dt mobile-card-table todo-table">
            <thead><tr>
              {(["title", "status", "priority", "assignee", "dueDate", "updatedAt", "actions"] as const)
                .map(key => <th key={key} scope="col">{t(`fields.${key}`)}</th>)}
            </tr></thead>
            <tbody>
              {data.items.map(item => (
                <tr key={item.id} className={selection.includes(item.id) ? "todo-selected" : ""}>
                  <td data-label="">
                    <div className="todo-subject">
                      {canSelect && <Checkbox checked={selection.includes(item.id)} aria-label={t("list.select", { title: item.title })}
                        onCheckedChange={checked => setSelection(current => checked
                          ? [...current, item.id] : current.filter(id => id !== item.id))} />}
                      <div>
                        <button type="button" className="todo-link" onClick={() => open(item.id, false)}>
                          <Highlight text={item.title} q={filters.q} />
                        </button>
                        <small>
                          {t(`source.${item.source}`)} · {item.health
                            ? <>{t(`reports.module.${item.health.asset.module}`)} · {item.health.asset.name}</>
                            : item.assets.length ? t("list.assets", { number: item.assets.length }) : t("list.none")}
                        </small>
                      </div>
                    </div>
                  </td>
                  <td data-label={t("fields.status")}><span><StatusBadge todo={item} /></span></td>
                  <td data-label={t("fields.priority")}><span><PriorityBadge todo={item} /></span></td>
                  <td data-label={t("fields.assignee")}>{item.assignee ?? t("list.unassigned")}</td>
                  <td data-label={t("fields.dueDate")}>
                    <span className={item.overdue ? "todo-late" : ""}>{item.dueDate ?? "—"}
                      {item.overdue && <Badge tone="danger">{t("views.overdue")}</Badge>}
                    </span>
                  </td>
                  <td data-label={t("fields.updatedAt")}><time>{formatDateTime(item.updatedAt).slice(0, 16)}</time></td>
                  <td className="mobile-card-actions" data-label="">
                    <div className="row-actions">
                      <Button size="sm" className="btn" onClick={() => open(item.id, false)}>{t("action.view")}</Button>
                      {access.canEdit && !item.deleted &&
                        <Button size="sm" className="btn" onClick={() => open(item.id, true)}>{t("action.edit")}</Button>}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </WideTableScroll>
      </div>
      {canSelect && batch && <TodoBatchDialog items={selected} onCancel={() => setBatch(false)}
        onUnavailable={onUnavailable} onSaved={({ updated }) => {
          toast.success(t("list.batchSaved", { number: updated }));
          refresh();
        }} />}
    </>
  );
}

interface RecordPanel {
  id: string;
  edit: boolean;
  version?: number;
}

export function GovernanceTodosView({ query, setQuery, onOpenAsset, canReadReports, ...access }: ViewProps) {
  const { t } = useTranslation("governanceTodos");
  const [filters, setFilters] = useState(() => ({ ...defaults, q: query }));
  const [panel, setPanel] = useState<RecordPanel | "new" | null>(null);
  const [reports, setReports] = useState<ReportSelection | null>(null);
  const load = useCallback((signal: AbortSignal) => getTodos(filters, signal), [filters]);
  const { data, error, loading, reload } = useTodoResource(load, undefined, filters.q ? 180 : 0);

  useLayoutEffect(() => {
    if (filters.q !== query) setFilters(current => ({ ...current, q: query, page: 1 }));
  }, [filters.q, query]);
  useLayoutEffect(() => {
    if (!data) return;
    const lastPage = Math.max(1, Math.ceil(data.total / data.pageSize));
    if (data.page > lastPage) setFilters(current => ({ ...current, page: lastPage }));
  }, [data]);
  useLayoutEffect(() => {
    if (error === "unavailable") {
      setPanel(null);
      setReports(null);
    }
  }, [error]);

  function unavailable() {
    setPanel(null);
    setReports(null);
    toast.error(t("problem.unavailable"));
    reload();
  }
  function saved(todo: Todo) {
    toast.success(t("list.saved"));
    setPanel(todo.deleted ? null : { id: todo.id, edit: false, version: todo.version });
    reload();
  }
  const download = useTodoMutation(unavailable);
  function update(patch: TodoQuery) {
    setFilters(current => ({ ...current, page: 1, ...patch }));
  }
  function reset() {
    setQuery("");
    setFilters({ ...defaults, pageSize: filters.pageSize });
  }
  return (
    <section className="todo-page" aria-labelledby="todo-title">
      <header className="page-head workspace-page-header">
        <div>
          <h1 id="todo-title" className="page-title"><Icon name="list" size={21} color="var(--ink-2)" />{t("title")}</h1>
          <div className="page-sub">{query ? t("list.search", { query }) : t("subtitle")}</div>
        </div>
        <div className="head-actions">
          <IconButton aria-label={t("action.refresh")} icon={<Icon name="refresh" />} disabled={loading} onClick={reload} />
          {canReadReports && <Button onClick={() => setReports({})}>
            <Icon name="checklist" size={15} />{t("reports.title")}
          </Button>}
          {access.canExport &&
            <Button disabled={!data?.total || download.busy || data.total > 2000}
              onClick={() => download.run(signal => exportTodos(filters, signal), () => toast.success(t("list.exported")))}>
              <Icon name="download" size={15} />{t("action.export")}
            </Button>}
          {access.canEdit && <Button variant="primary" onClick={() => setPanel("new")}>
            <Icon name="plus" size={15} />{t("action.create")}
          </Button>}
        </div>
      </header>
      {access.canExport && data && data.total > 2000 && <p>{t("list.exportHint")}</p>}
      {download.error && <p role="alert">{t(`problem.${download.error}`)}</p>}
      <Tabs className="todo-views" appearance="line" aria-label={t("list.views")} value={filters.view}
        tabs={views.filter(view => view !== "deleted" || access.canDelete).map(value => ({
          value, label: <span>{t(`views.${value}`)} <b>{data?.counts[value] ?? "—"}</b></span>,
        }))}
        onValueChange={value => {
          const view = views.find(candidate => candidate === value);
          if (view) update({ view });
        }} />
      <Toolbar onUnavailable={unavailable} filters={filters} update={update} reset={reset} />
      {loading && <LoadingState title={t("detail.loading")} desc={null} />}
      {error && <ErrorState title={t("problem.load")} desc={t(`problem.${error}`)} onRetry={reload} />}
      {data && <>
        {data.items.length
          ? <TodoRows data={data} filters={filters} access={access} open={(id, edit) => setPanel({ id, edit })}
              onUnavailable={unavailable} refresh={reload} />
          : <EmptyState title={t("list.empty")} desc={t("list.emptyHint")} />}
        <TablePagination ariaLabel={t("title")} page={data.page} pageSize={data.pageSize} total={data.total}
          onPageChange={page => update({ page })} onPageSizeChange={pageSize => update({ pageSize })} />
      </>}
      {panel === "new" && access.canEdit &&
        <TodoEditor onCancel={() => setPanel(null)} onSaved={saved} onUnavailable={unavailable} />}
      {panel && panel !== "new" &&
        <TodoDetail key={`${panel.id}-${panel.version ?? 0}`} id={panel.id} edit={panel.edit} access={access}
          onOpenReports={canReadReports ? selection => { setPanel(null); setReports(selection); } : null}
          onCancel={() => setPanel(null)} onSaved={saved} onUnavailable={unavailable} onOpenAsset={onOpenAsset} />}
      {canReadReports && reports && !panel &&
        <HealthReports selection={reports} onChange={setReports} onClose={() => setReports(null)}
          onOpenTodo={id => setPanel({ id, edit: false })} onOpenAsset={onOpenAsset} onUnavailable={unavailable} />}
    </section>
  );
}
