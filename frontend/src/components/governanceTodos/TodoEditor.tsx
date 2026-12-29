import { useLayoutEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  applyTodoAction, batchUpdateTodos, createTodo, updateTodo,
  type Todo, type TodoAction, type TodoBatchInput, type TodoPriority,
} from "../../api/governanceTodos.ts";
import { useTodoMutation } from "../../hooks/useTodoResource.ts";
import { Banner, Checkbox, ConfirmDialog, Field, FormModal, Input, Select, Textarea } from "../../ui/index.ts";
import { Icon } from "../ui.tsx";
import { HealthAssetLink } from "./HealthDisplay.tsx";
import { AssetPicker, AssigneePicker } from "./TodoPickers.tsx";
import { batchPayload, editPayload, initialDraft, needsReason, priorities, type TodoDraft } from "./model.ts";

interface ModalProps {
  onCancel: () => void;
  onUnavailable: () => void;
}

// Keep a failed save visible even if an expanded asset picker pushed it below the fold.
function SaveError({ message }: { message: string }) {
  const error = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => { error.current?.scrollIntoView({ block: "nearest" }); }, [message]);
  return <div ref={error}><Banner tone="error" title={message} /></div>;
}

interface EditorProps extends ModalProps {
  todo?: Todo;
  onSaved: (todo: Todo) => void;
}

export function TodoEditor({ todo, onCancel, onSaved, onUnavailable }: EditorProps) {
  const { t } = useTranslation("governanceTodos");
  const titleRef = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState(() => initialDraft(todo));
  const [attempted, setAttempted] = useState(false);
  const { busy, error, run } = useTodoMutation(onUnavailable);
  const change = (patch: Partial<TodoDraft>) => setDraft(current => ({ ...current, ...patch }));
  function save() {
    setAttempted(true);
    if (!draft.title.trim()) {
      titleRef.current?.focus();
      return;
    }
    const payload = editPayload(draft);
    return run(() => todo
      ? updateTodo(todo.id, { ...payload, version: todo.version })
      : createTodo(payload), onSaved);
  }
  return (
    <FormModal open className="todo-modal" closeOnOutsideClick={false} busy={busy}
      icon={<Icon name={todo ? "edit" : "plus"} />}
      title={t(todo ? "action.update" : "action.create")} submitText={t("action.save")}
      onClose={onCancel} onSubmit={save}>
      <fieldset className="todo-form" disabled={busy}>
        <Field label={t("fields.title")} error={attempted && !draft.title.trim() ? t("form.required") : null}>
          <Input aria-label={t("fields.title")} ref={titleRef} required maxLength={200} value={draft.title} placeholder={t("form.placeholder")}
            onChange={event => change({ title: event.target.value })} />
        </Field>
        <Field label={t("fields.description")}>
          <Textarea aria-label={t("fields.description")} rows={3} maxLength={4000} value={draft.description}
            onChange={event => change({ description: event.target.value })} />
        </Field>
        <div className="todo-fields">
          <div className="todo-control">
            {t("fields.assignee")}
            <AssigneePicker onUnavailable={onUnavailable} value={draft.assignee} onChange={assignee => change({ assignee })} />
          </div>
          <div className="todo-control">
            {t("fields.priority")}
            <Select<TodoPriority> value={draft.priority} aria-label={t("fields.priority")}
              items={priorities.map(value => ({ label: t(`priority.${value}`), value }))}
              onValueChange={priority => priority && change({ priority })} />
          </div>
          <Field label={t("fields.dueDate")}>
            <Input aria-label={t("fields.dueDate")} type="date" value={draft.dueDate ?? ""} max="9999-12-31"
              onChange={event => change({ dueDate: event.target.value || null })} />
          </Field>
        </div>
        {todo?.health
          ? <section className="todo-picker">
              <strong>{t("fields.assets")}</strong>
              <small>{t("reports.fixed")}</small>
              <HealthAssetLink asset={todo.health.asset} />
            </section>
          : <AssetPicker onUnavailable={onUnavailable} assets={draft.assets} onChange={assets => change({ assets })} />}
        <div className="todo-fields">
          <Field label={t("fields.note")}>
            <Textarea aria-label={t("fields.note")} rows={3} maxLength={2000} value={draft.note} onChange={event => change({ note: event.target.value })} />
          </Field>
          <Field label={t("fields.resolution")}>
            <Textarea aria-label={t("fields.resolution")} rows={3} maxLength={4000} value={draft.resolution} onChange={event => change({ resolution: event.target.value })} />
          </Field>
        </div>
        {todo && <Field label={t("form.reasonOptional")}>
          <Input aria-label={t("form.reasonOptional")} maxLength={1000} value={draft.reason} onChange={event => change({ reason: event.target.value })} />
        </Field>}
      </fieldset>
      {error && <SaveError message={t(`problem.${error}`)} />}
    </FormModal>
  );
}

