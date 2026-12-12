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

import { useState } from "react";
import { useTranslation } from "react-i18next";
import type { UseRootModuleResult } from "../../hooks/useRootModule.ts";
import type { RootRoute } from "../../routing/types.ts";
import { pushModuleNavigationState } from "../../routing/navigation.ts";
import { RootDetail, RootEditor, RootImport, RootLibrary } from "../RootPages.tsx";
import { Icon } from "../ui.tsx";
import { EmptyState, ErrorState, LoadingState } from "../common/index.ts";

type RequireLogin = (action?: () => void, permission?: string) => boolean;

export interface RootViewProps {
  root: UseRootModuleResult;
  query: string;
  setQuery: (query: string) => void;
  requireLogin: RequireLogin;
  rootRoute: RootRoute;
  setRootRoute: (route: RootRoute) => void;
  canEdit?: boolean | undefined;
}

export function RootView({
  root,
  query,
  setQuery,
  requireLogin,
  rootRoute,
  setRootRoute,
  canEdit = false,
}: RootViewProps) {
  const { t } = useTranslation("dictionary");
  // The library unmounts while a category or page is loading.
  const [countsOpen, setCountsOpen] = useState(false);
  const {
    rootCategories = [],
    rootTotal,
    rootGlobalTotal,
    rootPage,
    rootPageSize,
    setRootPage,
    setRootPageSize,
    rootLoading,
    rootError,
    loadRootData,
    rootCategory,
    setRootCategory,
    rootBack,
    handleSaveRoot,
    handleDeleteRoot,
    handleImportRoots,
    filteredRoots = [],
    currentRoot,
    rootAbbrs,
    rootImportCandidates,
    rootImportLoading,
    rootImportError,
    loadRootImportCandidates,
    rootDetailLoading,
    rootDetailError,
    loadRootDetail,
  } = root;

  if (rootRoute.page === "library" && rootLoading) {
    return (
      <LoadingState title={t("module.libraryLoading")} desc={t("module.libraryLoadingDescription")} />
    );
  }
  if (rootRoute.page === "library" && rootError) {
    return (
      <ErrorState
        title={t("module.libraryError")}
        desc={rootError}
        onRetry={() => loadRootData()}
      />
    );
  }
  if (!canEdit && rootRoute.page !== "library" && rootRoute.page !== "detail") {
    return (
      <div className="state-card" role="status">
        <h4>{t("module.accessTitle")}</h4>
        <p>{t("module.accessDescription")}</p>
      </div>
    );
  }
  if (rootRoute.page === "library") {
    return (
      <RootLibrary
        roots={filteredRoots}
        total={rootTotal}
        globalTotal={rootGlobalTotal}
        page={rootPage}
        pageSize={rootPageSize}
        onPageChange={setRootPage}
        onPageSizeChange={setRootPageSize}
        query={query}
        activeCategory={rootCategory}
        countsOpen={countsOpen}
        onCountsOpenChange={setCountsOpen}
        categories={rootCategories}
        onSetCategory={setRootCategory}
        canEdit={canEdit}
        onView={(abbr) => {
          pushModuleNavigationState("root", {
            query,
            rootRoute,
            rootCategory,
          });
          setRootRoute({ page: "detail", abbr });
        }}
        onEdit={
          canEdit
            ? (abbr) =>
                requireLogin(() => {
                  pushModuleNavigationState("root", {
                    query,
                    rootRoute,
                    rootCategory,
                  });
                  setRootRoute({ page: "edit", abbr });
                }, "root:write")
            : () => undefined
        }
        onNew={
          canEdit
            ? () =>
                requireLogin(() => {
                  pushModuleNavigationState("root", {
                    query,
                    rootRoute,
                    rootCategory,
                  });
                  setRootRoute({ page: "new", abbr: null });
                }, "root:write")
            : () => undefined
        }
        onImport={
          canEdit
            ? () =>
                requireLogin(() => {
                  pushModuleNavigationState("root", {
                    query,
                    rootRoute,
                    rootCategory,
                  });
                  setRootRoute({ page: "import", abbr: null });
                }, "root:write")
            : () => undefined
        }
        onClearQuery={() => setQuery("")}
      />
    );
  }
  if ((rootRoute.page === "edit" || rootRoute.page === "detail") && rootDetailLoading) {
    return <LoadingState title={t("module.detailLoading")} desc={t("module.detailLoadingDescription")} />;
  }
  if ((rootRoute.page === "edit" || rootRoute.page === "detail") && rootDetailError) {
    return <ErrorState title={t("module.detailError")} desc={rootDetailError} onRetry={loadRootDetail} />;
  }
  if (rootRoute.page === "import" && rootImportLoading) {
    return <LoadingState title={t("module.importLoading")} desc={t("module.importLoadingDescription")} />;
  }
  if (rootRoute.page === "import" && rootImportError) {
    return <ErrorState title={t("module.importError")} desc={rootImportError} onRetry={loadRootImportCandidates} />;
  }
  if (rootRoute.page === "new") {
    return (
      <RootEditor
        mode="new"
        initial={null}
        categories={rootCategories}
        existingAbbrs={rootAbbrs}
        onSave={handleSaveRoot}
        onCancel={rootBack}
      />
    );
  }
  if (rootRoute.page === "edit" && currentRoot) {
    return (
      <RootEditor
        mode="edit"
        initial={currentRoot}
        categories={rootCategories}
        existingAbbrs={rootAbbrs}
        onSave={handleSaveRoot}
        onCancel={rootBack}
        onDelete={handleDeleteRoot}
      />
    );
  }
  if (rootRoute.page === "detail" && currentRoot) {
    return (
      <RootDetail
        item={currentRoot}
        canEdit={canEdit}
        onBack={rootBack}
        onEdit={() => requireLogin(
          () => setRootRoute({ page: "edit", abbr: currentRoot.abbr }),
          "root:write",
        )}
      />
    );
  }
  if (rootRoute.page === "import") {
    return (
      <RootImport
        roots={rootImportCandidates}
        categories={rootCategories}
        onBack={rootBack}
        onCommit={handleImportRoots}
      />
    );
  }
  if ((rootRoute.page === "edit" || rootRoute.page === "detail") && !currentRoot) {
    return (
      <EmptyState
        title={t("module.notFound")}
        desc={t("module.notFoundDescription")}
        actionText={t("module.backToLibrary")}
        onAction={rootBack}
      />
    );
  }
  return (
    <div className="empty">
      <div className="ec">
        <Icon name="inbox" size={26} />
      </div>
      <h4>{t("module.pageNotFound")}</h4>
    </div>
  );
}
