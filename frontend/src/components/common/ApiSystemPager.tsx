import { useTranslation } from "react-i18next";
import type { ApiSystemChoices } from "../../hooks/useApiSystemPage.ts";
import { Button, IconButton } from "../../ui/index.ts";
import { Icon } from "../ui.tsx";

export function ApiSystemPager({ choices, disabled, compact }: { choices: ApiSystemChoices; disabled?: boolean; compact?: boolean }) {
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
  function step(delta: -1 | 1) {
    const previous = delta < 0;
    const action = {
      "aria-label": previous ? t("system.previous") : t("system.next"),
      disabled: disabled || (previous ? page <= 1 : page >= pages),
      onClick: () => setPage(page + delta),
    };
    return compact ? (
      <IconButton variant="tertiary" size="sm" type="button" {...action}
        icon={<span className={previous ? "api-system-prev" : undefined}><Icon name="chevron" size={15} /></span>} />
    ) : (
      <Button variant="tertiary" size="sm" type="button" {...action}>
        {previous ? t("system.back") : t("system.forward")}
      </Button>
    );
  }
  return (
    <div className="api-system-pager">
      {pages > 1 && step(-1)}
      <span role="status">{t("system.page", { page, pages, total })}</span>
      {pages > 1 && step(1)}
    </div>
  );
}
