import { useTranslation } from "react-i18next";

import { getTableReferencePage, type TableOption } from "../../api/assets.ts";
import { getIndicatorReferencePage, type IndicatorOption } from "../../api/indicator.ts";
import { isRedactedReference, ReferencePageError } from "../../api/referenceOptions.ts";
import { useReferencePage } from "../../hooks/useReferencePage.ts";
import { TablePagination } from "../../ui/index.ts";
import { Icon } from "../ui.tsx";

// API relations store the bare table name and a snapshot label. Only a newly
// chosen option has an asset ID, which distinguishes candidates in this editor.
export type TableReference = Pick<TableOption, "tableName" | "tableCn" | "layer" | "domain">
  & Partial<Pick<TableOption, "assetId" | "schemaName" | "qualifiedName">>;
export type IndicatorReference = IndicatorOption;

interface SelectionProps<T extends object> {
  title: string;
  selectedItems: readonly T[];
  itemKey: keyof T;
  titleKey: keyof T;
  captionKey?: keyof T;
  onRemove?: (key: string) => void;
  disabled?: boolean;
}

function Selection<T extends object>({
  title, selectedItems, itemKey, titleKey, captionKey, onRemove, disabled,
}: SelectionProps<T>) {
  const { t } = useTranslation("common");
  return (
    <>
      <div className="report-picker-head">
        <div className="report-picker-title">{title}</div>
        <div className="report-picker-meta">{t("shared.selected", { count: selectedItems.length })}</div>
      </div>
      {selectedItems.length ? (
        <div className="report-ref-chip-list">
          {selectedItems.map((item) => {
            const key = String(item[itemKey]);
            const label = String(item[titleKey] || key);
            const caption = captionKey ? String(item[captionKey] || "") : "";
            return (
              <span key={key} className="tag tag-neutral mono" title={[label, caption].filter(Boolean).join(" · ")}>
                <span className="report-ref-chip-text">{label}</span>
                {caption && caption !== label && <span className="report-ref-caption">{caption}</span>}
                {onRemove && (
                  <button type="button" className="report-ref-chip-remove" disabled={disabled}
                    onClick={() => onRemove(key)} aria-label={t("shared.removeItem", { label })}>
                    <Icon name="close" size={11} />
                  </button>
                )}
              </span>
            );
          })}
        </div>
      ) : <div className="report-ref-empty">{t("shared.emptySelection", { title })}</div>}
    </>
  );
}

interface AssetReferencePickerProps<T extends object> extends SelectionProps<T> {
  searchValue: string;
  onSearchChange: (value: string) => void;
  candidates: readonly T[];
  candidateKey?: keyof T;
  subtitleBuilder: (item: T) => string;
  onAdd: (item: T) => void;
  onRemove: (key: string) => void;
  emptyText: string;
  pagination?: ReturnType<typeof useReferencePage<unknown>>;
  formatError?: (error: unknown) => string;
}

export function AssetReferencePicker<T extends object>(props: AssetReferencePickerProps<T>) {
  const { t } = useTranslation("common");
  const {
    title, searchValue, onSearchChange, candidates, itemKey, candidateKey = itemKey,
    subtitleBuilder, onAdd, emptyText, disabled = false, pagination, formatError,
  } = props;
  const selected = new Map(props.selectedItems.map(item => [item[itemKey], item[candidateKey]]));
  const error = pagination?.error;
  const searchLabel = t("shared.searchFor", { title });
  return (
    <div className="report-picker">
      <Selection {...props} />
      <div className="report-picker-search">
        <Icon name="search" size={14} />
        <input value={searchValue} disabled={disabled} onChange={event => onSearchChange(event.target.value)}
          aria-label={searchLabel} placeholder={searchLabel} />
      </div>
      <div key={pagination?.page} className="report-picker-list" aria-busy={pagination?.loading}>
        {error ? (
          <div className="match-hint" role="alert">
            {error instanceof ReferencePageError ? t("shared.invalidReferencePage")
              : formatError?.(error) ?? t("shared.referenceError")}{" "}
            <button className="btn" type="button" disabled={disabled} onClick={pagination?.retry}>
              {t("shared.referenceRetry")}
            </button>
            {pagination && pagination.page > 1 && (
              <button className="btn" type="button" disabled={disabled}
                onClick={() => pagination.onPageChange(pagination.page - 1)}>
                {t("pagination.previous")}
              </button>
            )}
          </div>
        ) : pagination?.loading ? (
          <div className="report-ref-empty" role="status">{t("shared.referenceLoading")}</div>
        ) : candidates.length ? candidates.map(item => {
          const redacted = isRedactedReference(String(item[itemKey]));
          const alreadyLinked = selected.has(item[itemKey]);
          const chosen = alreadyLinked && selected.get(item[itemKey]) === item[candidateKey];
          return (
            <button key={String(item[candidateKey])} type="button" disabled={disabled || alreadyLinked || redacted}
              className={`report-picker-item${chosen ? " selected" : ""}`} onClick={() => onAdd(item)}>
              <span className="report-picker-item-title">{String(item[itemKey])}</span>
              <span className="report-picker-item-sub">{subtitleBuilder(item) || "-"}</span>
              {redacted && <span className="report-picker-item-sub">{t("shared.redactedIdentifier")}</span>}
            </button>
          );
        }) : <div className="report-ref-empty">{emptyText}</div>}
      </div>
      {pagination && !error && (
        <TablePagination
          ariaLabel={t("shared.referencePages", { title })}
          page={pagination.page} pageSize={pagination.pageSize} total={pagination.total}
          onPageChange={pagination.onPageChange} onPageSizeChange={pagination.onPageSizeChange}
          loading={pagination.loading} disabled={disabled || pagination.loading}
        />
      )}
    </div>
  );
}

