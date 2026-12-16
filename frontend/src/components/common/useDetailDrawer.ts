import { useLayoutEffect, useRef, type KeyboardEvent } from "react";
import { cycleModalTab, getFocusableElements, useModalOpener } from "../../ui/modalFocus.ts";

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
      if (!(target instanceof Element)) return;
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
    if (event.defaultPrevented) return;
    if (event.key === "Tab") cycleModalTab(event, event.currentTarget);
    if (event.key === "Escape") {
      event.preventDefault();
      onClose();
    }
  }

  return { ref, tabIndex: -1, onKeyDown };
}
