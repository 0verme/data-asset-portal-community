import { getInitialAuth, hasPermission } from "../auth.ts";
import type { AccountNotification, Inbox, NotificationQuery, ReadSelection } from "../api/notifications.ts";
import { getTodos } from "./governanceTodos.ts";

function canRead(owner: string) {
  const auth = getInitialAuth();
  if (!owner || auth.user !== owner) throw new Error("Account changed");
  return hasPermission(auth, "governance_todo:read");
}

// Persist only the versions of the current account's assigned demo tasks.
// Titles and other private fields are always taken from the live mock catalog.
async function snapshot(owner: string, allowGovernance: boolean, signal?: AbortSignal) {
  signal?.throwIfAborted();
  const tasks = canRead(owner) && allowGovernance
    ? (await getTodos({ view: "mine", sort: "updatedAt", order: "desc", pageSize: Number.MAX_SAFE_INTEGER })).items
    : [];
  signal?.throwIfAborted();
  const key = "dap.mock.inbox.v1." + encodeURIComponent(owner);
  let seen: Record<string, unknown> = {};
  try {
    const stored: unknown = JSON.parse(window.localStorage.getItem(key) || "{}");
    if (stored && typeof stored === "object" && !Array.isArray(stored)) seen = stored as Record<string, unknown>;
  } catch { /* Rebuild an unread list if local storage is unavailable or corrupt. */ }
  const items: AccountNotification[] = canRead(owner) && allowGovernance
    ? tasks.map(({ id, version, title, updatedAt, status, dueDate }) => ({
      id, version, kind: "todo", title, updatedAt, status, dueDate, read: seen[id] === version,
    }))
    : [];
  return { key, items };
}

export async function getNotifications(
  query: NotificationQuery, signal: AbortSignal | undefined, allowGovernance: boolean, owner: string,
): Promise<Inbox> {
  const { items } = await snapshot(owner, allowGovernance, signal);
  const { page, pageSize, unreadOnly } = query;
  const unread = items.filter(item => !item.read);
  const filtered = unreadOnly ? unread : items;
  const start = (page - 1) * pageSize;
  return { items: filtered.slice(start, start + pageSize), page, pageSize, total: filtered.length, unread: unread.length };
}

export async function readNotifications(
  selection: ReadSelection, signal: AbortSignal, allowGovernance: boolean, owner: string,
) {
  const { key, items } = await snapshot(owner, allowGovernance, signal);
  signal.throwIfAborted();
  if (!canRead(owner) || !allowGovernance) throw new Error("Notifications unavailable");
  if ("all" in selection) {
    for (const item of items) item.read = true;
  } else {
    const message = items.find(item => item.id === selection.id && item.version === selection.version);
    if (!message) throw new Error("Notification updated");
    message.read = true;
  }
  const read = items.filter(item => item.read);
  window.localStorage.setItem(key, JSON.stringify(Object.fromEntries(read.map(item => [item.id, item.version]))));
  return { unread: items.length - read.length };
}
