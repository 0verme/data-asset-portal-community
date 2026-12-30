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
import type { MenuItem } from "../../data/menus.ts";
import { EmptyState, RowActions, StatusBadge, WideTableScroll } from "../common/index.ts";
import { Highlight, Icon } from "../ui.tsx";
import { Button, IconButton, TablePagination } from "../../ui/index.ts";

export interface MenuManagementPageProps {
  menus: readonly MenuItem[];
  total: number;
  page: number;
  pageSize: number;
  onPageChange: (page: number) => void;
  onPageSizeChange: (pageSize: number) => void;
  query: string;
  canEdit: boolean;
  onNew: () => void;
  onEdit: (menu: MenuItem) => void;
  onChangeStatus: (menu: MenuItem, status: string) => void;
  onMove: (menu: MenuItem, direction: "up" | "down") => void;
}

export function MenuManagementPage({
  menus,
  total,
  page,
  pageSize,
  onPageChange,
  onPageSizeChange,
  query,
  canEdit,
  onNew,
  onEdit,
  onChangeStatus,
  onMove,
}: MenuManagementPageProps) {
  const { t } = useTranslation("common");
  const normalizedQuery = query.trim().toLowerCase();
  const filteredMenus = menus.filter((item) => {
    if (!normalizedQuery) return true;
    return [item.code, item.name, item.path, item.desc]
      .some((value) => String(value || "").toLowerCase().includes(normalizedQuery));
  });

  return (
    <div className="system-page admin-directory-page">
      <div className="page-head">
        <div>
          <div className="page-title"><span className="pt-code">{t("adminDirectory.menu.pageCode")}</span>{t("adminDirectory.menu.title")}</div>
          <div className="page-sub">
            <Trans t={t} i18nKey="adminDirectory.menu.total" count={total} components={{ b: <b /> }} />
            {query ? t("adminDirectory.matching", { query }) : null}
            {canEdit ? t("adminDirectory.menu.summaryHint") : null}
          </div>
        </div>
        {canEdit ? (
          <div className="head-actions">
            <Button className="btn primary" variant="primary" type="button" onClick={onNew}>
              <Icon name="plus" size={15} />{t("adminDirectory.menu.new")}
            </Button>
          </div>
        ) : null}
      </div>

      {!filteredMenus.length ? (
        <EmptyState
          title={t("adminDirectory.menu.empty")}
          desc={query ? t("adminDirectory.menu.emptySearch") : canEdit ? t("adminDirectory.menu.emptyHint") : null}
          actionText={canEdit && !query ? t("adminDirectory.menu.new") : ""}
          onAction={canEdit && !query ? onNew : undefined}
        />
      ) : (
        <div className="tbl-wrap">
          <WideTableScroll ariaLabel={t("adminDirectory.menu.table")}>
            <table className="dt mobile-card-table menu-mobile-table menu-management-table">
              <thead>
                <tr>
                  <th style={{ width: 110 }}>{t("adminDirectory.menu.order")}</th>
                  <th style={{ width: 200 }}>{t("adminDirectory.menu.name")}</th>
                  <th style={{ width: 130 }}>{t("adminDirectory.menu.shortCode")}</th>
                  <th style={{ width: 200 }}>{t("adminDirectory.menu.path")}</th>
                  <th style={{ width: 100 }}>{t("adminDirectory.menu.visibility")}</th>
                  <th style={{ width: 96 }}>{t("adminDirectory.status")}</th>
                  <th>{t("adminDirectory.description")}</th>
                  {canEdit ? (
                    <th className="menu-actions-head" style={{ width: 240, textAlign: "right" }}>{t("adminDirectory.actions")}</th>
                  ) : null}
                </tr>
              </thead>
              <tbody>
                {filteredMenus.map((item, index) => (
                  <tr key={item.id}>
                    <td data-label={t("adminDirectory.menu.order")}>
                      <div className="system-cell-inline">
                        <span className="mono">{item.order}</span>
                        {canEdit ? (
                          <>
                            <IconButton
                              aria-label={t("adminDirectory.menu.up")}
                              disabled={!!query || (page === 1 && index === 0)}
                              icon={<Icon name="up" size={14} />}
                              onClick={() => onMove(item, "up")}
                              size="sm"
                              type="button"
                              variant="secondary"
                            />
                            <IconButton
                              aria-label={t("adminDirectory.menu.down")}
                              disabled={!!query || (page === Math.max(1, Math.ceil(total / pageSize)) && index === filteredMenus.length - 1)}
                              icon={<Icon name="down" size={14} />}
                              onClick={() => onMove(item, "down")}
                              size="sm"
                              type="button"
                              variant="secondary"
                            />
                          </>
                        ) : null}
                      </div>
                    </td>
                    <td data-label="" className="menu-name-cell">
                      <span className="system-cell-inline">
                        <Icon name={item.icon || "grid"} size={15} />
                        <Highlight text={item.name} q={query} />
                      </span>
                    </td>
                    <td data-label={t("adminDirectory.menu.shortCode")} className="mono"><Highlight text={item.code} q={query} /></td>
                    <td data-label={t("adminDirectory.menu.path")} className="mono menu-path-cell"><Highlight text={item.path || "-"} q={query} /></td>
                    <td data-label={t("adminDirectory.menu.visibility")}>
                      <span className="admin-visibility"><Icon name={item.adminOnly ? "shield" : "user"} size={14} />
                        {item.adminOnly ? t("adminDirectory.menu.adminOnly") : t("adminDirectory.menu.allUsers")}</span>
                    </td>
                    <td data-label={t("adminDirectory.status")}><StatusBadge status={item.status} /></td>
                    <td data-label={t("adminDirectory.description")}><span className="system-line-clamp"><Highlight text={item.desc || "-"} q={query} /></span></td>
                    {canEdit ? (
                      <td data-label="" className="mobile-card-actions menu-actions-cell" style={{ textAlign: "right" }}>
                        <RowActions
                          onEdit={() => onEdit(item)}
                          toggle={{
                            enabled: item.status === "enabled",
                            label: item.name,
                            onToggle: () => onChangeStatus(item, item.status === "enabled" ? "disabled" : "enabled"),
                          }}
                        />
                      </td>
                    ) : null}
                  </tr>
                ))}
              </tbody>
            </table>
            </WideTableScroll>
        </div>
      )}
      <TablePagination
        ariaLabel={t("adminDirectory.menu.pagination")}
        page={page}
        pageSize={pageSize}
        total={total}
        onPageChange={onPageChange}
        onPageSizeChange={onPageSizeChange}
      />
    </div>
  );
}
