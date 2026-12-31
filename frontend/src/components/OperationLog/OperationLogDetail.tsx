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

import { operationLogStatusLabel } from "./operationLogUiLabels.ts";
import type { OperationLogItem } from "../../data/operationLogs.ts";
import { formatDateTime } from "../../utils/date.ts";
import { ActionErrorBanner, StatusBadge } from "../common/index.ts";
import { Icon } from "../ui.tsx";
import { Button, Dialog } from "../../ui/index.ts";
import { formatCost } from "./OperationLogTable.tsx";

interface RowProps {
  label: string;
  children?: ReactNode;
  mono?: boolean | undefined;
  full?: boolean | undefined;
}

function Row({ label, children, mono = false, full = false }: RowProps) {
  return (
    <div className={`oplog-detail-row${full ? " full" : ""}`}>
      <div className="oplog-detail-label">{label}</div>
      <div className={`oplog-detail-value${mono ? " mono" : ""}`}>
        {children ?? "-"}
      </div>
    </div>
  );
}

export interface OperationLogDetailProps {
  recordId: OperationLogItem["id"] | null;
  log: OperationLogItem | null;
  loading: boolean;
  error: string;
  onClose: () => void;
  onRetry: () => void;
}

/**
 * 操作日志详情弹窗。复用系统管理模块的 modal 样式。
 */
export function OperationLogDetail({
  recordId,
  log,
  loading,
  error,
  onClose,
  onRetry,
}: OperationLogDetailProps) {
  const { t } = useTranslation("common");
  if (recordId === null) return null;

  return (
    <Dialog open title={t("operationLogUi.detailTitle")} size="lg" className="system-modal-card admin-log-detail"
      description={t("operationLogUi.recordId", { id: recordId })}
      titleAdornment={<Icon name="eye" size={17} />}
      onOpenChange={nextOpen => { if (!nextOpen) onClose(); }}
      titleAction={(
        <Button className="btn" variant="secondary" type="button" onClick={onClose}>
          <Icon name="close" size={14} />{t("operationLogUi.close")}
        </Button>
      )}>
        <div className="system-modal-body">
          {loading ? (
            <div className="state-card" role="status" aria-live="polite">
              <div className="state-spinner" aria-hidden="true"></div>
              <h4>{t("operationLogUi.loadingDetail")}</h4>
            </div>
          ) : error ? (
            <div>
              <ActionErrorBanner title={t("operationLogUi.detailError")} message={error} />
              <Button type="button" variant="secondary" onClick={onRetry}>
                <Icon name="refresh" size={14} />{t("operationLogUi.retry")}
              </Button>
            </div>
          ) : log ? (
            <div className="oplog-detail-grid">
              <Row label={t("operationLogUi.time")} mono>
                {formatDateTime(log.createdAt)}
              </Row>
              <Row label={t("operationLogUi.user")}>{log.userName}</Row>
              <Row label={t("operationLogUi.userId")} mono>
                {log.userId}
              </Row>
              <Row label={t("operationLogUi.department")}>{log.deptName}</Row>
              <Row label={t("operationLogUi.moduleName")}>{log.moduleName}</Row>
              <Row label={t("operationLogUi.type")}>{log.operationType}</Row>
              <Row label={t("operationLogUi.object")} mono full>
                {log.operationObject}
              </Row>
              <Row label={t("operationLogUi.description")} full>{log.operationDesc || "-"}</Row>
              <Row label={t("operationLogUi.operationResult")}>
                <StatusBadge
                  on={log.resultStatus === "success"}
                  label={operationLogStatusLabel(t, log.resultStatus)}
                />
              </Row>
              <Row label={t("operationLogUi.duration")} mono>
                {formatCost(log.costTimeMs)}
              </Row>
              <Row label={t("operationLogUi.errorMessage")} full>
                {log.errorMessage ? (
                  <span className="oplog-detail-error">{log.errorMessage}</span>
                ) : (
                  "-"
                )}
              </Row>
              <h3 className="admin-log-heading"><Icon name="server" size={15} />{t("operationLogUi.request")}</h3>
              <Row label={t("operationLogUi.method")} mono>
                <span className="admin-method">{log.requestMethod}</span>
              </Row>
              <Row label={t("operationLogUi.ip")} mono>{log.ipAddress}</Row>
              <Row label={t("operationLogUi.url")} mono full>
                {log.requestUrl}
              </Row>
              <Row label={t("operationLogUi.params")} mono full>
                <pre className="oplog-detail-pre">
                  {log.requestParams || "-"}
                </pre>
              </Row>
              <Row label={t("operationLogUi.agent")} mono full>
                <pre className="oplog-detail-pre">{log.userAgent || "-"}</pre>
              </Row>
              <Row label={t("operationLogUi.remark")} full>
                {log.remark || "-"}
              </Row>
            </div>
          ) : null}
        </div>
    </Dialog>
  );
}
