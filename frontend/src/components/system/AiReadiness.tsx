import { CheckCircle, MinusCircle, Pulse, WarningCircle } from "@phosphor-icons/react";
import { useTranslation } from "react-i18next";
import type { RagSearchDiagnostics } from "../../api/ragSearchConfig.ts";
import type { IndicatorSummary } from "./IndicatorAuthorizationPanel.tsx";

function Status({ value, label }: { value: boolean | undefined; label: string }) {
  const Icon = value === undefined ? MinusCircle : value ? CheckCircle : WarningCircle;
  return (
    <span data-tone={value === undefined ? "muted" : value ? "success" : "warn"}>
      <Icon size={15} aria-hidden />{label}
    </span>
  );
}

export function AiReadiness({ catalog, indicators }: {
  catalog: RagSearchDiagnostics | undefined;
  indicators: IndicatorSummary;
}) {
  const { t, i18n } = useTranslation("common", { keyPrefix: "aiManagement.readiness" });
  const index = catalog?.indexConsistency;
  const scope = typeof indicators === "object" ? indicators : undefined;
  const published = scope?.status === "published" ? true : !scope || scope.status === "unavailable" ? undefined : false;
  const health = catalog?.health === "unknown" || !catalog?.health ? undefined : catalog.health === "ok";
  const matching = index?.reason === null && !!index.indexGeneration && !!index.verifiedAt;
  const model = index?.reason === "model_mismatch" ? false : index?.modelVerified;
  const account = indicators === "denied" ? "unauthorized" : indicators === "unavailable" ? "unavailable" : "unchecked";
  const capabilities = {
    catalogAsk: catalog?.catalogAsk ?? "unchecked",
    ask: scope?.purposeStatus?.ask ?? account,
    development: scope?.purposeStatus?.development ?? account,
  } as const;
  function asset(kind: "tables" | "fields" | "indicators", total: number | undefined, isPublished: boolean | undefined,
    consistent: boolean | undefined, timestamp?: string) {
    const state = isPublished === undefined ? "unknown" : !isPublished ? "unpublished"
      : consistent ? "consistent" : "check";
    return (
      <div>
        <div className="ai-line"><strong>{t(kind)}</strong><b>{total ?? "—"}</b></div>
        <Status value={isPublished === undefined ? undefined : isPublished && !!consistent} label={t(state)} />
        <small>{timestamp ? t("updated", { time: new Date(timestamp).toLocaleString(i18n.language) }) : t("noTime")}</small>
      </div>
    );
  }

  return (
    <section className="ai-readiness" aria-label={t("title")} aria-live="polite">
      <div className="ai-line">
        <strong><Pulse size={18} aria-hidden />{t("title")}</strong>
        <Status value={health} label={t(health === undefined ? "serviceUnknown" : health ? "serviceOk" : "serviceDown")} />
        <Status value={model} label={t(model === undefined ? "modelUnknown" : model ? "modelOk" : "modelMismatch")} />
        <span>{t("answerModel")} · {t(`model.${catalog?.modelStatus ?? "unchecked"}`)}</span>
      </div>
      <div className="ai-readiness-grid">
        {asset("tables", index?.indexedTables, index?.published, matching, index?.builtAt)}
        {asset("fields", index?.indexedFields, index?.published, matching, index?.builtAt)}
        {asset("indicators", scope?.entityCount, published, published, scope?.publishedAt)}
      </div>
      <div className="ai-readiness-grid">
        {(["catalogAsk", "ask", "development"] as const).map(key => {
          const state = capabilities[key];
          return (
            <div key={key}>
              <strong>{t(key)}</strong>
              <Status value={state === "unchecked" ? undefined : state === "configured"} label={t(`state.${state}`)} />
              {state !== "configured" && <small>{t(`help.${state}`)}</small>}
            </div>
          );
        })}
      </div>
      <small>{t("note")}</small>
    </section>
  );
}
