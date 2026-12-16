import { useLayoutEffect, useRef, type KeyboardEvent } from "react";
import { cycleModalTab, getFocusableElements, useModalOpener } from "../../ui/modalFocus.ts";

const HIDDEN_LAYER = '[aria-hidden="true"], [inert]';

// A detail error unmounts the list. Keep only the identity of the initiating
// button until we return, never the row or its detail data.
export function useDetailErrorReturn(
  page: string,
  detailKey: string | null,
  error: string,
  onView: (key: string) => void,
) {
  const origin = useRef<{ key: string; buttonId: string; failed: boolean } | null>(null);

  useLayoutEffect(() => {
    const entry = origin.current;
    if (!entry) return;
    if (page === "view" && detailKey === entry.key) {
      if (error) entry.failed = true;
      return;
    }
    origin.current = null;
    if (page === "list" && entry.failed && document.activeElement === document.body) {
      document.getElementById(entry.buttonId)?.focus();
    }
  }, [page, detailKey, error]);

  return (key: string, buttonId?: string) => {
    origin.current = buttonId ? { key, buttonId, failed: false } : null;
    onView(key);
  };
}

export function useDetailDrawer(open: boolean, onClose: () => void) {
  const ref = useRef<HTMLElement>(null);
  const opener = useModalOpener(open, ref);

  useLayoutEffect(() => {
    const drawer = ref.current;
    if (!open || !drawer) {
      const button = opener.current;
      if (button?.isConnected && button.closest(".indicator-page") && document.activeElement === document.body) {
        button.focus();
      }
      return;
    }
    const first = getFocusableElements(drawer)[0] ?? drawer;
    first.focus({ preventScroll: true });

    const keepFocus = (event: FocusEvent) => {
      const target = event.target;
      // A separate confirmation dialog owns focus while it is open.
      if (!(target instanceof Element) || drawer.closest(HIDDEN_LAYER)) return;
      if (drawer.contains(target)) {
        target.scrollIntoView({ block: "nearest", inline: "nearest" });
      } else if (!target.closest('[aria-modal="true"]')) {
        first.focus({ preventScroll: true });
      }
    };
    drawer.ownerDocument.addEventListener("focusin", keepFocus, true);
    return () => drawer.ownerDocument.removeEventListener("focusin", keepFocus, true);
  }, [open, opener]);

  function onKeyDown(event: KeyboardEvent<HTMLElement>) {
    // The trigger can still have focus until the confirmation's first frame.
    if (event.defaultPrevented || event.currentTarget.closest(HIDDEN_LAYER)) return;
    if (event.key === "Tab") cycleModalTab(event, event.currentTarget);
    if (event.key === "Escape") {
      event.preventDefault();
      onClose();
    }
  }

  return { ref, tabIndex: -1, onKeyDown };
}
