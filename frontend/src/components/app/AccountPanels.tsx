import {
  useEffectEvent, useId, useLayoutEffect, useRef, useState, type FormEvent,
} from "react";
import {
  ArrowClockwise, ArrowUpRight, Bell, BellRinging, CaretRight, Check, Checks, ClipboardText, Eye,
  EyeSlash, Key, ShieldCheck, X,
} from "@phosphor-icons/react";
import { useTranslation } from "react-i18next";

import { changePassword, passwordProblem } from "../../api/changePassword.ts";
import {
  getNotifications, readNotifications, type AccountNotification, type Inbox,
} from "../../api/notifications.ts";
import { API_MODE } from "../../config/apiMode.ts";
import { Button, Dialog, IconButton, Tooltip, toast } from "../../ui/index.ts";
import { formatDateTime } from "../../utils/date.ts";
import "./accountPanels.css";

interface PanelProps {
  owner: string;
  onClose: () => void;
}

type PasswordField = "current" | "next" | "confirm";
type Problem = ReturnType<typeof passwordProblem> | "required" | "mismatch";

export function PasswordPanel({ owner, onClose, onSuccess }: PanelProps & { onSuccess: () => void }) {
  const { t } = useTranslation("navigation", { keyPrefix: "accountPanels.password" });
  const { t: auth } = useTranslation("auth");
  const id = useId();
  const current = useRef<HTMLInputElement>(null);
  const next = useRef<HTMLInputElement>(null);
  const confirm = useRef<HTMLInputElement>(null);
  const fields = { current, next, confirm };
  const [visible, setVisible] = useState<PasswordField | null>(null);
  const [error, setError] = useState<{ key: Problem; field?: PasswordField }>();
  const [busy, setBusy] = useState(false);
  const pending = useRef<AbortController | null>(null);
  useLayoutEffect(() => () => pending.current?.abort(), []);

  const fail = (key: Problem, field: PasswordField) => {
    setError({ key, field });
    fields[field].current?.focus();
  };

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending.current || API_MODE !== "remote") return;
    const old = current.current!.value;
    const password = next.current!.value;
    const length = Array.from(password).length;
    if (!old) return fail("required", "current");
    if (!password.trim() || length < 8 || length > 128) return fail("invalid", "next");
    if (old === password) return fail("unchanged", "next");
    if (password !== confirm.current!.value) return fail("mismatch", "confirm");

    setVisible(null);
    setError(undefined);
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    try {
      await changePassword(old, password, controller.signal, owner);
    } catch (cause) {
      if (controller.signal.aborted) return;
      pending.current = null;
      setBusy(false);
      const key = passwordProblem(cause);
      if (key === "incorrect") {
        current.current!.value = "";
        fail(key, "current");
      } else if (key === "unchanged" || key === "invalid") {
        fail(key, "next");
      } else {
        setError({ key });
      }
      return;
    }
    if (controller.signal.aborted) return;
    for (const input of Object.values(fields)) if (input.current) input.current.value = "";
    onSuccess();
  }

  return (
    <Dialog open size="sm" className="account-panel account-password" busy={busy}
      onOpenChange={open => { if (!open) onClose(); }} initialFocus={current}
      title={t("title")} titleAdornment={<Key size={18} />}
      titleAction={<IconButton type="button" size="sm" variant="tertiary" icon={<X size={16} />}
        aria-label={auth("close")} onClick={onClose} disabled={busy} />}>
      {API_MODE !== "remote" ? <p className="account-password-hint">{t("mock")}</p> : (
        <form onSubmit={submit} noValidate autoComplete="on" aria-busy={busy}
          onKeyDown={event => {
            if (event.key === "Enter" && (event.nativeEvent.isComposing || event.keyCode === 229 || event.repeat)) {
              event.preventDefault();
            }
          }}>
          <input type="text" hidden autoComplete="username" readOnly value={owner} />
          <p className="account-password-hint"><ShieldCheck size={18} /><span>{t("session", { owner })}</span></p>
          {(["current", "next", "confirm"] as const).map(field => {
            const revealed = field === visible;
            const invalid = error?.field === field;
            return <div className="account-password-field" key={field}>
              <label htmlFor={id + field}>{t(field)}</label>
              <div className="account-password-box">
                <input id={id + field} type={revealed ? "text" : "password"} readOnly={busy} required
                  autoComplete={field === "current" ? "current-password" : "new-password"}
                  spellCheck={false} autoCapitalize="none" autoCorrect="off"
                  ref={fields[field]} onInput={() => setError(undefined)}
                  aria-invalid={invalid}
                  aria-describedby={invalid ? id + "problem" : field === "next" ? id + "rule" : undefined} />
                <IconButton type="button" variant="tertiary" size="sm" icon={revealed ? <EyeSlash size={17} /> : <Eye size={17} />}
                  disabled={busy} aria-label={t(revealed ? "hide" : "show", { field: t(field) })}
                  onClick={() => setVisible(revealed ? null : field)} />
              </div>
              {field === "next" && <small id={id + "rule"}>{t("rule")}</small>}
            </div>;
          })}
          {error && <p id={id + "problem"} className="account-panel-error" role="alert">{t(error.key)}</p>}
          <div className="dap-ui-dialog-actions">
            <Button type="button" onClick={onClose} disabled={busy}>{auth("cancel")}</Button>
            <Button type="submit" variant="primary" disabled={busy}>{t(busy ? "saving" : "submit")}</Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

interface NotificationProps extends PanelProps {
  allowGovernance: boolean;
  onOpenTask: (id?: string) => void;
  onUnreadChange: (count: number) => void;
}

const pageSize = 20;
export function NotificationPanel({ owner, allowGovernance, onClose, onOpenTask, onUnreadChange }: NotificationProps) {
  const { t } = useTranslation("navigation", { keyPrefix: "accountPanels.inbox" });
  const { t: todo } = useTranslation("governanceTodos");
  const { t: navigation } = useTranslation("navigation");
  const [query, setQuery] = useState({ page: 1, unreadOnly: false });
  const [data, setData] = useState<Inbox>();
  const [failure, setFailure] = useState<"loadError" | "saveError">();
  const [busy, setBusy] = useState(false);
  const mutation = useRef<AbortController | null>(null);
  const updateCount = useEffectEvent(onUnreadChange);
  const content = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setFailure(undefined);
    setData(undefined);
    getNotifications({ ...query, pageSize }, signal, allowGovernance, owner).then(page => {
      if (signal.aborted) return;
      const last = Math.max(1, Math.ceil(page.total / pageSize));
      if (query.page > last) {
        setQuery({ ...query, page: last });
        return;
      }
      updateCount(page.unread);
      setData(page);
      if (content.current) content.current.scrollTop = 0;
    }).catch(() => {
      if (!signal.aborted) setFailure("loadError");
    });
    return () => controller.abort();
  }, [query, owner, allowGovernance]);

  useLayoutEffect(() => {
    setBusy(false);
    return () => {
      mutation.current?.abort();
      mutation.current = null;
    };
  }, [owner, allowGovernance]);

  async function mark(item?: AccountNotification, open = false) {
    if (mutation.current) return;
    if (item?.read) {
      if (open) onOpenTask(item.id);
      return;
    }
    const controller = new AbortController();
    mutation.current = controller;
    setBusy(true);
    setFailure(undefined);
    try {
      const selection = item ? { id: item.id, version: item.version } : { all: true } as const;
      const { unread } = await readNotifications(selection, controller.signal, allowGovernance, owner);
      if (controller.signal.aborted) return;
      onUnreadChange(unread);
      if (open && item) {
        onOpenTask(item.id);
      } else {
        if (!item) toast.success(t("allRead"));
        setQuery({ ...query, page: query.unreadOnly && !item ? 1 : query.page });
      }
    } catch {
      if (!controller.signal.aborted) setFailure("saveError");
    } finally {
      if (mutation.current === controller) mutation.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  const loading = !data && !failure;
  const pages = data ? Math.ceil(data.total / pageSize) : 0;
  return (
    <Dialog open size="md" className="account-panel account-inbox" busy={busy}
      onOpenChange={open => { if (!open) onClose(); }} title={t("title")} titleAdornment={<Bell size={18} />}
      titleAction={<>
        {allowGovernance && <Button type="button" variant="tertiary" size="sm" disabled={busy}
          onClick={() => onOpenTask()}>{navigation("library.mine")}<ArrowUpRight size={15} /></Button>}
        <IconButton type="button" size="sm" variant="tertiary" aria-label={todo("action.close")}
        icon={<X size={16} />} onClick={onClose} disabled={busy} /></>}>
      <div className="account-inbox-toolbar">
        <div role="group" aria-label={t("filter")}>
          {([false, true] as const).map(unreadOnly => <Button type="button" key={String(unreadOnly)}
            size="sm" variant="tertiary" aria-pressed={unreadOnly === query.unreadOnly} disabled={busy}
            onClick={() => setQuery({ page: 1, unreadOnly })}>
            {t(unreadOnly ? "unread" : "all")}
            {unreadOnly && data && <small>{data.unread}</small>}
          </Button>)}
        </div>
        <div>
          <Button type="button" size="sm" variant="tertiary" disabled={busy || !data?.unread}
            onClick={() => void mark()}><Checks size={16} />{t("markAll")}</Button>
          <Tooltip content={todo("action.refresh")} trigger={<IconButton type="button" size="sm" variant="tertiary"
            disabled={busy || loading} aria-label={todo("action.refresh")} icon={<ArrowClockwise size={16} />}
            onClick={() => setQuery({ ...query })} />} />
        </div>
      </div>
      {failure && <div role="alert" className="account-panel-error">{t(failure)}
        <Button type="button" size="sm" variant="tertiary" onClick={() => setQuery({ ...query })}>{todo("action.refresh")}</Button>
      </div>}
      <div className="account-inbox-content" ref={content} aria-busy={busy || loading}>
        {loading && <p className="account-inbox-state" role="status">{todo("detail.loading")}</p>}
        {data?.items.length === 0 && <p className="account-inbox-state" role="status">
          <BellRinging size={26}/>{t(query.unreadOnly ? "caughtUp" : "empty")}
        </p>}
        {data?.items.map(item => {
          const task = item.kind === "todo";
          const title = task ? item.title : t("securityTitle");
          const canOpen = task && allowGovernance;
          const timestamp = !task && /(?:Z|[+-]\d\d:\d\d)$/.test(item.updatedAt)
            ? new Date(item.updatedAt) : item.updatedAt;
          const text = <span className="account-message-text">
            <span className="account-message-kind">{t(task ? "task" : "security")}
              {task && item.status && <> · {todo(`status.${item.status}`)}</>}
            </span>
            <strong>{title}</strong>
            <span className="account-message-time"><time dateTime={item.updatedAt}>{formatDateTime(timestamp)}</time>
              {task && item.dueDate && <span>{t("due", { date: item.dueDate })}</span>}
            </span>
          </span>;
          return <article key={item.kind + item.id} className="account-message" data-unread={!item.read}>
            <span className="account-message-icon" data-kind={item.kind} aria-hidden="true">
              {task ? <ClipboardText size={19} /> : <ShieldCheck size={19} />}
            </span>
            {canOpen ? <button type="button" className="account-message-open" disabled={busy}
              onClick={() => void mark(item, true)}>{text}<CaretRight size={15}/></button> : text}
            {item.read ? <small className="account-message-read">{t("read")}</small>
              : <Tooltip content={t("mark")} trigger={<IconButton type="button" size="sm" variant="tertiary"
                  className="account-message-mark" disabled={busy} aria-label={t("markItem", { title })}
                  icon={<Check size={16} />} onClick={() => void mark(item)} />} />}
          </article>;
        })}
      </div>
      {data && pages > 1 && <div className="account-inbox-pages">
        <Button type="button" size="sm" disabled={busy || query.page <= 1}
          onClick={() => setQuery({ ...query, page: query.page - 1 })}>{todo("form.previous")}</Button>
        <span>{t("page", { page: query.page, total: pages })}</span>
        <Button type="button" size="sm" disabled={busy || query.page >= pages}
          onClick={() => setQuery({ ...query, page: query.page + 1 })}>{todo("form.next")}</Button>
      </div>}
    </Dialog>
  );
}
