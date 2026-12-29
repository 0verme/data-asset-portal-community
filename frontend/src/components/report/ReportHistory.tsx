import { useId, useRef } from "react";
import { useTranslation } from "react-i18next";
import { isRedactedReference, ReferencePageError } from "../../api/referenceOptions.ts";
import type { useReferencePage } from "../../hooks/useReferencePage.ts";
import { Input, TablePagination } from "../../ui/index.ts";
import { reportLoadMessage } from "./reportMessages.ts";

interface HistoryProps {
  label: string;
  page: ReturnType<typeof useReferencePage<string>>;
  open: boolean;
  onToggle: (open: boolean) => void;
  onChoose: (value: string) => void;
  disabled: boolean;
  showError?: boolean;
}

/** Native datalists support typing but have no way to request a later page. */
export function ReportHistory({ label, page, open, onToggle, onChoose, disabled, showError = true }: HistoryProps) {
  const { t } = useTranslation("report");
  const panel = useId();
  const toggle = useRef<HTMLButtonElement>(null);
  const close = () => {
    onToggle(false);
    toggle.current?.focus();
  };
  return (
    <div className="report-history">
      <button ref={toggle} type="button" className="report-history-toggle" aria-expanded={open}
        aria-controls={open ? panel : undefined} disabled={disabled} onClick={() => onToggle(!open)}>
        {open ? t("references.closeHistory") : t("references.browse", { label })}
      </button>
      {showError && Boolean(page.error) && (
        <div className="match-hint" role="alert">
          {page.error instanceof ReferencePageError ? t("shared.invalidReferencePage", { ns: "common" })
            : reportLoadMessage(page.error, "references", t)}{" "}
          <button className="btn" type="button" onClick={page.retry} disabled={disabled}>{t("references.retry")}</button>
        </div>
      )}
      {open && (
        <div className="report-history-panel" id={panel}
          onKeyDown={event => { if (event.key === "Escape") close(); }}>
          <Input className="inp" value={page.keyword} onChange={event => page.setKeyword(event.target.value)}
            disabled={disabled} aria-label={t("references.filterHistory")} placeholder={t("references.filterHistory")} />
          <div key={page.page} className="report-history-list" aria-busy={page.loading}>
            {page.loading ? <span role="status">{t("references.loading")}</span>
              : !page.error && !page.items.length ? <span role="status">{t("references.emptyHistory")}</span>
              : page.items.map(value => (
                <button key={value} type="button" disabled={disabled || isRedactedReference(value)}
                  onClick={() => { onChoose(value); close(); }}>{value}</button>
              ))}
          </div>
          <TablePagination ariaLabel={t("shared.referencePages", { ns: "common", title: label })}
            page={page.page} pageSize={page.pageSize} total={page.total}
            onPageChange={page.onPageChange} onPageSizeChange={page.onPageSizeChange}
            allowPreviousWithoutTotal={Boolean(page.error)}
            loading={page.loading} disabled={disabled || page.loading} />
        </div>
      )}
    </div>
  );
}
