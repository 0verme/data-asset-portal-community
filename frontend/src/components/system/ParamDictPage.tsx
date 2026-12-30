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
import { AdminDirectoryFilter } from "./AdminDirectoryFilter.tsx";
import { Trans, useTranslation } from "react-i18next";
import type {
  ParamDictCategoryWithCount,
  ParamDictItemWithCategoryName,
} from "../../api/paramDicts.ts";
import { formatDateTime } from "../../utils/date.ts";
import { EmptyState, RowActions, StatusBadge, WideTableScroll } from "../common/index.ts";
import { Highlight, Icon } from "../ui.tsx";
import { Button, TablePagination } from "../../ui/index.ts";

export interface ParamDictPageProps {
  categories: readonly ParamDictCategoryWithCount[];
  items: readonly ParamDictItemWithCategoryName[];
  total: number;
  page: number;
  pageSize: number;
  onPageChange: (page: number) => void;
  onPageSizeChange: (pageSize: number) => void;
  selectedCategoryCode: string;
  query: string;
  canEdit: boolean;
  onPickCategory: (categoryCode: string) => void;
  onNew: () => void;
  onEdit: (item: ParamDictItemWithCategoryName) => void;
  onChangeStatus: (item: ParamDictItemWithCategoryName, status: string) => void;
}

