import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { accountLibrary, type Entry, type LibraryAction, type LibrarySnapshot } from "../../api/accountLibrary.ts";
import { toast } from "../common/index.ts";

export function useAccountLibrary(owner: string | null) {
  const { t } = useTranslation("navigation");
  const [items, setItems] = useState<LibrarySnapshot>({ recent: [], saved: [] });
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [saving, setSaving] = useState(false);
  const active = useRef<AbortController | null>(null);
  const queue = useRef(Promise.resolve());
  const busy = useRef(false);
  const messages = useRef(t);
  useLayoutEffect(() => { messages.current = t; }, [t]);

  // Order the initial load, visits and explicit changes per owner. A slow load
  // must not roll back a newer favorite. Never replay a write after sign-out.
  const run = useCallback((action: LibraryAction) => {
    const signal = active.current?.signal;
    if (!owner || !signal || signal.aborted) return;
    const explicit = action.type === "favorite" || action.type === "clear";
    if (explicit) {
      if (busy.current) return;
      busy.current = true;
      setSaving(true);
    }
    queue.current = queue.current.then(async () => {
      if (signal.aborted) return;
      try {
        const next = await accountLibrary(owner, action, signal);
        if (signal.aborted) return;
        setItems(next);
        setStatus("ready");
      } catch {
        if (signal.aborted) return;
        if (action.type === "load") setStatus("error");
        else if (explicit) toast.error(messages.current("library.writeError"));
        else setStatus("error");
      } finally {
        if (!signal.aborted && explicit) {
          busy.current = false;
          setSaving(false);
        }
      }
    });
  }, [owner]);

  useLayoutEffect(() => {
    if (!owner) return;
    const controller = new AbortController();
    active.current = controller;
    busy.current = false;
    setSaving(false);
    setStatus("loading");
    run({ type: "load" });
    const refresh = () => {
      if (!document.hidden) run({ type: "load" });
    };
    document.addEventListener("visibilitychange", refresh);
    return () => {
      controller.abort();
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [owner, run]);

  const visit = useCallback((entry: Entry) => run({ type: "visit", entry }), [run]);
  const reload = () => {
    setStatus("loading");
    run({ type: "load" });
  };
  return { ...items, visit, status, saving, reload, run };
}
