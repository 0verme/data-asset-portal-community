import { useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { CheckCircle, Key, LockKey, PlugsConnected, Trash } from "@phosphor-icons/react";

import { probeError, testAiConnection, type ProbeResult } from "../../api/aiConnection.ts";
import { Button } from "../../ui/index.ts";
import { isAiEndpoint } from "./AiSettingsControls.tsx";

type Target = { serviceUrl: string } | { baseUrl: string; model: string; disableThinking: boolean };

export function useAiConnection(target: Target, savedUrl: string, configured: boolean, editable: boolean, onTest?: () => void) {
  const { t } = useTranslation("common", { keyPrefix: "aiManagement.connection" });
  const [secret, setSecret] = useState<string | null>();
  const [result, setResult] = useState<ProbeResult | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState<"models" | "test" | null>(null);
  const request = useRef<AbortController | null>(null);
  const rag = "serviceUrl" in target;
  const url = rag ? target.serviceUrl : target.baseUrl;
  const changed = savedUrl.replace(/\/+$/, "") !== url.replace(/\/+$/, "");
  const replacing = typeof secret === "string";
  const typed = secret?.trim();
  const invalid = !!secret && (!typed || !/^[!-~]{1,4096}$/.test(typed));
  const credential = secret === null ? null : typed || undefined;
  const missing = !credential && (!configured || changed || secret !== undefined);
  const warning = invalid ? t("invalid")
    : changed && configured && secret !== null && !credential ? t("rebind")
    : configured && replacing && !credential ? t("replaceHint") : "";
  const canProbe = editable && !missing && !invalid && isAiEndpoint(url, rag);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (!secret) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [secret]);
  const clearProbe = () => {
    request.current?.abort();
    setPending(null);
    setResult(null);
    setError("");
  };
  const change = (value: string | null | undefined) => {
    setSecret(value);
    clearProbe();
  };
  const probe = async (action: "test" | "models") => {
    if (pending || !canProbe) return;
    const controller = new AbortController();
    request.current = controller;
    setPending(action);
    setError("");
    setResult(null);
    try {
      const auth = credential ? { credential } : {};
      const response = await testAiConnection(rag ? { ...target, ...auth } : { ...target, ...auth, action }, controller.signal);
      if (controller.signal.aborted) return;
      if (action === "models" && !response.models?.length) setError(t("errors.MODELS_UNAVAILABLE"));
      else setResult(response);
    } catch (reason) {
      if (!controller.signal.aborted) setError(t(`errors.${probeError(reason)}`));
    } finally {
      if (!controller.signal.aborted) {
        setPending(null);
        if (action === "test") onTest?.();
      }
    }
  };
  return {
    configured, credential, secret, change, editable, rag, warning, pending, error, result,
    dirty: secret !== undefined, canProbe, clearProbe, probe,
  };
}

type Connection = ReturnType<typeof useAiConnection>;

export function CredentialField({ connection, disabled, enabled, onEdit }: {
  connection: Connection; disabled: boolean; enabled: boolean; onEdit: () => void;
}) {
  const { t } = useTranslation("common", { keyPrefix: "aiManagement.connection" });
  const help = useId();
  const inputId = useId();
  const input = useRef<HTMLInputElement>(null);
  const { configured, secret, editable, rag, warning } = connection;
  const write = (value: string | null | undefined) => {
    onEdit();
    connection.change(value);
    if (value === "") requestAnimationFrame(() => input.current?.focus());
  };
  const editing = !configured || typeof secret === "string";
  const label = rag ? t("token") : t("key");
  return <div className="ai-credential">
    <div className="ai-line">
      <label htmlFor={inputId}><strong>{label}</strong></label>
      <span className="ai-pill" data-tone={secret === null || !configured ? "muted" : "success"}>
        {configured ? <LockKey size={14} aria-hidden /> : <Key size={14} aria-hidden />}
        {secret === null ? t("pendingRemoval") : configured ? t("encrypted") : t("unset")}
      </span>
    </div>
    {editable && <div className="ai-key-actions">
      {editing ? (
        <input id={inputId} ref={input} type="password" maxLength={4096} spellCheck={false} autoComplete="new-password"
          aria-label={label} aria-describedby={help} disabled={disabled} placeholder={t("placeholder", { label })}
          value={secret ?? ""} onChange={event => write(event.target.value || (configured ? "" : undefined))} />
      ) : <span className="ai-key-mask">{secret === null ? t("removeHint") : t("hidden")}</span>}
      {configured && (secret !== undefined ? (
        <Button type="button" variant="secondary" size="sm" disabled={disabled} onClick={() => write(undefined)}>
          {t("cancel")}
        </Button>
      ) : <>
        <Button type="button" variant="secondary" size="sm" disabled={disabled} onClick={() => write("")}>{t("replace")}</Button>
        <Button type="button" variant="tertiary" size="sm" className="ai-key-remove"
          disabled={disabled || enabled} onClick={() => write(null)}>
          <Trash size={15} aria-hidden />{t("remove")}
        </Button>
      </>)}
    </div>}
    <small id={help} className={warning ? "ai-field-error" : undefined}>
      {warning || (enabled && configured ? t("turnOff") : t("secretHelp"))}
    </small>
  </div>;
}

export function ProbeButton({ connection, disabled, models = false }: {
  connection: Connection; disabled: boolean; models?: boolean;
}) {
  const { t } = useTranslation("common", { keyPrefix: "aiManagement.connection" });
  const action = models ? "models" : "test";
  return <Button type="button" variant="secondary" size={models ? "sm" : "md"}
    disabled={!connection.canProbe || !!connection.pending || disabled} onClick={() => void connection.probe(action)}>
    {!models && <PlugsConnected size={17} aria-hidden />}
    {connection.pending === action ? t("checking") : models ? t("fetch") : t("test")}
  </Button>;
}

export function ProbeFeedback({ connection }: { connection: Connection }) {
  const { t } = useTranslation("common", { keyPrefix: "aiManagement.connection" });
  if (connection.error) return <div className="rag-config-error" role="alert">{connection.error}</div>;
  if (!connection.result || connection.result.models) return null;
  return <div className="rag-config-message ai-saved" role="status">
    <CheckCircle size={16} aria-hidden /> {t(connection.rag ? "ragPassed" : "passed", { ms: connection.result.latencyMs })}
  </div>;
}
