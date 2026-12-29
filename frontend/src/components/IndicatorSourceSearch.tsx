import { useTranslation } from "react-i18next";
import { ReferencePageError } from "../api/referenceOptions.ts";
import type { useReferencePage } from "../hooks/useReferencePage.ts";
import { Button, Input } from "../ui/index.ts";
import { indicatorErrorMessage } from "./indicatorFormErrors.ts";

interface RetryProps {
  kind: "assets" | "fields";
  error?: unknown;
  retry: () => void;
}

export function SourceRetry({ kind, error, retry }: RetryProps) {
  const { t } = useTranslation("indicator");
  if (!error) return null;
  return (
    <div className="match-hint indicator-source-error" role="alert">
      {error instanceof ReferencePageError ? t("shared.invalidReferencePage", { ns: "common" })
        : indicatorErrorMessage({ error, fallback: kind === "assets" ? "error.assets" : "error.fields" }, t)}{" "}
      <Button size="sm" variant="secondary" type="button" onClick={retry}>
        {t(kind === "assets" ? "source.retryAssets" : "source.retryFields")}
      </Button>
    </div>
  );
}

interface Props {
  title: string;
  kind: RetryProps["kind"];
  page: ReturnType<typeof useReferencePage<unknown>>;
  masked: boolean;
}

/** Filters the adjacent Select. The selection itself can be outside this page. */
export function IndicatorSourceSearch({ title, kind, page, masked }: Props) {
  const { t } = useTranslation("indicator");
  const label = t("source.search", { title });
  const pages = Math.ceil((page.total ?? 0) / page.pageSize);
  const prev = t("pagination.previous", { ns: "common" });
  const next = t("pagination.next", { ns: "common" });
  return (
    <div className="indicator-source-search">
      <Input type="search" size="sm" aria-label={label} placeholder={label} value={page.keyword}
        onChange={event => page.setKeyword(event.target.value)} />
      <SourceRetry kind={kind} error={page.error} retry={page.retry} />
      {masked && <span className="match-hint">{t("shared.redactedIdentifier", { ns: "common" })}</span>}
      <div className="indicator-source-pages">
        <span role="status">
          {page.loading ? t("shared.referenceLoading", { ns: "common" })
            : page.total === 0 ? t("source.noMatches")
            : page.total !== null ? t("source.pages", { page: page.page, pages, total: page.total }) : null}
        </span>
        {(pages > 1 || page.page > 1) && <div className="indicator-source-buttons">
          <Button size="sm" variant="secondary" type="button" aria-label={title + " " + prev}
            disabled={page.loading || page.page === 1} onClick={() => page.onPageChange(page.page - 1)}>{prev}</Button>
          <Button size="sm" variant="secondary" type="button" aria-label={title + " " + next}
            disabled={page.loading || page.page >= pages} onClick={() => page.onPageChange(page.page + 1)}>{next}</Button>
        </div>}
      </div>
    </div>
  );
}
