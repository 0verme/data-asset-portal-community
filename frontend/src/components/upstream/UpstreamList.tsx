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

import { Trans, useTranslation } from "react-i18next";
import type { PublicUpstreamSystem } from "../../api/upstream.ts";
import { mappingSourceRoute } from "../fieldMapping/fieldMappingUtils.ts";
import type { MappingRoute } from "../../routing/types.ts";
import { CardGridView, EmptyState, RowActions, StatusBadge, ViewModeSwitcher, WideTableScroll } from "../common/index.ts";
import type { ViewMode } from "../common/ViewModeSwitcher.tsx";
import { Icon } from "../ui.tsx";
import { Button, Select } from "../../ui/index.ts";
import { intervalSummary } from "./scheduleStepper.ts";
import { DbBadge } from "./UpstreamParts.tsx";

const MAX_FIXED_TIMES = 4;

function ScheduleSummary({ system }: { system: PublicUpstreamSystem }) {
  const { t } = useTranslation("upstream");
  if (system.unloadInterval) {
    return <span className="upstream-interval-summary">{intervalSummary(t, system.unloadInterval)}</span>;
  }
  const times = system.unloadTimes ?? [];
  if (!times.length) return <span>{t("schedule.noPlan")}</span>;
  const more = times.length - MAX_FIXED_TIMES;
  return (
    <div className="time-chips">
      {times.slice(0, MAX_FIXED_TIMES).map(time => <span key={time} className="time-chip">{time}</span>)}
      {more > 0 && <span className="time-chip" title={t("list.moreTimes", { more })}>+{more}</span>}
    </div>
  );
}

/**
 * Lightweight connection locator line for the card view. The remote API only
 * returns these fields under the `internal` profile; under `strict` they are
 * absent and the line is not rendered.
 */
function UpstreamConnectionMeta({ system }: { system: PublicUpstreamSystem }) {
  const { t } = useTranslation("upstream");
  const items: Array<[string, string]> = [];
  if (system.schema) items.push([t("fields.schema"), system.schema]);
  if (system.host) items.push([t("list.connection"), system.host]);
  else if (system.db) items.push([t("fields.db"), system.db]);
  if (!items.length) return null;
  return (
    <div className="upstream-connection">
      {items.map(([label, value]) => (
        <span key={label} className="uc-item">
          <span className="uc-label">{label}</span>
          <span className="uc-value mono">{value}</span>
        </span>
      ))}
    </div>
  );
}

export interface UpstreamListProps {
  systems: readonly PublicUpstreamSystem[];
  total?: number | undefined;
  pendingIds?: readonly string[] | undefined;
  query: string;
  view: ViewMode;
  onChangeView: (view: ViewMode) => void;
  onOpen: (systemId: string) => void;
  onEdit?: ((systemId: string) => void) | undefined;
  onNew?: (() => void) | undefined;
  onToggle: (systemId: string, status: string) => void | Promise<unknown>;
  onViewTables?: ((route: Partial<MappingRoute>) => void) | undefined;
  sort: string;
  onSortChange: (sort: string) => void;
  canEdit?: boolean | undefined;
}

