import { useTranslation } from "react-i18next";
import { useEffect, type MouseEventHandler, type ReactNode } from "react";
import { Banner as KumoBanner } from "@cloudflare/kumo/components/banner";
import { Empty as KumoEmpty } from "@cloudflare/kumo/components/empty";
import { Loader as KumoLoader, SkeletonLine } from "@cloudflare/kumo/components/loader";
import { Toasty, createKumoToastManager } from "@cloudflare/kumo/components/toast";
import type { ComponentProps } from "react";
import { Button } from "./Button.tsx";
import { joinClassNames } from "./classNames.ts";
import { createToastId, DEFAULT_TOAST_DURATION, resolveToastDuration } from "./toastConfig.ts";
import {
  ensureOverlayRoot,
  useOverlayPortalRoot,
} from "./overlayPortal.ts";
import "./feedback.css";

export { SkeletonLine };

export type ToastTone = "success" | "error" | "warning" | "info";

export interface ToastOptions {
  duration?: number | undefined;
}

export { DEFAULT_TOAST_DURATION, resolveToastDuration };

const toastManager = createKumoToastManager();
let mountedToastHosts = 0;

function LocalizedToastTitle({ resolveMessage }: { resolveMessage: () => string }) {
  useTranslation();
  return resolveMessage();
}

function emitToast(message: unknown, tone: ToastTone, options: ToastOptions = {}, title?: ReactNode): void {
  const text = typeof message === "string" ? message : String(message ?? "");
  if (mountedToastHosts === 0) {
    if (typeof window !== "undefined") window.alert(text);
    return;
  }

  toastManager.add({
    id: createToastId(text, tone),
    title: title ?? text,
    variant: tone,
    timeout: resolveToastDuration(options.duration),
    priority: tone === "error" ? "high" : "low",
  });
}

export const toast = {
  localized(tone: ToastTone, resolveMessage: () => string, options?: ToastOptions): void {
    emitToast(resolveMessage(), tone, options, <LocalizedToastTitle resolveMessage={resolveMessage} />);
  },
  success: (message: unknown, options?: ToastOptions): void => emitToast(message, "success", options),
  error: (message: unknown, options?: ToastOptions): void => emitToast(message, "error", options),
  warning: (message: unknown, options?: ToastOptions): void => emitToast(message, "warning", options),
  info: (message: unknown, options?: ToastOptions): void => emitToast(message, "info", options),
};

export interface ToastHostProps {
  children?: ReactNode;
}

export function ToastHost({ children }: ToastHostProps) {
  const portalRoot = useOverlayPortalRoot();
  useEffect(() => {
    // Ensure the shared portal exists even if a toast is dispatched immediately after mount.
    const overlayRoot = ensureOverlayRoot();
    if (!overlayRoot) return undefined;
    mountedToastHosts += 1;

    let frame: number | null = null;
    let observedActionBar: HTMLElement | null = null;
    let observedToast: HTMLElement | null = null;
    let resizeObserver: ResizeObserver | null = null;
    const notificationSelector = '[role="region"][aria-label="Notifications"]';

    const syncActionBarOffset = (): void => {
      const region = overlayRoot.querySelector<HTMLElement>(notificationSelector);
      if (!region) return;

      const actionBar = Array.from(document.querySelectorAll<HTMLElement>(".form-action-bar")).find((candidate) => {
        const rect = candidate.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0;
      }) ?? null;

      const surface = actionBar && region.querySelector<HTMLElement>('[data-kumo-part="surface"]');
      if (resizeObserver && (actionBar !== observedActionBar || surface !== observedToast)) {
        resizeObserver.disconnect();
        observedActionBar = actionBar;
        observedToast = surface;
        if (actionBar) resizeObserver.observe(actionBar);
        if (surface) resizeObserver.observe(surface);
      }

      region.toggleAttribute("data-dap-toast-near-action-bar", actionBar !== null);
      if (!actionBar) {
        region.style.removeProperty("--dap-toast-action-bar-bottom");
        return;
      }

      // A scrolled form can leave less than one message above the bar.
      // The header covers the area above main even when it is inside the viewport.
      const bar = actionBar.getBoundingClientRect();
      const topLimit = Math.max(0, actionBar.closest("main")?.getBoundingClientRect().top ?? 0);
      const bottomLimit = window.innerHeight - 12;
      const height = surface?.offsetHeight ?? 0;
      const gap = 16;
      const above = bar.top - topLimit;
      const below = bottomLimit - bar.bottom;
      const placeBelow = above < height + gap && below > above;
      const preferred = placeBelow ? bar.bottom + gap + height : bar.top - gap;
      const toastBottom = Math.min(bottomLimit, Math.max(topLimit + height, preferred));
      region.style.setProperty("--dap-toast-action-bar-bottom", `${window.innerHeight - toastBottom}px`);
    };

    const scheduleSync = (): void => {
      if (frame !== null) return;
      frame = window.requestAnimationFrame(() => {
        frame = null;
        syncActionBarOffset();
      });
    };

    resizeObserver = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(scheduleSync);
    const mutationObserver = new MutationObserver((records) => {
      // A new toast can begin fading in before the next animation frame.
      const inserted = records.some(({ target, addedNodes }) =>
        addedNodes.length > 0 && target instanceof HTMLElement && target.matches(notificationSelector)
        && overlayRoot.contains(target));
      if (inserted) syncActionBarOffset();
      else scheduleSync();
    });
    mutationObserver.observe(document.body, { childList: true, subtree: true });
    window.addEventListener("resize", scheduleSync);
    window.addEventListener("scroll", scheduleSync, true);
    const visualViewport = window.visualViewport;
    visualViewport?.addEventListener("resize", scheduleSync);
    visualViewport?.addEventListener("scroll", scheduleSync);
    syncActionBarOffset();

    return () => {
      if (frame !== null) window.cancelAnimationFrame(frame);
      mutationObserver.disconnect();
      resizeObserver?.disconnect();
      window.removeEventListener("resize", scheduleSync);
      window.removeEventListener("scroll", scheduleSync, true);
      visualViewport?.removeEventListener("resize", scheduleSync);
      visualViewport?.removeEventListener("scroll", scheduleSync);
      const region = overlayRoot.querySelector<HTMLElement>(notificationSelector);
      region?.removeAttribute("data-dap-toast-near-action-bar");
      region?.style.removeProperty("--dap-toast-action-bar-bottom");
      mountedToastHosts = Math.max(0, mountedToastHosts - 1);
      if (mountedToastHosts === 0) toastManager.close();
    };
  }, []);

  return (
    <Toasty
      {...(portalRoot ? { container: portalRoot } : {})}
      toastManager={toastManager}
    >
      {children}
    </Toasty>
  );
}

