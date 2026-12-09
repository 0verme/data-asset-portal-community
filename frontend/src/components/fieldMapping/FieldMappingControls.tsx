import { useTranslation } from "react-i18next";
import type { ChangeEventHandler, ReactNode } from "react";

import type { FieldMappingStats } from "../../api/fieldMapping.ts";
import { Icon } from "../ui.tsx";
import { Button, Input, Tooltip } from "../../ui/index.ts";
import type { FieldMappingFilters } from "./fieldMappingUtils.ts";
import {
  fieldMappingStatDisplayValue,
  fieldMappingStatsHintKey,
  type FieldMappingStatsStatus,
} from "./fieldMappingStatsState.ts";

interface StatCardProps {
  label: string;
  value: ReactNode;
  hint: ReactNode;
}

function StatCard({ label, value, hint }: StatCardProps) {
  return (
    <div className="fm-stat-card">
      <div className="fm-stat-value">{value}</div>
      <div className="fm-stat-label">{label}</div>
      <div className="fm-stat-hint">{hint}</div>
    </div>
  );
}

export interface FieldMappingStatsProps {
  stats?: FieldMappingStats | null | undefined;
  status?: FieldMappingStatsStatus | undefined;
}

export function FieldMappingStats({
  stats,
  status = stats ? "ready" : "unknown",
}: FieldMappingStatsProps) {
  const { t } = useTranslation("fieldMapping");
  const value = (count: number | undefined) =>
    fieldMappingStatDisplayValue(count, status);
  const statusKey = fieldMappingStatsHintKey(status);
  const statusHint = statusKey ? t(statusKey) : undefined;
  const mappingCoverageHint = !stats
    ? statusHint
    : stats.coverage === null
      ? t("stats.noFields")
      : t("stats.coverage", { value: stats.coverage });
  const mappingCoverageValue = stats
    ? `${stats.mappedFieldCount} / ${stats.fieldCount}`
    : value(undefined);
  const tableConfigValue = stats?.sourceTableCount
    ? `${stats.configuredTableCount} / ${stats.sourceTableCount}`
    : value(undefined);
  const tableConfigHint = !stats
    ? statusHint
    : stats.sourceTableCount === 0
      ? t("stats.noTables")
      : stats.tableConfigCoverage === null
        ? t("stats.configUnknown")
        : t("stats.configCoverage", { value: stats.tableConfigCoverage });

  return (
    <div className="fm-stats">
      <StatCard
        label={t("stats.labels.sourceSystems")}
        value={value(stats?.sourceSystemCount)}
        hint={statusHint ?? t("stats.hints.sourceSystems")}
      />
      <StatCard
        label={t("stats.labels.tables")}
        value={value(stats?.sourceTableCount)}
        hint={statusHint ?? t("stats.hints.tables")}
      />
      <StatCard
        label={t("stats.labels.fields")}
        value={value(stats?.fieldCount)}
        hint={statusHint ?? t("stats.hints.fields")}
      />
      <StatCard
        label={t("stats.labels.mapped")}
        value={mappingCoverageValue}
        hint={mappingCoverageHint}
      />
      <StatCard
        label={t("stats.labels.pending")}
        value={value(stats?.unmappedFieldCount)}
        hint={statusHint ?? t("stats.hints.pending")}
      />
      <StatCard
        label={t("stats.labels.configured")}
        value={tableConfigValue}
        hint={tableConfigHint}
      />
      <StatCard
        label={t("stats.labels.emptyComments")}
        value={value(stats?.emptyCommentCount)}
        hint={statusHint ?? t("stats.hints.emptyComments")}
      />
    </div>
  );
}

type FieldMappingFilterField = keyof FieldMappingFilters;
type FieldMappingChangeHandler = ChangeEventHandler<
  HTMLInputElement | HTMLSelectElement
>;

export interface FieldMappingFiltersProps {
  open: boolean;
  draftFilters: FieldMappingFilters;
  onToggle: () => void;
  onChange: (key: FieldMappingFilterField) => FieldMappingChangeHandler;
  onReset: () => void;
  onApply: () => void;
}

export function FieldMappingFilters({
  open,
  draftFilters,
  onToggle,
  onChange,
  onReset,
  onApply,
}: FieldMappingFiltersProps) {
  const { t } = useTranslation("fieldMapping");
  return (
    <section className="fm-card">
      <div className="fm-card-head">
        <div className="fm-card-title">
          <Icon name="filter" size={15} color="var(--ink-2)" />
          {t("filters.title")}
        </div>
        <button className="fm-toggle" type="button" onClick={onToggle}>
          {open ? t("filters.collapse") : t("filters.expand")}
          <Icon name="chevron" size={14} />
        </button>
      </div>

      {open ? (
        <>
          <div className="fm-filter-grid">
            <label className="fm-field">
              <span>{t("filters.sourceTable")}</span>
              <Input
                aria-label={t("filters.sourceTable")}
                className="inp mono"
                value={draftFilters.srcTable}
                onChange={onChange("srcTable")}
                placeholder={t("filters.sourceTablePlaceholder")}
              />
            </label>
            <label className="fm-field">
              <span>{t("filters.sourceField")}</span>
              <Input
                aria-label={t("filters.sourceField")}
                className="inp mono"
                value={draftFilters.srcField}
                onChange={onChange("srcField")}
                placeholder={t("filters.sourceFieldPlaceholder")}
              />
            </label>
            <label className="fm-field">
              <span>{t("filters.targetTable")}</span>
              <Input
                aria-label={t("filters.targetTable")}
                className="inp mono"
                value={draftFilters.targetTable}
                onChange={onChange("targetTable")}
                placeholder={t("filters.targetTablePlaceholder")}
              />
            </label>
            <label className="fm-field">
              <span>{t("filters.targetField")}</span>
              <Input
                aria-label={t("filters.targetField")}
                className="inp mono"
                value={draftFilters.targetField}
                onChange={onChange("targetField")}
                placeholder={t("filters.targetFieldPlaceholder")}
              />
            </label>
          </div>
          <div className="fm-actions">
            <label className="fm-field fm-optional-filter">
              <span>{t("filters.emptyComment")}</span>
              <select
                className="sel"
                value={draftFilters.emptyComment}
                onChange={onChange("emptyComment")}
              >
                <option value="">{t("filters.all")}</option>
                <option value="yes">{t("filters.commentEmpty")}</option>
                <option value="no">{t("filters.commentPresent")}</option>
              </select>
            </label>
            <Tooltip
              trigger={(
                <button className="fm-help-trigger" type="button" aria-label={t("filters.helpLabel")}>
                  <Icon name="info" size={15} />
                </button>
              )}
              content={t("filters.help")}
            />
            <Button className="btn" variant="secondary" type="button" onClick={onReset}>
              {t("filters.reset")}
            </Button>
            <Button className="btn primary" variant="primary" type="button" onClick={onApply}>
              <Icon name="search" size={15} color="#fff" />
              {t("filters.apply")}
            </Button>
          </div>
        </>
      ) : null}
    </section>
  );
}