export function UpstreamList({
  systems,
  total = systems.length,
  pendingIds = [],
  query,
  view,
  onChangeView,
  onOpen,
  onEdit,
  onNew,
  onToggle,
  onViewTables,
  sort,
  onSortChange,
  canEdit = false,
}: UpstreamListProps) {
  const { t } = useTranslation("upstream");
  return (
    <section className="upstream-page upstream-list-page" aria-labelledby="upstream-list-title">
      <header className="page-head workspace-page-header">
        <div>
          <h1 id="upstream-list-title" className="page-title"><Icon name="download" size={21} color="var(--ink-2)" />{t("list.title")}</h1>
          <div className="page-sub">
            <Trans t={t} i18nKey="list.description" values={{ total }} components={{ strong: <b /> }} />
            {query ? t("list.match", { query }) : null}
          </div>
        </div>
        <div className="head-actions">
          <Select<string>
            aria-label={t("list.sort")}
            className="table-list-sort"
            size="sm"
            value={sort}
            onValueChange={(value) => onSortChange(value || "abbr:asc")}
            items={[
              { label: t("list.abbrAsc"), value: "abbr:asc" },
              { label: t("list.nameAsc"), value: "name:asc" },
              { label: t("list.idAsc"), value: "id:asc" },
              { label: t("list.idDesc"), value: "id:desc" },
            ]}
          />
          <ViewModeSwitcher value={view} onChange={onChangeView} modes={["card", "list"] as const} />
          {canEdit && onNew ? <Button className="btn primary" variant="primary" type="button" onClick={onNew}><Icon name="plus" size={15} />{t("list.create")}</Button> : null}
        </div>
      </header>

      {!systems.length ? (
        <EmptyState title={t("list.empty")} desc={t("list.emptyHint")} />
      ) : view === "card" ? (
        <CardGridView
          icon="server"
          items={systems}
          getKey={(item) => item.id}
          getAccessibleLabel={(item) => t("list.open", { name: item.name })}
          onItemClick={(item) => onOpen(item.id)}
          renderBadges={(item) => (
            <>
              <DbBadge type={item.dbType} />
              <StatusBadge status={item.status} />
            </>
          )}
          renderTitle={(item) => item.name}
          renderSubtitle={(item) => `${item.abbr} / ${item.id}`}
          renderDesc={(item) => (
            <>
              <span className="upstream-card-description">{item.desc}</span>
              <UpstreamConnectionMeta system={item} />
            </>
          )}
          renderFootLeft={(item) => (
            <div className="upstream-card-schedule">
              <span className="upstream-card-foot-label">{t("schedule.title")}</span>
              <ScheduleSummary system={item} />
            </div>
          )}
          renderFootMeta={(item) => (
            <span className="m"><Icon name="user" size={13} /><span>{item.owner} / {item.dept}</span></span>
          )}
          renderFootActions={(item) => {
            const enabled = item.status === "enabled";
            return (
              <RowActions
                disabled={pendingIds.includes(item.id)}
                onView={() => onOpen(item.id)}
                onEdit={canEdit && onEdit ? () => onEdit(item.id) : undefined}
                extraActions={[
                  {
                    key: "view-tables",
                    label: t("list.tables"),
                    icon: "link",
                    onClick: () => onViewTables?.({ ...mappingSourceRoute(item.upstreamSystemId), tab: "table" }),
                  },
                ]}
                toggle={canEdit ? {
                  enabled,
                  label: item.name,
                  onToggle: () => onToggle(item.id, enabled ? "disabled" : "enabled"),
                } : undefined}
              />
            );
          }}
        />
      ) : (
        <div className="tbl-wrap">
          <WideTableScroll ariaLabel={t("list.table")} className="upstream-wide-scroll">
            <table className="dt mobile-card-table upstream-wide-table">
            <thead>
              <tr>
                <th style={{ width: "24%" }}>{t("list.system")}</th>
                <th style={{ width: 140 }}>{t("fields.dbType")}</th>
                <th>{t("schedule.title")}</th>
                <th style={{ width: 150 }}>{t("list.ownerDept")}</th>
                <th style={{ width: 96 }}>{t("fields.status")}</th>
                <th style={{ width: 300, textAlign: "right" }}>{t("list.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {systems.map((item) => {
                const isPending = pendingIds.includes(item.id);
                const enabled = item.status === "enabled";
                return (
                  <tr
                    key={item.id}
                    tabIndex={0}
                    aria-label={t("list.open", { name: item.name })}
                    onClick={() => onOpen(item.id)}
                    onKeyDown={(event) => {
                      if (event.target !== event.currentTarget) return;
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        onOpen(item.id);
                      }
                    }}
                  >
                    <td data-label="">
                      <div className="job-row-name">
                        <span className="jn">{item.name}</span>
                        <span className="jf">{item.abbr} / {item.id}</span>
                      </div>
                    </td>
                    <td data-label={t("fields.dbType")}><DbBadge type={item.dbType} /></td>
                    <td data-label={t("schedule.title")}>
                      <ScheduleSummary system={item} />
                    </td>
                    <td data-label={t("list.ownerDept")}>{item.owner} / {item.dept}</td>
                    <td data-label={t("fields.status")}><StatusBadge status={item.status} /></td>
                    <td data-label="" className="mobile-card-actions" style={{ textAlign: "right" }} onClick={(event) => event.stopPropagation()}>
                      <RowActions
                        disabled={isPending}
                        onView={() => onOpen(item.id)}
                        onEdit={canEdit && onEdit ? () => onEdit(item.id) : undefined}
                        extraActions={[
                          {
                            key: "view-tables",
                            label: t("list.tables"),
                            icon: "link",
                            onClick: () => onViewTables?.({ ...mappingSourceRoute(item.upstreamSystemId), tab: "table" }),
                          },
                        ]}
                        toggle={canEdit ? {
                          enabled,
                          label: item.name,
                          onToggle: () => onToggle(item.id, enabled ? "disabled" : "enabled"),
                        } : undefined}
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
            </table>
          </WideTableScroll>
        </div>
      )}
    </section>
  );
}
