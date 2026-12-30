import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { canonicalTimes } from "../../data/unloadSchedule.ts";
import { Button, Input, Select } from "../../ui/index.ts";
import { TimeInput } from "../common/index.ts";
import { Icon } from "../ui.tsx";
import { INTERVAL_PRESETS, type ScheduleDraft, type activeSchedule } from "./scheduleDraft.ts";
import { intervalCount, intervalPreview, scheduleTimeZone } from "./scheduleStepper.ts";
import { formatUpstreamFieldError, type UpstreamFormError } from "./upstreamFormErrors.ts";

interface Props {
  draft: ScheduleDraft;
  schedule: ReturnType<typeof activeSchedule>;
  onChange: (patch: Partial<ScheduleDraft>) => void;
  errors: readonly UpstreamFormError[];
  children: ReactNode;
}

export function UnloadScheduleEditor({ draft, schedule, onChange, errors, children }: Props) {
  const { t } = useTranslation("upstream");
  const { unloadInterval: rule, unloadTimes } = schedule;
  const valid = !errors.some(({ field }) => field?.startsWith("unload"));
  const fixed = rule ? [] : canonicalTimes(unloadTimes);
  const preview = !valid ? [] : rule ? intervalPreview(rule) : fixed.slice(0, 5);
  const total = rule && valid ? intervalCount(rule) : fixed.length;
  const custom = draft.frequency === "custom";

  function choices(label: string, options: [string, string], selected: boolean, change: (value: boolean) => void) {
    return (
      <div className="seg" role="group" aria-label={label}>
        {options.map((text, index) => {
          const active = selected === Boolean(index);
          return (
            <Button key={index} variant="tertiary" type="button" className={active ? "active" : ""}
              aria-pressed={active} onClick={() => change(Boolean(index))}>
              {text}
            </Button>
          );
        })}
      </div>
    );
  }

  function fieldError(field: string) {
    const issue = errors.find(item => item.field === field);
    const id = issue ? `upstream-error-${field.replace(".", "-")}` : undefined;
    return {
      attrs: { "aria-invalid": issue ? true : undefined, "aria-describedby": id },
      hint: issue && <div id={id} className="upstream-field-error" role="alert">{formatUpstreamFieldError(issue, t)}</div>,
    };
  }

  function timeField(field: "startTime" | "endTime") {
    const key = field === "startTime" && !draft.windowed ? "firstTime" : field;
    const error = fieldError(`unloadInterval.${field}`);
    return (
      <div className="fl" data-form-field={`unloadInterval.${field}`}>
        <label htmlFor={`upstream-${field}`}>{t(`fields.${field}`)}</label>
        <TimeInput id={`upstream-${field}`} aria-label={t(`fields.${field}`)} value={draft[key]} required data-form-control
          onChange={event => onChange({ [key]: event.target.value })}
          invalid={error.attrs["aria-invalid"]} aria-describedby={error.attrs["aria-describedby"]} />
        {error.hint}
      </div>
    );
  }

  const minutesError = fieldError("unloadInterval.minutes");
  return (
    <div className="form-card upstream-schedule-editor" data-form-field="unloadInterval">
      <div className="form-card-head">
        <h3><Icon name="clock" size={14} />{t("schedule.title")}<span className="upstream-required" aria-hidden="true">{t("editor.required")}</span></h3>
        <span className="form-card-meta">{t("schedule.timezone", { zone: scheduleTimeZone() })}</span>
      </div>
      <div className="upstream-schedule-choices">
        {choices(t("editor.mode"), [t("editor.fixed"), t("fields.unloadInterval")], draft.interval, interval => onChange({ interval }))}
        {rule && choices(t("editor.period"), [t("editor.allDay"), t("editor.window")], draft.windowed, windowed => onChange({ windowed }))}
      </div>
      {fieldError("unloadInterval").hint}
      {rule ? (
        <>
          <div className="upstream-interval-fields">
            <div className="fl" data-form-field={custom ? undefined : "unloadInterval.minutes"}>
              <label>{t("editor.frequency")}</label>
              <Select<string> aria-label={t("editor.frequency")} value={draft.frequency}
                items={[
                  ...INTERVAL_PRESETS.map(value => ({ value, label: t("editor.preset", { minutes: value }) })),
                  { value: "custom", label: t("editor.custom") },
                ]}
                onValueChange={frequency => { if (frequency) onChange({ frequency }); }}
                {...(!custom ? minutesError.attrs : {})} />
              {!custom && minutesError.hint}
            </div>
            {custom && (
              <div className="fl" data-form-field="unloadInterval.minutes">
                <label htmlFor="upstream-minutes">{t("fields.minutes")}</label>
                <Input id="upstream-minutes" aria-label={t("fields.minutes")} className="inp mono" inputMode="numeric" required data-form-control
                  value={draft.customMinutes} onChange={event => onChange({ customMinutes: event.target.value })}
                  {...minutesError.attrs} />
                {minutesError.hint}
              </div>
            )}
            {timeField("startTime")}
            {draft.windowed && timeField("endTime")}
          </div>
          <div className="upstream-period-hint">{t(draft.windowed ? "editor.windowHint" : "editor.allDayHint")}</div>
        </>
      ) : children}
      <div role="status" className="upstream-schedule-preview">
        {preview.length > 0 && (
          <>
            <strong>{t("editor.timeTotal", { total })}</strong>
            {preview.map(time => <span className="mono" key={time}>{time}</span>)}
            {total > preview.length && <span aria-hidden="true">…</span>}
          </>
        )}
      </div>
    </div>
  );
}
