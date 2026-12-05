import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "../ui/index.ts";
import type { AiAskExecutionEvent, AiAskExecutionStatus } from "../api/aiAskExecution.ts";
import { receivedTerminalEvent } from "../api/aiAskExecutionSummary.ts";
import { StepDetail } from "./StepDetail.tsx";
import { StepSummary } from "./StepSummary.tsx";
import { formatSafeAiAskDiagnostics } from "./aiAskExecutionDiagnostics.ts";
import {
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
  citationCount: number;
  query: string;
  onCancel: () => void;
}

function record(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown>
    : {};
}

export function AiAskExecutionPanel({ developmentRun, events, status, loading, citationCount, query, onCancel }: AiAskExecutionPanelProps) {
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
        data: { ...(prior?.data || {}), ...data },
        timestamp: event.timestamp,
      });
    }
    return [...byId.values()];
  }, [events]);

  if (!status && !events.length) return null;
  const terminal = status === "completed" || status === "failed" || status === "cancelled";
  const backendTerminated = receivedTerminalEvent(events);
  const running = loading;
  const overallLabel = status === "cancelled" ? t("aiAsk.progress.cancelled")
    : t(backendTerminated ? "aiAsk.status.failed" : "aiAsk.status.interrupted");
  const displayedSteps = steps.map((step): AiAskRawStep => ({
    ...step,
    status: terminal && step.status === "running"
      ? status === "completed" ? "completed" : "failed"
      : step.status,
  }));
  const developmentSteps = developmentRun && steps.some(step => step.data?.["intent"] === "indicator_development");
  const collapsedSummary = formatCompletedSummary(groupSteps(displayedSteps), citationCount, {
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
                {status === "completed" ? collapsedSummary : overallLabel}
              </span>
            )}
          </span>
          {!running && <span className="sp-ai-execution-details-link">{t(expanded ? "aiAsk.progress.hide" : "aiAsk.progress.details")}</span>}
        </summary>
        {status === "failed" && !backendTerminated ? (
          <p className="sp-ai-execution-note">{t("aiAsk.progress.interruption")}</p>
        ) : null}
        {steps.length > 0 ? (
          developmentSteps ? <ol className="sp-ai-stage-list">
            {displayedSteps.map(step => <li key={step.id} className={`sp-ai-stage sp-ai-stage-${step.status}`}>
              <span className="sp-ai-stage-marker" aria-hidden="true" />
              <span className="sp-ai-stage-content"><strong>{step.id === "planning" || step.id === "retrieving"
                || step.id === "generating" || step.id === "verifying" ? t(`development.stages.${step.id}`) : step.message}</strong>
                <span className="sp-ai-stage-status">{t(`development.stageStatus.${step.status}`)}</span></span>
            </li>)}
          </ol> : <StepSummary steps={displayedSteps} />
        ) : <p className="sp-ai-execution-waiting">{t(running ? "aiAsk.progress.noSteps" : "aiAsk.progress.noStepsRecorded")}</p>}
        {running ? (
          <Button variant="tertiary" type="button" className="sp-ai-execution-cancel" onClick={onCancel}>
            {developmentRun ? t("development.cancelAction") : t("aiAsk.progress.cancel")}
          </Button>
        ) : null}
        <details className="sp-ai-execution-details">
          <summary>{t("aiAsk.progress.fullSteps")}</summary>
          {steps.length > 0 && <StepDetail steps={displayedSteps} messagesOnly={Boolean(developmentSteps)} />}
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
