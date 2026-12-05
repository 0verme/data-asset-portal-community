import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "../ui/index.ts";
import type { AiAskExecutionEvent, AiAskExecutionStatus } from "../api/aiAskExecution.ts";
import type { AiAskResponse } from "../api/aiAsk.ts";
import { executionWasInterrupted } from "../api/aiAskExecutionSummary.ts";
import { StepDetail } from "./StepDetail.tsx";
import { StepSummary } from "./StepSummary.tsx";
import { formatSafeAiAskDiagnostics } from "./aiAskExecutionDiagnostics.ts";
import {
  AI_ASK_EXECUTION_COPY,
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
  runId: number;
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

export function AiAskExecutionPanel({ developmentRun, events, status, runId, loading, response, protocolError, query, onCancel }: AiAskExecutionPanelProps) {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState(status === "running");
  const [detailsExpanded, setDetailsExpanded] = useState(false);
  const [copyFeedback, setCopyFeedback] = useState("");
  const previousRun = useRef(runId);
  const previousStatus = useRef(status);

  useEffect(() => {
    if (runId !== previousRun.current) {
      previousRun.current = runId;
      setDetailsExpanded(false);
      setCopyFeedback("");
      setExpanded(true);
    }
  }, [runId]);

  useEffect(() => {
    const previous = previousStatus.current;
    previousStatus.current = status;
    if (previous === "running" && status === "completed") {
      setExpanded(false);
    }
  }, [status]);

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
  const interrupted = executionWasInterrupted(status, events, protocolError);
  const overallLabel = status === "running" ? t("askExecution.overall.executing")
    : status === "completed" ? t("askExecution.overall.stepsComplete", {
      count: steps.filter((step) => step.status === "completed").length,
    }) : status === "cancelled" ? t("askExecution.statuses.cancelled")
      : t(interrupted ? "askExecution.overall.interrupted" : "askExecution.overall.failed");
  const developmentSteps = developmentRun && steps.some(step => step.data?.["intent"] === "indicator_development");
  const stages = groupSteps(steps, status, response);
  const collapsedSummary = formatCompletedSummary(stages, response?.citations.length ?? 0);
  const completedAndCollapsed = status === "completed" && !expanded;

  const copyDiagnostics = async (): Promise<void> => {
    setCopyFeedback("");
    try {
      if (typeof navigator === "undefined" || !navigator.clipboard?.writeText) {
        throw new Error("Clipboard API unavailable");
      }
      await navigator.clipboard.writeText(formatSafeAiAskDiagnostics(events, status, query));
      setCopyFeedback(AI_ASK_EXECUTION_COPY.copied);
    } catch {
      setCopyFeedback(AI_ASK_EXECUTION_COPY.copyFailed);
    }
  };

  return (
    <div className="sp-ai-execution-shell">
      <details
        className={`sp-ai-execution sp-ai-execution-${status || "running"}`}
        open={status === "running" || expanded}
        onToggle={(event) => {
          if (event.target !== event.currentTarget) return;
          if (status === "running") {
            setExpanded(true);
            return;
          }
          setExpanded(event.currentTarget.open);
        }}
        aria-label="AI 问答执行过程"
      >
        <summary
          className={`sp-ai-execution-summary${completedAndCollapsed ? " is-collapsed" : ""}`}
          onClick={(event) => {
            if (status === "running") event.preventDefault();
          }}
        >
          {completedAndCollapsed ? (
            <>
              <span className="sp-ai-execution-collapsed-summary">{collapsedSummary}</span>
              <span className="sp-ai-execution-details-link">{AI_ASK_EXECUTION_COPY.details}</span>
            </>
          ) : (
            <>
              <span>{developmentRun ? t("development.progress") : "问答执行过程"}</span>
              <span className="sp-ai-execution-overall">{overallLabel}</span>
            </>
          )}
        </summary>
        {interrupted ? (
          <p className="sp-ai-execution-note" role="status">
            {t("askExecution.interruptedNote")}
          </p>
        ) : null}
        {steps.length || (status !== "running" && status !== null) ? (
          <>
            {developmentSteps ? <ol className="sp-ai-stage-list">
              {steps.map(step => {
                const displayStatus = displayStepStatus(step.status, status);
                return <li key={step.id} className={`sp-ai-stage sp-ai-stage-${displayStatus}`}>
                  <span className="sp-ai-stage-marker" aria-hidden="true" />
                  <span className="sp-ai-stage-content"><strong>{step.id === "planning" || step.id === "retrieving"
                    || step.id === "generating" || step.id === "verifying" ? t(`development.stages.${step.id}`) : step.message}</strong>
                    <span className="sp-ai-stage-status">{t(`askExecution.statuses.${displayStatus}`)}</span></span>
                </li>;
              })}
            </ol> : <StepSummary stages={stages} />}
            {steps.length > 0 && <details
              className="sp-ai-execution-details"
              key={runId}
              open={detailsExpanded}
              onToggle={(event) => {
                if (event.target === event.currentTarget) setDetailsExpanded(event.currentTarget.open);
              }}
            >
              <summary>{detailsExpanded ? AI_ASK_EXECUTION_COPY.hideFullSteps : AI_ASK_EXECUTION_COPY.fullSteps}</summary>
              <StepDetail steps={steps} status={status} messagesOnly={Boolean(developmentSteps)} />
            </details>}
          </>
        ) : <p className="sp-ai-execution-waiting" role="status">{AI_ASK_EXECUTION_COPY.noSteps}</p>}
        {loading && status === "running" ? (
          <Button variant="tertiary" type="button" className="sp-ai-execution-cancel" onClick={onCancel}>
            {developmentRun ? t("development.cancelAction") : "取消问答"}
          </Button>
        ) : null}
      </details>
      <div className="sp-ai-execution-actions">
        <Button variant="tertiary" type="button" onClick={() => void copyDiagnostics()}>
          {AI_ASK_EXECUTION_COPY.copyDebug}
        </Button>
        {copyFeedback ? <span className="sp-ai-execution-copy-feedback" role="status">{copyFeedback}</span> : null}
      </div>
    </div>
  );
}