export function TodoActionDialog({ todo, action, onCancel, onSaved, onUnavailable }: EditorProps & { todo: Todo; action: TodoAction }) {
  const { t } = useTranslation("governanceTodos");
  const [reason, setReason] = useState("");
  const [resolution, setResolution] = useState(todo.resolution);
  const [attempted, setAttempted] = useState(false);
  const { busy, error, run } = useTodoMutation(onUnavailable);
  function confirm() {
    setAttempted(true);
    if (needsReason(action) && !reason.trim()) return;
    return run(() => applyTodoAction(todo.id, {
      version: todo.version, action, reason: reason.trim(),
      ...(action === "submit" && resolution !== todo.resolution ? { resolution } : {}),
    }), onSaved);
  }
  return (
    <ConfirmDialog open busy={busy} danger={action === "delete"} maskClosable={false}
      title={t(`action.${action}`)} confirmText={t(`action.${action}`)} onCancel={onCancel} onConfirm={confirm}
      content={<div className="todo-form">
        <strong>{todo.title}</strong>
        {action === "delete" && <span>{t("form.deleteHint")}</span>}
        {action === "submit" && <Field label={t("fields.resolution")}>
          <Textarea aria-label={t("fields.resolution")} rows={3} maxLength={4000} disabled={busy} value={resolution}
            onChange={event => setResolution(event.target.value)} />
        </Field>}
        <Field label={t(needsReason(action) ? "fields.reason" : "form.reasonOptional")}
          error={attempted && needsReason(action) && !reason.trim() ? t("form.reasonRequired") : null}>
          <Textarea aria-label={t("fields.reason")} rows={3} required={needsReason(action)} maxLength={1000} disabled={busy}
            value={reason} onChange={event => setReason(event.target.value)} />
        </Field>
        {error && <SaveError message={t(`problem.${error}`)} />}
      </div>}
    />
  );
}

interface BatchProps extends ModalProps {
  items: TodoBatchInput["items"];
  onSaved: (result: { updated: number }) => void;
}

export function TodoBatchDialog({ items, onCancel, onSaved, onUnavailable }: BatchProps) {
  const { t } = useTranslation("governanceTodos");
  const [assignee, setAssignee] = useState<string | null>();
  const [priority, setPriority] = useState<TodoPriority>();
  const [reason, setReason] = useState("");
  const [attempted, setAttempted] = useState(false);
  const { busy, error, run } = useTodoMutation(onUnavailable);
  const payload = batchPayload(items, assignee, priority, reason);
  function save() {
    setAttempted(true);
    if (!payload) return;
    return run(() => batchUpdateTodos(payload), onSaved);
  }
  return (
    <FormModal open busy={busy} className="todo-modal" closeOnOutsideClick={false} title={t("action.batch")}
      subtitle={t("form.batchHint", { number: items.length })} onSubmit={save} onClose={onCancel} submitText={t("action.apply")}>
      <fieldset className="todo-form" disabled={busy}>
        <div className="todo-row">
          <Checkbox checked={assignee !== undefined} label={t("fields.assignee")}
            onCheckedChange={checked => setAssignee(checked ? null : undefined)} />
          {assignee !== undefined && <AssigneePicker onUnavailable={onUnavailable} value={assignee} onChange={setAssignee} />}
        </div>
        <div className="todo-control">
          {t("fields.priority")}
          <Select<TodoPriority | ""> value={priority ?? ""} aria-label={t("fields.priority")}
            items={[{ value: "", label: t("form.unchanged") }, ...priorities.map(value => ({ label: t(`priority.${value}`), value }))]}
            onValueChange={value => setPriority(value || undefined)} />
        </div>
        <Field label={t("form.reasonOptional")}>
          <Input aria-label={t("form.reasonOptional")} value={reason} maxLength={1000} onChange={event => setReason(event.target.value)} />
        </Field>
        {attempted && !payload && <Banner tone="warning" title={t("form.choose")} />}
        {error && <SaveError message={t(`problem.${error}`)} />}
      </fieldset>
    </FormModal>
  );
}
