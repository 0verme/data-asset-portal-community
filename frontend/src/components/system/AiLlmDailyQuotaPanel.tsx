import { refreshAiAvailability } from "../../hooks/useAiAvailability.ts";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { CaretDown, Check, Gauge, Info, Power, Sparkle } from "@phosphor-icons/react";

import {
  DEFAULT_AI_LLM_DAILY_QUOTA,
  getAiLlmDailyQuota,
  supportsAiLlmDailyQuota,
  updateAiLlmDailyQuota,
  type AiLlmDailyQuota,
  type AiLlmDailyQuotaUpdate,
} from "../../api/aiLlmDailyQuota.ts";
import { CredentialField, ProbeButton, ProbeFeedback, useAiConnection } from "./AiConnection.tsx";
import { useAiDraft } from "./useAiDraft.ts";
import { Button } from "../../ui/index.ts";
import {
  AiDiscardChanges, AiPanelHeader, AiSecret, AiSettingField, AiToggle, isAiEndpoint,
} from "./AiSettingsControls.tsx";

const MAX_DAILY_LIMIT = 2_147_483_647;
const MIN_TIMEOUT_MS = 250;
const MAX_TIMEOUT_MS = 60_000;
const MIN_MAX_TOKENS = 64;
const MAX_MAX_TOKENS = 4096;

type QuotaErrorKey = "aiManagement.quota.readFailed" | "aiManagement.quota.saveFailed";
type Invalid = "dailyLimit" | "timeoutMs" | "maxTokens" | "baseUrl" | "model";

function editableValues(quota: AiLlmDailyQuota) {
  return {
    enabled: quota.enabled,
    indicatorDevelopmentEnabled: quota.indicatorDevelopmentEnabled,
    baseUrl: quota.baseUrl,
    model: quota.model,
    dailyLimit: String(quota.dailyLimit),
    timeoutMs: String(quota.timeoutMs),
    maxTokens: String(quota.maxTokens),
    disableThinking: quota.disableThinking,
  };
}

