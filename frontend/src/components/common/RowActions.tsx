import { useTranslation } from "react-i18next";
import type { MouseEventHandler, ReactNode } from "react";

import { Icon } from "../ui.tsx";
import { confirmAction, type ConfirmOptions } from "../../ui/index.ts";

export interface RowAction {
  key: string;
  label: ReactNode;
  icon?: string | undefined;
  danger?: boolean | undefined;
  confirm?: true | ConfirmOptions | undefined;
  onClick: () => void | Promise<unknown>;
}

export interface RowToggleAction {
  enabled: boolean;
  label?: string | undefined;
  onToggle: () => void | Promise<unknown>;
}

export interface RowActionsProps {
  viewButtonId?: string | undefined;
  onView?: MouseEventHandler<HTMLButtonElement> | undefined;
  onEdit?: MouseEventHandler<HTMLButtonElement> | undefined;
  extraActions?: readonly RowAction[] | undefined;
  toggle?: RowToggleAction | undefined;
  disabled?: boolean | undefined;
}

export function RowActions({
  viewButtonId,
  onView,
  onEdit,
  extraActions = [],
  toggle,
  disabled = false,
}: RowActionsProps) {
  const { t } = useTranslation("common");
  const runConfirm = async (
    options: true | ConfirmOptions | undefined,
    action: (() => void | Promise<unknown>) | undefined,
  ): Promise<void> => {
    if (!action) return;
    if (!options) {
      action();
      return;
    }
    const opts = options === true ? {} : options;
    if (await confirmAction(opts)) action();
  };

  const handleToggle = async () => {
    if (!toggle) return;
    if (await confirmAction({ preset: { toggleEnabled: toggle.enabled, name: toggle.label ?? "" } })) {
      toggle.onToggle();
    }
  };

  return (
    <div className="row-actions">
      {onView ? (
        <button id={viewButtonId} className="btn" type="button" disabled={disabled} onClick={onView}>
          <Icon name="eye" size={14} />{t("shared.view")}
        </button>
      ) : null}
      {onEdit ? (
        <button className="btn" type="button" disabled={disabled} onClick={onEdit}>
          <Icon name="edit" size={14} />{t("shared.edit")}
        </button>
      ) : null}
      {toggle ? (
        <button
          className={"btn " + (toggle.enabled ? "status-action-disable" : "status-action-enable")}
          type="button"
          disabled={disabled}
          onClick={handleToggle}
        >
          <Icon name={toggle.enabled ? "close" : "check"} size={14} />
          {toggle.enabled ? t("shared.disable") : t("shared.enable")}
        </button>
      ) : null}
      {extraActions.map((action) => (
        <button
          key={action.key}
          className={"btn" + (action.danger ? " ghost-danger" : "")}
          type="button"
          disabled={disabled}
          onClick={() => void runConfirm(action.confirm, action.onClick)}
        >
          {action.icon ? <Icon name={action.icon} size={14} /> : null}
          {action.label}
        </button>
      ))}
    </div>
  );
}