export type BannerTone = "info" | "warning" | "error" | "neutral";
type KumoBannerProps = ComponentProps<typeof KumoBanner>;

export type BannerProps = Omit<KumoBannerProps, "variant"> & {
  tone?: BannerTone | undefined;
};

const BANNER_VARIANTS: Record<BannerTone, NonNullable<KumoBannerProps["variant"]>> = {
  info: "default",
  warning: "alert",
  error: "error",
  neutral: "secondary",
};

export function Banner({ tone = "info", className, role, ...props }: BannerProps) {
  return (
    <KumoBanner
      {...props}
      role={role ?? (tone === "error" ? "alert" : "status")}
      variant={BANNER_VARIANTS[tone]}
      className={joinClassNames("dap-ui-banner", className)}
    />
  );
}

export interface LoadingStateProps {
  title: ReactNode;
  desc: ReactNode;
  className?: string | undefined;
  label?: string | undefined;
}

export function LoadingState({ title, desc, className, label }: LoadingStateProps) {
  const { t } = useTranslation("common");
  return (
    <div className={joinClassNames("dap-ui-loading-state", className)} role="status" aria-live="polite">
      <KumoLoader aria-label={label ?? t("action.loading")} />
      <h3>{title}</h3>
      <p>{desc}</p>
    </div>
  );
}

export interface EmptyStateProps {
  title: string;
  desc?: string | undefined;
  actionText?: string | undefined;
  onAction?: MouseEventHandler<HTMLButtonElement> | undefined;
  className?: string | undefined;
}

export function EmptyState({ title, desc, actionText, onAction, className }: EmptyStateProps) {
  const contents = actionText && onAction ? (
    <Button variant="secondary" type="button" onClick={onAction}>
      {actionText}
    </Button>
  ) : undefined;

  return (
    <KumoEmpty
      title={title}
      {...(desc !== undefined ? { description: desc } : {})}
      {...(contents !== undefined ? { contents } : {})}
      className={joinClassNames("dap-ui-empty-state", className)}
    />
  );
}

export interface ErrorStateProps {
  title: string;
  desc: ReactNode;
  onRetry?: MouseEventHandler<HTMLButtonElement> | undefined;
  className?: string | undefined;
  retryText?: string | undefined;
}

export function ErrorState({ title, desc, onRetry, className, retryText }: ErrorStateProps) {
  const { t } = useTranslation("common");
  return (
    <Banner
      tone="error"
      title={title}
      description={desc}
      action={onRetry ? <Button variant="secondary" type="button" onClick={onRetry}>{retryText ?? t("shared.reload")}</Button> : undefined}
      className={joinClassNames("dap-ui-error-state", className)}
    />
  );
}
