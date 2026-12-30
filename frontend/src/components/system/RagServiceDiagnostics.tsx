import type { ReactNode } from "react";
import { CaretDown, CheckCircle, Database, MinusCircle, Pulse, WarningCircle } from "@phosphor-icons/react";
import { useTranslation } from "react-i18next";
import type { RagSearchDiagnostics } from "../../api/ragSearchConfig.ts";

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

function Probe({ endpoint, skipped, result }: {
  endpoint: string;
  skipped: boolean;
  result: boolean | undefined;
}) {
  const { t } = useTranslation("common");
  if (skipped || result === undefined) {
    return <span><MinusCircle size={15} aria-hidden /><code>{endpoint}</code>{t(skipped ? "aiManagement.probeSkipped" : "aiManagement.probeUnknown")}</span>;
  }
  return (
    <span data-tone={result ? "success" : "warn"}>
      {result ? <CheckCircle size={15} aria-hidden /> : <WarningCircle size={15} aria-hidden />}
      <code>{endpoint}</code>{t(result ? "aiManagement.probeOk" : "aiManagement.probeFailed")}
    </span>
  );
}

export function RagServiceDiagnostics({ diagnostics, checkedAt, action }: {
  action: ReactNode;
  diagnostics: RagSearchDiagnostics;
  checkedAt: Date;
}) {
  const { t, i18n } = useTranslation("common");
  const index = diagnostics.indexConsistency;
  const indexState = indexStateFor(index?.reason ?? (index?.indexGeneration ? null : "index_source_unverified"));
  const hasCoverage = index && [index.sourceTables, index.sourceFields, index.indexedTables, index.indexedFields]
    .every(count => count !== undefined);
  const verifiedAt = index?.verifiedAt ? new Date(index.verifiedAt) : null;
  const skipped = diagnostics.status === "disabled" || diagnostics.status === "not_checked"
    || diagnostics.reasonCode === "service_auth_not_configured";
  const health = diagnostics.health === "ok" ? true : diagnostics.health === "unavailable" ? false : undefined;
  const description = diagnostics.status === "unavailable"
    ? t("aiManagement.rag.statusDescription.unavailable", { reason: diagnostics.reasonCode || t("aiManagement.rag.unknownReason") })
    : t(`aiManagement.rag.statusDescription.${diagnostics.status}`);

  return (
    <section className="ai-diagnostics" aria-label={t("aiManagement.diagnostics")} aria-live="polite">
      <div className="ai-line">
        <strong><Pulse size={17} aria-hidden />{t("aiManagement.diagnostics")}</strong>
        <time dateTime={checkedAt.toISOString()}>{t("aiManagement.lastCheck", { time: checkedAt.toLocaleTimeString(i18n.language) })}</time>
        {action}
      </div>
      {diagnostics.dapMode && <p>{t("aiManagement.rag.routing", {
        mode: diagnostics.dapMode, branches: diagnostics.eligibleBranches?.join(" + ") || "—",
        strategy: diagnostics.externalStrategy || "—",
      })}</p>}
      <div className="ai-probes">
        <Probe endpoint="/healthz" skipped={skipped} result={health} />
        <Probe endpoint="/readyz" skipped={skipped || health === false} result={diagnostics.ready} />
      </div>
      <small>
        {description}{" "}
        {diagnostics.tokenConfigured !== undefined && t("aiManagement.rag.tokenStatus", {
          status: diagnostics.tokenConfigured ? t("aiManagement.rag.configured") : t("aiManagement.rag.notConfigured"),
        })}
      </small>
      {!index && diagnostics.externalBlockReason === "index_source_unverified" && (
        <div className="rag-config-message ai-warning">{t("aiManagement.rag.sourceUnverified")}</div>
      )}
      {index && (
        <details open className="rag-index-status" aria-label={t("aiManagement.index.title")}>
          <summary><Database size={16} aria-hidden />{t("aiManagement.index.title")} · {t(`aiManagement.index.states.${indexState}`)}
            <CaretDown className="ai-chevron" size={14} aria-hidden />
          </summary>
          <small>{t(`aiManagement.index.actions.${indexState}`)}</small>
          <dl>
            {index.reason && <div><dt>{t("aiManagement.index.reason")}</dt><dd>{index.reason}</dd></div>}
            <div><dt>{t("aiManagement.index.generation")}</dt><dd>{index.indexGeneration ?? "—"}</dd></div>
            <div><dt>{t("aiManagement.index.revision")}</dt><dd>{index.sourceRevision ?? "—"}</dd></div>
            <div><dt>{t("aiManagement.index.coverage")}</dt><dd>{!hasCoverage ? "—" :
              t("aiManagement.index.counts", { tables: index.indexedTables, allTables: index.sourceTables,
                fields: index.indexedFields, allFields: index.sourceFields })}</dd></div>
            <div><dt>{t("aiManagement.index.model")}</dt><dd>{index.modelId ?? "—"}</dd></div>
            {index.modelDimension !== undefined && (
              <div><dt>{t("aiManagement.index.dimensions")}</dt><dd>{index.modelDimension}</dd></div>
            )}
            <div><dt>{t("aiManagement.index.verified")}</dt><dd>{verifiedAt && Number.isFinite(verifiedAt.getTime()) ?
              verifiedAt.toLocaleString(i18n.language) : "—"}</dd></div>
          </dl>
        </details>
      )}
    </section>
  );
}
