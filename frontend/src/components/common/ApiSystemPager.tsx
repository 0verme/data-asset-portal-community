import { useTranslation } from "react-i18next";
import type { ApiSystemChoices } from "../../hooks/useApiSystemPage.ts";
import { Button } from "../../ui/index.ts";

export function ApiSystemPager({ choices, disabled }: { choices: ApiSystemChoices; disabled?: boolean }) {
  const { t } = useTranslation("apiAsset");
  const { page, pages, total, loading, failed, keyword, setPage, retry } = choices;
  if (failed) {
    return (
      <div className="api-system-pager" role="alert">
        <span>{t("system.loadFailed")}</span>
        <Button variant="tertiary" size="sm" type="button" disabled={disabled} onClick={retry}>
          {t("system.retry")}
        </Button>
      </div>
    );
  }
  if (loading || !total) {
    return (
      <div className="api-system-pager" role="status">
        {loading ? t("system.loading") : t("system.empty")}
      </div>
    );
  }
  if (pages === 1 && !keyword) return null;
  return (
    <div className="api-system-pager">
      {pages > 1 && (
        <Button variant="tertiary" size="sm" type="button" aria-label={t("system.previous")}
          disabled={disabled || page <= 1} onClick={() => setPage(page - 1)}>
          {t("system.back")}
        </Button>
      )}
      <span role="status">{t("system.page", { page, pages, total })}</span>
      {pages > 1 && (
        <Button variant="tertiary" size="sm" type="button" aria-label={t("system.next")}
          disabled={disabled || page >= pages} onClick={() => setPage(page + 1)}>
          {t("system.forward")}
        </Button>
      )}
    </div>
  );
}
