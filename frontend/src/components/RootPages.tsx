import "./standardsWorkspace.css";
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

import React from "react";
import { useTranslation } from "react-i18next";

import { lookupRoots, type RootCategoryItem, type SanitizedWordRoot } from "../api/root.ts";
import { downloadCsvRows } from "../utils/csv.ts";
import { useRootImportLookup } from "../hooks/useRootImportLookup.ts";
import { rootErrorMessage } from "../utils/rootErrors.ts";
import { isValidRootAbbr } from "../utils/rootValidation.ts";
import { ActionErrorBanner, ConfirmDialog, DangerZone, EmptyState, FormActionBar, PageHeader, RowActions, WideTableScroll } from "./common/index.ts";
import { Highlight, Icon } from "./ui.tsx";
import {
  Button,
  FormErrorSummary,
  FormField,
  focusFirstFormError,
  Input,
  Select,
  TablePagination,
  Textarea,
  type FormFieldErrors,
} from "../ui/index.ts";
import { validateRootForm } from "./rootFormErrors.ts";
import {
  parseRootImport,
  preserveOmittedRootImportFields,
  type ParsedRoot,
} from "./rootImportParser.ts";

function buildRootBreadcrumbs(moduleName: string, page: string, onBack: () => void) {
  return [{ label: moduleName, onClick: onBack }, { label: page }];
}

interface CatBadgeProps {
  cat: string;
}

function CatBadge({ cat }: CatBadgeProps) {
  return <span className="tag tag-neutral">{cat}</span>;
}

export interface RootLibraryProps {
  roots: readonly SanitizedWordRoot[];
  total: number;
  globalTotal: number;
  page: number;
  pageSize: number;
  onPageChange: (page: number) => void;
  onPageSizeChange: (pageSize: number) => void;
  query: string;
  activeCategory: string | null;
  countsOpen: boolean;
  onCountsOpenChange: (open: boolean) => void;
  categories: readonly RootCategoryItem[];
  onSetCategory: (category: string | null) => void;
  onView: (abbr: string) => void;
  onEdit: (abbr: string) => void;
  onNew: () => void;
  onImport: () => void;
  onClearQuery: () => void;
  canEdit?: boolean | undefined;
}

