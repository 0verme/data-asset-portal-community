import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  DEFAULT_RAG_SEARCH_CONFIG,
  getRagSearchConfig,
  getRagSearchDiagnostics,
  supportsRagSearchConfig,
  updateRagSearchConfig,
  type RagSearchConfig,
  type RagSearchDiagnostics,
} from "../../api/ragSearchConfig.ts";
import { Button, Select } from "../../ui/index.ts";

function indexStateFor(reason: string | null) {
  switch (reason) {
    case null: return "consistent";
    case "index_content_stale": return "stale";
    case "scope_policy_mismatch":
    case "visibility_unavailable": return "scope";
    case "index_coverage_incomplete": return "partial";
    case "index_source_unverified": return "unknown";
    case "index_review_required": return "review";
    case "disabled": return "disabled";
    case "model_mismatch": return "model";
    default: return "unavailable";
  }
}

type RagErrorKey = `aiManagement.rag.${"readFailed" | "saveFailed" | "checkFailed"}`;

export function RagSearchConfigPanel({ canEdit }: { canEdit: boolean }) {
  const { t, i18n } = useTranslation("common");
  const [config, setConfig] = useState<RagSearchConfig>({ ...DEFAULT_RAG_SEARCH_CONFIG });
  const [diagnostics, setDiagnostics] = useState<RagSearchDiagnostics>({
    status: "disabled",
    reasonCode: "disabled",
    health: "unknown",
    ready: false,
    tokenConfigured: false,
  });
  const [loading, setLoading] = useState(true);
  const [loaded, setLoaded] = useState(false);
  const [legacyEnabled, setLegacyEnabled] = useState(false);
  const [saving, setSaving] = useState(false);
  const [checking, setChecking] = useState(false);
  const [failure, setError] = useState<RagErrorKey | Error | null>(null);
  const [notice, setNotice] = useState<"aiManagement.rag.saved" | null>(null);
  const error = failure instanceof Error ? failure.message : failure && t(failure);
  const supported = supportsRagSearchConfig();
  const oldServer = config.retrievalMode === "hybrid";

  const statusLabel = (status: RagSearchDiagnostics["status"]): string =>
    t(`aiManagement.rag.status.${status}`);
  const statusDescription = (status: RagSearchDiagnostics): string => {
    if (status.status === "not_checked") return t("aiManagement.rag.statusDescription.not_checked");
    if (status.status === "disabled") return t("aiManagement.rag.statusDescription.disabled");
    if (status.status === "ready") return t("aiManagement.rag.statusDescription.ready");
    return t("aiManagement.rag.statusDescription.unavailable", { reason: status.reasonCode || t("aiManagement.rag.unknownReason") });
  };

  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoaded(false);
    Promise.allSettled([getRagSearchConfig(), getRagSearchDiagnostics()])
      .then(([settings, health]) => {
        if (!active) return;
        setLoading(false);
        if (settings.status === "rejected") {
          setError("aiManagement.rag.readFailed");
          return;
        }
        setConfig(settings.value);
        setLegacyEnabled(settings.value.enabled);
        setLoaded(true);
        if (health.status === "rejected") {
          setDiagnostics({ status: "unavailable" });
          setError("aiManagement.rag.checkFailed");
          return;
        }
        setDiagnostics(health.value);
        setError(null);
      });
    return () => {
      active = false;
    };
  }, []);

  const update = <K extends keyof RagSearchConfig>(key: K, value: RagSearchConfig[K]): void => {
    setConfig((current) => ({ ...current, [key]: value }));
    setNotice(null);
  };

  const save = async (): Promise<void> => {
    if (!canEdit || !supported || !loaded || saving || config.retrievalMode === "hybrid") return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const saved = await updateRagSearchConfig({ ...config, retrievalMode: config.retrievalMode });
      setConfig(saved);
      setNotice("aiManagement.rag.saved");
      setDiagnostics(await getRagSearchDiagnostics());
    } catch (reason) {
      if (config.legacyHybrid) setDiagnostics({ status: "unavailable" });
      setError(reason instanceof Error ? reason : "aiManagement.rag.saveFailed");
    } finally {
      setSaving(false);
    }
  };

  const check = async (): Promise<void> => {
    setChecking(true);
    setError(null);
    try {
      setDiagnostics(await getRagSearchDiagnostics());
    } catch (reason) {
      setDiagnostics({ status: "unavailable" });
      setError(reason instanceof Error ? reason : "aiManagement.rag.checkFailed");
    } finally {
      setChecking(false);
    }
  };

  const index = diagnostics.indexConsistency;
  const indexState = indexStateFor(index?.reason ?? null);
  const verified = diagnostics.dapMode === "external" && diagnostics.ready === true
    && diagnostics.eligibleBranches?.includes("external") && !diagnostics.externalBlockReason
    && index?.reason === null && !!index.indexGeneration;

  return (
    <details className="rag-config-panel" open>
      <summary>
        <span className="rag-config-title">{t("aiManagement.rag.title")}</span>
        <span className={`rag-config-state rag-config-state-${diagnostics.status}`}>
          {statusLabel(diagnostics.status)}
        </span>
      </summary>
      <div className="rag-config-body">
        <p className="rag-config-intro">{t("aiManagement.rag.description")}</p>
        {!supported ? (
          <div className="rag-config-message" role="status">{t("aiManagement.rag.mockNotice")}</div>
        ) : null}
        {loading ? <div className="rag-config-message" role="status">{t("aiManagement.rag.reading")}</div> : null}
        {error ? <div className="rag-config-error" role="alert">{error}</div> : null}
        {notice ? <div className="rag-config-message" role="status">{t(notice)}</div> : null}

        {oldServer && <p role="alert">{t("aiManagement.rag.oldServer")}</p>}
        {config.legacyHybrid && (
          <div className="rag-config-message" role={legacyEnabled && !verified ? "alert" : "status"}>
            <strong>{t("aiManagement.rag.legacyHybrid")}</strong>{" "}
            {!legacyEnabled ? t("aiManagement.rag.legacyDisabled")
              : verified ? t("aiManagement.rag.legacyVerified")
              : t("aiManagement.rag.legacyBlocked", {
                reason: diagnostics.externalBlockReason || index?.reason || diagnostics.reasonCode || t("aiManagement.rag.unknownReason"),
              })}
          </div>
        )}
        {config.requireIndexProof && <p role="status">{t("aiManagement.rag.proofRequired")}</p>}

        <div className="rag-config-form">
          <label className="rag-config-field rag-config-field-wide">
            <span>{t("aiManagement.rag.retrievalMode")}</span>
            {oldServer ? <strong>{config.retrievalMode}</strong> : <Select<string>
              aria-label={t("aiManagement.rag.retrievalMode")}
              className="inp"
              items={[
                { label: t("aiManagement.rag.retrievalModes.local"), value: "local" },
                { label: t("aiManagement.rag.retrievalModes.external"), value: "external" },
              ]}
              value={config.retrievalMode}
              disabled={!canEdit || !supported || !loaded || saving || oldServer}
              onValueChange={(value) => {
                if (value === "local" || value === "external") update("retrievalMode", value);
              }}
            />}
            {config.retrievalMode !== "hybrid" && (
              <small>{t(`aiManagement.rag.retrievalModeDescription.${config.retrievalMode}`)}</small>
            )}
          </label>

          <label className="rag-config-toggle">
            <input
              type="checkbox"
              checked={config.enabled}
              disabled={!canEdit || !supported || !loaded || saving || oldServer}
              onChange={(event) => update("enabled", event.target.checked)}
            />
            <span>{t("aiManagement.rag.enabled")}</span>
          </label>
          <div className="rag-config-field rag-config-field-wide" role="note">
            <span>{t("aiManagement.rag.enabledDescription")}</span>
            <small>{t("aiManagement.rag.enabledValues")}</small>
          </div>

          <div className="rag-config-field" role="note">
            <span>{t("aiManagement.rag.strategy")}</span>
            <strong>{t(`aiManagement.rag.strategyValues.${config.strategy}`)}</strong>
            <small>{t("aiManagement.rag.strategyDescription")}</small>
            <small>{t("aiManagement.rag.strategyValuesDescription")}</small>
          </div>

          <label className="rag-config-field">
            <span>{t("aiManagement.rag.topK")}</span>
            <input
              type="number"
              min={1}
              max={20}
              step={1}
              value={config.topK}
              disabled={!canEdit || !supported || !loaded || saving || oldServer}
              onChange={(event) => update("topK", Number(event.target.value))}
            />
            <small>{t("aiManagement.rag.topKDescription")}</small>
            <small>{t("aiManagement.rag.topKRange")}</small>
          </label>

          <label className="rag-config-field">
            <span>{t("aiManagement.rag.timeoutMs")}</span>
            <input
              type="number"
              min={250}
              max={10000}
              step={1}
              value={config.timeoutMs}
              disabled={!canEdit || !supported || !loaded || saving || oldServer}
              onChange={(event) => update("timeoutMs", Number(event.target.value))}
            />
            <small>{t("aiManagement.rag.timeoutDescription")}</small>
            <small>{t("aiManagement.rag.timeoutRange")}</small>
          </label>

          <label className="rag-config-field rag-config-field-wide">
            <span>{t("aiManagement.rag.serviceUrl")}</span>
            <input
              type="url"
              value={config.serviceUrl}
              placeholder={t("aiManagement.rag.serviceUrlPlaceholder")}
              disabled={!canEdit || !supported || !loaded || saving || oldServer}
              onChange={(event) => update("serviceUrl", event.target.value)}
              autoComplete="off"
              spellCheck={false}
            />
            <small>{t("aiManagement.rag.serviceUrlDescription")}</small>
          </label>

          <div className="rag-config-field rag-config-field-wide" role="status">
            <span>{t("aiManagement.rag.tokenConfigured")}</span>
            <strong>{config.tokenConfigured ? t("aiManagement.rag.configured") : t("aiManagement.rag.notConfigured")}</strong>
            <small>{t("aiManagement.rag.tokenDescription")}</small>
          </div>
        </div>

        <div className="rag-config-diagnostic" role="status">
          {diagnostics.dapMode ? (
            <span>{t("aiManagement.rag.routing", {
              mode: diagnostics.dapMode, branches: diagnostics.eligibleBranches?.join(" + ") || "—",
              strategy: diagnostics.externalStrategy || "—",
            })}</span>
          ) : null}
          {!index && diagnostics.externalBlockReason === "index_source_unverified" ? (
            <strong>{t("aiManagement.rag.sourceUnverified")}</strong>
          ) : null}
          <strong>{statusLabel(diagnostics.status)}</strong>
          <span>{statusDescription(diagnostics)}</span>
          <span>{t("aiManagement.rag.tokenStatus", { status: diagnostics.tokenConfigured ? t("aiManagement.rag.configured") : t("aiManagement.rag.notConfigured") })}</span>
        </div>

        {index && (
          <section className="rag-index-status" aria-label={t("aiManagement.index.title")} aria-live="polite">
            <h3>{t("aiManagement.index.title")} · {t(`aiManagement.index.states.${indexState}`)}</h3>
            <p>{t(`aiManagement.index.actions.${indexState}`)}</p>
            <dl>
              {index.reason && <div><dt>{t("aiManagement.index.reason")}</dt><dd>{index.reason}</dd></div>}
              <div><dt>{t("aiManagement.index.generation")}</dt><dd>{index.indexGeneration ?? "—"}</dd></div>
              <div><dt>{t("aiManagement.index.revision")}</dt><dd>{index.sourceRevision ?? "—"}</dd></div>
              <div><dt>{t("aiManagement.index.coverage")}</dt><dd>{index.sourceTables === undefined ? "—" :
                t("aiManagement.index.counts", { tables: index.indexedTables, allTables: index.sourceTables,
                  fields: index.indexedFields, allFields: index.sourceFields })}</dd></div>
              <div><dt>{t("aiManagement.index.model")}</dt><dd>{index.modelId ?? "—"}</dd></div>
              <div><dt>{t("aiManagement.index.verified")}</dt><dd>{index.verifiedAt ?
                new Date(index.verifiedAt).toLocaleString(i18n.language) : "—"}</dd></div>
            </dl>
          </section>
        )}

        <div className="rag-config-actions">
          <Button
            variant="secondary"
            type="button"
            disabled={!supported || !loaded || checking}
            onClick={() => void check()}
          >
            {checking ? t("aiManagement.rag.checking") : t("aiManagement.rag.check")}
          </Button>
          <Button
            variant="primary"
            type="button"
            disabled={!canEdit || !supported || !loaded || saving || oldServer}
            onClick={() => void save()}
          >
            {saving ? t("aiManagement.rag.saving") : t("aiManagement.rag.save")}
          </Button>
        </div>
        <p className="rag-config-footnote">{t("aiManagement.rag.footnote")}</p>
      </div>
    </details>
  );
}
