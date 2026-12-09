import { useTranslation } from "react-i18next";
import type { RootRoute } from "../../routing/types.ts";
import type { UseRootModuleResult } from "../../hooks/useRootModule.ts";
import { SidebarActionGroup } from "./common/SidebarActionGroup.tsx";
import { SidebarFilterGroup } from "./common/SidebarFilterGroup.tsx";

export interface RootSidebarProps {
  root: UseRootModuleResult;
  requireLogin: (action: () => void, permission?: string) => boolean;
  canEdit?: boolean | undefined;
  setRootRoute: (route: RootRoute) => void;
}

export function RootSidebar({ root, requireLogin, canEdit = false, setRootRoute }: RootSidebarProps) {
  const { t } = useTranslation("dictionary");
  const { rootGlobalTotal, rootCategories, rootCategory, setRootCategory } = root;

  return (
    <>
      <SidebarFilterGroup
        title={t("module.categories")}
        allOption={{
          key: "all-roots",
          label: t("module.allRoots"),
          count: rootGlobalTotal,
          active: !rootCategory,
          onClick: () => setRootCategory(null),
        }}
        items={rootCategories.map((item) => ({
          key: item.name,
          label: item.name,
          count: item.count,
          active: rootCategory === item.name,
          onClick: () => setRootCategory(rootCategory === item.name ? null : item.name),
        }))}
      />

      <SidebarActionGroup
        actions={canEdit ? [
          {
            key: "create-root",
            label: t("library.add"),
            onClick: () => requireLogin(() => setRootRoute({ page: "new", abbr: null })),
          },
          {
            key: "import-root",
            label: t("library.bulkImport"),
            onClick: () => requireLogin(() => setRootRoute({ page: "import", abbr: null })),
          },
        ] : []}
      />
    </>
  );
}