export function RootLibrary({
  roots,
  total,
  globalTotal,
  page,
  pageSize,
  onPageChange,
  onPageSizeChange,
  query,
  activeCategory,
  countsOpen,
  onCountsOpenChange,
  categories,
  onSetCategory,
  onView,
  onEdit,
  onNew,
  onImport,
  onClearQuery,
  canEdit = false,
}: RootLibraryProps) {
  const { t } = useTranslation("dictionary");
  return (
    <div className="root-page">
      <div className="page-head">
        <div>
          <div className="page-title"><Icon name="book" size={21} color="var(--ink-2)" />{t("library.title")}</div>
          <div className="page-sub">
            {t("library.summary", { count: total })}
            {query ? t("library.query", { query }) : null}
          </div>
        </div>
        <div className="head-actions">
          {canEdit ? <Button className="btn" variant="secondary" type="button" onClick={onImport}><Icon name="upload" size={15} />{t("library.bulkImport")}</Button> : null}
          {canEdit ? <Button className="btn primary" variant="primary" type="button" onClick={onNew}><Icon name="plus" size={15} />{t("library.add")}</Button> : null}
        </div>
      </div>

      <div className="stats-disclosure root-counts">
        <Button
          type="button"
          variant="secondary"
          className="stats-toggle"
          aria-expanded={countsOpen}
          aria-controls="root-category-counts"
          onClick={() => onCountsOpenChange(!countsOpen)}
        >
          {t("library.categoryCounts", { count: categories.length })}
          <Icon name="chevron" size={14} />
        </Button>
        {countsOpen && <span className="std-root-hint">{t("workspace.categoryHint")}</span>}
        <div id="root-category-counts" className="stat-row" hidden={!countsOpen}>
          <div className="stat-card">
            <div className="sv">{globalTotal}</div>
            <div className="sl">{t("library.total")}</div>
          </div>
          {categories.map((item) => (
            <Button
              variant="tertiary"
              key={item.name}
              type="button"
              className={`stat-card${activeCategory === item.name ? " active" : ""}`}
              aria-pressed={activeCategory === item.name}
              onClick={() => onSetCategory(activeCategory === item.name ? null : item.name)}
            >
              <span className="sv">{item.count}</span>
              <span className="sl">{item.name}</span>
            </Button>
          ))}
        </div>
      </div>

      {(activeCategory || query) ? (
        <div className="filter-bar">
          <span className="fb-label">{t("library.filters")}</span>
          {activeCategory ? (
            <span className="chip-active">
              {activeCategory}
              <button type="button" aria-label={t("library.clearCategory", { category: activeCategory })} onClick={() => onSetCategory(null)}><Icon name="close" size={12} /></button>
            </span>
          ) : null}
          {query ? (
            <span className="chip-active">
              “{query}”
              <button type="button" aria-label={t("library.clearQuery", { query })} onClick={onClearQuery}><Icon name="close" size={12} /></button>
            </span>
          ) : null}
          {activeCategory && query && <Button type="button" variant="tertiary" size="sm"
            onClick={() => { onSetCategory(null); onClearQuery(); }}>{t("workspace.clearRoots")}</Button>}
        </div>
      ) : null}

      {!roots.length ? (
        <EmptyState
          title={globalTotal === 0 ? t("library.noRoots") : t("library.noMatches")}
          desc={globalTotal === 0 ? t("library.emptyHint") : t("library.noMatchesHint")}
          actionText={globalTotal === 0 && canEdit ? t("library.add") : ""}
          onAction={globalTotal === 0 && canEdit ? onNew : undefined}
        />
      ) : (
        <div className="tbl-wrap root-tbl">
          <div className="std-root-list-head">
            <strong>{t("library.table")}</strong>
            <span>{t("workspace.rootRange", { visible: roots.length, matched: total })}</span>
          </div>
          <WideTableScroll ariaLabel={t("library.table")} className="root-wide-scroll">
            <table className="dt mobile-card-table root-wide-table">
            <thead>
              <tr>
                <th style={{ width: 130 }}>{t("fields.abbr")}</th>
                <th style={{ width: 180 }}>{t("fields.en")}</th>
                <th style={{ width: 140 }}>{t("fields.cn")}</th>
                <th style={{ width: 120 }}>{t("fields.cat")}</th>
                <th>{t("fields.desc")}</th>
                <th>{t("fields.example")}</th>
                <th style={{ width: 100, textAlign: "right" }}>{t("library.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {roots.map((item) => (
                <tr key={item.abbr} onClick={() => onView(item.abbr)}>
                  <td data-label=""><span className="root-abbr"><Highlight text={item.abbr} q={query} /></span></td>
                  <td data-label={t("fields.en")}><RootEnglishName item={item} query={query} /></td>
                  <td data-label={t("fields.cn")}><Highlight text={item.cn} q={query} /></td>
                  <td data-label={t("fields.cat")}>
                    {item.cat && categories.some(cat => cat.name === item.cat) ? (
                      <Button size="sm" variant="tertiary" className="std-root-facet" type="button" aria-label={t("workspace.category", { name: item.cat })}
                        aria-pressed={activeCategory === item.cat} onClick={event => {
                          event.stopPropagation();
                          onSetCategory(activeCategory === item.cat ? null : item.cat);
                        }}>{item.cat}</Button>
                    ) : <CatBadge cat={item.cat} />}
                  </td>
                  <td data-label={t("fields.desc")}>{item.desc || <span style={{ color: "var(--ink-3)" }}>{t("fields.unfilled")}</span>}</td>
                  <td data-label={t("fields.example")} className="mono">{item.example || <span style={{ color: "var(--ink-3)" }}>{t("fields.unfilled")}</span>}</td>
                  <td data-label="" className="mobile-card-actions" style={{ textAlign: "right" }} onClick={(event) => event.stopPropagation()}>
                    <RowActions
                      onView={() => onView(item.abbr)}
                      onEdit={canEdit ? () => onEdit(item.abbr) : undefined}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
            </table>
          </WideTableScroll>
        </div>
      )}
      <TablePagination
        page={page}
        pageSize={pageSize}
        total={total}
        onPageChange={onPageChange}
        onPageSizeChange={onPageSizeChange}
        ariaLabel={t("library.pagination")}
      />
    </div>
  );
}

function RootEnglishName({ item, query }: { item: SanitizedWordRoot; query: string }) {
  const { t } = useTranslation("dictionary");
  if (!item.en) return <span style={{ color: "var(--ink-3)" }}>{t("fields.unfilled")}</span>;
  if (item.en.trim().toLowerCase() === item.abbr.trim().toLowerCase()) {
    return <span className="tag tag-warn" title={t("detail.unconfirmedHint")}>{t("detail.unconfirmed")}</span>;
  }
  return <span className="root-en"><Highlight text={item.en} q={query} /></span>;
}

export interface RootDetailProps {
  item: SanitizedWordRoot;
  canEdit: boolean;
  onBack: () => void;
  onEdit: () => void;
}

export function RootDetail({ item, canEdit, onBack, onEdit }: RootDetailProps) {
  const { t } = useTranslation("dictionary");
  const englishNameIsUnconfirmed = Boolean(item.en) &&
    item.en.trim().toLowerCase() === item.abbr.trim().toLowerCase();
  return (
    <div className="root-page">
      <PageHeader
        back={{ onClick: onBack, text: t("detail.back") }}
        breadcrumbs={buildRootBreadcrumbs(t("menus.root", { ns: "navigation" }), t("detail.title"), onBack)}
        icon="book"
        title={t("detail.title")}
        subtitle={item.abbr}
      />
      <div className="form-card">
        <h3><Icon name="book" size={14} />{t("detail.definition")}</h3>
        <div className="indicator-detail-grid">
          <div className="indicator-detail-item"><div className="indicator-detail-label">{t("detail.code")}</div><div className="indicator-detail-value mono">{item.abbr}</div></div>
          <div className="indicator-detail-item"><div className="indicator-detail-label">{t("fields.en")}</div><div className="indicator-detail-value">
            {englishNameIsUnconfirmed ? (
              <span className="tag tag-warn" title={t("detail.rawValue", { value: item.en })}>{t("detail.unconfirmedValue")}</span>
            ) : item.en || <span style={{ color: "var(--ink-3)" }}>{t("fields.unfilled")}</span>}
          </div></div>
          <div className="indicator-detail-item"><div className="indicator-detail-label">{t("fields.cn")}</div><div className="indicator-detail-value">{item.cn || <span style={{ color: "var(--ink-3)" }}>{t("fields.unfilled")}</span>}</div></div>
          <div className="indicator-detail-item"><div className="indicator-detail-label">{t("fields.cat")}</div><div className="indicator-detail-value"><CatBadge cat={item.cat} /></div></div>
          <div className="indicator-detail-item full"><div className="indicator-detail-label">{t("fields.desc")}</div><div className="indicator-detail-value">{item.desc || <span style={{ color: "var(--ink-3)" }}>{t("fields.unfilled")}</span>}</div></div>
          <div className="indicator-detail-item full"><div className="indicator-detail-label">{t("fields.example")}</div><div className="indicator-detail-value mono">{item.example || <span style={{ color: "var(--ink-3)" }}>{t("fields.unfilled")}</span>}</div></div>
        </div>
        {englishNameIsUnconfirmed ? <p className="page-sub">{t("detail.verifyName")}</p> : null}
        <a className="std-catalog-search" href={`/?q=${encodeURIComponent(item.abbr)}&scope=asset`}>
          <Icon name="search" size={14} />{t("importTools.find")}
        </a>
        {!canEdit ? <p className="page-sub">{t("detail.readOnly")}</p> : null}
      </div>
      {canEdit ? (
        <div className="ed-foot">
          <span className="ef-note">{t("detail.source")}</span>
          <div className="ed-foot-actions">
            <Button className="btn primary" variant="primary" type="button" onClick={onEdit}><Icon name="edit" size={14} />{t("detail.edit")}</Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

type RootFormData = Pick<SanitizedWordRoot, "abbr" | "en" | "cn" | "cat" | "desc" | "example">;

export interface RootEditorProps {
  mode: "new" | "edit";
  initial?: SanitizedWordRoot | null | undefined;
  categories: readonly RootCategoryItem[];
  onSave: (root: SanitizedWordRoot, oldAbbr?: string) => void | Promise<unknown>;
  onCancel: () => void;
  onDelete?: ((abbr: string) => void | Promise<unknown>) | undefined;
}

export function RootEditor({ mode, initial = null, categories, onSave, onCancel, onDelete }: RootEditorProps) {
  const { t } = useTranslation("dictionary");
  const [confirmation, setConfirmation] = React.useState<"delete" | "discard" | null>(null);
  const isEdit = mode === "edit";
  const oldAbbr = initial?.abbr || "";
  const defaultForm: RootFormData = {
    abbr: "",
    en: "",
    cn: "",
    cat: categories[0]?.name || "",
    desc: "",
    example: "",
  };
  const [form, setForm] = React.useState<RootFormData>(() => initial ? {
    abbr: initial.abbr,
    en: initial.en,
    cn: initial.cn,
    cat: initial.cat,
    desc: initial.desc,
    example: initial.example,
  } : defaultForm);
  const [touched, setTouched] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [duplicate, setDuplicate] = React.useState("");
  const [failure, setFailure] = React.useState<{ cause: unknown }>();
  const lookup = React.useRef<AbortController | null>(null);
  React.useLayoutEffect(() => {
    setFailure(undefined);
    return () => lookup.current?.abort();
  }, [form, oldAbbr, confirmation]);
  const formId = React.useId();
  const formRef = React.useRef<HTMLDivElement>(null);
  const [validationFocusRequest, setValidationFocusRequest] = React.useState(0);
  const handledFocusRequestRef = React.useRef(0);
  const initialSnapshotRef = React.useRef(JSON.stringify(form));
  const previousEditorRef = React.useRef<{ mode: RootEditorProps["mode"]; initial: SanitizedWordRoot | null } | null>(null);
  const isDirty = initialSnapshotRef.current !== JSON.stringify(form);

  React.useEffect(() => {
    const previousEditor = previousEditorRef.current;
    if (previousEditor?.mode === mode && previousEditor.initial === initial && isDirty) return;
    previousEditorRef.current = { mode, initial };

    const nextForm: RootFormData = initial ? {
      abbr: initial.abbr,
      en: initial.en,
      cn: initial.cn,
      cat: initial.cat,
      desc: initial.desc,
      example: initial.example,
    } : {
      ...defaultForm,
      cat: categories[0]?.name || "",
    };
    setForm(nextForm);
    setTouched(false);
    setDuplicate("");
    initialSnapshotRef.current = JSON.stringify(nextForm);
  }, [initial, mode, categories, isDirty]);

  const fieldLabels: Readonly<Record<string, string>> = {
    abbr: t("fields.abbr"),
    cn: t("fields.name"),
    en: t("fields.en"),
    desc: t("fields.desc"),
    example: t("fields.example"),
  };
  const categoryNames = categories.map((item) => item.name);
  const errors: FormFieldErrors = touched
    ? validateRootForm(form, [duplicate], oldAbbr, t)
    : {};

  React.useLayoutEffect(() => {
    if (!validationFocusRequest || handledFocusRequestRef.current === validationFocusRequest) return;
    handledFocusRequestRef.current = validationFocusRequest;
    focusFirstFormError(formRef.current, errors, "auto");
  }, [errors, validationFocusRequest]);

  const save = async (): Promise<void> => {
    const nextErrors = validateRootForm(form, [], oldAbbr, t);
    setTouched(true);
    if (saving) return;
    if (Object.keys(nextErrors).length) {
      setValidationFocusRequest((request) => request + 1);
      return;
    }
    setSaving(true);
    setFailure(undefined);
    setDuplicate("");
    const abbr = form.abbr.trim();
    try {
      if (abbr !== oldAbbr) {
        const controller = new AbortController();
        lookup.current = controller;
        try {
          const matches = await lookupRoots([abbr], controller.signal);
          if (controller.signal.aborted) return;
          if (matches.length) {
            setDuplicate(abbr);
            setValidationFocusRequest(request => request + 1);
            return;
          }
        } catch (cause) {
          if (!controller.signal.aborted) setFailure({ cause });
          return;
        } finally {
          lookup.current = null;
        }
      }
      await onSave({
        abbr,
        en: form.en.trim(),
        cn: form.cn.trim(),
        cat: form.cat,
        desc: form.desc.trim(),
        example: form.example.trim(),
      }, oldAbbr || undefined);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div id={formId} ref={formRef}>
      <PageHeader
        back={{ onClick: onCancel, text: isEdit ? t("editor.back") : t("detail.back") }}
        breadcrumbs={buildRootBreadcrumbs(t("menus.root", { ns: "navigation" }), isEdit ? t("detail.edit") : t("library.add"), onCancel)}
        icon={isEdit ? "edit" : "plus"}
        title={isEdit ? t("detail.edit") : t("library.add")}
        subtitle={isEdit ? oldAbbr : t("editor.newSubtitle")}
      />

      {failure && <ActionErrorBanner title={t("editor.lookupFailed")} message={rootErrorMessage(failure.cause, "saveFailed", t)} />}
      <FormErrorSummary
        formId={formId}
        errors={errors}
        getFieldLabel={(field) => fieldLabels[field] || t("editor.fieldFallback")}
      />

      <div className="form-card">
        <h3><Icon name="book" size={14} />{t("editor.information")}</h3>
        <div className="form-grid">
          <FormField className="fl" formId={formId} name="abbr" label={t("fields.abbr")} error={errors["abbr"]}>
            <Input aria-label={t("fields.abbr")} className={`inp mono${errors["abbr"] ? " invalid" : ""}`} value={form.abbr} maxLength={64} onChange={(event) => { setDuplicate(""); setForm((prev) => ({ ...prev, abbr: event.target.value })); }} placeholder={t("editor.abbrPlaceholder")} />
          </FormField>
          <div className="fl">
            <label>{t("fields.en")}</label>
            <Input aria-label={t("fields.en")} className="inp mono" value={form.en} onChange={(event) => setForm((prev) => ({ ...prev, en: event.target.value }))} placeholder={t("editor.enPlaceholder")} maxLength={256} />
            {isEdit && form.en.trim().toLowerCase() === form.abbr.trim().toLowerCase() ? <small className="page-sub">{t("editor.verifyEnglishName")}</small> : null}
          </div>
          <FormField className="fl" formId={formId} name="cn" label={t("fields.name")} error={errors["cn"]}>
            <Input aria-label={t("fields.name")} className={`inp${errors["cn"] ? " invalid" : ""}`} value={form.cn} maxLength={256} onChange={(event) => setForm((prev) => ({ ...prev, cn: event.target.value }))} placeholder={t("editor.namePlaceholder")} />
          </FormField>
          <div className="fl">
            <label>{t("fields.cat")}</label>
            <Select<string> aria-label={t("fields.cat")} className="sel" value={form.cat || null} onValueChange={(value) => setForm((prev) => ({ ...prev, cat: value || prev.cat }))}>
              {categoryNames.map((item) => <Select.Option key={item} value={item}>{item}</Select.Option>)}
            </Select>
          </div>
          <div className="fl full">
            <label>{t("fields.desc")}</label>
            <Textarea aria-label={t("fields.desc")} className="ta" value={form.desc} onChange={(event) => setForm((prev) => ({ ...prev, desc: event.target.value }))} placeholder={t("editor.descPlaceholder")} maxLength={2000} />
          </div>
          <div className="fl full">
            <label>{t("fields.example")}</label>
            <Textarea aria-label={t("fields.example")} className="ta mono" value={form.example} onChange={(event) => setForm((prev) => ({ ...prev, example: event.target.value }))} placeholder={t("editor.examplePlaceholder")} maxLength={2000} />
          </div>
        </div>
      </div>

      <FormActionBar
        note={isEdit ? t("editor.saveEditNote") : t("editor.saveNewNote")}
        onCancel={() => isDirty ? setConfirmation("discard") : onCancel()}
        onSave={save}
        saving={saving}
      />
      {isEdit ? (
        <DangerZone
          description={t("editor.deleteWarning")}
          actions={[
            {
              key: "delete-root",
              label: t("editor.deleteAction"),
              icon: "trash",
              danger: true,
              onClick: () => setConfirmation("delete"),
            },
          ]}
        />
      ) : null}
      <ConfirmDialog
        open={isEdit && confirmation === "delete"}
        danger
        content={t("editor.deleteImpact")}
        details={[t("editor.checkDependencies"), t("editor.showDeleteReason")]}
        confirmKeyword={oldAbbr}
        confirmKeywordLabel={t("editor.confirmKeyword")}
        onCancel={() => setConfirmation(null)}
        onConfirm={() => {
          setConfirmation(null);
          return onDelete?.(oldAbbr);
        }}
      />
      <ConfirmDialog
        open={confirmation === "discard"}
        title={t("shared.discardTitle", { ns: "common" })}
        content={t("shared.discardBody", { ns: "common" })}
        confirmText={t("shared.discard", { ns: "common" })}
        cancelText={t("shared.continueEditing", { ns: "common" })}
        onCancel={() => setConfirmation(null)}
        onConfirm={() => {
          setConfirmation(null);
          onCancel();
        }}
      />
    </div>
  );
}

type ImportAction = "error" | "new" | "same" | "update";

interface ImportPreviewItem {
  row: ParsedRoot;
  action: ImportAction;
  message?: string | undefined;
  changed?: string[] | undefined;
}

interface ImportPreview {
  items: ImportPreviewItem[];
  error?: string | undefined;
}

export interface RootImportProps {
  categories: readonly RootCategoryItem[];
  onBack: () => void;
  onCommit: (items: SanitizedWordRoot[]) => void | Promise<unknown>;
}

export function RootImport({ categories, onBack, onCommit }: RootImportProps) {
  const [text, setText] = React.useState("");
  const { t } = useTranslation("dictionary");
  const [showPreview, setShowPreview] = React.useState(false);
  const [filter, setFilter] = React.useState<ImportAction | "all">("all");
  const fileRef = React.useRef<HTMLInputElement | null>(null);
  const fileRead = React.useRef<FileReader | null>(null);
  const [fileFailed, setFileFailed] = React.useState(false);
  const [wrongType, setWrongType] = React.useState(false);
  React.useEffect(() => () => fileRead.current?.abort(), []);
  const parsed = React.useMemo(() => {
    const result = parseRootImport(text, t);
    // The write service trims abbreviations, including quoted CSV cells.
    // Use that same key for duplicate detection and omitted-field lookup.
    return { ...result, items: result.items.map(row => ({ ...row, abbr: row.abbr.trim() })) };
  }, [text, t]);
  const { matches: existingMap, failure } = useRootImportLookup(showPreview ? parsed.items : []);
  const [submitting, setSubmitting] = React.useState(false);

  const preview = React.useMemo<ImportPreview | null>(() => {
    if (!showPreview || !existingMap) return null;
    const categoryNames = categories.map((item) => item.name);
    if (parsed.error) {
      return { error: parsed.error, items: [] };
    }

    const seen = new Set<string>();
    const items: ImportPreviewItem[] = parsed.items.map((item) => {
      if (!item.abbr) return { row: item, action: "error", message: t("import.errors.missingAbbr") };
      if (item.abbr.length > 64) return { row: item, action: "error", message: t("import.errors.abbrTooLong") };
      if (!isValidRootAbbr(item.abbr)) return { row: item, action: "error", message: t("import.errors.invalidAbbr") };
      if (seen.has(item.abbr)) return { row: item, action: "error", message: t("import.errors.duplicate") };
      seen.add(item.abbr);

      const oldItem = existingMap.get(item.abbr);
      const preserved = preserveOmittedRootImportFields(item, oldItem);
      const normalized: ParsedRoot = {
        ...preserved,
        cat: item.missingFields?.includes("cat") && oldItem
          ? oldItem.cat
          : categoryNames.includes(preserved.cat) ? preserved.cat : "公共词根",
      };
      if (!normalized.cn) return { row: normalized, action: "error", message: t("import.errors.missingName") };
      if (!oldItem) return { row: normalized, action: "new" };
      const editableKeys: Array<keyof Pick<SanitizedWordRoot, "en" | "cn" | "cat" | "desc" | "example">> = ["en", "cn", "cat", "desc", "example"];
      const changed = editableKeys.filter((key) => (oldItem[key] || "") !== (normalized[key] || ""));
      if (!changed.length) return { row: normalized, action: "same" };
      return { row: normalized, action: "update", changed };
    });

    return { items };
  }, [showPreview, parsed, t, categories, existingMap]);

  const summary = (preview?.items || []).reduce<Record<ImportAction, number>>((acc, item) => {
    acc[item.action] = (acc[item.action] || 0) + 1;
    return acc;
  }, { error: 0, new: 0, same: 0, update: 0 });

  function selectFile(file: File) {
    if (submitting) return;
    setFilter("all");
    if (!/\.(csv|tsv|txt)$/i.test(file.name)) {
      fileRead.current?.abort();
      fileRead.current = null;
      setWrongType(true);
      setFileFailed(true);
      setShowPreview(false);
      return;
    }
    setWrongType(false);
    fileRead.current?.abort();
    const reader = new FileReader();
    fileRead.current = reader;
    setShowPreview(false);
    setFileFailed(false);
    reader.onerror = () => {
      if (fileRead.current !== reader) return;
      fileRead.current = null;
      setFileFailed(true);
    };
    reader.onload = () => {
      if (fileRead.current !== reader) return;
      fileRead.current = null;
      const value = String(reader.result || "");
      setText(value);
      setShowPreview(true);
    };
    reader.readAsText(file, "utf-8");
  }

  const renderImportValue = (item: ImportPreviewItem, field: "en" | "cn" | "cat" | "desc" | "example") => {
    const value = item.row[field] || "-";
    if (!item.changed?.includes(field)) return value;
    const before = existingMap?.get(item.row.abbr)?.[field] || t("importTools.noValue");
    return <div className="std-import-diff"><strong>{value}</strong><small>{t("importTools.changed", { before })}</small></div>;
  };

  const commit = async () => {
    if (!preview || preview.error || submitting) return;
    const items = preview.items
      .filter((item) => item.action === "new" || item.action === "update")
      .map((item): SanitizedWordRoot => ({
        abbr: item.row.abbr,
        en: item.row.en,
        cn: item.row.cn,
        cat: item.row.cat,
        desc: item.row.desc,
        example: item.row.example,
      }));
    setSubmitting(true);
    try {
      await onCommit(items);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div>
      <PageHeader
        back={{ onClick: onBack, text: t("detail.back") }}
        breadcrumbs={buildRootBreadcrumbs(t("menus.root", { ns: "navigation" }), t("library.bulkImport"), onBack)}
      />

      <div className="editor-head">
        <div>
          <div className="editor-title">
            <Icon name="upload" size={20} color="var(--ink-2)" />
            <h2>{t("import.title")}</h2>
          </div>
          <div className="editor-sub">{t("import.description")}</div>
        </div>
        <div className="editor-actions">
          <Button className="btn" variant="secondary" type="button"
            onClick={() => downloadCsvRows("word-roots.csv", [["abbr", "en", "cn", "cat", "desc", "example"]])}>
            <Icon name="download" size={14} />{t("importTools.template")}
          </Button>
          <Button className="btn" variant="secondary" type="button" onClick={onBack}><Icon name="close" size={14} />{t("import.back")}</Button>
        </div>
      </div>

      <div className="import-zone">
        <div className="drop-area" role="button" tabIndex={submitting ? -1 : 0}
          aria-label={t("import.chooseFile")} aria-disabled={submitting}
          onClick={() => fileRef.current?.click()}
          onKeyDown={event => {
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              fileRef.current?.click();
            }
          }}
          onDragOver={event => event.preventDefault()}
          onDrop={event => {
            event.preventDefault();
            const file = event.dataTransfer.files[0];
            if (file) selectFile(file);
          }}>
          <div className="di"><Icon name="file" size={26} /></div>
          <h4>{t("import.chooseFile")}</h4>
          <p>{t("import.columnOrder")}</p>
          <p>{t("importTools.drop")}</p>
          <input
            ref={fileRef}
            type="file"
            accept=".csv,.tsv,.txt"
            disabled={submitting}
            style={{ display: "none" }}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (!file) return;
              event.target.value = "";
              selectFile(file);
            }}
          />
        </div>

        <Textarea
          aria-label={t("import.inputLabel")}
          className="paste-ta"
          value={text}
          disabled={submitting}
          onChange={(event) => {
            fileRead.current?.abort();
            fileRead.current = null;
            setFileFailed(false);
            setFilter("all");
            const value = event.target.value;
            setText(value);
            setShowPreview(Boolean(value.trim()));
          }}
          placeholder={t("import.placeholder")}
        />
      </div>

      {fileFailed && (
        <div>
          <ActionErrorBanner title={t("import.previewFailure")} message={t(wrongType ? "importTools.fileType" : "import.fileFailed")} />
          {text.trim() && (
            <Button className="btn" variant="secondary" type="button" onClick={() => {
              setFileFailed(false);
              setShowPreview(true);
            }}>{t("import.restore")}</Button>
          )}
        </div>
      )}
      {showPreview && !existingMap && (
        failure ? (
          <div>
            <ActionErrorBanner title={t("module.importError")} message={rootErrorMessage(failure.cause, "candidatesFailed", t)} />
            <Button className="btn" variant="secondary" type="button" onClick={failure.retry}>{t("import.retry")}</Button>
          </div>
        ) : (
          <p className="page-sub" role="status">{t("module.importLoadingDescription")}</p>
        )
      )}
      {preview ? (
        preview.error ? (
          <ActionErrorBanner title={t("import.previewFailure")} message={preview.error} />
        ) : (
          <>
            <div className="imp-summary std-import-summary" role="group" aria-label={t("importTools.filter")}>
              <Button size="sm" type="button" aria-pressed={filter === "all"} onClick={() => setFilter("all")}>
                {t("importTools.all", { total: preview.items.length })}
              </Button>
              {(["new", "update", "same", "error"] as const).map(action => (
                <Button key={action} size="sm" type="button" variant="tertiary" disabled={!summary[action]}
                  className={`imp-chip ${action === "error" ? "err" : action === "update" ? "upd" : action}`}
                  aria-pressed={filter === action} onClick={() => setFilter(filter === action ? "all" : action)}>
                  {t(`import.summary.${action}`, { total: summary[action] })}
                </Button>
              ))}
            </div>
            {filter !== "all" && <p className="page-sub" role="status">
              {t("importTools.scope", { total: summary.new + summary.update })}
            </p>}

            <div className="panel">
              <div style={{ overflowX: "auto" }}>
                <table className="fields">
                  <thead>
                    <tr>
                      <th className="c-idx">{t("import.row")}</th>
                      <th style={{ width: 90 }}>{t("import.action")}</th>
                      <th style={{ width: 120 }}>{t("import.root")}</th>
                      <th style={{ width: 140 }}>{t("fields.en")}</th>
                      <th style={{ width: 140 }}>{t("fields.name")}</th>
                      <th style={{ width: 120 }}>{t("fields.cat")}</th>
                      <th>{t("fields.desc")}</th>
                      <th>{t("fields.example")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {preview.items.filter(item => filter === "all" || item.action === filter).map((item) => (
                      <tr key={`${item.row.abbr}_${item.row._line}`}>
                        <td className="c-idx">{item.row._line}</td>
                        <td>{t(`import.actions.${item.action}`)}</td>
                        <td className="c-name">{item.row.abbr || "-"}</td>
                        <td>{renderImportValue(item, "en")}</td>
                        <td>{renderImportValue(item, "cn")}</td>
                        <td>{renderImportValue(item, "cat")}</td>
                        <td>{item.message || renderImportValue(item, "desc")}</td>
                        <td>{renderImportValue(item, "example")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="ed-foot">
              <span className="ef-note">{t("import.submissionNote")}</span>
              <div className="ed-foot-actions">
                <Button className="btn" variant="secondary" type="button" disabled={submitting} onClick={() => { setText(""); setShowPreview(false); }}>{t("import.clear")}</Button>
                <Button className="btn primary" variant="primary" type="button" disabled={submitting || (!summary.new && !summary.update)} onClick={commit}>
                  <Icon name="check" size={14} />{t("import.confirm")}
                </Button>
              </div>
            </div>
          </>
        )
      ) : null}
    </div>
  );
}
