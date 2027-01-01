import { refreshAiAvailability } from "../../hooks/useAiAvailability.ts";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import {
  CaretDown, Check, CheckCircle, Cloud, Database, FlowArrow, MinusCircle, Pulse, WarningCircle,
} from "@phosphor-icons/react";

import {
  DEFAULT_RAG_SEARCH_CONFIG,
  getRagSearchConfig,
  getRagSearchDiagnostics,
  supportsRagSearchConfig,
  updateRagSearchConfig,
  type RagSearchConfig,
  type RagSearchDiagnostics,
} from "../../api/ragSearchConfig.ts";
import { CredentialField, ProbeButton, ProbeFeedback, useAiConnection } from "./AiConnection.tsx";
import { useAiDraft } from "./useAiDraft.ts";
import { Button } from "../../ui/index.ts";
import {
  AiDiscardChanges, AiPanelHeader, AiSecret, AiSettingField, AiToggle, isAiEndpoint,
} from "./AiSettingsControls.tsx";
import { RagServiceDiagnostics } from "./RagServiceDiagnostics.tsx";

type Invalid = "topK" | "timeoutMs" | "serviceUrl";

// Settings and diagnostics come from separate endpoints. Ignore malformed probes
// without discarding an editable settings response or claiming the index is ready.
const diagnosticsSchema = z.object({
  status: z.enum(["disabled", "ready", "unavailable", "not_checked"]),
  modelStatus: z.enum(["configured", "disabled", "not_configured", "unavailable"]).optional(),
  catalogAsk: z.enum(["configured", "disabled", "unauthorized", "retrieval_unavailable", "model_unavailable"]).optional(),
  health: z.enum(["ok", "unknown", "unavailable"]).optional(),
  ready: z.boolean().optional(),
  tokenConfigured: z.boolean().optional(),
  dapMode: z.enum(["local", "external", "hybrid"]).optional(),
  eligibleBranches: z.array(z.enum(["local", "external"])).optional(),
  reasonCode: z.string().nullish(),
  externalBlockReason: z.string().nullish(),
  externalStrategy: z.string().optional(),
  indexConsistency: z.object({
    reason: z.string().nullable(),
    indexGeneration: z.string().optional(),
    sourceRevision: z.string().optional(),
    modelId: z.string().optional(),
    modelDimension: z.number().int().positive().optional(),
    verifiedAt: z.string().optional(),
    builtAt: z.iso.datetime({ offset: true }).optional(),
    published: z.boolean().optional(),
    modelVerified: z.boolean().optional(),
    indexedTables: z.number().int().nonnegative().optional(),
    sourceTables: z.number().int().nonnegative().optional(),
    indexedFields: z.number().int().nonnegative().optional(),
    sourceFields: z.number().int().nonnegative().optional(),
  }).optional(),
});

function checkedSnapshot(data: RagSearchDiagnostics) {
  return diagnosticsSchema.safeParse(data).success ? { data, time: new Date() } : null;
}

function editableValues(config: RagSearchConfig) {
  return {
    enabled: config.enabled,
    retrievalMode: config.retrievalMode,
    serviceUrl: config.serviceUrl,
    topK: String(config.topK),
    timeoutMs: String(config.timeoutMs),
  };
}

