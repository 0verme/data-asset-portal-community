import { createContext, lazy, Suspense, useContext, useEffect, useState, type ReactNode } from "react";
import { ArrowUpRight, Bell, Key, ChartBar, ClockCounterClockwise, Code, FileText, Star, Table } from "@phosphor-icons/react";
import { useTranslation } from "react-i18next";
import type { ModuleNavigationTarget } from "../../hooks/useNavigationController.ts";
import { keyOf, type Entry } from "../../api/accountLibrary.ts";
import { getNotifications } from "../../api/notifications.ts";
import { API_MODE } from "../../config/apiMode.ts";
import { confirmAction, toast } from "../common/index.ts";
import { useAccountLibrary } from "./useAccountLibrary.ts";
import type { AuthSession } from "../../api/auth.ts";
import { positiveCatalogId } from "../../utils/catalogId.ts";
import { Button, Dialog, IconButton, Tooltip } from "../../ui/index.ts";
import "./sessionLibrary.css";

const AssignedTasks = lazy(() => import("./AssignedTasks.tsx"));
const kinds = { dwm: Table, indicator: ChartBar, report: FileText, apiAsset: Code };
const PasswordPanel = lazy(() => import("./AccountPanels.tsx").then(module => ({ default: module.PasswordPanel })));
const NotificationPanel = lazy(() => import("./AccountPanels.tsx").then(module => ({ default: module.NotificationPanel })));
type Tab = "recent" | "saved";
type View = Tab | "account" | "password" | "inbox";

function destination({ kind, code, assetId }: Entry): ModuleNavigationTarget {
  switch (kind) {
    case "dwm": return { module: kind, assetName: code, assetId: positiveCatalogId(assetId) };
    case "report": return { module: kind, reportRoute: { page: "view", code } };
    case "indicator": return { module: kind, indicatorRoute: { page: "view", id: code } };
    case "apiAsset": return { module: kind, apiAssetRoute: { page: "view", code } };
  }
}

interface Library {
  task: { id?: string } | null;
  openTask: (id?: string) => void;
  modules: readonly string[];
  recent: readonly Entry[];
  saved: readonly Entry[];
  visit: (entry: Entry) => void;
  toggle: (entry: Entry) => void;
  open: (entry: Entry) => void;
  show: (tab: View) => void;
  unread: number;
  saving: boolean;
  status: "loading" | "ready" | "error";
  reload: () => void;
  clear: () => void;
}

const Session = createContext<Library | null>(null);

