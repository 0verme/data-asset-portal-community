import { z } from "zod";
import { API_MODE } from "../config/apiMode.ts";
import { positiveCatalogId, type CatalogId } from "../utils/catalogId.ts";
import { requestRemote } from "./http.ts";

const entry = z.object({
  kind: z.enum(["dwm", "indicator", "report", "apiAsset"]),
  code: z.string().min(1),
  title: z.string(),
  assetId: z.union([z.string(), z.number()]).nullish(),
}).transform(item => {
  if (item.kind !== "dwm") return { ...item, assetId: undefined };
  const id = positiveCatalogId(item.assetId);
  if (id == null) throw new Error("Missing asset identity");
  return { ...item, assetId: id };
});

const snapshot = z.object({ recent: z.array(entry).max(30), saved: z.array(entry) });
export type Entry = {
  kind: z.infer<typeof entry>["kind"];
  title: string;
  code: string;
  assetId?: CatalogId | null | undefined;
};
export type LibrarySnapshot = { recent: Entry[]; saved: Entry[] };
export type LibraryAction =
  | { type: "load" | "clear" }
  | { type: "visit"; entry: Entry }
  | { type: "favorite"; entry: Entry; saved: boolean };

function routeKey(item: Entry) {
  return item.kind === "dwm" ? String(item.assetId) : item.code;
}

export function keyOf(item: Entry) {
  return item.kind + "/" + routeKey(item);
}

// Mock operates on synthetic records only. Remote account metadata never goes
// to localStorage, even when the network is unavailable.
function simulate(owner: string, action: LibraryAction): LibrarySnapshot {
  const key = "dap_mock_library_v1:" + encodeURIComponent(owner);
  const raw = localStorage.getItem(key);
  let data: LibrarySnapshot = { recent: [], saved: [] };
  if (raw) {
    try { data = snapshot.parse(JSON.parse(raw)); } catch { /* ignore malformed Mock data */ }
  }
  if (action.type === "load") return data;
  if (action.type === "clear") data.recent = [];
  if ("entry" in action) {
    const item = action.entry;
    const matches = (row: Entry) => keyOf(row) === keyOf(item);
    if (action.type === "visit") {
      data.recent = [item, ...data.recent.filter(row => !matches(row))].slice(0, 30);
      data.saved = data.saved.map(row => matches(row) ? item : row);
    } else {
      data.saved = data.saved.filter(row => !matches(row));
      if (action.saved) data.saved.unshift(item);
    }
  }
  localStorage.setItem(key, JSON.stringify(data));
  return data;
}

export async function accountLibrary(owner: string, action: LibraryAction, signal: AbortSignal): Promise<LibrarySnapshot> {
  if (API_MODE === "mock") return simulate(owner, action);
  const paths = { load: "", clear: "/recent", favorite: "/favorite", visit: "/visit" };
  const request = await requestRemote("/account/library" + paths[action.type], {
    method: action.type === "load" ? "GET" : action.type === "clear" ? "DELETE" : "POST",
    cache: "no-store", signal, suppressTimeoutPayloadLogging: true,
    headers: { "X-DAP-Account": encodeURIComponent(owner) },
    ...("entry" in action ? { body: {
      kind: action.entry.kind, key: routeKey(action.entry),
      ...(action.type === "favorite" ? { saved: action.saved } : {}),
    } } : {}),
  });
  return snapshot.parse(request);
}
