import { useTranslation } from "react-i18next";
import { Button } from "../ui/index.ts";

export function EditionPages({ page, more, change }: {
  page: number;
  more: boolean;
  change: (next: number) => void;
}) {
  const { t } = useTranslation("manualGovernance");
  if (!more && page === 1) return null;
  return (
    <nav className="head-actions" aria-label={t("standards")}>
      <Button type="button" disabled={page === 1} onClick={() => change(page - 1)}>
        {t("pagination.previous", { ns: "common" })}
      </Button>
      <span aria-current="page">{page}</span>
      <Button type="button" disabled={!more} onClick={() => change(page + 1)}>
        {t("pagination.next", { ns: "common" })}
      </Button>
    </nav>
  );
}