// AppSession remounts when the identity, role or grants change.
export function SessionLibraryProvider({ children, auth, ready, module, modules, navigate, onPasswordChanged, onLogout }: {
  children: ReactNode;
  auth: AuthSession;
  ready: boolean;
  module: string;
  modules: readonly string[];
  navigate: (target: ModuleNavigationTarget) => void;
  onPasswordChanged: () => void;
  onLogout: () => Promise<void>;
}) {
  const { t } = useTranslation("navigation");
  const { t: login } = useTranslation("auth");
  const { t: common } = useTranslation("common");
  const roleLabel = auth.role === "admin" ? common("adminDirectory.user.admin")
    : auth.role === "maintainer" ? common("adminDirectory.user.maintainer") : auth.role;
  const owner = ready ? auth.user : null;
  const { recent, saved, visit, saving, status, reload, run } = useAccountLibrary(owner);
  const [task, setTask] = useState<{ id?: string } | null>(null);
  const [view, show] = useState<View | null>(null);
  const [unread, setUnread] = useState(0);
  const allowGovernance = modules.includes("governanceTodos");
  const reading = view === "inbox";
  useEffect(() => {
    if (!owner || reading) return;
    let controller: AbortController | undefined;
    function refresh() {
      if (document.hidden || !owner) return;
      controller?.abort();
      controller = new AbortController();
      const { signal } = controller;
      void getNotifications({ page: 1, pageSize: 1, unreadOnly: true }, signal, allowGovernance, owner)
        .then(data => { if (!signal.aborted) setUnread(data.unread); })
        .catch(() => { if (!signal.aborted) setUnread(0); });
    }
    refresh();
    const timer = window.setInterval(refresh, 60000);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      controller?.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [owner, reading, allowGovernance]);
  const toggle = (entry: Entry) => run({
    type: "favorite", entry, saved: !saved.some(row => keyOf(row) === keyOf(entry)),
  });
  const clear = async () => {
    if (await confirmAction({
      title: t("library.clear"), content: t("library.clearHint"),
      confirmText: t("library.clear"), cancelText: t("library.cancel"),
    })) run({ type: "clear" });
  };
  const allowed = (entry: Entry) => ready && modules.includes(entry.kind);
  const open = (entry: Entry) => {
    if (!allowed(entry)) return;
    show(null);
    navigate(destination(entry));
  };
  const openTask = (id?: string) => {
    if (ready && modules.includes("governanceTodos")) {
      show(null);
      setTask(id ? { id } : {});
      navigate({ module: "governanceTodos" });
    }
  };
  useEffect(() => {
    if (module !== "governanceTodos") setTask(null);
  }, [module]);
  const value: Library | null = auth.user && ready ? {
    unread, saving, status, reload, clear, task, openTask, modules, recent: recent.filter(allowed), saved: saved.filter(allowed), visit, toggle, open, show,
  } : null;
  return <Session.Provider value={value}>
    {children}
    {owner && value && (view === "password" || view === "inbox") && (
      <Suspense fallback={null}>
        {view === "password"
          ? <PasswordPanel owner={owner} onClose={() => show("account")} onSuccess={() => {
            show(null);
            onPasswordChanged();
            toast.success(t("accountPanels.password.success"));
          }} />
          : <NotificationPanel owner={owner} allowGovernance={allowGovernance}
            onClose={() => show(null)} onOpenTask={openTask} onUnreadChange={setUnread} />}
      </Suspense>
    )}
    {view && view !== "password" && view !== "inbox" && value && <Dialog open onOpenChange={next => { if (!next) show(null); }} size="md"
      title={t(view === "account" ? "library.account" : "library.mySpace")}>
      {view === "account" && <section className="library-profile">
        <div className="library-person"><span>{(auth.name || auth.user || "").trim().slice(0, 1).toUpperCase()}</span>
          <div><strong>{auth.name || auth.user}</strong><small>{auth.user}</small></div>
          <code title={auth.role}>{roleLabel}</code>
        </div>
        <div className="library-tools">
          <Button type="button" size="sm" variant="secondary" onClick={() => show("password")}>
            <Key size={16}/>{t("accountPanels.password.title")}
          </Button>
          <Button type="button" size="sm" variant="secondary" onClick={() => show("inbox")}>
            <Bell size={16}/>{t("accountPanels.inbox.title")}{unread > 0 && <small>{unread}</small>}
          </Button>
          <Button type="button" className="library-mobile-logout" variant="tertiary" size="sm"
            onClick={() => { show(null); void onLogout(); }}>{login("logout")}</Button>
        </div>
        <details>
          <summary>{t("library.permissions", { count: auth.permissions.length })}</summary>
          <div className="library-grants">{auth.permissions.map(code => <code key={code}>{code}</code>)}</div>
        </details>
      </section>}
      <SessionLibrary full initial={view === "account" ? "saved" : view} />
    </Dialog>}
  </Session.Provider>;
}

export function useHomeTask() {
  return useContext(Session)?.task;
}

export function SessionDashboard() {
  const session = useContext(Session);
  if (!session) return null;
  const showTasks = session.modules.includes("governanceTodos");
  if (!showTasks && !session.recent.length && !session.saved.length) return null;
  return <div className="session-dashboard" data-assigned={showTasks}>
    <SessionLibrary />
    {showTasks && <Suspense fallback={null}><AssignedTasks open={session.openTask} /></Suspense>}
  </div>;
}

export function useLibraryActions() {
  const session = useContext(Session);
  return {
    favorites: session ? () => session.show("saved") : undefined,
    notifications: session ? () => session.show("inbox") : undefined,
    unread: session?.unread ?? 0,
  };
}

export function useAccountPanel() {
  const session = useContext(Session);
  return session ? () => session.show("account") : undefined;
}

function SaveButton({ item, session }: { item: Entry; session: Library }) {
  const { t } = useTranslation("navigation");
  const selected = session.saved.some(row => keyOf(row) === keyOf(item));
  const title = t(selected ? "library.remove" : "library.save");
  return <Tooltip content={title} trigger={<IconButton type="button" size="sm" variant="tertiary" className="library-star"
    aria-label={title + " · " + item.title} aria-pressed={selected}
    icon={<Star size={17} weight={selected ? "fill" : "regular"} />}
    disabled={session.saving || session.status !== "ready"}
    onClick={() => session.toggle(item)} />} />;
}

export function AssetPin({ kind, code, title, assetId }: Entry) {
  const session = useContext(Session);
  const allowed = !!code && session?.modules.includes(kind) && (kind !== "dwm" || positiveCatalogId(assetId) != null);
  const visit = allowed ? session?.visit : undefined;
  useEffect(() => {
    visit?.({ kind, code, title, assetId });
  }, [visit, kind, code, title, assetId]);
  if (!allowed || !session) return null;
  return <SaveButton item={{ kind, code, title, assetId }} session={session}/>;
}

export function SessionLibrary({ full = false, initial = "recent" }: { full?: boolean; initial?: Tab }) {
  const session = useContext(Session);
  const { t } = useTranslation("navigation");
  const [tab, select] = useState<Tab>(initial);
  if (!session) return null;
  const entries = session[tab];
  return <section className={full ? "library library-full" : "library library-home"} aria-label={t("library.mySpace")}>
    <div className="library-tabs">
      {(["recent", "saved"] as const).map(key => <button key={key} type="button" aria-pressed={tab === key} onClick={() => select(key)}>
        {key === "recent" ? <ClockCounterClockwise size={16}/> : <Star size={16}/>}
        {t(key === "recent" ? "library.recent" : "library.saved")} <small>{session[key].length}</small>
      </button>)}
      {full && tab === "recent" && entries.length > 0 && (
        <Button type="button" size="sm" variant="tertiary" disabled={session.saving} onClick={session.clear}>
          {t("library.clear")}
        </Button>
      )}
      {!full && <Button type="button" size="sm" variant="tertiary" onClick={() => session.show(tab)}>
        {t("library.all")}<ArrowUpRight size={15}/>
      </Button>}
    </div>
    {session.status === "loading" && <p role="status">{t("library.loading")}</p>}
    {session.status === "error" && <p role="alert">{t("library.loadError")} <Button type="button"
      size="sm" variant="tertiary" onClick={session.reload}>{t("library.retry")}</Button></p>}
    {session.status === "ready" && entries.length === 0 && <p>{t(tab === "saved" ? "library.emptySaved" : "library.emptyRecent")}</p>}
    {session.status === "ready" && (full ? entries : entries.slice(0, 3)).map(entry => {
      const Glyph = kinds[entry.kind];
      return <div key={keyOf(entry)} className="library-row">
        <button type="button" onClick={() => session.open(entry)}>
          <span className="library-icon" data-kind={entry.kind}><Glyph size={18}/></span>
          <span><strong>{entry.title}</strong><code>{entry.code}</code></span>
          <small>{t(`menus.${entry.kind}`)}</small>
        </button>
        <SaveButton item={entry} session={session} />
      </div>;
    })}
    <p className="library-note">{t(API_MODE === "mock" ? "library.mockHint" : "library.hint")}</p>
  </section>;
}
