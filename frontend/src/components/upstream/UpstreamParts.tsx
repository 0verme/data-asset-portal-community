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

import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";
import type { UnloadInterval } from "../../data/upstreamSystems.ts";
import { Button, Select } from "../../ui/index.ts";
import { Icon } from "../ui.tsx";
import {
  dailySchedule,
  intervalSummary,
  scheduleTimeZone,
  scheduleTimeline,
  timesForHour,
  type DailySchedule,
  type ScheduleStep,
} from "./scheduleStepper.ts";

export interface DbBadgeProps {
  type: string;
}

export function DbBadge({ type }: DbBadgeProps) {
  return <span className="tag tag-neutral">{type}</span>;
}

function useScheduleClock(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    let timeout: number;
    const sync = () => {
      window.clearTimeout(timeout);
      const current = new Date();
      setNow(current);
      timeout = window.setTimeout(sync, 60_000 - current.getTime() % 60_000);
    };
    sync();
    document.addEventListener("visibilitychange", sync);
    window.addEventListener("pageshow", sync);
    return () => {
      window.clearTimeout(timeout);
      document.removeEventListener("visibilitychange", sync);
      window.removeEventListener("pageshow", sync);
    };
  }, []);
  return now;
}

function datedTime(t: TFunction<"upstream">, { label: time, day }: ScheduleStep): string {
  if (!day) return time;
  if (day === 1) return t("schedule.tomorrow", { time });
  if (day === -1) return t("schedule.yesterday", { time });
  return day < 0
    ? t("schedule.daysAgo", { time, days: -day })
    : t("schedule.daysAhead", { time, days: day });
}

const hours = Array.from({ length: 24 }, (_, hour) => {
  const value = String(hour).padStart(2, "0");
  return { value, label: `${value}:00` };
});

function HourlySchedule({ plan, initialHour }: { plan: DailySchedule; initialHour: string }) {
  const { t } = useTranslation("upstream");
  const [hour, setHour] = useState<string | null>(null);
  const id = useId();
  const times = hour === null ? [] : timesForHour(plan, Number(hour));
  return (
    <div className="schedule-hourly">
      <div className="schedule-hourly-tools">
        <Button
          size="sm"
          variant="tertiary"
          type="button"
          aria-expanded={hour !== null}
          aria-controls={id}
          onClick={() => setHour(hour === null ? initialHour : null)}
        >
          {hour === null ? t("schedule.showHour") : t("schedule.hideHour")}
          <Icon name="chevron" size={13} />
        </Button>
        {hour !== null ? (
          <Select<string>
            aria-label={t("schedule.hour")}
            size="sm"
            value={hour}
            onValueChange={(value) => value && setHour(value)}
            items={hours}
          />
        ) : null}
      </div>
      <div id={id} role="status" hidden={hour === null}>
        {hour !== null && (times.length ? (
          <ul className="schedule-hourly-times" aria-label={t("schedule.hourlyTimes")}>
            {times.map((time) => <li className="mono" key={time}>{time}</li>)}
          </ul>
        ) : t("schedule.emptyHour"))}
      </div>
    </div>
  );
}

function ScheduleStepper({ steps, rolling }: { steps: ScheduleStep[]; rolling: boolean }) {
  const { t } = useTranslation("upstream");
  const scroll = useRef<HTMLDivElement>(null);
  const current = useRef<HTMLLIElement>(null);
  const [scrollable, setScrollable] = useState(false);
  const next = steps.find((step) => step.status === "next");

  useLayoutEffect(() => {
    const viewport = scroll.current;
    if (!viewport) return;
    const center = () => {
      setScrollable(viewport.scrollWidth > viewport.clientWidth);
      const active = current.current;
      if (!active) return;
      // Scroll only this track so the minute update never moves the page.
      const item = active.getBoundingClientRect();
      const box = viewport.getBoundingClientRect();
      viewport.scrollLeft += item.left + item.width / 2 - box.left - box.width / 2;
    };
    center();
    const observer = new ResizeObserver(center);
    observer.observe(viewport);
    return () => observer.disconnect();
  }, [next?.label, next?.day, t]);

  return (
    <div
      className="schedule-stepper-scroll"
      ref={scroll}
      tabIndex={scrollable ? 0 : undefined}
      role="region"
      aria-label={t("schedule.title")}
    >
      <ol className={`schedule-steps${rolling ? " rolling" : ""}`} aria-label={t("schedule.timeline")}>
        {steps.map((step, index) => {
          const time = datedTime(t, step);
          const status = t(`schedule.${step.status}`);
          return (
            <li
              key={`${step.day}-${step.label}`}
              ref={step.status === "next" ? current : undefined}
              className={`schedule-step schedule-step-${step.status}`}
              aria-label={t("schedule.step", { time, status })}
              aria-current={step.status === "next" ? "step" : undefined}
            >
              <div className="schedule-step-content">
                <span className="schedule-step-node" aria-hidden="true" />
                <span className={`schedule-step-time mono${step.day ? " dated" : ""}`}>{time}</span>
                <span className="schedule-step-status">{status}</span>
              </div>
              {index < steps.length - 1 ? <span className="schedule-step-connector" aria-hidden="true" /> : null}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

interface ScheduleCardProps {
  times: readonly string[];
  interval: UnloadInterval | null | undefined;
  enabled: boolean;
}

export function ScheduleCard({ times, interval, enabled }: ScheduleCardProps) {
  const { t } = useTranslation("upstream");
  const now = useScheduleClock();
  const plan = dailySchedule(times, interval);
  const { steps, next } = scheduleTimeline(plan, now, enabled);
  return (
    <div className="file-head-card schedule-card">
      <div className="schedule-card-header">
        <div className="schedule-card-heading">
          <h3 className="schedule-card-title"><Icon name="clock" size={14} color="var(--ink-3)" />{t("schedule.title")}</h3>
          {plan.total ? (
            <div className="schedule-card-subtitle">
              <span>{interval ? intervalSummary(t, interval) : t("schedule.frequency", { total: plan.total })}</span>
              <span>{t("schedule.timezone", { zone: scheduleTimeZone() })}</span>
            </div>
          ) : null}
        </div>
        <div className={`schedule-next${next ? "" : " is-muted"}`} role="status" aria-atomic="true">
          {enabled ? <span className="schedule-next-label">{t("schedule.next")}</span> : null}
          <span className="schedule-next-value">
            {next ? datedTime(t, next) : enabled ? t("schedule.noPlan") : t("schedule.paused")}
          </span>
        </div>
      </div>
      {steps.length ? (
        <div className="schedule-stepper">
          <ScheduleStepper steps={steps} rolling={plan.rolling && (enabled || plan.total > steps.length)} />
          {plan.rolling ? (
            <HourlySchedule plan={plan} initialHour={(next?.label ?? plan.timeAt(0)).slice(0, 2)} />
          ) : null}
        </div>
      ) : (
        <div className="schedule-empty" role="status">{t("schedule.empty")}</div>
      )}
    </div>
  );
}
