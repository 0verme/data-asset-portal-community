import { useTranslation } from "react-i18next";
import type { AiAskRawStep, AiAskStageSummary } from "./aiAskStepSummary.ts";
import { groupSteps } from "./aiAskStepSummary.ts";

const TECHNICAL_TERMS = /hybrid|exact|bm25|vector|rrf|http|候选资产\s*id/i;

function safeConcept(value: string): string | null {
  const normalized = value.replace(/\s+/g, " ").trim();
  return normalized && !TECHNICAL_TERMS.test(normalized) ? normalized : null;
}

function description(stage: AiAskStageSummary, t: ReturnType<typeof useTranslation<"common">>["t"]): string {
  if (stage.id === "understanding") {
    const concept = stage.concepts.map(safeConcept).find((item) => item !== null);
    return concept ? t("aiAsk.progress.concept", { concept }) : "";
  }
  if (stage.id === "retrieval") {
    return stage.candidateCount === null
      ? t("aiAsk.progress.multiRouteRetrieval")
      : t("aiAsk.progress.foundCandidates", { count: stage.candidateCount });
  }
  if (stage.id === "verification") {
    const parts: string[] = [];
    if (stage.verifiedTableCount !== null) parts.push(t("aiAsk.progress.tableCount", { count: stage.verifiedTableCount }));
    if (stage.verifiedFieldCount !== null) parts.push(t("aiAsk.progress.fieldCount", { count: stage.verifiedFieldCount }));
    return parts.length ? t("aiAsk.progress.verified", { details: parts.join(" · ") }) : "";
  }
  return stage.status === "completed" ? t("aiAsk.progress.answerGenerated") : "";
}

function marker(stage: AiAskStageSummary): string {
  if (stage.status === "completed") return "✓";
  if (stage.status === "failed") return "!";
  if (stage.status === "running") return "";
  return "○";
}

export function StepSummary({ steps }: { steps: readonly AiAskRawStep[] }) {
  const { t } = useTranslation("common");
  const stages = groupSteps(steps);
  return (
    <ol className="sp-ai-stage-list" aria-label={t("aiAsk.progress.stagesLabel")}>
      {stages.map((stage, index) => {
        const detail = description(stage, t);
        return (
          <li className={`sp-ai-stage sp-ai-stage-${stage.status}`} key={stage.id}>
            <span className="sp-ai-stage-marker" aria-hidden="true">
              {marker(stage)}
            </span>
            <span className="sp-ai-stage-content">
              <span className="sp-ai-stage-heading">
                <strong>{index + 1} {t(`aiAsk.progress.stages.${stage.id}`)}</strong>
                <span className="sp-ai-stage-status">{t(`aiAsk.progress.stageStatus.${stage.status}`)}</span>
              </span>
              {detail ? <span className="sp-ai-stage-description">{detail}</span> : null}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
