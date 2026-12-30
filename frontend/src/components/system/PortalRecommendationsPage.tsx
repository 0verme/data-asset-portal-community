import { ArrowDown, ArrowUp, DotsSixVertical, Flask, MagnifyingGlass, Sparkle, SquaresFour } from "@phosphor-icons/react";
import { useTranslation } from "react-i18next";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import {
  createAdminPortalRecommendation,
  deleteAdminPortalRecommendation,
  getAdminPortalRecommendations,
  getAdminRecommendationGroups,
  saveAdminRecommendationGroups,
  restoreAdminPortalRecommendationDefaults,
  updateAdminPortalRecommendation,
  updateAdminPortalRecommendationStatus,
  type AdminPortalRecommendationItem,
} from "../../api/hotKeywords.ts";
import {
  defaultRecommendationGroups, HOT_SEARCH_CATEGORIES, RECOMMENDATION_TYPES,
  type RecommendationGroupSettings, type RecommendationType,
} from "../../config/portalSearch.ts";
import { nextTableSort, sortMarker, type TableSort } from "../../utils/tableSort.ts";
import { formatDateTime } from "../../utils/date.ts";
import { formFieldErrorEntries } from "../../utils/formFieldErrorMapping.ts";
import {
  BinaryStatusToggle,
  confirmAction,
  confirmDeleteAction,
  DangerZone,
  EmptyState,
  FormModal,
  FormSection,
  RowActions,
  StatusBadge,
  WideTableScroll,
} from "../common/index.ts";
import { Highlight, Icon } from "../ui.tsx";
import {
  Button,
  FormErrorSummary,
  FormField,
  focusFirstFormError,
  IconButton,
  Input,
  Select,
  Switch,
  TablePagination,
  Textarea,
} from "../../ui/index.ts";
import type { ApiHttpError } from "../../api/http.ts";

type RecommendationGroupFilter = "all" | RecommendationType;
type RecommendationSortKey = "sortOrder" | "itemType";

interface RecommendationFormState {
  itemType: RecommendationType;
  category: string;
  keyword: string;
  sortOrder: string;
  status: "enabled" | "disabled";
}

interface RecommendationFieldError {
  field: string;
  key: `required.${RecommendationType}` | "maxLength" | "sortError" | "duplicate" | "saveError" | "deleteError";
}

type RecommendationNotice =
  | { key: "updated" | "created" | "groupSaved" | "restored" }
  | { key: "enabledNotice" | "disabledNotice" | "deleted"; name: string };

const RECOMMENDATION_FORM_ID = "portal-recommendation-form";

export interface PortalRecommendationsPageProps {
  query?: string | undefined;
  canEdit: boolean;
}

