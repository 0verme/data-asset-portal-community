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

import type { CSSProperties } from "react";

import { operationLogStatusLabel } from "./operationLogUiLabels.ts";
import type { OperationLogSummary } from "../../data/operationLogs.ts";
import { formatDateTime } from "../../utils/date.ts";
import { RowActions, StatusBadge, WideTableScroll } from "../common/index.ts";
import { Highlight } from "../ui.tsx";

export function formatCost(ms: unknown): string {
  const value = Number(ms);
  if (!Number.isFinite(value)) return "-";
  if (value < 1000) return `${value} ms`;
  return `${(value / 1000).toFixed(2)} s`;
}

export interface OperationLogTableProps {
  logs: readonly OperationLogSummary[];
  query: string;
  onView: (id: OperationLogSummary["id"]) => void;
}

export function OperationLogTable({
  logs,
  query,
  onView,
}: OperationLogTableProps) {
  const { t } = useTranslation("common");
  const width = (value: number): CSSProperties => ({ width: value });

  return (
    <div className="tbl-wrap">
      <WideTableScroll ariaLabel={t("operationLogUi.table")} className="operation-log-wide-scroll">
        <table className="dt mobile-card-table operation-log-wide-table">
        <thead>
          <tr>
            <th style={width(168)}>{t("operationLogUi.time")}</th>
            <th style={width(110)}>{t("operationLogUi.user")}</th>
            <th style={width(120)}>{t("operationLogUi.department")}</th>
            <th style={width(96)}>{t("operationLogUi.module")}</th>
            <th style={width(80)}>{t("operationLogUi.type")}</th>
            <th style={width(180)}>{t("operationLogUi.object")}</th>
            <th>{t("operationLogUi.description")}</th>
            <th style={width(88)}>{t("operationLogUi.result")}</th>
            <th style={width(124)}>{t("operationLogUi.ip")}</th>
            <th style={width(88)}>{t("operationLogUi.duration")}</th>
            <th style={{ width: 96, textAlign: "right" }}>{t("operationLogUi.actions")}</th>
          </tr>
        </thead>
        <tbody>
          {logs.map((log) => (
            <tr key={log.id}>
              <td data-label="" className="mono">
                {formatDateTime(log.createdAt)}
              </td>
              <td data-label={t("operationLogUi.user")}>
                <Highlight text={log.userName || "-"} q={query} />
              </td>
              <td data-label={t("operationLogUi.department")}>{log.deptName || "-"}</td>
              <td data-label={t("operationLogUi.module")}>
                <Highlight text={log.moduleName || "-"} q={query} />
              </td>
              <td data-label={t("operationLogUi.type")}><span className="admin-log-type">{log.operationType || "-"}</span></td>
              <td data-label={t("operationLogUi.object")} className="mono">
                <span className="system-line-clamp">
                  <Highlight text={log.operationObject || "-"} q={query} />
                </span>
              </td>
              <td data-label={t("operationLogUi.description")}>
                <span className="system-line-clamp">
                  <Highlight text={log.operationDesc || "-"} q={query} />
                </span>
              </td>
              <td data-label={t("operationLogUi.result")}>
                <StatusBadge
                  on={log.resultStatus === "success"}
                  label={operationLogStatusLabel(t, log.resultStatus)}
                />
              </td>
              <td data-label={t("operationLogUi.ip")} className="mono">
                {log.ipAddress || "-"}
              </td>
              <td data-label={t("operationLogUi.duration")} className="mono">
                {formatCost(log.costTimeMs)}
              </td>
              <td
                data-label=""
                className="mobile-card-actions"
                style={{ textAlign: "right" }}
              >
                <RowActions
                  extraActions={[
                    {
                      key: "view",
                      label: t("operationLogUi.detail"),
                      icon: "eye",
                      onClick: () => onView(log.id),
                    },
                  ]}
                />
              </td>
            </tr>
          ))}
        </tbody>
        </table>
      </WideTableScroll>
    </div>
  );
}
