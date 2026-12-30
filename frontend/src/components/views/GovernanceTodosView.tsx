import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { CheckCircle, ClockCountdown, ClipboardText, ListChecks, Trash, UserCircle } from "@phosphor-icons/react";
import { useTranslation } from "react-i18next";
import {
  exportTodos, getTodos, type Todo, type TodoList, type TodoQuery,
} from "../../api/governanceTodos.ts";
import { useHomeTask } from "../app/SessionLibrary.tsx";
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
import { Highlight, Icon, initial } from "../ui.tsx";
import "../governanceTodos/todos.css";

interface ViewProps extends TodoAccess {
  canReadReports: boolean;
  query: string;
  setQuery: (q: string) => void;
  onOpenAsset: (asset: TodoDestination) => void;
}

const viewIcons = { all: ListChecks, mine: UserCircle, overdue: ClockCountdown, review: ClipboardText, completed: CheckCircle, deleted: Trash };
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
  const active: { key: string; label: string; patch: TodoQuery }[] = [];
  if (filters.status) active.push({ key: "status", label: t(`status.${filters.status}`), patch: { status: "" } });
  if (filters.priority) active.push({ key: "priority", label: t(`priority.${filters.priority}`), patch: { priority: "" } });
  if (filters.unassigned || filters.assignee) {
    active.push({ key: "assignee", label: filters.unassigned ? t("list.unassigned") : filters.assignee,
      patch: { unassigned: false, assignee: "" } });
  }
  if (filters.assetType) active.push({ key: "assetType", label: t(`assetType.${filters.assetType}`), patch: { assetType: "" } });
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
      {active.length > 0 && <div className="todo-row todo-filter-tags">
        {active.map(({ key, label, patch }) => (
          <Button key={key} variant="tertiary" size="sm" aria-label={t("list.clearFilter", { filter: label })}
            onClick={() => update(patch)}>
            {label}<Icon name="close" size={12} />
          </Button>
        ))}
      </div>}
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
        {selected.length > 0 && <>
          <span role="status">{t("list.selected", { number: selected.length })}</span>
          <Button size="sm" variant="tertiary" onClick={() => setSelection([])}>{t("list.clearSelection")}</Button>
        </>}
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
                          {!item.health && item.assets[0]?.name && <span className="todo-first-asset" translate="no" title={item.assets[0].name}>
                            <Highlight text={item.assets[0].name} q={filters.q} />
                          </span>}
                        </small>
                      </div>
                    </div>
                  </td>
                  <td data-label={t("fields.status")}><span><StatusBadge todo={item} /></span></td>
                  <td data-label={t("fields.priority")}><span><PriorityBadge todo={item} /></span></td>
                  <td data-label={t("fields.assignee")}>
                    {item.assignee ? <span className="todo-assignee">
                      <span aria-hidden>{initial(item.assignee)}</span>{item.assignee}
                    </span> : <small>{t("list.unassigned")}</small>}
                  </td>
                  <td data-label={t("fields.dueDate")}>
                    <span className={item.overdue ? "todo-late" : ""}>{item.dueDate ? <time dateTime={item.dueDate}>{item.dueDate}</time> : "—"}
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
  const [reports, setReports] = useState<ReportSelection | null>(null);
  const task = useHomeTask();
  const [filters, setFilters] = useState<Filters>(() => ({ ...defaults, q: query, view: task ? "mine" : "all" }));
  const [panel, setPanel] = useState<RecordPanel | "new" | null>(() => task?.id ? { id: task.id, edit: false } : null);
  // The account dialog can also open a notification from this same route.
  const lastTask = useRef(task);
  useLayoutEffect(() => {
    if (task && task !== lastTask.current) {
      setReports(null);
      setFilters(current => ({ ...defaults, q: query, view: "mine", pageSize: current.pageSize }));
      setPanel(task.id ? { id: task.id, edit: false } : null);
    }
    lastTask.current = task;
  }, [task, query]);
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
          <h1 id="todo-title" className="page-title"><Icon name="list" size={21} color="var(--accent)" />{t("title")}</h1>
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
        tabs={views.filter(view => view !== "deleted" || access.canDelete).map(value => {
          const ViewIcon = viewIcons[value];
          return {
            value,
            label: <span className="todo-view-label" data-view={value}>
              <ViewIcon size={16} aria-hidden />{t(`views.${value}`)} <b>{data?.counts[value] ?? "—"}</b>
            </span>,
          };
        })}
        onValueChange={value => {
          const view = views.find(candidate => candidate === value);
          if (view) update({ view });
        }} />
      <div className="todo-board">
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
      </div>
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
