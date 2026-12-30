import { Database, Table, BracketsCurly, ArrowsLeftRight, Hourglass, Sliders, ChatText } from "@phosphor-icons/react";
import { useTranslation } from "react-i18next";
import type { ChangeEventHandler } from "react";

import type { FieldMappingStats } from "../../api/fieldMapping.ts";
import { Icon } from "../ui.tsx";
import { Button, IconButton, Input, Tooltip } from "../../ui/index.ts";
import { areFieldMappingFiltersEqual, type FieldMappingFilters } from "./fieldMappingUtils.ts";
import {
  fieldMappingStatDisplayValue,
  fieldMappingStatsHintKey,
  type FieldMappingStatsStatus,
} from "./fieldMappingStatsState.ts";

const statIcons = {
  sourceSystems: Database, tables: Table, fields: BracketsCurly, mapped: ArrowsLeftRight,
  pending: Hourglass, configured: Sliders, emptyComments: ChatText,
};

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

  const metrics = [
    { key: "sourceSystems", value: value(stats?.sourceSystemCount), hint: t("stats.hints.sourceSystems") },
    { key: "tables", value: value(stats?.sourceTableCount), hint: t("stats.hints.tables") },
    { key: "fields", value: value(stats?.fieldCount), hint: t("stats.hints.fields") },
    { key: "mapped", value: mappingCoverageValue, hint: mappingCoverageHint },
    { key: "pending", value: value(stats?.unmappedFieldCount), hint: t("stats.hints.pending") },
    { key: "configured", value: tableConfigValue, hint: tableConfigHint },
    { key: "emptyComments", value: value(stats?.emptyCommentCount), hint: t("stats.hints.emptyComments") },
  ] as const;

  return (
    <>
      <div className="fm-stats">
        {metrics.map((metric) => {
          const Symbol = statIcons[metric.key];
          return <div key={metric.key} className="fm-stat-card" title={metric.hint}>
            <Symbol className="std-symbol" size={17} aria-hidden />
            <div className="fm-stat-value">{metric.value}</div>
            <div className="fm-stat-label">{t(`stats.labels.${metric.key}`)}</div>
          </div>;
        })}
      </div>
      {statusHint ? (
        <div className="fm-stat-status" role="status">{statusHint}</div>
      ) : (
        <details className="stats-disclosure fm-definitions">
          <summary className="stats-toggle">{t("stats.definitions")}<Icon name="chevron" size={14} /></summary>
          <dl>
            {metrics.map((metric) => (
              <div key={metric.key}>
                <dt>{t(`stats.labels.${metric.key}`)}</dt>
                <dd>{metric.hint}</dd>
              </div>
            ))}
          </dl>
        </details>
      )}
    </>
  );
}

type VisibleFilter = "srcTable" | "srcField" | "targetTable" | "targetField" | "emptyComment";
type FieldMappingFilterField = keyof FieldMappingFilters;
type FieldMappingChangeHandler = ChangeEventHandler<
  HTMLInputElement | HTMLSelectElement
>;

export interface FieldMappingFiltersProps {
  open: boolean;
  appliedFilters: FieldMappingFilters;
  draftFilters: FieldMappingFilters;
  onToggle: () => void;
  onChange: (key: FieldMappingFilterField) => FieldMappingChangeHandler;
  onDiscard: () => void;
  onRemove: ((key: VisibleFilter) => void) | undefined;
  onReset: () => void;
  onApply: () => void;
}

export function FieldMappingFilters({
  open,
  appliedFilters,
  draftFilters,
  onToggle,
  onChange,
  onDiscard,
  onRemove,
  onReset,
  onApply,
}: FieldMappingFiltersProps) {
  const { t } = useTranslation("fieldMapping");
  const applied = ([
    ["srcTable", t("filters.sourceTable"), appliedFilters.srcTable],
    ["srcField", t("filters.sourceField"), appliedFilters.srcField],
    ["targetTable", t("filters.targetTable"), appliedFilters.targetTable],
    ["targetField", t("filters.targetField"), appliedFilters.targetField],
    ["emptyComment", t("filters.emptyComment"), appliedFilters.emptyComment === "yes" ? t("filters.commentEmpty")
      : appliedFilters.emptyComment === "no" ? t("filters.commentPresent") : ""],
  ] as const).filter(([, , value]) => value);
  const pending = !areFieldMappingFiltersEqual(appliedFilters, draftFilters);

  return (
    <section className="fm-card" aria-label={t("filters.title")}>
      <div className="fm-card-head">
        <div className="fm-card-title">
          <Icon name="filter" size={15} color="var(--ink-2)" />
          {t("filters.title")}
        </div>
        {pending && <Button className="fm-discard" type="button" variant="tertiary" size="sm" onClick={onDiscard}>
          {t("workspace.discard")}
        </Button>}
        <button className="fm-toggle" type="button" aria-expanded={open} onClick={onToggle}>
          {open ? t("filters.collapse") : t("filters.expand")}
          <Icon name="chevron" size={14} />
        </button>
      </div>

      {!open && (applied.length > 0 || pending) ? (
        <div className="fm-filter-summary">
          {applied.length > 0 && (
            <dl aria-label={t("filters.applied")}>
              {applied.map(([key, label, value]) => (
                <div key={key}><dt>{label}</dt><dd>{value}
                  {onRemove && <IconButton type="button" size="sm" variant="tertiary"
                    aria-label={t("workspace.clear", { label })} icon={<Icon name="close" size={13} />}
                    onClick={() => onRemove(key)} />}
                </dd></div>
              ))}
            </dl>
          )}
          {pending && <span>{t("filters.pending")}</span>}
        </div>
      ) : null}

      {open ? (
        <>
          <div className="fm-filter-grid" onKeyDown={event => {
            if (event.key === "Enter" && !event.nativeEvent.isComposing && event.target instanceof HTMLInputElement) {
              event.preventDefault();
              onApply();
            }
          }}>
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
