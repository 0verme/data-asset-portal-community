// Copyright 2025 Jearhe
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

import { useTranslation } from "react-i18next";
import type { ReactNode } from "react";

import { getScheduleSteps, type ScheduleStatus } from "./scheduleStepper.ts";

export { getScheduleSteps, nextUnload } from "./scheduleStepper.ts";

export interface DbBadgeProps {
  type: string;
}

export function DbBadge({ type }: DbBadgeProps) {
  return <span className="tag tag-neutral">{type}</span>;
}

const STATUS_SYMBOLS: Record<ScheduleStatus, ReactNode> = {
  completed: "✓",
  next: "●",
  pending: "○",
};

export interface ScheduleStepperProps {
  times: readonly unknown[] | null | undefined;
  muted?: boolean | undefined;
  now?: Date | undefined;
}

export function ScheduleStepper({ times, muted = false, now = new Date() }: ScheduleStepperProps) {
  const { t } = useTranslation("upstream");
  const steps = getScheduleSteps(times, now);
  if (!steps.length) return null;

  return (
    <div className={`schedule-stepper${muted ? " muted" : ""}`}>
      <div className="schedule-stepper-scroll">
        <ol className="schedule-steps" aria-label={t("schedule.progress")}>
          {steps.map((step, index) => (
            <li
              key={`${step.label}-${index}`}
              className={`schedule-step schedule-step-${step.status}`}
              aria-label={t("schedule.step", { time: step.label, status: t(`schedule.${step.status}`) })}
              aria-current={step.status === "next" ? "step" : undefined}
            >
              <div className="schedule-step-content">
                <span className="schedule-step-node" aria-hidden="true">{STATUS_SYMBOLS[step.status]}</span>
                <span className="schedule-step-time mono">{step.label}</span>
                <span className="schedule-step-status">{t(`schedule.${step.status}`)}</span>
              </div>
              {index < steps.length - 1 ? <span className="schedule-step-connector" aria-hidden="true" /> : null}
            </li>
          ))}
        </ol>
      </div>
    </div>
  );
}
