import { useCallback, useState } from "react";
import { useTranslation } from "react-i18next";
import { getTodo, getTodoHistory, type Todo, type TodoAction, type TodoHistory } from "../../api/governanceTodos.ts";
import { useTodoResource } from "../../hooks/useTodoResource.ts";
import type { TodoDestination } from "../../routing/todoAssetTarget.ts";
import { Badge, Button, Dialog, ErrorState, IconButton, TablePagination } from "../../ui/index.ts";
import { formatDateTime } from "../../utils/date.ts";
import { Icon } from "../ui.tsx";
import { HealthAssetLink, HealthRule, HealthTime } from "./HealthDisplay.tsx";
import type { ReportSelection } from "./HealthReports.tsx";
import { actionsFor, assetKey, priorities, statuses, type TodoAccess } from "./model.ts";
import { TodoActionDialog, TodoEditor } from "./TodoEditor.tsx";

export function StatusBadge({ todo }: { todo: Todo }) {
  const { t } = useTranslation("governanceTodos");
  const tones = { pending: "neutral", in_progress: "info", review: "warning", completed: "success", ignored: "neutral" } as const;
  return <Badge tone={tones[todo.status]}>{t(`status.${todo.status}`)}</Badge>;
}

export function PriorityBadge({ todo }: { todo: Todo }) {
  const { t } = useTranslation("governanceTodos");
  const tones = { low: "neutral", medium: "neutral", high: "warning", urgent: "danger" } as const;
  return <Badge appearance="dot" tone={tones[todo.priority]}>{t(`priority.${todo.priority}`)}</Badge>;
}

const changeFields = ["title", "description", "priority", "assignee", "dueDate", "note", "resolution", "status", "deleted", "assets"] as const;

function ChangeList({ item }: { item: TodoHistory }) {
  const { t } = useTranslation("governanceTodos");
  function valueOf(key: string, value: string | null) {
    if (!value) return "—";
    if (key === "status") {
      const status = statuses.find(option => option === value);
      if (status) return t(`status.${status}`);
    }
    if (key === "priority") {
      const priority = priorities.find(option => option === value);
      if (priority) return t(`priority.${priority}`);
    }
    if (key === "deleted") return t(value === "true" ? "detail.deleted" : "detail.active");
    return value;
  }
  return (
    <li>
      <div className="todo-row">
        <strong>{t(`action.${item.action}`)}</strong><span>{item.actor}</span>
        <small>{formatDateTime(item.createdAt)}</small>
      </div>
      {item.reason && <p>{item.reason}</p>}
      {Object.keys(item.changes).length > 0 && (
        <details>
          <summary>{t("detail.version", { number: item.version })} · {changeFields
            .filter(key => item.changes[key]).map(key => t(`fields.${key}`)).join(" / ")}</summary>
          {changeFields.map(key => {
            const change = item.changes[key];
            return change && <div key={key} className="todo-change">
              <strong>{t(`fields.${key}`)}</strong>
              <div><small>{t("detail.before")}</small><p>{valueOf(key, change.before)}</p></div>
              <div><small>{t("detail.after")}</small><p>{valueOf(key, change.after)}</p></div>
            </div>;
          })}
        </details>
      )}
    </li>
  );
}

function History({ id, onUnavailable }: { id: string; onUnavailable: () => void }) {
  const { t } = useTranslation("governanceTodos");
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(10);
  const load = useCallback((signal: AbortSignal) => getTodoHistory(id, page, size, signal), [id, page, size]);
  const { data, error, reload, loading } = useTodoResource(load, onUnavailable);
  return (
    <section className="todo-history">
      <h3>{t("detail.history")}</h3>
      {loading && <span role="status">{t("detail.loading")}</span>}
      {error && <ErrorState title={t("problem.load")} desc={t(`problem.${error}`)} onRetry={reload} />}
      {data && (data.items.length ? (
        <>
          <ol>{data.items.map(item => <ChangeList key={item.version} item={item} />)}</ol>
          {data.total > 10 && <TablePagination page={page} pageSize={size} total={data.total}
            ariaLabel={t("detail.history")} onPageChange={setPage} onPageSizeChange={setSize} />}
        </>
      ) : <span>{t("detail.noHistory")}</span>)}
    </section>
  );
}

interface DetailProps {
  id: string;
  edit: boolean;
  access: TodoAccess;
  onCancel: () => void;
  onSaved: (todo: Todo) => void;
  onUnavailable: () => void;
  onOpenAsset: (asset: TodoDestination) => void;
  onOpenReports: ((selection: ReportSelection) => void) | null;
}

