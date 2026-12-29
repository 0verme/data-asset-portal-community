import { useCallback, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import {
  getTodoAssets, getTodoAssignees, type TodoAsset, type TodoAssetType, type TodoPage,
} from "../../api/governanceTodos.ts";
import { useTodoResource } from "../../hooks/useTodoResource.ts";
import { Button, ErrorState, IconButton, Input, Popover, Select } from "../../ui/index.ts";
import { Icon } from "../ui.tsx";
import { assetKey, assetTypes } from "./model.ts";

interface OptionsProps<T> {
  onUnavailable: () => void;
  search: (q: string, page: number, size: number, signal: AbortSignal) => Promise<TodoPage<T>>;
  label: string;
  render: (item: T) => ReactNode;
}

function Options<T>({ search, label, render, onUnavailable }: OptionsProps<T>) {
  const { t } = useTranslation("governanceTodos");
  const [q, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const load = useCallback((signal: AbortSignal) => search(q.trim(), page, 8, signal), [search, q, page]);
  const { data, loading, error, reload } = useTodoResource(load, onUnavailable, q ? 220 : 0);
  return (
    <div className="todo-options">
      <Input
        type="search" aria-label={label} placeholder={label} value={q} maxLength={100}
        onChange={event => { setQuery(event.target.value); setPage(1); }}
      />
      <div className="todo-options-list" aria-busy={loading}>
        {error && <ErrorState title={t("problem.load")} desc={t(`problem.${error}`)} onRetry={reload} />}
        {loading && <span role="status">{t("detail.loading")}</span>}
        {data && !data.items.length && <span role="status">{t("form.none")}</span>}
        {data?.items.map(render)}
      </div>
      {data && data.total > data.pageSize && (
        <div className="todo-row todo-options-pages">
          <IconButton size="sm" aria-label={t("form.previous")} disabled={page === 1}
            icon={<Icon name="chevron" />} onClick={() => setPage(page - 1)} />
          <span>{page} / {Math.ceil(data.total / data.pageSize)}</span>
          <IconButton size="sm" aria-label={t("form.next")} disabled={page * data.pageSize >= data.total}
            icon={<Icon name="chevron" />} onClick={() => setPage(page + 1)} />
        </div>
      )}
    </div>
  );
}

interface AssigneeProps {
  onUnavailable: () => void;
  value: string | null;
  onChange: (user: string | null) => void;
  filter?: boolean;
}

export function AssigneePicker({ value, onChange, filter, onUnavailable }: AssigneeProps) {
  const { t } = useTranslation("governanceTodos");
  const [open, setOpen] = useState(false);
  function select(user: string | null) {
    onChange(user);
    setOpen(false);
  }
  const label = value === null ? t("list.unassigned") : value || t("list.assignee");
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <Popover.Trigger render={<Button className="todo-person" aria-label={`${t("fields.assignee")} · ${label}`} />}>
        <Icon name="user" size={15} /><span>{label}</span>
      </Popover.Trigger>
      <Popover.Content className="todo-people" align="start" side="bottom">
        <Popover.Title>{t("fields.assignee")}</Popover.Title>
        <div className="todo-row">
          {filter && <Button size="sm" onClick={() => select("")}>{t("list.assignee")}</Button>}
          <Button size="sm" onClick={() => select(null)}>{t("list.unassigned")}</Button>
        </div>
        {open && <Options onUnavailable={onUnavailable}
          label={t("form.searchAssignee")} search={getTodoAssignees}
          render={person => (
            <button type="button" key={person.user} aria-pressed={value === person.user} onClick={() => select(person.user)}>
              <span>{person.name}</span><small>{person.user}</small>
            </button>
          )}
        />}
      </Popover.Content>
    </Popover>
  );
}

interface AssetPickerProps {
  onUnavailable: () => void;
  assets: TodoAsset[];
  onChange: (assets: TodoAsset[]) => void;
}

export function AssetPicker({ assets, onChange, onUnavailable }: AssetPickerProps) {
  const { t } = useTranslation("governanceTodos");
  const [type, setType] = useState<TodoAssetType>("table");
  const [open, setOpen] = useState(false);
  const search = useCallback((q: string, page: number, size: number, signal: AbortSignal) =>
    getTodoAssets(type, q, page, size, signal), [type]);
  const selected = new Set(assets.map(assetKey));
  const remove = (key: string) => onChange(assets.filter(item => assetKey(item) !== key));
  return (
    <section className="todo-picker">
      <div className="todo-row">
        <strong>{t("fields.assets")} · {assets.length}</strong>
        <Button size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>
          <Icon name={open ? "close" : "link"} size={14} />{t(open ? "action.close" : "action.searchAsset")}
        </Button>
      </div>
      <small>{t(assets.length >= 30 ? "form.limit" : "form.assetHint")}</small>
      {assets.length > 0 && <div className="todo-row">
        {assets.map(asset => (
          <button key={assetKey(asset)} type="button" className="todo-asset"
            aria-label={t("action.remove", { name: asset.name })} onClick={() => remove(assetKey(asset))}>
            <small>{t(`assetType.${asset.assetType}`)}</small>{asset.name}
            <span className="todo-id">{asset.assetId}</span><Icon name="close" size={13} />
          </button>
        ))}
      </div>}
      {open && <div className="todo-picker-results">
        <Select<TodoAssetType>
          value={type} aria-label={t("fields.assetType")} onValueChange={value => value && setType(value)}
          items={assetTypes.map(value => ({ label: t(`assetType.${value}`), value }))}
        />
        <Options key={type} onUnavailable={onUnavailable} label={t("form.searchAsset")} search={search} render={asset => {
          const key = assetKey(asset);
          const linked = selected.has(key);
          return (
            <button type="button" key={key} aria-pressed={linked} disabled={!linked && assets.length >= 30}
              onClick={() => linked ? remove(key) : onChange([...assets, asset])}>
              <Icon name={linked ? "check" : "plus"} size={14} />
              <span>{asset.name}</span><small>{asset.assetId}</small>
            </button>
          );
        }} />
      </div>}
    </section>
  );
}
