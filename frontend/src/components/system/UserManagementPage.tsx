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

import { useState } from "react";
import { Trans, useTranslation } from "react-i18next";
import type { TFunction } from "i18next";
import { i18n } from "../../i18n/index.ts";
import type { RowAction } from "../common/RowActions.tsx";
import type { MockSystemUser } from "../../data/systemUsers.ts";
import { formatDateTime } from "../../utils/date.ts";
import { EmptyState, RowActions, StatusBadge, WideTableScroll } from "../common/index.ts";
import { Highlight, Icon, initial } from "../ui.tsx";
import { Button, Dialog, TablePagination } from "../../ui/index.ts";

// 用户账号状态统一为启用/禁用，重置密码和状态切换作为业务动作展示。
export function buildUserStatusActions(
  user: MockSystemUser,
  onResetPassword: (user: MockSystemUser) => void,
  onChangeStatus: (user: MockSystemUser, status: string) => void,
  t: TFunction<"common"> = i18n.getFixedT(null, "common"),
): RowAction[] {
  const label = user.displayName || user.username;
  return [
    {
      key: "reset",
      label: t("adminDirectory.user.reset"),
      icon: "key",
      onClick: () => onResetPassword(user),
      confirm: {
        renderCopy: (t) => ({
          title: t("adminDirectory.user.resetTitle"),
          content: t("adminDirectory.user.resetHint"),
          details: [t("adminDirectory.user.usernameDetail", { name: user.username }), t("adminDirectory.user.displayNameDetail", { name: user.displayName || "-" })],
          confirmText: t("adminDirectory.user.confirmReset"),
          cancelText: t("adminDirectory.cancel"),
        }),
      },
    },
    user.status === "enabled"
      ? {
          key: "disable",
          label: t("adminDirectory.disable"),
          icon: "close",
          onClick: () => onChangeStatus(user, "disabled"),
          confirm: {
            renderCopy: (t) => ({
              title: t("adminDirectory.disable"),
              content: t("adminDirectory.user.disableConfirm", { name: label }),
              confirmText: t("adminDirectory.disable"),
            }),
          },
        }
      : { key: "enable", label: t("adminDirectory.enable"), icon: "check", onClick: () => onChangeStatus(user, "enabled") },
  ];
}

export interface UserManagementPageProps {
  users: readonly MockSystemUser[];
  total: number;
  page: number;
  pageSize: number;
  onPageChange: (page: number) => void;
  onPageSizeChange: (pageSize: number) => void;
  query: string;
  canEdit: boolean;
  onNew: () => void;
  onEdit: (user: MockSystemUser) => void;
  onResetPassword: (user: MockSystemUser) => void;
  onChangeStatus: (user: MockSystemUser, status: string) => void;
}

