import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";
import {
  cloneElement,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentProps,
  type ComponentPropsWithoutRef,
  type CSSProperties,
  type ReactElement,
  type ReactNode,
} from "react";
import { Dialog as KumoDialogPrimitive } from "@cloudflare/kumo/primitives/dialog";
import { Tooltip as KumoTooltipPrimitive } from "@cloudflare/kumo/primitives/tooltip";
import { TooltipProvider } from "@cloudflare/kumo/components/tooltip";
import { DropdownMenu as KumoDropdownMenu } from "@cloudflare/kumo/components/dropdown";
import { Popover as KumoPopover } from "@cloudflare/kumo/components/popover";
import { LayerCard as KumoLayerCard } from "@cloudflare/kumo/components/layer-card";
import type { PortalContainer } from "@cloudflare/kumo";
import { forwardRef } from "react";

import { Button } from "./Button.tsx";
import { joinClassNames } from "./classNames.ts";
import {
  OverlayContainerContext,
  useOverlayContainer,
} from "./overlayPortal.ts";
import { cycleModalTab, FOCUSABLE_SELECTOR, getFocusableElements } from "./modalFocus.ts";
import "./overlays.css";

export type DialogRole = "dialog" | "alertdialog";

export interface DialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: ReactNode;
  initialFocus?: ComponentProps<typeof KumoDialogPrimitive.Popup>["initialFocus"];
  titleAdornment?: ReactNode;
  titleAction?: ReactNode;
  description?: ReactNode;
  ariaLabel?: string | undefined;
  children?: ReactNode;
  role?: DialogRole | undefined;
  closeOnOutsideClick?: boolean | undefined;
  busy?: boolean | undefined;
  className?: string | undefined;
  style?: CSSProperties | undefined;
  size?: "sm" | "md" | "lg" | "xl" | undefined;
  container?: PortalContainer | undefined;
}

export function Dialog({
  open,
  onOpenChange,
  title,
  initialFocus,
  titleAdornment,
  titleAction,
  description,
  ariaLabel,
  children,
  role = "dialog",
  closeOnOutsideClick = true,
  busy = false,
  className,
  style,
  size = "md",
  container,
}: DialogProps) {
  const portalContainer = useOverlayContainer(container);
  const popupRef = useRef<HTMLDivElement>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);
  const openRef = useRef(open);
  openRef.current = open;

  useLayoutEffect(() => {
    if (open) {
      const active = document.activeElement;
      if (!returnFocusRef.current && active instanceof HTMLElement && active !== document.body && !popupRef.current?.contains(active)) {
        returnFocusRef.current = active;
      }
      return undefined;
    }
    // WebKit does not focus buttons on pointer activation. Remember the opener
    // before its click opens the controlled Root (which has no primitive Trigger).
    const rememberOpener = (event: Event) => {
      if (!(event.target instanceof Element)) return;
      const target = event.target.closest<HTMLElement>(FOCUSABLE_SELECTOR);
      if (target && !popupRef.current?.contains(target)) returnFocusRef.current = target;
    };
    document.addEventListener("pointerdown", rememberOpener, true);
    document.addEventListener("focusin", rememberOpener, true);
    return () => {
      document.removeEventListener("pointerdown", rememberOpener, true);
      document.removeEventListener("focusin", rememberOpener, true);
    };
  }, [open]);

  useEffect(() => {
    const popup = popupRef.current;
    if (!open || !popup) return undefined;

    const onFocusIn = (event: FocusEvent) => {
      const target = event.target;
      if (!openRef.current || !(target instanceof Node) || popup.contains(target)) return;
      const first = getFocusableElements(popup)[0] ?? popup;
      first.focus({ preventScroll: true });
    };

    popup.ownerDocument.addEventListener("focusin", onFocusIn, true);
    return () => popup.ownerDocument.removeEventListener("focusin", onFocusIn, true);
  }, [open]);

  const handleTabKey = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (!openRef.current || event.key !== "Tab") return;
    const popup = popupRef.current;
    if (!popup) return;

    cycleModalTab(event, popup);
  };

  if (!portalContainer) return null;

  return (
    <KumoDialogPrimitive.Root
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen && busy) return;
        onOpenChange(nextOpen);
      }}
      disablePointerDismissal={busy || !closeOnOutsideClick}
      modal
    >
      <KumoDialogPrimitive.Portal container={portalContainer}>
        <KumoDialogPrimitive.Backdrop className="dap-ui-dialog-backdrop" />
        <KumoLayerCard
          ref={popupRef}
          style={style}
          render={(
            <KumoDialogPrimitive.Popup
              role={role}
              aria-modal={open || undefined}
              inert={!open}
              aria-hidden={open ? undefined : true}
              initialFocus={initialFocus}
              finalFocus={() => returnFocusRef.current?.isConnected ? returnFocusRef.current : false}
              aria-label={title == null ? ariaLabel : undefined}
              onKeyDownCapture={handleTabKey}
            />
          )}
          className={joinClassNames("dap-ui-dialog-popup", `dap-ui-dialog-${size}`, className)}
        >
          <OverlayContainerContext.Provider value={popupRef}>
            {title != null || titleAdornment != null || titleAction != null ? (
              <div className="dap-ui-dialog-heading">
                {titleAdornment != null ? <span className="dap-ui-dialog-title-adornment" aria-hidden="true">{titleAdornment}</span> : null}
                {title != null ? <KumoDialogPrimitive.Title className="dap-ui-dialog-title">{title}</KumoDialogPrimitive.Title> : null}
                {titleAction != null ? <span className="dap-ui-dialog-title-action">{titleAction}</span> : null}
              </div>
            ) : null}
            {description != null ? (
              <KumoDialogPrimitive.Description className="dap-ui-dialog-description">
                {description}
              </KumoDialogPrimitive.Description>
            ) : null}
            {children}
          </OverlayContainerContext.Provider>
        </KumoLayerCard>
      </KumoDialogPrimitive.Portal>
    </KumoDialogPrimitive.Root>
  );
}