export function RagSearchConfigPanel({ canEdit, onDiagnostic, modelRevision = 0 }: {
  modelRevision?: number;
  canEdit: boolean;
  onDiagnostic?: (value: RagSearchDiagnostics | undefined) => void;
}) {
  const { t } = useTranslation("common");
  const { t: c } = useTranslation("common", { keyPrefix: "aiManagement.connection" });
  const [stored, setStored] = useState<RagSearchConfig | null>(null);
  const [config, setConfig] = useState(() => editableValues(DEFAULT_RAG_SEARCH_CONFIG));
  const [diagnostic, setDiagnostic] = useState<{ data: RagSearchDiagnostics; time: Date } | null>(null);
  useEffect(() => { onDiagnostic?.(diagnostic?.data); }, [onDiagnostic, diagnostic]);
  const checkRevision = useRef(0);
  const [attempt, setAttempt] = useState(0);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [checking, setChecking] = useState(false);
  const [failure, setFailure] = useState<Error | "aiManagement.rag.saveFailed" | null>(null);
  const [invalid, setInvalid] = useState<Invalid | null>(null);
  const [saved, setSaved] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const supported = supportsRagSearchConfig();
  const oldServer = stored?.retrievalMode === "hybrid";
  const managed = stored?.credentialEditable === true && !oldServer;
  const connection = useAiConnection({ serviceUrl: config.serviceUrl.trim() }, stored?.serviceUrl ?? "",
    stored?.tokenConfigured ?? false, managed && canEdit);
  const locked = !canEdit || !supported || !stored || saving || oldServer || !!connection.pending;
  const current = editableValues(stored ?? DEFAULT_RAG_SEARCH_CONFIG);
  const cache = useAiDraft("rag", managed && canEdit, current, config, setConfig);
  const dirty = cache.dirty || connection.dirty;
  const needsSetup = !stored?.tokenConfigured || !stored.serviceUrl;

  const applyLoaded = (value: RagSearchConfig) => {
    setStored(value);
    setConfig(editableValues(value));
    connection.change(undefined);
  };

  useEffect(() => {
    let active = true;
    const revision = ++checkRevision.current;
    Promise.allSettled([getRagSearchConfig(), getRagSearchDiagnostics()])
      .then(([settings, health]) => {
        if (!active) return;
        setLoading(false);
        if (settings.status === "rejected") return;
        applyLoaded(settings.value);
        if (revision === checkRevision.current && health.status === "fulfilled") setDiagnostic(checkedSnapshot(health.value));
      });
    return () => { active = false; };
  }, [attempt]);

  const edit = (values: Partial<typeof config>) => {
    connection.clearProbe();
    setConfig((previous) => ({ ...previous, ...values }));
    setFailure(null);
    setInvalid(null);
    setSaved(false);
  };

  const reject = (field: Invalid) => {
    setInvalid(field);
    requestAnimationFrame(() => form.current?.querySelector<HTMLInputElement>("input[aria-invalid=true]")?.focus());
  };

  // The diagnostics endpoint always checks persisted settings, never the draft.
  const check = async () => {
    const revision = ++checkRevision.current;
    setChecking(true);
    try {
      const data = await getRagSearchDiagnostics();
      if (revision === checkRevision.current) setDiagnostic(checkedSnapshot(data));
    } catch {
      if (revision === checkRevision.current) setDiagnostic(null);
    } finally {
      if (revision === checkRevision.current) setChecking(false);
    }
  };

  useEffect(() => {
    if (!modelRevision || !supported) return;
    setDiagnostic(null);
    void check();
  }, [modelRevision, supported]);

  const save = async (enabled?: boolean) => {
    if (!stored || locked || checking || config.retrievalMode === "hybrid") return;
    const topK = Number(config.topK);
    const timeoutMs = Number(config.timeoutMs);
    const serviceUrl = config.serviceUrl.trim();
    if (enabled === undefined) {
      if (managed && (connection.warning || (!dirty && !stored.legacyHybrid))) return;
      if (connection.credential && !serviceUrl) return reject("serviceUrl");
      // Legacy local configurations may contain a dormant, invalid URL.
      if ((config.retrievalMode === "external" && config.enabled && !serviceUrl)
        || (serviceUrl && (config.retrievalMode === "external" || serviceUrl !== stored.serviceUrl)
          && !isAiEndpoint(serviceUrl, true))) return reject("serviceUrl");
      if (!Number.isSafeInteger(topK) || topK < 1 || topK > 20) return reject("topK");
      if (!Number.isSafeInteger(timeoutMs) || timeoutMs < 250 || timeoutMs > 10000) return reject("timeoutMs");
    }
    setSaving(true);
    setFailure(null);
    setSaved(false);
    try {
      const value = await updateRagSearchConfig(enabled === undefined ? {
        ...(managed && connection.credential !== undefined ? { credential: connection.credential } : {}),
        ...stored, enabled: config.enabled, retrievalMode: config.retrievalMode, serviceUrl, topK, timeoutMs,
      } : { enabled });
      refreshAiAvailability();
      if (enabled === false && dirty) {
        setStored(value);
        setConfig(previous => ({ ...previous, enabled: false }));
      } else {
        applyLoaded(value);
        setSaved(true);
      }
      setDiagnostic(null);
      await check();
    } catch (reason) {
      if (stored.legacyHybrid) setDiagnostic(null);
      setFailure(reason instanceof Error ? reason : "aiManagement.rag.saveFailed");
    } finally {
      setSaving(false);
    }
  };

  const checkSaved = (
    <Button type="button" size="sm" variant="secondary"
      disabled={!supported || !stored || checking || saving || !!connection.pending} onClick={() => void check()}>
      <Pulse size={15} aria-hidden />{checking ? t("aiManagement.rag.checking") : managed ? c("refresh") : t("aiManagement.rag.check")}
    </Button>
  );
  const diagnostics = diagnostic?.data;
  const index = diagnostics?.indexConsistency;
  const verified = diagnostics?.status === "ready" && diagnostics.dapMode === "external" && diagnostics.ready === true
    && diagnostics.eligibleBranches?.includes("external") && !diagnostics.externalBlockReason
    && index?.reason === null && !!index.indexGeneration;
  const blocked = diagnostics?.status === "ready" && !!diagnostics.externalBlockReason;
  const unhealthy = !loading && !checking && (!diagnostics || blocked || diagnostics.status === "unavailable");
  const state = loading ? t("aiManagement.quota.loading") : !stored ? t("aiManagement.failed")
    : checking ? t("aiManagement.rag.checking") : blocked ? t("aiManagement.blocked")
    : t(`aiManagement.rag.status.${diagnostics?.status ?? "unavailable"}`);

  return (
    <details className="rag-config-panel" open>
      <AiPanelHeader icon={<FlowArrow size={20} />} title={t("aiManagement.rag.title")}
        state={(
          <span className="ai-pill" data-tone={unhealthy ? "warn" : diagnostics?.status === "ready" ? "success" : "muted"}>
            {unhealthy ? <WarningCircle size={15} aria-hidden /> : diagnostics?.status === "ready"
              ? <CheckCircle size={15} aria-hidden /> : <MinusCircle size={15} aria-hidden />}
            {state}
          </span>
        )} />
      <form ref={form} className="ai-form" noValidate onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <p className="ai-caption">{t("aiManagement.rag.description")}</p>
        {!supported && <div className="rag-config-message" role="status">{t("aiManagement.rag.mockNotice")}</div>}
        {loading && <div className="rag-config-message" role="status">{t("aiManagement.rag.reading")}</div>}
        {!loading && !stored && (
          <div className="rag-config-error" role="alert">
            {t("aiManagement.rag.readFailed")}
            <Button type="button" size="sm" onClick={() => {
              setLoading(true);
              setAttempt((value) => value + 1);
            }}>{t("aiManagement.reload")}</Button>
          </div>
        )}
        {cache.restored && <div className="rag-config-message" role="status">{c("restored")}</div>}
        {oldServer && <div className="rag-config-message ai-warning" role="alert">{t("aiManagement.rag.oldServer")}</div>}
        {stored?.legacyHybrid && (
          <div className="rag-config-message ai-warning" role={stored.enabled && !verified ? "alert" : "status"}>
            <strong>{t("aiManagement.rag.legacyHybrid")}</strong>{" "}
            {!stored.enabled ? t("aiManagement.rag.legacyDisabled")
              : verified ? t("aiManagement.rag.legacyVerified")
              : t("aiManagement.rag.legacyBlocked", {
                reason: diagnostics?.externalBlockReason || index?.reason || diagnostics?.reasonCode || t("aiManagement.rag.unknownReason"),
              })}
          </div>
        )}

        <div className="ai-fields">
          <div>
            <strong>{t("aiManagement.rag.retrievalMode")}</strong>
            {config.retrievalMode === "hybrid" ? <code>{config.retrievalMode}</code> : (
              <>
                <div className="ai-modes" role="radiogroup" aria-label={t("aiManagement.rag.retrievalMode")}>
                  {(["local", "external"] as const).map((mode) => (
                    <label key={mode}>
                      <input type="radio" name="retrievalMode" value={mode} checked={config.retrievalMode === mode}
                        aria-label={t(`aiManagement.rag.retrievalModes.${mode}`)} disabled={locked}
                        onChange={() => edit({ retrievalMode: mode })} />
                      <strong>
                        {mode === "local" ? <Database size={17} aria-hidden /> : <Cloud size={18} aria-hidden />}
                        {t(mode === "local" ? "aiManagement.localLabel" : "aiManagement.externalLabel")}
                        <CheckCircle size={16} weight="fill" className="ai-selected" aria-hidden />
                      </strong>
                      <small>{t(`aiManagement.rag.retrievalModes.${mode}`)}</small>
                    </label>
                  ))}
                </div>
                <small>{t(`aiManagement.rag.retrievalModeDescription.${config.retrievalMode}`)}</small>
              </>
            )}
          </div>
          <AiToggle label={t("aiManagement.rag.enabled")} checked={config.enabled}
            disabled={locked || checking || (managed && !config.enabled && (dirty || needsSetup))}
            onChange={(enabled) => managed ? void save(enabled) : edit({ enabled })}
            help={!managed ? <>{t("aiManagement.rag.enabledDescription")} {t("aiManagement.rag.enabledValues")}</>
              : dirty && !config.enabled ? c("saveFirst") : !config.enabled && needsSetup ? c("ragEnableHint") : c("instant")} />
          <AiSettingField label={t("aiManagement.rag.serviceUrl")} type="url" maxLength={2048}
            placeholder={t("aiManagement.rag.serviceUrlPlaceholder")} value={config.serviceUrl} disabled={locked}
            onChange={(serviceUrl) => edit({ serviceUrl })} help={t("aiManagement.rag.serviceUrlDescription")}
            error={invalid === "serviceUrl" ? t("aiManagement.invalidRagUrl") : null} />
          {managed && <CredentialField connection={connection} disabled={locked} enabled={config.enabled} onEdit={() => edit({})} />}
          <div className="ai-pair">
            <AiSettingField label={t("aiManagement.rag.topK")} type="number" min={1} max={20}
              value={stored ? config.topK : ""} disabled={locked} onChange={(topK) => edit({ topK })}
              help={<>{t("aiManagement.rag.topKDescription")} {invalid !== "topK" && t("aiManagement.rag.topKRange")}</>}
              error={invalid === "topK" ? t("aiManagement.rag.topKRange") : null} />
            <AiSettingField label={t("aiManagement.rag.timeoutMs")} type="number" min={250} max={10000}
              value={stored ? config.timeoutMs : ""} disabled={locked} onChange={(timeoutMs) => edit({ timeoutMs })}
              help={<>{t("aiManagement.rag.timeoutDescription")} {invalid !== "timeoutMs" && t("aiManagement.rag.timeoutRange")}</>}
              error={invalid === "timeoutMs" ? t("aiManagement.rag.timeoutRange") : null} />
          </div>
          {stored && (
            <details className="ai-strategy">
              <summary>
                {t("aiManagement.rag.strategy")}<code>{t(`aiManagement.rag.strategyValues.${stored.strategy}`)}</code>
                <CaretDown className="ai-chevron" size={14} aria-hidden />
              </summary>
              <small>{t("aiManagement.rag.strategyDescription")} {t("aiManagement.rag.strategyValuesDescription")}</small>
            </details>
          )}
          {!managed && supported && stored && <AiSecret title={t("aiManagement.rag.tokenConfigured")} configured={stored.tokenConfigured}
            state={stored.tokenConfigured ? t("aiManagement.rag.configured") : t("aiManagement.rag.notConfigured")}
            help={t("aiManagement.rag.tokenDescription")} />}
          {stored?.requireIndexProof && <small role="status">{t("aiManagement.rag.proofRequired")}</small>}
        </div>

        {connection.editable && <ProbeFeedback connection={connection} />}
        {failure && <div className="rag-config-error" role="alert">{failure instanceof Error ? failure.message : t(failure)}</div>}
        {saved && <div className="rag-config-message ai-saved" role="status">{t("aiManagement.rag.saved")}</div>}
        {dirty && !managed && <small>{t("aiManagement.checkSaved")}</small>}
        <div className="ai-actions">
          {dirty && canEdit && <AiDiscardChanges disabled={locked} onClick={() => { edit(current); connection.change(undefined); }} />}
          {connection.editable && <ProbeButton connection={connection} disabled={locked || checking} />}
          <Button variant="primary" type="submit" disabled={locked || checking || (managed && (!!connection.warning || (!dirty && !stored?.legacyHybrid)))}>
            <Check size={16} aria-hidden />{saving ? t("aiManagement.rag.saving") : t("aiManagement.rag.save")}
          </Button>
        </div>
        {supported && stored && !diagnostic && !checking && <div className="rag-config-error" role="alert">{t("aiManagement.rag.checkFailed")}</div>}
        {supported && diagnostic
          ? <RagServiceDiagnostics diagnostics={diagnostic.data} checkedAt={diagnostic.time} action={checkSaved} />
          : <div className="ai-check-saved">{checkSaved}</div>}
        <small>{t("aiManagement.rag.footnote")}</small>
      </form>
    </details>
  );
}