export function AiLlmDailyQuotaPanel({ canEdit, onSaved }: { canEdit: boolean; onSaved?: () => void }) {
  const { t } = useTranslation("common");
  const { t: c } = useTranslation("common", { keyPrefix: "aiManagement.connection" });
  const [quota, setQuota] = useState(DEFAULT_AI_LLM_DAILY_QUOTA);
  const [draft, setDraft] = useState(() => editableValues(DEFAULT_AI_LLM_DAILY_QUOTA));
  const [attempt, setAttempt] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loaded, setLoaded] = useState(false);
  const [saving, setSaving] = useState(false);
  const [failure, setError] = useState<QuotaErrorKey | Error | null>(null);
  const [invalid, setInvalid] = useState<Invalid | null>(null);
  const [saved, setSaved] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const error = failure instanceof Error ? failure.message : failure && t(failure);
  const supported = supportsAiLlmDailyQuota();
  const usageAvailable = supported && loaded && !error;
  const configAvailable = loaded || !supported;
  const split = quota.credentialEditable === true;
  const refreshUsage = () => {
    void getAiLlmDailyQuota().then(({ used, remaining, businessDate }) => {
      setQuota(last => ({ ...last, used, remaining, businessDate }));
      setUsageStale(false);
    }).catch(() => setUsageStale(true));
  };
  const [usageStale, setUsageStale] = useState(false);
  const connection = useAiConnection({
    baseUrl: draft.baseUrl.trim(), model: draft.model.trim(), disableThinking: draft.disableThinking,
  }, quota.baseUrl, quota.apiKeyConfigured, split && canEdit, refreshUsage);
  const locked = !canEdit || !supported || !loaded || loading || saving || !!connection.pending;
  const current = editableValues(quota);
  const cache = useAiDraft("llm", split && canEdit, current, draft, setDraft);
  const dirty = cache.dirty || connection.dirty;
  const ready = quota.apiKeyConfigured && !!quota.baseUrl && !!quota.model;
  const switchingBlocked = split && !quota.enabled && (dirty || !ready);

  const applyLoaded = (value: AiLlmDailyQuota): void => {
    setQuota(value);
    setUsageStale(false);
    connection.change(undefined);
    setDraft(editableValues(value));
    setLoaded(true);
    setError(null);
  };

  useEffect(() => {
    let active = true;
    getAiLlmDailyQuota()
      .then((value) => {
        if (active) applyLoaded(value);
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason : "aiManagement.quota.readFailed");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [attempt]);

  const edit = (values: Partial<typeof draft>) => {
    connection.clearProbe();
    setDraft((previous) => ({ ...previous, ...values }));
    setError(null);
    setInvalid(null);
    setSaved(false);
  };

  const reject = (field: Invalid) => {
    setInvalid(field);
    requestAnimationFrame(() => form.current?.querySelector<HTMLInputElement>("input[aria-invalid=true]")?.focus());
  };

  const send = async (changes: AiLlmDailyQuotaUpdate) => {
    setSaving(true);
    setError(null);
    setSaved(false);
    try {
      const value = await updateAiLlmDailyQuota(changes);
      refreshAiAvailability();
      onSaved?.();
      if (split && changes.enabled === false && dirty) {
        // Stopping an active service must never submit or discard unsaved fields.
        setQuota(value);
        setDraft(previous => ({ ...previous, enabled: false }));
      } else {
        applyLoaded(value);
        setSaved(true);
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason : "aiManagement.quota.saveFailed");
    } finally {
      setSaving(false);
    }
  };

  const save = async (): Promise<void> => {
    if (locked || (split && (!dirty || connection.warning))) return;
    const dailyLimit = Number(draft.dailyLimit);
    const timeoutMs = Number(draft.timeoutMs);
    const maxTokens = Number(draft.maxTokens);
    if (!Number.isSafeInteger(dailyLimit) || dailyLimit < 1 || dailyLimit > MAX_DAILY_LIMIT) return reject("dailyLimit");
    const baseUrl = draft.baseUrl.trim();
    const model = draft.model.trim();
    // Older quota-only responses omit model settings. Send changes only, so the
    // server can retain those values and an independent limit update stays valid.
    const changes: AiLlmDailyQuotaUpdate = {};
    if (split && connection.credential !== undefined) {
      changes.credential = connection.credential;
      if (connection.credential) {
        if (!baseUrl) return reject("baseUrl");
        changes.baseUrl = baseUrl;
      }
    }
    if (!split && draft.enabled !== quota.enabled) changes.enabled = draft.enabled;
    if (draft.indicatorDevelopmentEnabled !== quota.indicatorDevelopmentEnabled) {
      changes.indicatorDevelopmentEnabled = draft.indicatorDevelopmentEnabled;
    }
    if (baseUrl !== quota.baseUrl) changes.baseUrl = baseUrl;
    if (model !== quota.model) changes.model = model;
    if (draft.disableThinking !== quota.disableThinking) changes.disableThinking = draft.disableThinking;
    if (timeoutMs !== quota.timeoutMs) changes.timeoutMs = timeoutMs;
    if (maxTokens !== quota.maxTokens) changes.maxTokens = maxTokens;
    const settingsChanged = Object.keys(changes).length > 0;
    if (draft.enabled && settingsChanged) {
      if (!baseUrl && (quota.availability !== undefined || changes.baseUrl !== undefined)) return reject("baseUrl");
      if (!model && (quota.availability !== undefined || changes.model !== undefined)) return reject("model");
    }
    if (changes.baseUrl && !isAiEndpoint(changes.baseUrl, false)) return reject("baseUrl");
    if (!Number.isSafeInteger(timeoutMs) || timeoutMs < MIN_TIMEOUT_MS || timeoutMs > MAX_TIMEOUT_MS) return reject("timeoutMs");
    if (!Number.isSafeInteger(maxTokens) || maxTokens < MIN_MAX_TOKENS || maxTokens > MAX_MAX_TOKENS) return reject("maxTokens");
    if (!split && (!settingsChanged || dailyLimit !== quota.dailyLimit)) changes.dailyLimit = dailyLimit;
    if (Object.keys(changes).length) {
      await send(changes);
    } else if (split) {
      // Normalizing whitespace or numeric input can leave nothing to write.
      // Clear the draft so the separate activation switch is available again.
      setDraft(current);
    }
  };

  const summary = loading ? t("aiManagement.quota.loading")
    : usageAvailable ? t("aiManagement.quota.remaining", { count: quota.remaining })
    : supported ? t("aiManagement.quota.unavailable") : t("aiManagement.quota.mock");

  return (
    <>
    <details className={split ? "rag-config-panel ai-model-panel" : "rag-config-panel llm-quota-panel"} open>
      <AiPanelHeader icon={<Sparkle size={20} />} title={split ? c("title") : t("aiManagement.quota.title")}
        state={split ? <span className="ai-pill" data-tone={quota.availability === "enabled" ? "success" : "muted"}>
          <Power size={15} aria-hidden />{quota.availability === "enabled" ? c("on") : c("off")}
        </span> : <span className="ai-pill" data-tone={usageAvailable ? "accent" : "muted"}><Gauge size={16} aria-hidden />{summary}</span>} />
      <form ref={form} className="ai-form" noValidate onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <p className="ai-caption">{split ? c("description") : t("aiManagement.quota.description")}</p>
        {!supported && <div className="rag-config-message" role="status">{t("aiManagement.quota.mockNotice")}</div>}
        {loading && <div className="rag-config-message" role="status">{t("aiManagement.quota.reading")}</div>}
        {!loaded && !loading && (
          <div className="rag-config-error" role="alert">
            {error}
            <Button type="button" size="sm" onClick={() => {
              setError(null);
              setLoading(true);
              setAttempt((value) => value + 1);
            }}>{t("aiManagement.reload")}</Button>
          </div>
        )}
        {loaded && quota.availability === "forced_off" && (
          <div className="rag-config-message ai-warning" role="status">{t("aiManagement.quota.forcedOff")}</div>
        )}
        {loaded && quota.availability === "invalid_deployment" && (
          <div className="rag-config-error" role="alert">{t("aiManagement.quota.invalidDeployment")}</div>
        )}
        {!split && (usageAvailable ? <AiMeter quota={quota} />
          : !loading && supported && <small>{t("aiManagement.quota.noUsageStats")}</small>)}
        {cache.restored && <div className="rag-config-message" role="status">{c("restored")}</div>}
        <div className="ai-fields">
          {!split && <AiSettingField label={t("aiManagement.quota.dailyLimit")} type="number" min={1} max={MAX_DAILY_LIMIT}
            value={configAvailable ? draft.dailyLimit : ""} disabled={locked} onChange={(dailyLimit) => edit({ dailyLimit })}
            error={invalid === "dailyLimit" ? t("aiManagement.quota.invalidLimit") : null}
            help={t("aiManagement.quota.limitRange")} />}
          <AiToggle label={t("aiManagement.quota.enabled")} checked={draft.enabled}
            disabled={locked || switchingBlocked} onChange={(enabled) => split ? void send({ enabled }) : edit({ enabled })}
            help={!split ? t("aiManagement.quota.enabledDescription")
              : dirty && !quota.enabled ? c("saveFirst") : !quota.enabled && !ready ? c("enableHint") : c("instant")} />
          <AiToggle label={t("aiManagement.quota.indicatorDevelopment")} checked={draft.indicatorDevelopmentEnabled}
            disabled={locked || !draft.enabled} onChange={(indicatorDevelopmentEnabled) => edit({ indicatorDevelopmentEnabled })}
            help={<>{t("aiManagement.quota.indicatorDevelopmentDescription")}{" "}
              {!draft.enabled && t("aiManagement.quota.indicatorDevelopmentRequiresAsk")}</>} />
          <AiSettingField label={t("aiManagement.quota.baseUrl")} type="url" maxLength={2048}
            value={configAvailable ? draft.baseUrl : ""} disabled={locked} onChange={(baseUrl) => edit({ baseUrl })}
            placeholder={t("aiManagement.quota.baseUrlPlaceholder")} help={t("aiManagement.quota.baseUrlDescription")}
            error={invalid === "baseUrl" ? t("aiManagement.invalidModelUrl") : null} />
          {split && <CredentialField connection={connection} disabled={locked} enabled={quota.enabled} onEdit={() => edit({})} />}
          <div className="ai-model-row">
            <AiSettingField label={t("aiManagement.quota.model")} type="text" maxLength={128}
              value={configAvailable ? draft.model : ""} disabled={locked} onChange={(model) => edit({ model })}
              placeholder={t("aiManagement.quota.modelPlaceholder")} help={t("aiManagement.quota.modelDescription")}
              error={invalid === "model" ? t("aiManagement.modelRequired") : null} />
            {connection.editable && <ProbeButton models connection={connection} disabled={locked} />}
          </div>
          {connection.result?.models && (
            <div className="ai-model-choices">
              <label>{c("models", { count: connection.result.models.length })}
                <select value="" aria-label={c("choose")} disabled={locked} onChange={event => edit({ model: event.target.value })}>
                  <option disabled value="">{c("choose")}</option>
                  {connection.result.models.map(id => <option key={id} value={id}>{id}</option>)}
                </select>
              </label>
            </div>
          )}
          <div className="ai-pair">
            <AiSettingField label={t("aiManagement.quota.timeoutMs")} type="number" min={MIN_TIMEOUT_MS} max={MAX_TIMEOUT_MS}
              value={configAvailable ? draft.timeoutMs : ""} disabled={locked} onChange={(timeoutMs) => edit({ timeoutMs })}
              error={invalid === "timeoutMs" ? t("aiManagement.quota.invalidTimeout") : null}
              help={t("aiManagement.quota.timeoutRange")} />
            <AiSettingField label={t("aiManagement.quota.maxTokens")} type="number" min={MIN_MAX_TOKENS} max={MAX_MAX_TOKENS}
              value={configAvailable ? draft.maxTokens : ""} disabled={locked} onChange={(maxTokens) => edit({ maxTokens })}
              error={invalid === "maxTokens" ? t("aiManagement.quota.invalidMaxTokens") : null}
              help={t("aiManagement.quota.maxTokensRange")} />
          </div>
          <AiToggle label={t("aiManagement.quota.disableThinking")} checked={draft.disableThinking}
            disabled={locked} onChange={(disableThinking) => edit({ disableThinking })}
            help={t("aiManagement.quota.disableThinkingDescription")} />
          {!split && supported && loaded && <AiSecret title={t("aiManagement.quota.apiKeyConfigured")} configured={quota.apiKeyConfigured}
            state={quota.apiKeyConfigured ? t("aiManagement.quota.apiKeyReady") : t("aiManagement.quota.apiKeyMissing")}
            help={<>{t("aiManagement.quota.apiKeyDescription")} {t("aiManagement.quota.enabledRequirement")}</>} />}
        </div>

        {connection.editable && <>
          <small>{c("cost")}</small>
          <ProbeFeedback connection={connection} />
        </>}
        {loaded && error && <div className="rag-config-error" role="alert">{error}</div>}
        {saved && <div className="rag-config-message ai-saved" role="status">{split ? c("saved") : t("aiManagement.quota.saved")}</div>}
        <div className="ai-actions">
          {dirty && canEdit && <AiDiscardChanges disabled={locked} onClick={() => { edit(current); connection.change(undefined); }} />}
          {connection.editable && <ProbeButton connection={connection} disabled={locked || !draft.model.trim()} />}
          <Button type="submit" variant="primary" disabled={locked || (split && (!dirty || !!connection.warning))}>
            <Check size={16} aria-hidden />{saving ? t("aiManagement.quota.saving") : split ? t("aiManagement.rag.save") : t("aiManagement.quota.save")}
          </Button>
        </div>
        {!split && <AiUsageRules />}
      </form>
    </details>
    {split && <AiUsagePanel quota={quota} canEdit={canEdit} stale={usageStale}
      onSaved={(value) => {
        setUsageStale(false);
        setQuota(last => ({ ...last, dailyLimit: value.dailyLimit, used: value.used,
          remaining: value.remaining, businessDate: value.businessDate }));
        setDraft(last => ({ ...last, dailyLimit: String(value.dailyLimit) }));
      }} />}
    </>
  );
}

function AiUsageRules() {
  const { t } = useTranslation("common");
  return <details className="ai-info">
          <summary><Info size={15} aria-hidden />{t("aiManagement.rules")}<CaretDown size={14} className="ai-chevron" aria-hidden /></summary>
          <small>{t("aiManagement.quota.sharedDescription")} {t("aiManagement.quota.footnote")}</small>
        </details>;
}

function AiMeter({ quota }: { quota: AiLlmDailyQuota }) {
  const { t, i18n } = useTranslation("common");
  return <div className="ai-meter" role="status">
            <div className="ai-line">
              <span>{t("aiManagement.quota.sharedLabel")}</span>
              <span>{t("aiManagement.quota.resetDate", { date: quota.businessDate, timezone: quota.timezone })}</span>
            </div>
            <div className="ai-line">
              <strong>{quota.used.toLocaleString(i18n.language)} <span>/ {quota.dailyLimit.toLocaleString(i18n.language)}</span></strong>
              <span>{t("aiManagement.quota.usageValues", { used: quota.used, remaining: quota.remaining })}</span>
            </div>
            <progress max={quota.dailyLimit} value={Math.min(quota.used, quota.dailyLimit)} aria-label={t("aiManagement.quota.usage")} />
            <span>{t("aiManagement.quota.resetTime")}</span>
          </div>;
}

function AiUsagePanel({ quota, stale, canEdit, onSaved }: {
  quota: AiLlmDailyQuota; stale: boolean; canEdit: boolean; onSaved: (quota: AiLlmDailyQuota) => void;
}) {
  const { t } = useTranslation("common");
  const [draft, setDraft] = useState({ dailyLimit: String(quota.dailyLimit) });
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState(false);
  const [invalid, setInvalid] = useState(false);
  const current = { dailyLimit: String(quota.dailyLimit) };
  const cache = useAiDraft("quota", canEdit, current, draft, setDraft);
  const edit = (dailyLimit: string) => {
    setDraft({ dailyLimit });
    setInvalid(false);
    setSaved(false);
    setError(false);
  };
  const save = async () => {
    if (!canEdit || saving || !cache.dirty) return;
    const value = Number(draft.dailyLimit);
    if (!Number.isSafeInteger(value) || value < 1 || value > MAX_DAILY_LIMIT) return setInvalid(true);
    setSaving(true);
    setError(false);
    try {
      const next = await updateAiLlmDailyQuota({ dailyLimit: value });
      onSaved(next);
      edit(String(next.dailyLimit));
      setSaved(true);
    } catch {
      setError(true);
    } finally {
      setSaving(false);
    }
  };
  return <details className="rag-config-panel ai-usage-panel" open>
    <AiPanelHeader icon={<Gauge size={20} />} title={t("aiManagement.quota.title")}
      state={<span className="ai-pill" data-tone="accent">{t("aiManagement.quota.remaining", { count: quota.remaining })}</span>} />
    <form className="ai-form ai-usage" noValidate onSubmit={event => { event.preventDefault(); void save(); }}>
      <div>
        <AiMeter quota={quota} />
        {stale && <small role="alert">{t("aiManagement.connection.stale")}</small>}
        <AiUsageRules />
      </div>
      <div>
        {cache.restored && <small role="status">{t("aiManagement.connection.restored")}</small>}
        <AiSettingField label={t("aiManagement.quota.dailyLimit")} type="number" min={1} max={MAX_DAILY_LIMIT}
          value={draft.dailyLimit} disabled={!canEdit || saving} onChange={edit}
          error={invalid ? t("aiManagement.quota.invalidLimit") : null} help={t("aiManagement.quota.limitRange")} />
        {error && <div className="rag-config-error" role="alert">{t("aiManagement.quota.saveFailed")}</div>}
        {saved && <div className="rag-config-message ai-saved" role="status">{t("aiManagement.connection.limitSaved")}</div>}
        <div className="ai-actions">
          {cache.dirty && <AiDiscardChanges disabled={saving} onClick={() => edit(current.dailyLimit)} />}
          <Button type="submit" variant="primary" disabled={!canEdit || saving || !cache.dirty}>
            <Check size={16} aria-hidden />{saving ? t("aiManagement.quota.saving") : t("aiManagement.connection.saveLimit")}
          </Button>
        </div>
      </div>
    </form>
  </details>;
}