export interface ConfirmDialogProps {
  open: boolean;
  title?: string | undefined;
  content?: ReactNode | undefined;
  desc?: ReactNode | undefined;
  details?: readonly string[] | undefined;
  confirmKeyword?: string | undefined;
  confirmKeywordLabel?: string | undefined;
  keywordPlaceholder?: string | undefined;
  confirmText?: string | undefined;
  cancelText?: string | undefined;
  busy?: boolean | undefined;
  danger?: boolean | undefined;
  maskClosable?: boolean | undefined;
  onConfirm?: (() => void | Promise<unknown>) | undefined;
  onCancel?: (() => void) | undefined;
}

type ConfirmCopy = Pick<ConfirmDialogProps,
  "title" | "content" | "desc" | "details" | "confirmText" | "cancelText" | "confirmKeywordLabel" | "keywordPlaceholder"
>;

export interface ConfirmOptions extends Omit<ConfirmDialogProps, "open" | "busy"> {
  renderCopy?: ((t: TFunction<"common">) => ConfirmCopy) | undefined;
  preset?: "discard" | { toggleEnabled: boolean; name: string } | undefined;
}

export function ConfirmDialog({
  open,
  title,
  content,
  desc,
  details = [],
  confirmKeyword = "",
  confirmKeywordLabel,
  keywordPlaceholder = "",
  confirmText,
  cancelText,
  busy = false,
  danger = false,
  maskClosable = true,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const { t } = useTranslation("common");
  const [internalBusy, setInternalBusy] = useState(false);
  const [keywordValue, setKeywordValue] = useState("");
  const cancelRef = useRef<HTMLButtonElement>(null);
  const keywordInputId = useId();
  const keywordHintId = useId();
  const pending = busy || internalBusy;
  const normalizedKeyword = String(confirmKeyword || "").trim();
  const keywordMatched = !normalizedKeyword || keywordValue.trim() === normalizedKeyword;
  const body = desc != null ? desc : content === undefined ? t("shared.deleteWarning") : content;

  useEffect(() => {
    if (!open) {
      setInternalBusy(false);
      setKeywordValue("");
    }
  }, [open]);

  const handleConfirm = async () => {
    if (pending || !keywordMatched) return;
    try {
      const result = onConfirm?.();
      if (result && typeof result.then === "function") {
        setInternalBusy(true);
        await result;
      }
    } catch {
      // A rejected action keeps the confirmation open for the caller to report its error.
    } finally {
      setInternalBusy(false);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onCancel?.();
      }}
      title={title ?? t("shared.deleteTitle")}
      initialFocus={cancelRef}
      role="alertdialog"
      closeOnOutsideClick={maskClosable}
      busy={pending}
      size="sm"
      className={danger ? "confirm-card dap-ui-confirm-danger" : "confirm-card"}
    >
      {body ? <div className="dap-ui-confirm-description">{body}</div> : null}
      {details.length ? (
        <ul className="dap-ui-confirm-details">
          {details.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}
        </ul>
      ) : null}
      {normalizedKeyword ? (
        <div className="confirm-keyword dap-ui-confirm-keyword">
          <label htmlFor={keywordInputId}>{confirmKeywordLabel ?? t("shared.keyword")}</label>
          <input
            id={keywordInputId}
            className="dap-ui-confirm-keyword-input"
            type="text"
            value={keywordValue}
            placeholder={keywordPlaceholder || normalizedKeyword}
            aria-describedby={keywordHintId}
            onChange={(event) => setKeywordValue(event.target.value)}
            disabled={pending}
          />
          <p id={keywordHintId}>{t("confirmKeywordHint", { keyword: normalizedKeyword })}</p>
        </div>
      ) : null}
      <div className="dap-ui-dialog-actions">
        <Button ref={cancelRef} variant="secondary" type="button" onClick={onCancel} disabled={pending}>
          {cancelText ?? t("action.cancel")}
        </Button>
        <Button
          variant={danger ? "danger" : "primary"}
          type="button"
          onClick={handleConfirm}
          disabled={pending || !keywordMatched}
        >
          {pending ? t("shared.processing") : confirmText ?? t("shared.delete")}
        </Button>
      </div>
    </Dialog>
  );
}