export function TodoDetail({ id, edit, access, onOpenAsset, onOpenReports, onCancel, onSaved, onUnavailable }: DetailProps) {
  const { t } = useTranslation("governanceTodos");
  const [editing, setEditing] = useState(edit);
  const [action, setAction] = useState<TodoAction | null>(null);
  const load = useCallback((signal: AbortSignal) => getTodo(id, signal), [id]);
  const { data: todo, error, reload, loading } = useTodoResource(load, onUnavailable);
  const health = todo?.health;
  const reportId = health?.reportId;
  const actions = todo ? actionsFor(todo, access) : [];
  if (todo && !todo.deleted && editing && access.canEdit) {
    return <TodoEditor todo={todo} onCancel={edit ? onCancel : () => setEditing(false)}
      onSaved={onSaved} onUnavailable={onUnavailable} />;
  }
  if (todo && action && actions.includes(action)) {
    return <TodoActionDialog action={action} todo={todo} onCancel={() => setAction(null)}
      onSaved={onSaved} onUnavailable={onUnavailable} />;
  }
  return (
    <Dialog open title={t("detail.title")} size="lg" className="todo-modal" onOpenChange={open => !open && onCancel()}
      titleAction={<IconButton variant="tertiary" aria-label={t("action.close")} icon={<Icon name="close" />} onClick={onCancel} />}>
      {loading && <span role="status">{t("detail.loading")}</span>}
      {error && <ErrorState title={t("problem.load")} desc={t(`problem.${error}`)} onRetry={reload} />}
      {todo && <>
        <div className="todo-detail">
          <div className="todo-row">
            <StatusBadge todo={todo} />
            {todo.deleted && <Badge tone="danger">{t("detail.deleted")}</Badge>}
            <small>{t(`source.${todo.source}`)}</small>
            <small>{t("detail.version", { number: todo.version })}</small>
          </div>
          <h2>{todo.title}</h2>
          <p>{todo.description}</p>
          <dl className="todo-facts">
            <div><dt>{t("fields.assignee")}</dt><dd>{todo.assignee ?? t("list.unassigned")}</dd></div>
            <div><dt>{t("fields.priority")}</dt><dd><PriorityBadge todo={todo} /></dd></div>
            <div><dt>{t("fields.dueDate")}</dt><dd className={todo.overdue ? "todo-late" : ""}>
              {todo.dueDate ?? "—"} {todo.overdue && t("views.overdue")}
            </dd></div>
          </dl>
          <h3>{t("fields.assets")}</h3>
          <div className="todo-row">
            {!health && !todo.assets.length && <small>{t("list.none")}</small>}
            {health ? <HealthAssetLink asset={health.asset} onOpen={onOpenAsset} /> : todo.assets.map(asset =>
              <button type="button" key={assetKey(asset)} className="todo-asset" onClick={() => onOpenAsset(asset)}>
                <small>{t(`assetType.${asset.assetType}`)}</small>{asset.name}
                <span className="todo-id">{asset.assetId}</span><Icon name="arrow" size={14} />
              </button>)}
          </div>
          {health && <section className="todo-health">
            <h3>{t("reports.issue")}</h3>
            <p><HealthRule code={health.ruleCode} module={health.asset.module} /> · {t("reports.lastSeen")} <HealthTime value={health.lastSeenAt} /></p>
            {onOpenReports && <div className="todo-row">
              {reportId &&
                <Button size="sm" onClick={() => onOpenReports({ reportId, todoId: id })}>
                  {t("reports.latest")}
                </Button>}
              <Button size="sm" onClick={() => onOpenReports({ todoId: id })}>{t("reports.todoHistory")}</Button>
              <Button size="sm" onClick={() => onOpenReports({ bindingId: health.asset.bindingId })}>
                {t("reports.assetHistory")}
              </Button>
            </div>}
          </section>}
          <div className="todo-notes">
            {(["note", "resolution"] as const).map(key =>
              <div key={key}><h3>{t(`fields.${key}`)}</h3><p>{todo[key] || t("detail.noValue")}</p></div>)}
          </div>
          <div className="todo-row">
            <small>{t("fields.createdBy")} · {todo.createdBy} · {formatDateTime(todo.createdAt)}</small>
            <small>{t("fields.updatedBy")} · {todo.updatedBy} · {formatDateTime(todo.updatedAt)}</small>
          </div>
          <History id={id} onUnavailable={onUnavailable} />
        </div>
        <div className="todo-row todo-footer">
          {access.canEdit && !todo.deleted &&
            <Button onClick={() => setEditing(true)}><Icon name="edit" size={14} />{t("action.edit")}</Button>}
          {actions.map((value, index) =>
            <Button key={value} variant={value === "delete" ? "danger" : index === 0 ? "primary" : "secondary"}
              onClick={() => setAction(value)}>{t(`action.${value}`)}</Button>)}
        </div>
      </>}
    </Dialog>
  );
}
