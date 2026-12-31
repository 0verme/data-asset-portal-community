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

import { useId } from "react";
import { useTranslation } from "react-i18next";

import { operationLogOptionKeys, operationLogStatusLabel } from "./operationLogUiLabels.ts";
import {
  OPERATION_MODULES,
  OPERATION_RESULTS,
  OPERATION_TYPES,
} from "../../data/operationLogs.ts";
import { hasReversedLogRange, type OperationLogFilter as OperationLogFilterState } from "./operationLogQuery.ts";
import { Icon } from "../ui.tsx";
import { Button, Input, Select } from "../../ui/index.ts";

/**
 * 操作日志查询筛选组件。
 * 关键词搜索复用顶部全局搜索，这里负责模块 / 操作类型 / 操作结果 / 时间范围。
 */

// The selected minute includes timestamps up to its last microsecond.
function toDateTime(value: string, endOfMinute: boolean): string {
  if (!value) return "";
  return `${value.slice(0, 16).replace("T", " ")}:${endOfMinute ? "59.999999" : "00"}`;
}

// 存储值 "YYYY-MM-DD HH:MM:SS" → datetime-local "YYYY-MM-DDTHH:MM"
function toLocalInput(value: string): string {
  if (!value) return "";
  return value.slice(0, 16).replace(" ", "T");
}

export interface OperationLogFilterProps {
  filter: OperationLogFilterState;
  onChange: (filter: OperationLogFilterState) => void;
  onReset: () => void;
}

export function OperationLogFilter({
  filter,
  onChange,
  onReset,
}: OperationLogFilterProps) {
  const { t } = useTranslation("common");
  const invalid = hasReversedLogRange(filter);
  const problemId = useId();
  const update = (patch: Partial<OperationLogFilterState>) =>
    onChange({ ...filter, ...patch });

  const hasFilter = Boolean(
    filter.module ||
      filter.operationType ||
      (filter.result && filter.result !== "all") ||
      filter.startTime ||
      filter.endTime,
  );

  return (
    <div className="oplog-filter">
      <div className="oplog-filter-field">
        <label>
          <Icon name="layers" size={13} />
          {t("operationLogUi.module")}
        </label>
        <Select<string>
          aria-label={t("operationLogUi.module")}
          className="inp"
          placeholder={t("operationLogUi.allModules")}
          items={[{ label: t("operationLogUi.allModules"), value: "" }, ...OPERATION_MODULES.map((item) => ({ label: t(operationLogOptionKeys[item]), value: item }))]}
          value={filter.module || ""}
          onValueChange={(value) => update({ module: value || "" })}
        />
      </div>

      <div className="oplog-filter-field">
        <label>
          <Icon name="filter" size={13} />
          {t("operationLogUi.type")}
        </label>
        <Select<string>
          aria-label={t("operationLogUi.type")}
          className="inp"
          placeholder={t("operationLogUi.allTypes")}
          items={[{ label: t("operationLogUi.allTypes"), value: "" }, ...OPERATION_TYPES.map((item) => ({ label: t(operationLogOptionKeys[item]), value: item }))]}
          value={filter.operationType || ""}
          onValueChange={(value) => update({ operationType: value || "" })}
        />
      </div>

      <div className="oplog-filter-field">
        <label>
          <Icon name="check" size={13} />
          {t("operationLogUi.operationResult")}
        </label>
        <Select<string>
          aria-label={t("operationLogUi.operationResult")}
          className="inp"
          placeholder={t("operationLogUi.all")}
          items={[{ label: t("operationLogUi.all"), value: "all" }, ...OPERATION_RESULTS.map((item) => ({ label: operationLogStatusLabel(t, item.value, item.name), value: item.value }))]}
          value={filter.result || "all"}
          onValueChange={(value) => update({ result: value || "all" })}
        />
      </div>

      <div className="oplog-filter-field">
        <label>
          <Icon name="clock" size={13} />
          {t("operationLogUi.start")}
        </label>
        <Input
          aria-label={t("operationLogUi.start")}
          className="inp"
          type="datetime-local"
          aria-invalid={invalid}
          aria-describedby={invalid ? problemId : undefined}
          value={toLocalInput(filter.startTime)}
          onChange={(event) =>
            update({ startTime: toDateTime(event.target.value, false) })
          }
        />
      </div>

      <div className="oplog-filter-field">
        <label>
          <Icon name="clock" size={13} />
          {t("operationLogUi.end")}
        </label>
        <Input
          aria-label={t("operationLogUi.end")}
          className="inp"
          type="datetime-local"
          aria-invalid={invalid}
          aria-describedby={invalid ? problemId : undefined}
          value={toLocalInput(filter.endTime)}
          onChange={(event) =>
            update({ endTime: toDateTime(event.target.value, true) })
          }
        />
      </div>

      {hasFilter ? (
        <Button
          className="btn oplog-filter-reset"
          variant="secondary"
          type="button"
          onClick={onReset}
        >
          <Icon name="refresh" size={14} />
          {t("operationLogUi.reset")}
        </Button>
      ) : null}
      {invalid && <p role="alert" id={problemId} className="admin-log-range-error">{t("operationLogUi.invalidRange")}</p>}
    </div>
  );
}