export function ConfirmDialogHost() {
  const { t } = useTranslation("common");
  const [state, setState] = useState<{ open: boolean; options: ConfirmOptions; busy: boolean }>({
    open: false,
    options: {},
    busy: false,
  });
  const resolverRef = useRef<((result: boolean) => void) | null>(null);

  useEffect(() => {
    openConfirm = (options: ConfirmOptions) => {
      if (resolverRef.current) return Promise.resolve(false);
      return new Promise<boolean>((resolve) => {
        resolverRef.current = resolve;
        setState({ open: true, options, busy: false });
      });
    };
    return () => {
      openConfirm = null;
      resolverRef.current?.(false);
      resolverRef.current = null;
    };
  }, []);

  const settle = (result: boolean) => {
    const resolve = resolverRef.current;
    resolverRef.current = null;
    setState((previous) => ({ ...previous, open: false, busy: false }));
    resolve?.(result);
  };

  const handleConfirm = async () => {
    const { onConfirm } = state.options;
    if (onConfirm) {
      setState((previous) => ({ ...previous, busy: true }));
      try {
        await onConfirm();
      } catch {
        setState((previous) => ({ ...previous, busy: false }));
        return;
      }
    }
    settle(true);
  };

  const options = { ...state.options, ...state.options.renderCopy?.(t) };
  const discard = options.preset === "discard";
  const toggle = typeof options.preset === "object" ? options.preset : undefined;
  const action = toggle ? t(toggle.toggleEnabled ? "shared.disable" : "shared.enable") : undefined;
  return (
    <ConfirmDialog
      open={state.open}
      title={options.title ?? (discard ? t("shared.discardTitle") : action)}
      content={options.content ?? (discard ? t("shared.discardBody") : toggle && action
        ? t("shared.toggle", { action, name: toggle.name ? ` ${toggle.name}` : "" }) : undefined)}
      desc={options.desc}
      details={options.details}
      confirmKeyword={options.confirmKeyword}
      confirmKeywordLabel={options.confirmKeywordLabel}
      keywordPlaceholder={options.keywordPlaceholder}
      confirmText={options.confirmText ?? (discard ? t("shared.discard") : action)}
      cancelText={options.cancelText ?? (discard ? t("shared.continueEditing") : toggle ? t("action.cancel") : undefined)}
      maskClosable={options.maskClosable !== false}
      busy={state.busy}
      danger={options.danger === true}
      onConfirm={handleConfirm}
      onCancel={() => !state.busy && settle(false)}
    />
  );
}

let openConfirm: ((options: ConfirmOptions) => Promise<boolean>) | null = null;

export function confirmAction(options: ConfirmOptions = {}): Promise<boolean> {
  return openConfirm ? openConfirm(options) : Promise.resolve(false);
}

export function confirmDelete(options: ConfirmOptions = {}): Promise<boolean> {
  return confirmAction({
    danger: true,
    ...options,
  });
}