export function UserManagementPage({
  users,
  total,
  page,
  pageSize,
  onPageChange,
  onPageSizeChange,
  query,
  canEdit,
  onNew,
  onEdit,
  onResetPassword,
  onChangeStatus,
}: UserManagementPageProps) {
  const { t } = useTranslation("common");
  const [selected, setSelected] = useState<string | null>(null);
  // Details are limited to the visible, authorized page. Do not fetch edit data.
  const detail = users.find(user => user.username === selected);
  const roleName = (role: string) => role === "admin" ? t("adminDirectory.user.admin")
    : role === "maintainer" ? t("adminDirectory.user.maintainer") : role;
  const filteredUsers = users;

  return (
    <div className="system-page admin-directory-page">
      <div className="page-head">
        <div>
          <div className="page-title"><span className="pt-code">{t("adminDirectory.user.pageCode")}</span>{t("adminDirectory.user.title")}</div>
          <div className="page-sub">
            <Trans t={t} i18nKey="adminDirectory.user.total" count={total} components={{ b: <b /> }} />
            {query ? t("adminDirectory.matching", { query }) : null}
          </div>
        </div>
        {canEdit && <div className="head-actions">
          <Button className="btn primary" variant="primary" type="button" onClick={onNew}>
            <Icon name="plus" size={15} />{t("adminDirectory.user.new")}
          </Button>
        </div>}
      </div>

      {!filteredUsers.length ? (
        <EmptyState
          title={t("adminDirectory.user.empty")}
          desc={canEdit ? t("adminDirectory.user.emptyHint") : null}
          actionText={canEdit ? t("adminDirectory.user.new") : ""}
          onAction={canEdit ? onNew : undefined}
        />
      ) : (
        <div className="tbl-wrap">
          <WideTableScroll ariaLabel={t("adminDirectory.user.table")} className="system-users-wide-scroll">
            <table className="dt mobile-card-table system-users-table">
            <thead>
              <tr>
                <th style={{ width: 180 }}>{t("adminDirectory.username")}</th>
                <th style={{ width: 160 }}>{t("adminDirectory.displayName")}</th>
                <th style={{ width: 96 }}>{t("adminDirectory.status")}</th>
                <th style={{ width: 176 }}>{t("adminDirectory.user.lastLoginTime")}</th>
                <th style={{ width: 176 }}>{t("adminDirectory.createdAt")}</th>
                <th>{t("adminDirectory.remark")}</th>
                {canEdit && <th style={{ width: 280, textAlign: "right" }}>{t("adminDirectory.actions")}</th>}
              </tr>
            </thead>
            <tbody>
              {filteredUsers.map((user) => (
                <tr key={user.username}>
                  <td data-label="">
                    <div className="system-user-cell">
                      <span className="system-avatar" aria-hidden="true">{initial(user.displayName || user.username)}</span>
                      <div>
                        <Button type="button" variant="tertiary" className="system-user-name mono admin-user-open"
                          aria-label={t("adminDirectory.user.viewDetails", { name: user.username })}
                          onClick={() => setSelected(user.username)}>
                          <Highlight text={user.username} q={query} />
                        </Button>
                        {user.email.trim() ? (
                          <div className="system-user-sub"><Highlight text={user.email} q={query} /></div>
                        ) : null}
                        <div className="system-user-sub admin-user-role">{roleName(user.role)}</div>
                      </div>
                    </div>
                  </td>
                  <td data-label={t("adminDirectory.displayName")}><Highlight text={user.displayName || "-"} q={query} /></td>
                  <td data-label={t("adminDirectory.status")}><StatusBadge status={user.status} /></td>
                  <td data-label={t("adminDirectory.user.lastLogin")} className="mono">{formatDateTime(user.lastLoginAt)}</td>
                  <td data-label={t("adminDirectory.createdAt")} className="mono">{formatDateTime(user.createdAt)}</td>
                  <td data-label={t("adminDirectory.remark")}><span className="system-line-clamp"><Highlight text={user.remark || "-"} q={query} /></span></td>
                  {canEdit && <td data-label="" className="mobile-card-actions" style={{ textAlign: "right" }}>
                    <RowActions
                      onEdit={() => onEdit(user)}
                      extraActions={buildUserStatusActions(user, onResetPassword, onChangeStatus, t)}
                    />
                  </td>}
                </tr>
              ))}
            </tbody>
            </table>
          </WideTableScroll>
        </div>
      )}
      {detail && (
        <Dialog open title={t("adminDirectory.user.detailTitle")} size="md" className="admin-user-detail"
          onOpenChange={open => { if (!open) setSelected(null); }}
          titleAction={<Button type="button" variant="tertiary" size="sm" onClick={() => setSelected(null)}>
            <Icon name="close" size={15} />{t("action.close")}
          </Button>}>
          <dl>
            <div><dt>{t("adminDirectory.username")}</dt><dd translate="no">{detail.username}</dd></div>
            <div><dt>{t("adminDirectory.displayName")}</dt><dd translate="no">{detail.displayName || "—"}</dd></div>
            <div><dt>{t("adminDirectory.accountRole")}</dt><dd>{roleName(detail.role)}</dd></div>
            <div><dt>{t("adminDirectory.accountStatus")}</dt><dd><StatusBadge status={detail.status} /></dd></div>
            <div><dt>{t("adminDirectory.user.lastLogin")}</dt><dd>{formatDateTime(detail.lastLoginAt)}</dd></div>
            <div><dt>{t("adminDirectory.createdAt")}</dt><dd>{formatDateTime(detail.createdAt)}</dd></div>
            <div><dt>{t("adminDirectory.email")}</dt><dd translate="no">{detail.email || "—"}</dd></div>
            <div><dt>{t("adminDirectory.remark")}</dt><dd translate="no">{detail.remark || "—"}</dd></div>
          </dl>
        </Dialog>
      )}
      <TablePagination
        ariaLabel={t("adminDirectory.user.pagination")}
        page={page}
        pageSize={pageSize}
        total={total}
        onPageChange={onPageChange}
        onPageSizeChange={onPageSizeChange}
      />
    </div>
  );
}
