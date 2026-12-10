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
import type { PublicUpstreamSystem } from "../../api/upstream.ts";
import type { MockUpstreamSystem } from "../../data/upstreamSystems.ts";
import {
  displayDictValue,
  isLegacyDictValue,
  type DictOption,
} from "../../utils/optionUtils.ts";
import { MetaItem, PageHeader, StatusBadge } from "../common/index.ts";
import { Icon } from "../ui.tsx";
import { Button } from "../../ui/index.ts";
import { nextUnload, ScheduleStepper } from "./UpstreamParts.tsx";
import {
  displayUpstreamValue,
  getUpstreamDetailMetadata,
} from "./upstreamFieldContract.ts";

type UpstreamDetailSystem = PublicUpstreamSystem | MockUpstreamSystem;

export interface UpstreamDetailProps {
  system: UpstreamDetailSystem;
  dbTypeOptions?: readonly DictOption[] | undefined;
  deptOptions?: readonly DictOption[] | undefined;
  onBack: () => void;
  onBackToList: () => void;
  onEdit?: (() => void) | undefined;
}

export function UpstreamDetail({ system, dbTypeOptions = [], deptOptions = [], onBack, onBackToList, onEdit }: UpstreamDetailProps) {
  const { t } = useTranslation("upstream");
  const status = system.status || "";
  const enabled = status === "enabled";
  const unloadTimes = Array.isArray(system.unloadTimes) ? system.unloadTimes : [];
  const scheduleNow = new Date();
  const next = unloadTimes.length ? nextUnload(unloadTimes, scheduleNow) : null;
  const nextTime = next?.nextDay ? t("schedule.tomorrow", { time: next.label }) : next?.label;
  const systemName = displayUpstreamValue(system.name);
  const systemAbbr = displayUpstreamValue(system.abbr);
  const displaySystem = {
    ...system,
    dbType: displayDictValue(dbTypeOptions, system.dbType),
    dept: displayDictValue(deptOptions, system.dept),
  };
  const detailMetadata = getUpstreamDetailMetadata(displaySystem);
  const businessMetadata = detailMetadata.filter(({ visibility }) => visibility !== "connection");
  const connectionMetadata = detailMetadata.filter(({ visibility }) => visibility === "connection");
  const dbTypeLegacy = isLegacyDictValue(dbTypeOptions, system.dbType);
  const deptLegacy = Boolean(system.dept) && isLegacyDictValue(deptOptions, system.dept);

  return (
    <div className="upstream-detail-page">
      <PageHeader
        back={{ onClick: onBack, text: t("detail.back") }}
        breadcrumbs={[{ label: t("menus.upstream", { ns: "navigation" }), onClick: onBackToList }, { label: systemAbbr }]}
      />

      <div className="detail-head">
        <div className="dh-top">
          <div>
            <div className="dh-title">
              <span className="up-mark"><Icon name="download" size={18} color="var(--ink-2)" /></span>
              <span className="upstream-detail-title">{systemName}</span>
              <span className="upstream-detail-abbr mono">{systemAbbr}</span>
              <StatusBadge status={status} />
            </div>
            <div className="dh-desc">{displayUpstreamValue(system.desc)}</div>
            {dbTypeLegacy || deptLegacy ? (
              <div className="editor-sub" style={{ marginTop: 8, color: "var(--warn)" }}>
                {t("detail.legacy", { field: dbTypeLegacy ? t("fields.dbType") : t("fields.dept") })}
              </div>
            ) : null}
          </div>
          {onEdit ? <div className="dh-actions">
            <Button className="btn" variant="secondary" type="button" onClick={onEdit}><Icon name="edit" size={15} />{t("shared.edit", { ns: "common" })}</Button>
          </div> : null}
        </div>
        <div className="upstream-detail-groups" data-field-contract="upstream-system">
          <section className="upstream-detail-section" aria-label={t("detail.basic")}>
            <h2 className="upstream-section-title">{t("detail.basic")}</h2>
            <div className="dh-meta upstream-detail-meta">
              {businessMetadata.map(({ key, value, mono }) => (
                <MetaItem key={key} label={t(`fields.${key}`)} value={value} mono={mono} />
              ))}
            </div>
          </section>
          {connectionMetadata.length ? (
            <section className="upstream-detail-section" aria-label={t("detail.connectionMeta")}>
              <h2 className="upstream-section-title">{t("detail.connection")}</h2>
              <div className="dh-meta upstream-detail-meta upstream-connection-meta">
                {connectionMetadata.map(({ key, value, mono }) => (
                  <MetaItem key={key} label={t(`fields.${key}`)} value={value} mono={mono} />
                ))}
              </div>
            </section>
          ) : null}
        </div>
      </div>

      <h2 className="upstream-section-title upstream-flow-heading">{t("detail.flow")}</h2>
      <div className="flow-card">
        <div className="flow-node">
          <span className="fn-abbr">{systemAbbr}</span>
          <div className="fn-txt">
            <div className="fn-k">{t("detail.source")}</div>
            <div className="fn-v mono">{displayUpstreamValue(displaySystem.dbType)}</div>
          </div>
        </div>
        <div className="flow-arrow">
          <span className="fa-label">{t("detail.transfer")}</span>
          <Icon name="chevron" size={16} color="var(--ink-3)" />
        </div>
        <div className="flow-node">
          <span className="fn-abbr lake"><Icon name="db" size={14} color="var(--ink-2)" /></span>
          <div className="fn-txt">
            <div className="fn-k">{t("detail.lake")}</div>
            <div className="fn-v mono">{t("detail.layer")}</div>
          </div>
        </div>
      </div>

      <div className="file-head-card schedule-card">
        <div className="schedule-card-header">
          <div className="schedule-card-heading">
            <h3 className="schedule-card-title"><Icon name="clock" size={14} color="var(--ink-3)" />{t("schedule.title")}</h3>
            <div className="schedule-card-subtitle">{t("schedule.frequency", { total: unloadTimes.length })}</div>
          </div>
          <div className={`schedule-next${!enabled ? " is-muted" : ""}`}>
            <span className="schedule-next-label">{t("schedule.nextUnload")}</span>
            <span className="schedule-next-value">
              {enabled ? nextTime ?? t("schedule.noPlan") : t("schedule.paused")}
            </span>
          </div>
        </div>
        {unloadTimes.length ? (
          <ScheduleStepper times={unloadTimes} muted={!enabled} now={scheduleNow} />
        ) : (
          <div className="schedule-empty" role="status">{t("schedule.empty")}</div>
        )}
      </div>
    </div>
  );
}