export function DeleteConfirmationContent({ name, typeLabel }: {
  name?: string | undefined;
  typeLabel?: string | undefined;
}) {
  const { t } = useTranslation("common");
  const type = typeLabel ?? t("shared.item");
  return name ? t("shared.deleteNamedItem", { type, name }) : t("shared.deleteItem", { item: type });
}

export interface ConfirmDeleteActionOptions extends ConfirmOptions {
  name?: string | undefined;
  typeLabel?: string | undefined;
  impact?: string | undefined;
  consequences?: readonly string[] | undefined;
}

export function confirmDeleteAction({
  name,
  typeLabel,
  impact = "",
  consequences = [],
  confirmKeyword = "",
  confirmKeywordLabel,
  keywordPlaceholder,
  ...options
}: ConfirmDeleteActionOptions = {}): Promise<boolean> {
  const content = impact || <DeleteConfirmationContent name={name} typeLabel={typeLabel} />;
  return confirmDelete({
    content,
    details: consequences,
    confirmKeyword,
    confirmKeywordLabel,
    keywordPlaceholder,
    ...options,
  });
}

export interface TooltipProps {
  trigger: ReactElement;
  content: ReactNode;
  side?: ComponentProps<typeof KumoTooltipPrimitive.Positioner>["side"];
  align?: ComponentProps<typeof KumoTooltipPrimitive.Positioner>["align"];
  delay?: number | undefined;
  closeDelay?: number | undefined;
  className?: string | undefined;
  container?: PortalContainer | undefined;
}

export function Tooltip({
  trigger,
  content,
  side = "top",
  align = "center",
  delay = 500,
  closeDelay = 0,
  className,
  container,
}: TooltipProps) {
  const portalContainer = useOverlayContainer(container);
  const tooltipId = useId();
  const [open, setOpen] = useState(false);
  const existingDescription = (trigger.props as { "aria-describedby"?: string })["aria-describedby"];
  const describedBy = open
    ? Array.from(new Set([...(existingDescription ?? "").split(/\s+/).filter(Boolean), tooltipId])).join(" ")
    : existingDescription;
  const describedTrigger = describedBy
    ? cloneElement(trigger as ReactElement<{ "aria-describedby"?: string }>, { "aria-describedby": describedBy })
    : trigger;

  if (!portalContainer) return describedTrigger;

  return (
    <KumoTooltipPrimitive.Root open={open} onOpenChange={setOpen}>
      <KumoTooltipPrimitive.Trigger delay={delay} closeDelay={closeDelay} render={describedTrigger} />
      <KumoTooltipPrimitive.Portal container={portalContainer}>
        <KumoTooltipPrimitive.Positioner side={side} align={align} sideOffset={8}>
          <KumoTooltipPrimitive.Popup
            id={tooltipId}
            role="tooltip"
            className={joinClassNames("dap-ui-tooltip-popup", className)}
          >
            {content}
          </KumoTooltipPrimitive.Popup>
        </KumoTooltipPrimitive.Positioner>
      </KumoTooltipPrimitive.Portal>
    </KumoTooltipPrimitive.Root>
  );
}

export { TooltipProvider };

const DapPopoverContent = (props: ComponentProps<typeof KumoPopover.Content>) => {
  const container = useOverlayContainer(props.container);
  return <KumoPopover.Content {...props} container={container} className={joinClassNames("dap-ui-popover-content", props.className)} />;
};

function DapPopoverRoot(props: ComponentProps<typeof KumoPopover>) {
  return <KumoPopover {...props} />;
}

export const Popover = Object.assign(DapPopoverRoot, { ...KumoPopover, Content: DapPopoverContent });

type DropdownContentProps = Omit<ComponentPropsWithoutRef<typeof KumoDropdownMenu.Content>, "className"> & {
  className?: string | undefined;
};

const DapDropdownContent = forwardRef<HTMLDivElement, DropdownContentProps>(function DapDropdownContent(
  { className, container, ...props },
  ref,
) {
  const portalContainer = useOverlayContainer(container);
  return (
    <KumoDropdownMenu.Content
      {...props}
      ref={ref}
      container={portalContainer}
      className={className ?? ""}
      data-dap-ui-layer="dropdown"
    />
  );
});

function DapDropdownRoot(props: ComponentProps<typeof KumoDropdownMenu>) {
  return <KumoDropdownMenu {...props} />;
}

export const DropdownMenu = Object.assign(DapDropdownRoot, { ...KumoDropdownMenu, Content: DapDropdownContent });
