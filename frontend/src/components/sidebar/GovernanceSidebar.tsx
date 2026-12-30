import { useTranslation } from "react-i18next";
import type { AppModuleContext } from "../app/appTypes.ts";
import { Icon } from "../ui.tsx";

interface GovernanceSidebarProps {
  modules: readonly string[];
  onOpenTodos: () => void;
  onShowIncomplete: AppModuleContext["showIncompleteAssets"];
}

export function GovernanceSidebar({ modules, onOpenTodos, onShowIncomplete }: GovernanceSidebarProps) {
  const { t } = useTranslation("navigation");
  const links = (["dwm", "indicator", "report", "apiAsset"] as const)
    .filter((code) => modules.includes(code));

  return (
    <>
      <nav className="side-group" aria-label={t("menus.governanceTodos")}>
        <div className="side-title">{t("menus.governanceTodos")}</div>
        <button type="button" className="side-item active" aria-current="page" data-sidebar-dismiss onClick={onOpenTodos}>
          <Icon name="checklist" />{t("governance.todos")}
        </button>
      </nav>
      {links.length > 0 && (
        <nav className="side-group todo-links" aria-label={t("governance.incomplete")}>
          <div className="side-title">{t("governance.incomplete")}</div>
          {links.map((code) => (
            <button type="button" key={code} className="side-item" data-sidebar-dismiss onClick={() => onShowIncomplete(code)}>
              <Icon name={{ dwm: "db", indicator: "hash", report: "file", apiAsset: "api" }[code]} />
              {t(`menus.${code}`)}<Icon name="arrow" size={14} />
            </button>
          ))}
        </nav>
      )}
    </>
  );
}
