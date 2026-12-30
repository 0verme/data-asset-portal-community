import { useId, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ArrowCounterClockwise, CaretDown, ShieldCheck, ShieldWarning } from "@phosphor-icons/react";

import { Button } from "../../ui/index.ts";

export function AiPanelHeader({ title, icon, state }: { title: string; icon: ReactNode; state: ReactNode }) {
  return (
    <summary>
      <span className="ai-panel-icon" aria-hidden>{icon}</span>
      <strong>{title}</strong>
      {state}
      <CaretDown className="ai-chevron" size={16} aria-hidden />
    </summary>
  );
}

export function AiToggle({ label, help, checked, disabled, onChange }: {
  label: string;
  help: ReactNode;
  checked: boolean;
  disabled: boolean;
  onChange: (checked: boolean) => void;
}) {
  const helpId = useId();
  return (
    <label className="ai-toggle">
      <span>
        <strong>{label}</strong>
        <small id={helpId}>{help}</small>
      </span>
      <input type="checkbox" aria-label={label} aria-describedby={helpId}
        disabled={disabled} checked={checked} onChange={(event) => onChange(event.target.checked)} />
    </label>
  );
}

export function AiSecret({ title, configured, state, help }: {
  title: string;
  configured: boolean;
  state: string;
  help: ReactNode;
}) {
  return (
    <div className="ai-secret">
      <div className="ai-line">
        <strong>{title}</strong>
        <span className="ai-pill" data-tone={configured ? "success" : "warn"}>
          {configured ? <ShieldCheck size={15} aria-hidden /> : <ShieldWarning size={15} aria-hidden />}
          {state}
        </span>
      </div>
      <small>{help}</small>
    </div>
  );
}

export function AiSettingField({ label, help, value, disabled, onChange, error, ...props }: {
  label: string;
  help: ReactNode;
  value: string | number;
  disabled: boolean;
  error: string | null;
  onChange: (value: string) => void;
} & (
  | { type: "number"; min: number; max: number }
  | { type: "text" | "url"; placeholder: string; maxLength: number }
)) {
  const helpId = useId();
  return (
    <label className="ai-setting-field">
      <strong>{label}</strong>
      <input {...props} autoComplete="off" spellCheck={false} value={value} disabled={disabled}
        aria-label={label} aria-describedby={helpId} aria-invalid={!!error}
        onChange={(event) => onChange(event.target.value)} />
      <small id={helpId}>
        {error && <span className="ai-field-error" role="alert">{error}</span>}
        {help}
      </small>
    </label>
  );
}

export function AiDiscardChanges({ disabled, onClick }: { disabled: boolean; onClick: () => void }) {
  const { t } = useTranslation("common");
  return (
    <Button type="button" variant="tertiary" disabled={disabled} className="ai-discard" onClick={onClick}>
      <ArrowCounterClockwise size={15} aria-hidden />{t("aiManagement.discard")}
    </Button>
  );
}

// Early feedback only. The server validates the endpoint and credential binding on save.
export function isAiEndpoint(value: string, rootOnly: boolean): boolean {
  try {
    const url = new URL(value);
    if (url.username || url.password || url.search || url.hash || value.includes("\\")) return false;
    if (rootOnly && url.pathname !== "/") return false;
    const loopback = url.hostname === "localhost" || url.hostname === "[::1]" || /^127\.\d+\.\d+\.\d+$/.test(url.hostname);
    return url.protocol === "https:" || (url.protocol === "http:" && loopback);
  } catch {
    return false;
  }
}