export function ParamDictPage({
  categories,
  items,
  total,
  page,
  pageSize,
  onPageChange,
  onPageSizeChange,
  selectedCategoryCode,
  query,
  canEdit,
  onPickCategory,
  onNew,
  onEdit,
  onChangeStatus,
}: ParamDictPageProps) {
  const { t } = useTranslation("common", { keyPrefix: "systemParameters" });
  const [categoryQuery, setCategoryQuery] = useState("");
  const categoryNeedle = categoryQuery.trim().toLowerCase();
  const visibleCategories = categories.filter(({ code, name }) =>
    !categoryNeedle || [code, name].some(value => value.toLowerCase().includes(categoryNeedle)));
  const selectedCategory =
    categories.find((item) => item.code === selectedCategoryCode) || null;
  const canEditCategory = Boolean(canEdit && selectedCategory && !selectedCategory.readOnlyReason);
  const normalizedQuery = query.trim().toLowerCase();
  const filteredItems = items.filter((item) => {
    if (selectedCategoryCode && item.categoryCode !== selectedCategoryCode)
      return false;
    if (!normalizedQuery) return true;
    return [
      item.categoryCode,
      item.categoryName,
      item.code,
      item.name,
      item.value,
      item.desc,
    ].some((value) =>
      String(value || "")
        .toLowerCase()
        .includes(normalizedQuery),
    );
  });

  return (
    <div className="system-page admin-directory-page param-directory-page">
      <div className="page-head">
        <div>
          <div className="page-title">
            <span className="pt-code">{t("pageCode")}</span>{t("title")}
          </div>
          <div className="page-sub">
            {t("currentCategory")}<b>{selectedCategory?.name || t("noneSelected")}</b>
            {selectedCategory ? (
              <Trans t={t} i18nKey="entryCount" count={total} components={{ strong: <b /> }} />
            ) : null}
            {query ? t("match", { query }) : null}
          </div>
        </div>
        <div className="head-actions">
          <Button className="btn primary" variant="primary" type="button" onClick={onNew} disabled={!canEditCategory}>
            <Icon name="plus" size={15} />
            {t("add")}
          </Button>
        </div>
      </div>

      <div className="system-split">
        <div className="system-panel system-panel-nav">
          <div className="system-panel-head">
            <h3>
              <Icon name="book" size={14} />
              {t("fields.categoryCode")}
            </h3>
          </div>
          <AdminDirectoryFilter label={t("categorySearch")} value={categoryQuery} onChange={setCategoryQuery} />
          <div className="system-category-list">
            {!visibleCategories.length && <span role="status" className="admin-filter-empty">{t("noCategories")}</span>}
            {visibleCategories.map((category) => (
              <button
                key={category.code}
                type="button"
                className={`system-category-item${selectedCategoryCode === category.code ? " active" : ""}`}
                aria-pressed={selectedCategoryCode === category.code}
                onClick={() => onPickCategory(category.code)}
              >
                <div>
                  <div className="system-category-name"><Highlight text={category.name} q={categoryQuery} /></div>
                  <div className="system-category-code mono">
                    <Highlight text={category.code} q={categoryQuery} />
                  </div>
                </div>
                <span className="system-category-count">
                  {category.count || 0}
                </span>
              </button>
            ))}
          </div>
        </div>

        <div className="system-panel system-panel-main">
          <div className="system-panel-head">
            <div>
              <h3>{selectedCategory?.name || t("title")}</h3>
              <div className="system-panel-sub">
                {selectedCategory?.usage || selectedCategory?.desc || t("chooseToView")}
              </div>
              {selectedCategory?.readOnlyReason && (
                <div className="system-panel-sub admin-read-only"><Icon name="shield" size={14} />{selectedCategory.readOnlyReason}</div>
              )}
            </div>
          </div>

          {!selectedCategory ? (
            <EmptyState title={t("noCategories")} desc={t("noCategoriesHint")} />
          ) : !filteredItems.length ? (
            <EmptyState
              title={t("noEntries")}
              desc={canEditCategory ? t("noEntriesEditable") : t("noEntriesReadOnly")}
              actionText={canEditCategory ? t("add") : ""}
              onAction={canEditCategory ? onNew : undefined}
            />
          ) : (
            <div className="tbl-wrap system-inner-table param-dict-table-wrap">
              <WideTableScroll ariaLabel={t("table")} className="param-dict-wide-scroll">
                <table className="dt param-dict-table mobile-card-table">
                <thead>
                  <tr>
                    <th className="param-col-category">{t("fields.categoryCode")}</th>
                    <th className="param-col-code">{t("fields.code")}</th>
                    <th className="param-col-name">{t("fields.name")}</th>
                    <th className="param-col-value">{t("fields.value")}</th>
                    <th className="param-col-status">{t("fields.status")}</th>
                    <th className="param-col-updated">{t("updatedAt")}</th>
                    <th className="param-col-desc">{t("fields.desc")}</th>
                    <th className="param-col-actions">{t("actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredItems.map((item) => (
                    <tr key={`${item.categoryCode}-${item.id}-${item.code}`}>
                      <td data-label="">
                        <span className="system-line-clamp">
                          <Highlight
                            text={item.categoryName || item.categoryCode}
                            q={query}
                          />
                        </span>
                      </td>
                      <td data-label={t("fields.code")} className="mono">
                        <span className="system-line-clamp">
                          <Highlight text={item.code} q={query} />
                        </span>
                      </td>
                      <td data-label={t("fields.name")}>
                        <span className="system-line-clamp">
                          <Highlight text={item.name} q={query} />
                        </span>
                      </td>
                      <td data-label={t("fields.value")} className="mono">
                        <span className="system-line-clamp">
                          <Highlight text={item.value} q={query} />
                        </span>
                      </td>
                      <td data-label={t("fields.status")}>
                        <StatusBadge status={item.status} />
                      </td>
                      <td
                        data-label={t("updatedAt")}
                        className="mono param-updated-cell"
                      >
                        {formatDateTime(item.updatedAt)}
                      </td>
                      <td data-label={t("fields.desc")}>
                        <span className="system-line-clamp">
                          <Highlight text={item.desc || "-"} q={query} />
                        </span>
                      </td>
                      <td
                        data-label=""
                        className="param-col-actions mobile-card-actions"
                      >
                        {canEditCategory && <RowActions
                          onEdit={() => onEdit(item)}
                          toggle={{
                            enabled: item.status === "enabled",
                            label: item.name,
                            onToggle: () =>
                              onChangeStatus(
                                item,
                                item.status === "enabled"
                                  ? "disabled"
                                  : "enabled",
                              ),
                          }}
                        />}
                      </td>
                    </tr>
                  ))}
                </tbody>
                </table>
              </WideTableScroll>
            </div>
          )}
        </div>
      </div>
      <TablePagination
        ariaLabel={t("pagination")}
        page={page}
        pageSize={pageSize}
        total={total}
        onPageChange={onPageChange}
        onPageSizeChange={onPageSizeChange}
      />
    </div>
  );
}