export function PortalRecommendationsPage({
  query = "",
  canEdit,
}: PortalRecommendationsPageProps) {
  const { t } = useTranslation("common", { keyPrefix: "recommendations" });
  const categoryOptions = HOT_SEARCH_CATEGORIES.map(value => ({ value, label: t(`scopes.${value}`) }));
  const statusMeta = {
    enabled: { label: t("enabled"), className: "st-on" },
    disabled: { label: t("disabled"), className: "st-off" },
  };
  const fieldLabels: Record<string, string> = {
    itemType: t("type"), category: t("scope"), keyword: t("content"), sortOrder: t("sort"), status: t("status"),
  };
  const [items, setItems] = useState<AdminPortalRecommendationItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<"loadError" | "toggleError" | "restoreError" | null>(null);
  const [notice, setNotice] = useState<RecommendationNotice | null>(null);
  const [restoring, setRestoring] = useState(false);
  const [groupFilter, setGroupFilter] = useState<RecommendationGroupFilter>("all");
  const [page, setPage] = useState(1);
  const [tableSort, setTableSort] = useState<TableSort<RecommendationSortKey>>({ key: "", direction: "asc" });
  const [groupSettings, setGroupSettings] = useState<RecommendationGroupSettings[] | null>(null);
  const [groupLoading, setGroupLoading] = useState(true);
  const [groupAttempt, setGroupAttempt] = useState(0);
  const [groupSaving, setGroupSaving] = useState(false);
  const [groupError, setGroupError] = useState<"groupLoadError" | "groupSaveError" | "groupSaveUnconfirmed" | null>(null);
  const [draggedGroup, setDraggedGroup] = useState<RecommendationType | null>(null);
  const [pageSize, setPageSize] = useState(10);

  const [modal, setModal] = useState<{
    open: boolean;
    mode: "new" | "edit";
    initial: AdminPortalRecommendationItem | null;
    busy: boolean;
  }>({
    open: false,
    mode: "new",
    initial: null,
    busy: false,
  });

  const [form, setForm] = useState<RecommendationFormState>({
    itemType: "ai_example",
    category: "all",
    keyword: "",
    sortOrder: "10",
    status: "enabled",
  });
  const [formErrors, setFormErrors] = useState<RecommendationFieldError[]>([]);
  const [focusRevision, setFocusRevision] = useState(0);
  const fieldErrors = useMemo(
    () => formFieldErrorEntries(formErrors.map(({ field, key }) => ({ field, message: t(key) }))),
    [formErrors, t],
  );
  const formRef = useRef<HTMLDivElement>(null);
  const previousFocusRevision = useRef(focusRevision);

  useLayoutEffect(() => {
    if (previousFocusRevision.current === focusRevision) return;
    previousFocusRevision.current = focusRevision;
    focusFirstFormError(formRef.current, fieldErrors, "auto");
  }, [fieldErrors, focusRevision]);

  const loadItems = async () => {
    setLoading(true);
    setError(null);
    try {
      const loaded = await getAdminPortalRecommendations();
      setItems(loaded);
    } catch {
      setError("loadError");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadItems();
  }, []);

  useEffect(() => {
    let active = true;
    getAdminRecommendationGroups()
      .then((groups) => {
        if (!active) return;
        setGroupSettings(groups);
        setGroupError(null);
      })
      .catch(() => { if (active) setGroupError("groupLoadError"); })
      .finally(() => { if (active) setGroupLoading(false); });
    return () => { active = false; };
  }, [groupAttempt]);

  const normalizedQuery = query.trim().toLowerCase();
  const [lastQuery, setLastQuery] = useState(normalizedQuery);
  if (normalizedQuery !== lastQuery) {
    setLastQuery(normalizedQuery);
    setPage(1);
  }
  const groups = groupSettings ?? defaultRecommendationGroups();
  const rankByType = new Map(groups.map((group) => [group.itemType, group.sortOrder]));
  const filteredItems = items.filter(item => {
    if (groupFilter !== "all" && item.itemType !== groupFilter) return false;
    return !normalizedQuery || [item.keyword, item.category, t(item.itemType),
      categoryOptions.find(option => option.value === item.category)?.label,
    ].some(value => value?.toLowerCase().includes(normalizedQuery));
  }).sort((left, right) => {
    const groupOrder = (rankByType.get(left.itemType) ?? 0) - (rankByType.get(right.itemType) ?? 0);
    const itemOrder = left.sortOrder - right.sortOrder;
    const direction = tableSort.direction === "asc" ? 1 : -1;
    if (tableSort.key === "sortOrder") return direction * itemOrder || groupOrder || left.id - right.id;
    return (tableSort.key === "itemType" ? direction : 1) * groupOrder || itemOrder || left.id - right.id;
  });

  const visiblePage = Math.min(page, Math.max(1, Math.ceil(filteredItems.length / pageSize)));
  const start = (visiblePage - 1) * pageSize;
  const pagedItems = filteredItems.slice(start, start + pageSize);

  const clearFieldError = (field: string) => {
    setFormErrors((current) => current.filter((entry) => entry.field !== field));
  };

  const openNew = () => {
    const nextType = groupFilter === "all" ? "ai_example" : groupFilter;
    const matching = items.filter(item => item.itemType === nextType);
    const maxSort = matching.reduce((acc, item) => Math.max(acc, item.sortOrder), 0);
    setForm({
      itemType: nextType,
      category: "all",
      keyword: "",
      sortOrder: String(maxSort + 10),
      status: "enabled",
    });
    setFormErrors([]);
    setNotice(null);
    setModal({ open: true, mode: "new", initial: null, busy: false });
  };

  const openEdit = (item: AdminPortalRecommendationItem) => {
    setForm({
      itemType: item.itemType,
      category: item.itemType === "hot_keyword" ? item.category : "all",
      keyword: item.keyword,
      sortOrder: String(item.sortOrder),
      status: item.status,
    });
    setFormErrors([]);
    setNotice(null);
    setModal({ open: true, mode: "edit", initial: item, busy: false });
  };

  const handleSubmit = async () => {
    const nextErrors: RecommendationFieldError[] = [];
    const trimmedKeyword = form.keyword.trim();
    if (!trimmedKeyword) {
      nextErrors.push({
        field: "keyword",
        key: `required.${form.itemType}`,
      });
    } else if (trimmedKeyword.length > 255) {
      nextErrors.push({
        field: "keyword",
        key: "maxLength",
      });
    }

    const parsedSort = Number(form.sortOrder.trim());
    if (!form.sortOrder.trim() || !Number.isInteger(parsedSort) || parsedSort < -9999 || parsedSort > 99999) {
      nextErrors.push({
        field: "sortOrder",
        key: "sortError",
      });
    }

    const effectiveCategory = form.itemType === "hot_keyword" ? form.category : form.itemType;

    if (nextErrors.length > 0) {
      setFormErrors(nextErrors);
      setFocusRevision((rev) => rev + 1);
      return;
    }

    setModal((current) => ({ ...current, busy: true }));
    setFormErrors([]);
    try {
      if (modal.mode === "edit" && modal.initial) {
        await updateAdminPortalRecommendation(modal.initial.id, {
          keyword: trimmedKeyword,
          category: effectiveCategory,
          sortOrder: parsedSort,
          status: form.status,
        });
        setNotice({ key: "updated" });
      } else {
        await createAdminPortalRecommendation({
          keyword: trimmedKeyword,
          category: effectiveCategory,
          sortOrder: parsedSort,
          status: form.status,
        });
        setNotice({ key: "created" });
      }
      setModal({ open: false, mode: "new", initial: null, busy: false });
      await loadItems();
    } catch (error) {
      setModal((current) => ({ ...current, busy: false }));
      setFormErrors([
        {
          field: "keyword",
          key: (error as ApiHttpError)?.status === 409 ? "duplicate" : "saveError",
        },
      ]);
      setFocusRevision((rev) => rev + 1);
    }
  };

  const handleToggleStatus = async (
    item: AdminPortalRecommendationItem,
    nextStatus: "enabled" | "disabled",
  ) => {
    setError(null);
    setNotice(null);
    try {
      await updateAdminPortalRecommendationStatus(item.id, nextStatus);
      setNotice({ key: nextStatus === "enabled" ? "enabledNotice" : "disabledNotice", name: item.keyword });
      await loadItems();
    } catch {
      setError("toggleError");
    }
  };

  const handleDelete = async (item: AdminPortalRecommendationItem) => {
    setModal((current) => ({ ...current, busy: true }));
    setError(null);
    setNotice(null);
    try {
      await deleteAdminPortalRecommendation(item.id);
      setModal({ open: false, mode: "new", initial: null, busy: false });
      setNotice({ key: "deleted", name: item.keyword });
      await loadItems();
    } catch {
      setModal((current) => ({ ...current, busy: false }));
      setFormErrors([
        {
          field: "keyword",
          key: "deleteError",
        },
      ]);
      setFocusRevision((rev) => rev + 1);
    }
  };

  const unconfirmed = groupError === "groupSaveUnconfirmed" || groupError === "groupLoadError";
  const groupControlsDisabled = !canEdit || !groupSettings || groupSaving || restoring || unconfirmed;
  const saveGroups = async (next: RecommendationGroupSettings[]) => {
    if (groupControlsDisabled) return;
    setGroupSaving(true);
    setGroupError(null);
    setNotice(null);
    try {
      setGroupSettings(await saveAdminRecommendationGroups(next));
      setPage(1);
      setNotice({ key: "groupSaved" });
    } catch {
      // The response can be lost after commit. Refresh before showing the saved settings.
      const saved = await getAdminRecommendationGroups().catch(() => null);
      if (saved) setGroupSettings(saved);
      setGroupError(saved ? "groupSaveError" : "groupSaveUnconfirmed");
    } finally {
      setGroupSaving(false);
    }
  };

  const moveGroup = (type: RecommendationType, toIndex: number) => {
    const fromIndex = groups.findIndex((group) => group.itemType === type);
    const group = groups[fromIndex];
    if (!group || fromIndex === toIndex || toIndex < 0 || toIndex >= groups.length) return;
    const next = groups.filter((entry) => entry.itemType !== type);
    next.splice(toIndex, 0, group);
    void saveGroups(next.map((entry, index) => ({ ...entry, sortOrder: (index + 1) * 10 })));
  };

  const sortButton = (key: RecommendationSortKey, label: string) => (
    <Button type="button" variant="tertiary" size="sm" className="recommendation-sort-button"
      aria-label={tableSort.key === key
        ? label + " " + t(tableSort.direction === "asc" ? "ascending" : "descending")
        : label}
      onClick={() => { setTableSort((current) => nextTableSort(current, key)); setPage(1); }}>
      {label}<span aria-hidden="true">{sortMarker(tableSort, key) || " ↕"}</span>
    </Button>
  );
  const ariaSort = (key: RecommendationSortKey) => tableSort.key === key
    ? tableSort.direction === "asc" ? "ascending" : "descending"
    : undefined;

  const groupIcon = (type: RecommendationGroupFilter) => {
    const Symbol = { all: SquaresFour, hot_keyword: MagnifyingGlass, ai_example: Sparkle, indicator_development: Flask }[type];
    return <Symbol size={16} aria-hidden />;
  };

  const filterGroup = (type: RecommendationGroupFilter) => (
    <button type="button" aria-pressed={groupFilter === type}
      className={`system-category-item${groupFilter === type ? " active" : ""}`}
      onClick={() => { setGroupFilter(type); setPage(1); }}>
      <span>
        <span className="system-category-name">{groupIcon(type)}{t(type)}</span>
        <span className="system-category-code">{t(`description.${type}`)}</span>
      </span>
      <span className="system-category-count">{type === "all"
        ? items.length : items.filter((item) => item.itemType === type).length}</span>
    </button>
  );

  const handleRestoreDefaults = async () => {
    if (!await confirmAction({
      renderCopy: (t) => ({
        title: t("recommendations.restore"),
        content: t("recommendations.restoreConfirm", { group: t(`recommendations.${groupFilter}`) }),
        confirmText: t("recommendations.restore"),
      }),
    })) return;
    setRestoring(true);
    setGroupError(null);
    setError(null);
    setNotice(null);
    try {
      const updated = await restoreAdminPortalRecommendationDefaults(groupFilter);
      setItems(updated);
      setGroupSettings(defaultRecommendationGroups());
      setPage(1);
      setNotice({ key: "restored" });
    } catch {
      setError("restoreError");
    } finally {
      setRestoring(false);
    }
  };

  if (loading || groupLoading) {
    // Mount a fresh header after loading. WebKit can retain the spinner's
    // animation when React reuses its div for the page actions.
    return (
      <div key="recommendations-loading" className="state-card" role="status" aria-live="polite">
        <div className="state-spinner" aria-hidden="true"></div>
        <h4>{t("loading")}</h4>
        <p>{t("loadingHint")}</p>
      </div>
    );
  }

  if (error === "loadError") {
    return (
      <div className="state-card state-card-error" role="alert">
        <h4>{t("loadError")}</h4>
        <Button variant="secondary" type="button" onClick={() => void loadItems()}>
          <Icon name="refresh" size={15} />{t("retryList")}
        </Button>
      </div>
    );
  }

  return (
    <div className="system-page portal-recommendations-page">
      <div className="page-head">
        <div>
          <div className="page-title">
            <span className="pt-code">{t("pageCode")}</span>{t("title")}
          </div>
          <div className="page-sub">
            {t("summary", { count: filteredItems.length })} {query && t("matching", { query })}
          </div>
        </div>
        {canEdit ? (
          <div className="head-actions">
            <Button
              className="btn"
              variant="secondary"
              type="button"
              disabled={restoring || groupSaving}
              onClick={() => void handleRestoreDefaults()}
            >
              <Icon name="refresh" size={15} />{restoring ? t("restoring") : t("restore")}
            </Button>
            <Button
              className="btn primary"
              variant="primary"
              type="button"
              onClick={() => openNew()}
            >
              <Icon name="plus" size={15} />
              {t(`add.${groupFilter}`)}
            </Button>
          </div>
        ) : null}
      </div>

      {!canEdit ? (
        <div className="rag-config-message" role="status">
          {t("readonly")}
        </div>
      ) : null}
      {error ? (
        <div className="rag-config-error" role="alert">
          {t(error)}
        </div>
      ) : null}
      {groupError && (
        <div className="rag-config-error admin-retry-groups" role="alert">
          {t(groupError)}
          {unconfirmed && <Button type="button" variant="secondary" size="sm"
            onClick={() => { setGroupLoading(true); setGroupAttempt(value => value + 1); }}>
            <Icon name="refresh" size={14} />{t("retryGroups")}
          </Button>}
        </div>
      )}
      {notice ? (
        <div className="rag-config-message" role="status">
          {"name" in notice ? t(notice.key, { name: notice.name }) : t(notice.key)}
        </div>
      ) : null}

      <div className="system-split">
        <div className="system-panel system-panel-nav">
          <div className="system-panel-head">
            <h3>
              <Icon name="search" size={14} />
              {t("type")}
            </h3>
          </div>
          <div className="system-category-list">
            {filterGroup("all")}
            {groups.map((group, index) => (
              <div key={group.itemType} className="recommendation-group-setting" data-group={group.itemType} data-dragging={draggedGroup === group.itemType}
                onDragOver={(event) => {
                  if (!draggedGroup || groupControlsDisabled) return;
                  event.preventDefault();
                  event.dataTransfer.dropEffect = "move";
                }}
                onDrop={(event) => {
                  if (!draggedGroup || groupControlsDisabled) return;
                  event.preventDefault();
                  moveGroup(draggedGroup, index);
                  setDraggedGroup(null);
                }}>
                {filterGroup(group.itemType)}
                {groupSettings && <div className="recommendation-group-controls">
                  {canEdit && (
                    <>
                      <span className="recommendation-drag-handle" draggable={!groupControlsDisabled}
                        title={t("dragGroup", { group: t(group.itemType) })}
                        onDragStart={(event) => {
                          if (groupControlsDisabled) return;
                          event.dataTransfer.setData("text/plain", group.itemType);
                          event.dataTransfer.effectAllowed = "move";
                          setDraggedGroup(group.itemType);
                        }}
                        onDragEnd={() => setDraggedGroup(null)}>
                        <DotsSixVertical size={17} aria-hidden="true" />
                      </span>
                      <IconButton aria-label={t("moveUp", { group: t(group.itemType) })}
                        variant="tertiary" size="sm" disabled={groupControlsDisabled || index === 0}
                        onClick={() => moveGroup(group.itemType, index - 1)} icon={<ArrowUp size={15} />} />
                      <IconButton aria-label={t("moveDown", { group: t(group.itemType) })}
                        variant="tertiary" size="sm" disabled={groupControlsDisabled || index === groups.length - 1}
                        onClick={() => moveGroup(group.itemType, index + 1)} icon={<ArrowDown size={15} />} />
                    </>
                  )}
                  <span className="recommendation-group-visibility">
                    <span aria-hidden="true">{t("showOnHome")}</span>
                    <Switch checked={group.visible} disabled={groupControlsDisabled}
                      aria-label={t("groupVisibility", { group: t(group.itemType) })}
                      onCheckedChange={(visible) => void saveGroups(groups.map((entry) =>
                        entry.itemType === group.itemType ? { ...entry, visible } : entry))} />
                  </span>
                </div>}
              </div>
            ))}
          </div>
        </div>

        <div className="system-panel system-panel-main">
          {!filteredItems.length ? (
            <EmptyState
              title={t("empty")}
              desc={
                query
                  ? t("noMatch")
                  : t("emptyHint")
              }
              actionText={canEdit && !query ? t("new") : ""}
              onAction={canEdit && !query ? () => openNew() : undefined}
            />
          ) : (
            <div className="tbl-wrap">
              <div className="recommendation-mobile-sort" role="group" aria-label={t("sort")}>
                {sortButton("sortOrder", t("order"))}
                {sortButton("itemType", t("type"))}
              </div>
              <WideTableScroll ariaLabel={t("table")}>
                <table className="dt mobile-card-table">
                  <thead>
                    <tr>
                      <th style={{ width: 96 }} aria-sort={ariaSort("sortOrder")}>{sortButton("sortOrder", t("order"))}</th>
                      <th style={{ width: 152 }} aria-sort={ariaSort("itemType")}>{sortButton("itemType", t("type"))}</th>
                      <th>{t("content")}</th>
                      <th style={{ width: 120 }}>{t("range")}</th>
                      <th style={{ width: 96 }}>{t("status")}</th>
                      <th style={{ width: 164 }}>{t("time")}</th>
                      {canEdit && <th style={{ width: 180, textAlign: "right" }}>{t("actions")}</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {pagedItems.map((item) => {
                      return (
                        <tr key={item.id}>
                          <td data-label={t("order")} className="mono">
                            {item.sortOrder}
                          </td>
                          <td data-label={t("type")}>
                            <span className="admin-recommendation-kind" data-group={item.itemType}>
                              {groupIcon(item.itemType)}{t(item.itemType)}
                            </span>
                          </td>
                          <td data-label={t("content")}>
                            {canEdit ? (
                              <Button type="button" variant="tertiary" className="admin-recommendation-edit"
                                onClick={() => openEdit(item)}>
                                <Highlight text={item.keyword} q={query} />
                              </Button>
                            ) : <Highlight text={item.keyword} q={query} />}
                          </td>
                          <td data-label={t("range")}>
                            <span>{item.itemType === "hot_keyword" ? categoryOptions.find(option => option.value === item.category)?.label ?? item.category : "—"}</span>
                          </td>
                          <td data-label={t("status")}>
                            <StatusBadge status={item.status} metaMap={statusMeta} />
                          </td>
                          <td data-label={t("time")} className="mono">
                            {formatDateTime(item.updatedAt || item.createdAt)}
                          </td>
                          {canEdit && (
                            <td data-label="" className="mobile-card-actions" style={{ textAlign: "right" }}>
                              <RowActions
                                onEdit={() => openEdit(item)}
                                toggle={{
                                  enabled: item.status === "enabled",
                                  label: item.keyword,
                                  onToggle: () =>
                                    void handleToggleStatus(
                                      item,
                                      item.status === "enabled" ? "disabled" : "enabled",
                                    ),
                                }}
                              />
                            </td>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </WideTableScroll>
            </div>
          )}

          <TablePagination
            ariaLabel={t("pagination")}
            page={visiblePage}
            pageSize={pageSize}
            total={filteredItems.length}
            onPageChange={setPage}
            onPageSizeChange={(nextSize) => {
              setPage(1);
              setPageSize(nextSize);
            }}
          />
        </div>
      </div>

      <FormModal
        open={modal.open}
        title={modal.mode === "edit" ? t("edit") : t("create")}
        subtitle={
          modal.mode === "edit"
            ? t("editing", { name: modal.initial?.keyword })
            : t("createHint")
        }
        icon="search"
        onClose={() =>
          !modal.busy && setModal({ open: false, mode: "new", initial: null, busy: false })
        }
        onSubmit={() => void handleSubmit()}
        submitText={modal.mode === "edit" ? t("save") : t("submit")}
        busy={modal.busy}
      >
        <div id={RECOMMENDATION_FORM_ID} ref={formRef}>
          <FormErrorSummary
            formId={RECOMMENDATION_FORM_ID}
            errors={fieldErrors}
            getFieldLabel={(field) => fieldLabels[field] || t("form")}
          />
          <FormSection title={t("section")}>
            <div className="form-grid">
              <FormField
                className={form.itemType === "hot_keyword" ? "fl" : "fl full"}
                formId={RECOMMENDATION_FORM_ID}
                name="itemType"
                label={t("type")}
                error={fieldErrors["itemType"]}
              >
                <Select<RecommendationType>
                  aria-label={t("type")}
                  className="inp"
                  items={RECOMMENDATION_TYPES.map(value => ({ value, label: t(value) }))}
                  value={form.itemType}
                  onValueChange={(value) => {
                    if (!value) return;
                    clearFieldError("itemType");
                    setForm(prev => ({ ...prev, itemType: value }));
                  }}
                />
              </FormField>

              {form.itemType === "hot_keyword" ? (
                <FormField
                  className="fl"
                  formId={RECOMMENDATION_FORM_ID}
                  name="category"
                  label={t("range")}
                  error={fieldErrors["category"]}
                >
                  <Select<string>
                    aria-label={t("scope")}
                    className="inp"
                    items={categoryOptions}
                    value={form.category}
                    onValueChange={(value) => {
                      clearFieldError("category");
                      setForm((prev) => ({ ...prev, category: value || "all" }));
                    }}
                  />
                </FormField>
              ) : null}

              <FormField
                className="fl full"
                formId={RECOMMENDATION_FORM_ID}
                name="keyword"
                label={t(`field.${form.itemType}`)}
                error={fieldErrors["keyword"]}
              >
                {form.itemType !== "hot_keyword" ? (
                  <Textarea
                    aria-label={t("content")}
                    className={`ta${fieldErrors["keyword"] ? " invalid" : ""}`}
                    value={form.keyword}
                    onChange={(event) => {
                      clearFieldError("keyword");
                      setForm((prev) => ({ ...prev, keyword: event.target.value }));
                    }}
                    placeholder={t(`placeholder.${form.itemType}`)}
                  />
                ) : (
                  <Input
                    aria-label={t("content")}
                    className={`inp${fieldErrors["keyword"] ? " invalid" : ""}`}
                    value={form.keyword}
                    onChange={(event) => {
                      clearFieldError("keyword");
                      setForm((prev) => ({ ...prev, keyword: event.target.value }));
                    }}
                    placeholder={t("keywordHint")}
                  />
                )}
              </FormField>

              <FormField
                className="fl"
                formId={RECOMMENDATION_FORM_ID}
                name="sortOrder"
                label={t("sortLabel")}
                error={fieldErrors["sortOrder"]}
              >
                <Input
                  aria-label={t("sort")}
                  className={`inp mono${fieldErrors["sortOrder"] ? " invalid" : ""}`}
                  value={form.sortOrder}
                  onChange={(event) => {
                    clearFieldError("sortOrder");
                    setForm((prev) => ({ ...prev, sortOrder: event.target.value }));
                  }}
                  placeholder={t("sortHint")}
                />
              </FormField>

              <FormField
                className="fl"
                formId={RECOMMENDATION_FORM_ID}
                name="status"
                label={t("status")}
                error={fieldErrors["status"]}
              >
                <div role="group" aria-label={t("status")}>
                  <BinaryStatusToggle
                    mode="status"
                    value={form.status}
                    className="system-status-seg"
                    onChange={(value) => {
                      clearFieldError("status");
                      const normalized =
                        typeof value === "boolean"
                          ? value
                            ? "enabled"
                            : "disabled"
                          : value === "disabled"
                            ? "disabled"
                            : "enabled";
                      setForm((prev) => ({ ...prev, status: normalized }));
                    }}
                  />
                </div>
              </FormField>
            </div>
          </FormSection>

          {modal.mode === "edit" && modal.initial ? (
            <DangerZone
              description={t("danger")}
              actions={[
                {
                  key: "delete-recommendation",
                  label: t("delete"),
                  icon: "trash",
                  danger: true,
                  onClick: async () => {
                    if (
                      modal.initial &&
                      (await confirmDeleteAction({
                        renderCopy: (t) => ({ content: t("recommendations.impact") }),
                      }))
                    ) {
                      await handleDelete(modal.initial);
                    }
                  },
                },
              ]}
            />
          ) : null}
        </div>
      </FormModal>
    </div>
  );
}