interface ApiReferences {
  selectedTables: readonly TableReference[];
  selectedIndicators: readonly IndicatorReference[];
}

export function AssetReferenceSummary({ selectedTables, selectedIndicators }: ApiReferences) {
  const { t } = useTranslation("common");
  return (
    <div className="report-picker-grid">
      <div className="report-picker">
        <Selection title={t("shared.relatedTables")} selectedItems={selectedTables}
          itemKey="tableName" titleKey="tableName" captionKey="tableCn" />
      </div>
      <div className="report-picker">
        <Selection title={t("shared.relatedIndicators")} selectedItems={selectedIndicators}
          itemKey="indicatorId" titleKey="indicatorId" captionKey="indicatorName" />
      </div>
    </div>
  );
}

interface SelectorProps extends ApiReferences {
  onTablesChange: (items: TableReference[]) => void;
  onIndicatorsChange: (items: IndicatorReference[]) => void;
  disabled: boolean;
  formatError: (error: unknown) => string;
}

export function AssetReferenceSelector({
  selectedTables, selectedIndicators, onTablesChange, onIndicatorsChange, disabled, formatError,
}: SelectorProps) {
  const { t } = useTranslation("common");
  const tables = useReferencePage(getTableReferencePage);
  const indicators = useReferencePage(getIndicatorReferencePage);

  return (
    <>
      <p className="match-hint">{t("shared.referenceNameHint")}</p>
      <div className="report-picker-grid">
        <AssetReferencePicker<TableReference>
          title={t("shared.relatedTables")} selectedItems={selectedTables}
          itemKey="tableName" titleKey="tableName" captionKey="tableCn" candidateKey="assetId"
          searchValue={tables.keyword} onSearchChange={tables.setKeyword}
          candidates={tables.items} pagination={tables}
          subtitleBuilder={item => [item.qualifiedName || item.schemaName || `#${item.assetId}`, item.layer, item.domain, item.tableCn].filter(Boolean).join(" / ")}
          onAdd={item => onTablesChange([...selectedTables, item])}
          onRemove={key => onTablesChange(selectedTables.filter(item => item.tableName !== key))}
          disabled={disabled} formatError={formatError} emptyText={t("shared.noTables")}
        />
        <AssetReferencePicker
          title={t("shared.relatedIndicators")} selectedItems={selectedIndicators}
          itemKey="indicatorId" titleKey="indicatorId" captionKey="indicatorName"
          searchValue={indicators.keyword} onSearchChange={indicators.setKeyword}
          candidates={indicators.items} pagination={indicators}
          subtitleBuilder={item => [item.indicatorName, item.path, item.dimension].filter(Boolean).join(" / ")}
          onAdd={item => onIndicatorsChange([...selectedIndicators, item])}
          onRemove={key => onIndicatorsChange(selectedIndicators.filter(item => item.indicatorId !== key))}
          disabled={disabled} formatError={formatError} emptyText={t("shared.noIndicators")}
        />
      </div>
    </>
  );
}
