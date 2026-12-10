import type { TFunction } from "i18next";
import React from "react";
import { useTranslation } from "react-i18next";

import { ConfirmDialog, DeleteConfirmationContent, type ConfirmOptions } from "./ConfirmDialog.tsx";

type ConfirmCopy = Pick<ConfirmOptions,
  "title" | "content" | "desc" | "details" | "confirmText" | "cancelText" | "confirmKeywordLabel" | "keywordPlaceholder"
>;

export interface ServiceConfirmOptions extends ConfirmOptions {
  renderCopy?: ((t: TFunction<"common">) => ConfirmCopy) | undefined;
  preset?: "discard" | { toggleEnabled: boolean; name: string } | undefined;
}

let openConfirm: ((options: ServiceConfirmOptions) => Promise<boolean>) | null = null;

export function confirmAction(options: ServiceConfirmOptions = {}): Promise<boolean> {
  if (!openConfirm) {
    return Promise.resolve(false);
  }
  return openConfirm(options);
}

export function confirmDelete(options: ServiceConfirmOptions = {}): Promise<boolean> {
  return confirmAction({
    danger: true,
    ...options,
  });
}

export interface ConfirmDeleteActionOptions extends ServiceConfirmOptions {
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

interface ConfirmDialogState {
  open: boolean;
  options: ServiceConfirmOptions;
  busy: boolean;
}

export function ConfirmDialogHost() {
  const { t } = useTranslation("common");
  const [state, setState] = React.useState<ConfirmDialogState>({ open: false, options: {}, busy: false });
  const resolverRef = React.useRef<((result: boolean) => void) | null>(null);

  React.useEffect(() => {
    openConfirm = (options: ServiceConfirmOptions) => {
      if (resolverRef.current) return Promise.resolve(false);
      return new Promise<boolean>((resolve) => {
        resolverRef.current = resolve;
        setState({ open: true, options, busy: false });
      });
    };
    return () => {
      openConfirm = null;
      const resolve = resolverRef.current;
      resolverRef.current = null;
      resolve?.(false);
    };
  }, []);

  const settle = (result: boolean) => {
    const resolve = resolverRef.current;
    resolverRef.current = null;
    setState((prev) => ({ ...prev, open: false, busy: false }));
    resolve?.(result);
  };

  const handleConfirm = async () => {
    const { onConfirm } = state.options;
    if (onConfirm) {
      setState((prev) => ({ ...prev, busy: true }));
      try {
        await onConfirm();
      } catch {
        setState((prev) => ({ ...prev, busy: false }));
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
