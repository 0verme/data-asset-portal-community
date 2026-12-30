import { z } from "zod";
import { requestRemote } from "./http.ts";

// Private GETs always have their own signal, including the navbar badge.
// They must not join a request made by the previous account.
const loadMock = import.meta.env?.VITE_API_MODE === "mock"
  ? () => import("../mock/notifications.ts")
  : null;

const count = z.number().int().nonnegative();
const message = z.object({
  id: z.string().regex(/^[a-zA-Z0-9_-]{1,64}$/),
  version: z.number().int().positive(),
  kind: z.enum(["todo", "password"]),
  title: z.string(),
  updatedAt: z.string().min(1),
  read: z.boolean(),
  status: z.enum(["pending", "in_progress", "review", "completed", "ignored"]).nullish(),
  dueDate: z.string().nullish(),
});
const totals = z.object({ unread: count });
const inbox = totals.extend({
  items: z.array(message), page: count.positive(), pageSize: count.positive(), total: count,
});
export type AccountNotification = z.infer<typeof message>;
export type Inbox = z.infer<typeof inbox>;
export type NotificationQuery = Pick<Inbox, "page" | "pageSize"> & { unreadOnly: boolean };
export type ReadSelection = Pick<AccountNotification, "id" | "version"> | { all: true };

export async function getNotifications(
  query: NotificationQuery, signal: AbortSignal | undefined, allowGovernance: boolean, owner: string,
): Promise<Inbox> {
  if (loadMock) return (await loadMock()).getNotifications(query, signal, allowGovernance, owner);
  const data = inbox.parse(await requestRemote("/account/notifications", {
    headers: { "X-DAP-Account": encodeURIComponent(owner) },
    params: { ...query }, signal: signal ?? new AbortController().signal, cache: "no-store",
    suppressTimeoutPayloadLogging: true,
  }));
  if ((!allowGovernance && data.items.some(item => item.kind === "todo"))
    || data.page !== query.page || data.pageSize !== query.pageSize || data.items.length > query.pageSize
    || data.items.length > data.total || data.unread > data.total
    || (query.unreadOnly && (data.unread !== data.total || data.items.some(item => item.read)))) {
    throw new Error("Inconsistent notification page");
  }
  return data;
}

export async function readNotifications(
  selection: ReadSelection, signal: AbortSignal, allowGovernance: boolean, owner: string,
) {
  if (loadMock) return (await loadMock()).readNotifications(selection, signal, allowGovernance, owner);
  return totals.parse(await requestRemote("/account/notifications/read", {
    headers: { "X-DAP-Account": encodeURIComponent(owner) },
    method: "POST", signal, cache: "no-store", suppressTimeoutPayloadLogging: true,
    body: "all" in selection ? { all: true } : { id: selection.id, version: selection.version },
  }));
}
