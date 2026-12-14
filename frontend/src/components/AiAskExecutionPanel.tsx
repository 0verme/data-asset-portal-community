import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "../ui/index.ts";
import type { AiAskExecutionEvent, AiAskExecutionStatus } from "../api/aiAskExecution.ts";
import type { AiAskResponse } from "../api/aiAsk.ts";
import { executionWasInterrupted } from "../api/aiAskExecutionSummary.ts";
import { StepDetail } from "./StepDetail.tsx";
import { StepSummary } from "./StepSummary.tsx";
import { formatSafeAiAskDiagnostics } from "./aiAskExecutionDiagnostics.ts";
import {
  displayStepStatus,
  formatCompletedSummary,
  groupSteps,
  type AiAskRawStep,
} from "./aiAskStepSummary.ts";
import "../styles/aiAskExecution.css";

interface AiAskExecutionPanelProps {
  developmentRun?: boolean;
  events: AiAskExecutionEvent[];
  status: AiAskExecutionStatus | null;
  loading: boolean;
  response: AiAskResponse | null;
  protocolError: boolean;
  query: string;
  onCancel: () => void;
}

function record(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {};
}

export function AiAskExecutionPanel({ developmentRun, events, status, loading, response, protocolError, query, onCancel }: AiAskExecutionPanelProps) {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const [copyFeedback, setCopyFeedback] = useState<"copied" | "copyFailed" | null>(null);

  const steps = useMemo<AiAskRawStep[]>(() => {
    const byId = new Map<string, AiAskRawStep>();
    for (const event of events) {
      if (event.event !== "step_start" && event.event !== "step_complete" && event.event !== "step_error") continue;
      const data = record(event.data);
      const prior = byId.get(event.stepId);
      const nextStatus: AiAskRawStep["status"] = event.event === "step_error"
        ? "failed"
        : event.event === "step_complete" ? "completed" : "running";
      byId.set(event.stepId, {
        id: event.stepId,
        status: nextStatus,
        message: event.message,
        // A verification start counts planned candidates. Never carry that number into the result.
        data: event.stepId === "verification" ? data : { ...prior?.data, ...data },
        timestamp: event.timestamp,
      });
    }
    return [...byId.values()];
  }, [events]);

  if (!status && !events.length) return null;
  const running = loading;
  const interrupted = executionWasInterrupted(status, events, protocolError);
  const overallLabel = status === "completed" ? t("askExecution.overall.stepsComplete", {
    count: steps.filter((step) => step.status === "completed").length,
  }) : status === "cancelled" ? t("askExecution.statuses.cancelled")
    : t(interrupted ? "askExecution.overall.interrupted" : "askExecution.overall.failed");
  const developmentSteps = developmentRun && steps.some(step => step.data?.["intent"] === "indicator_development");
  const stages = groupSteps(steps, status, response);
  const collapsedSummary = formatCompletedSummary(stages, response?.citations.length ?? 0, {
    verifiedAssets: (count) => t("aiAsk.progress.assetCount", { count }),
    verifiedTables: (count) => t("aiAsk.progress.tableCount", { count }),
    verifiedFields: (count) => t("aiAsk.progress.fieldCount", { count }),
    completedVerified: (parts) => t("aiAsk.progress.verified", { details: parts.join(" · ") }),
    completedWithoutCounts: t("aiAsk.progress.completed"),
    sourcesTraceable: t("aiAsk.progress.sourcesTraceable"),
  });

  const copyDiagnostics = async (): Promise<void> => {
    setCopyFeedback(null);
    try {
      if (typeof navigator === "undefined" || !navigator.clipboard?.writeText) {
        throw new Error("Clipboard API unavailable");
      }
      await navigator.clipboard.writeText(formatSafeAiAskDiagnostics(events, status, query));
      setCopyFeedback("copied");
    } catch {
      setCopyFeedback("copyFailed");
    }
  };

  return (
    <div className="sp-ai-execution-shell">
      <details
        className={`sp-ai-execution sp-ai-execution-${status || "running"}`}
        open={running || expanded}
        aria-label={t("aiAsk.progress.region")}
      >
        <summary
          className="sp-ai-execution-summary"
          aria-disabled={running || undefined}
          onClick={(event) => {
            event.preventDefault();
            if (!running) setExpanded((open) => !open);
          }}
        >
          <span className="sp-ai-execution-summary-main">
            <span>{developmentRun ? t("development.progress") : t("aiAsk.progress.title")}</span>
            {!running && (
              <span className="sp-ai-execution-collapsed-summary">
                {status === "completed" && !expanded && !developmentSteps ? collapsedSummary : overallLabel}
              </span>
            )}
          </span>
          {!running && <span className="sp-ai-execution-details-link">{t(expanded ? "aiAsk.progress.hide" : "aiAsk.progress.details")}</span>}
        </summary>
        {interrupted && <p className="sp-ai-execution-note" role="status">{t("askExecution.interruptedNote")}</p>}
        {developmentSteps ? (
          <ol className="sp-ai-stage-list">
            {steps.map((step) => {
              const displayStatus = displayStepStatus(step.status, status);
              return <li key={step.id} className={`sp-ai-stage sp-ai-stage-${displayStatus}`}>
                <span className="sp-ai-stage-marker" aria-hidden="true" />
                <span className="sp-ai-stage-content"><strong>{step.id === "planning" || step.id === "retrieving"
                  || step.id === "generating" || step.id === "verifying" ? t(`development.stages.${step.id}`) : step.message}</strong>
                  <span className="sp-ai-stage-status">{t(`askExecution.statuses.${displayStatus}`)}</span></span>
              </li>;
            })}
          </ol>
        ) : steps.length || !running ? <StepSummary stages={stages} />
          : <p className="sp-ai-execution-waiting">{t("aiAsk.progress.noSteps")}</p>}
        {running ? (
          <Button variant="tertiary" type="button" className="sp-ai-execution-cancel" onClick={onCancel}>
            {developmentRun ? t("development.cancelAction") : t("aiAsk.progress.cancel")}
          </Button>
        ) : null}
        <details className="sp-ai-execution-details">
          <summary>{t("aiAsk.progress.fullSteps")}</summary>
          {steps.length > 0 && <StepDetail steps={steps} status={status} messagesOnly={Boolean(developmentSteps)} />}
          <div className="sp-ai-execution-actions">
            <Button variant="tertiary" type="button" onClick={() => void copyDiagnostics()}>
              {t("aiAsk.progress.copyDebug")}
            </Button>
            {copyFeedback && <span className="sp-ai-execution-copy-feedback" role="status">{t(`aiAsk.progress.${copyFeedback}`)}</span>}
          </div>
        </details>
      </details>
    </div>
  );
}
