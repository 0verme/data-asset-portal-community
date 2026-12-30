import { useCallback } from "react";
import { useTranslation } from "react-i18next";
import type { SystemRoute } from "../../routing/types.ts";
import type { UseRoleModuleResult } from "../../hooks/useRoleModule.ts";
import type { UseSystemModuleResult } from "../../hooks/useSystemModule.ts";
import { Icon } from "../ui.tsx";
import { Button } from "../../ui/index.ts";
import { FormModal } from "../common/index.ts";
import { useRoleModule } from "../../hooks/useRoleModule.ts";
import { useSystemModule } from "../../hooks/useSystemModule.ts";
import { UserForm } from "./UserForm.tsx";
import { ParamForm } from "./ParamForm.tsx";
import { MenuForm } from "./MenuForm.tsx";
import { UserManagementPage } from "./UserManagementPage.tsx";
import { ParamDictPage } from "./ParamDictPage.tsx";
import { MenuManagementPage } from "./MenuManagementPage.tsx";
import { RoleForm, RoleManagementPage } from "./RoleManagementPage.tsx";

export interface SystemManagementPageProps {
  route: SystemRoute;
  query: string;
  canEdit: boolean;
  canViewRoles: boolean;
  requireLogin: (action?: () => void, permission?: string) => boolean;
  actionIntent?: string | undefined;
  onActionHandled: () => void;
}

export function SystemManagementPage({
  route,
  query,
  canEdit,
  canViewRoles,
  requireLogin,
  actionIntent,
  onActionHandled,
}: SystemManagementPageProps) {
  const { t } = useTranslation("common");
  // The global default gate checks asset writes. Directory-only operators can
  // maintain the system resources explicitly granted to their own account.
  const requireDirectoryWrite = useCallback<SystemManagementPageProps["requireLogin"]>((action, permission) => {
    if (!canEdit) return false;
    if (permission) return requireLogin(action, permission);
    if (route.page === "users") return requireLogin(action, "system:user:write");
    if (route.page === "param-dicts") return requireLogin(action, "system:param:write");
    return false;
  }, [canEdit, requireLogin, route.page]);
  const systemModule: UseSystemModuleResult = useSystemModule({
    page: route.page, query, requireLogin: requireDirectoryWrite, actionIntent, onActionHandled,
  });
  const {
    loading,
    error,
    users,
    usersTotal,
    userPage,
    userPageSize,
    setUserPage,
    setUserPageSize,
    categories,
    items,
    itemsTotal,
    itemPage,
    itemPageSize,
    setItemPage,
    setItemPageSize,
    menus,
    menusTotal,
    menuPage,
    menuPageSize,
    setMenuPage,
    setMenuPageSize,
    selectedCategoryCode,
    pickCategory,
    userModal,
    setUserModal,
    paramModal,
    setParamModal,
    menuModal,
    setMenuModal,
    userForm,
    setUserForm,
    paramForm,
    setParamForm,
    menuForm,
    setMenuForm,
    userErrors,
    paramErrors,
    menuErrors,
    userErrorFocusRevision,
    paramErrorFocusRevision,
    menuErrorFocusRevision,
    clearUserFieldError,
    clearParamFieldError,
    clearMenuFieldError,
    loadAll,
    openNewUser,
    openEditUser,
    openNewParam,
    openEditParam,
    openNewMenu,
    openEditMenu,
    handleSubmitUser,
    handleSubmitParam,
    handleSubmitMenu,
    handleResetPassword,
    handleChangeUserStatus,
    handleChangeParamStatus,
    handleChangeMenuStatus,
    handleMoveMenu,
    handleDeleteUser,
    handleDeleteParam,
    handleDeleteMenu,
  } = systemModule;
  const roleModule: UseRoleModuleResult = useRoleModule({
    active: route.page === "roles",
    query,
    requireLogin,
    actionIntent,
    onActionHandled,
  });

  if (loading || (route.page === "roles" && roleModule.loading)) {
    return (
      <div className="state-card" role="status" aria-live="polite">
        <div className="state-spinner" aria-hidden="true"></div>
        <h4>{t("systemManagement.loadingTitle")}</h4>
        <p>{t("systemManagement.loadingDescription")}</p>
      </div>
    );
  }

  if (error || (route.page === "roles" && roleModule.error)) {
    return (
      <div className="state-card state-card-error" role="alert">
        <div className="ec"><Icon name="inbox" size={24} /></div>
        <h4>{t("systemManagement.loadFailedTitle")}</h4>
        <p>{error || roleModule.error}</p>
        <Button className="btn state-btn" variant="secondary" type="button" onClick={route.page === "roles" ? () => void roleModule.load() : () => void loadAll()}>{t("shared.reload")}</Button>
      </div>
    );
  }

  return (
    <>
      {route.page === "roles" ? (
        <RoleManagementPage
          roles={roleModule.roles}
          total={roleModule.total}
          page={roleModule.page}
          pageSize={roleModule.pageSize}
          onPageChange={roleModule.setPage}
          onPageSizeChange={(nextSize) => { roleModule.setPage(1); roleModule.setPageSize(nextSize); }}
          permissions={roleModule.permissions}
          query={query}
          canEdit={canEdit}
          onNew={roleModule.openNew}
          onEdit={roleModule.openEdit}
          onDelete={roleModule.remove}
          deletingRoleCode={roleModule.deletingRoleCode}
        />
      ) : route.page === "menus" ? (
        <MenuManagementPage menus={menus} total={menusTotal} page={menuPage} pageSize={menuPageSize} onPageChange={setMenuPage} onPageSizeChange={(nextSize) => { setMenuPage(1); setMenuPageSize(nextSize); }} query={query} canEdit={canEdit} onNew={openNewMenu} onEdit={openEditMenu} onChangeStatus={handleChangeMenuStatus} onMove={handleMoveMenu} />
      ) : route.page === "param-dicts" ? (
        <ParamDictPage categories={categories} items={items} total={itemsTotal} page={itemPage} pageSize={itemPageSize} onPageChange={setItemPage} onPageSizeChange={(nextSize) => { setItemPage(1); setItemPageSize(nextSize); }} selectedCategoryCode={selectedCategoryCode} query={query} canEdit={canEdit} onPickCategory={pickCategory} onNew={openNewParam} onEdit={openEditParam} onChangeStatus={handleChangeParamStatus} />
      ) : (
        <UserManagementPage users={users} total={usersTotal} page={userPage} pageSize={userPageSize} onPageChange={setUserPage} onPageSizeChange={(nextSize) => { setUserPage(1); setUserPageSize(nextSize); }} query={query} canEdit={canEdit} onNew={openNewUser} onEdit={openEditUser} onResetPassword={handleResetPassword} onChangeStatus={handleChangeUserStatus} />
      )}

      <FormModal
        open={canEdit && route.page === "users" && userModal.open}
        title={t(userModal.mode === "edit" ? "systemFeedback.dialog.editUser" : "systemManagement.newUser")}
        subtitle={userModal.mode === "edit" ? t("systemFeedback.dialog.editing", { name: userModal.initial?.username || "-" }) : t("systemFeedback.dialog.newUser")}
        icon="user"
        onClose={() => !userModal.busy && setUserModal({ open: false, mode: "new", initial: null, busy: false })}
        onSubmit={handleSubmitUser}
        submitText={t(userModal.mode === "edit" ? "systemFeedback.dialog.save" : "systemFeedback.dialog.create")}
        busy={userModal.busy}
      >
        <UserForm form={userForm} setForm={setUserForm} canViewRoles={canViewRoles && userModal.open && route.page === "users"} errors={userErrors} focusRevision={userErrorFocusRevision} onFieldChange={clearUserFieldError} mode={userModal.mode} initial={userModal.initial} onDelete={handleDeleteUser} />
      </FormModal>

      <FormModal
        open={canEdit && route.page === "roles" && roleModule.modal.open}
        title={t(roleModule.modal.mode === "edit" ? "systemFeedback.dialog.editRole" : "systemManagement.newRole")}
        subtitle={roleModule.modal.mode === "edit" ? t("systemFeedback.dialog.editing", { name: roleModule.modal.initial?.roleCode || "-" }) : t("systemFeedback.dialog.newRole")}
        icon="shield"
        onClose={() => !roleModule.modal.busy && roleModule.setModal({ open: false, mode: "new", initial: null, busy: false })}
        onSubmit={roleModule.submit}
        submitText={t(roleModule.modal.mode === "edit" ? "systemFeedback.dialog.save" : "systemFeedback.dialog.create")}
        busy={roleModule.modal.busy}
      >
        <RoleForm form={roleModule.form} setForm={roleModule.setForm} permissions={roleModule.permissions} errors={roleModule.errors} focusRevision={roleModule.errorFocusRevision} onFieldChange={roleModule.clearFieldError} mode={roleModule.modal.mode} initial={roleModule.modal.initial} onDelete={roleModule.remove} />
      </FormModal>

      <FormModal
        open={canEdit && route.page === "param-dicts" && paramModal.open}
        title={t(paramModal.mode === "edit" ? "systemFeedback.dialog.editParam" : "systemManagement.newParam")}
        subtitle={paramModal.mode === "edit" ? t("systemFeedback.dialog.editing", { name: paramModal.initial?.code || "-" }) : t("systemFeedback.dialog.newParam")}
        icon="book"
        onClose={() => !paramModal.busy && setParamModal({ open: false, mode: "new", initial: null, busy: false })}
        onSubmit={handleSubmitParam}
        submitText={t(paramModal.mode === "edit" ? "systemFeedback.dialog.save" : "systemFeedback.dialog.create")}
        busy={paramModal.busy}
      >
        <ParamForm form={paramForm} categories={categories} setForm={setParamForm} errors={paramErrors} focusRevision={paramErrorFocusRevision} onFieldChange={clearParamFieldError} mode={paramModal.mode} initial={paramModal.initial} onDelete={handleDeleteParam} />
      </FormModal>

      <FormModal
        open={route.page === "menus" && canEdit && menuModal.open}
        title={t(menuModal.mode === "edit" ? "systemFeedback.dialog.editMenu" : "systemManagement.newMenu")}
        subtitle={menuModal.mode === "edit" ? t("systemFeedback.dialog.editing", { name: menuModal.initial?.name || "-" }) : t("systemFeedback.dialog.newMenu")}
        icon="layers"
        onClose={() => !menuModal.busy && setMenuModal({ open: false, mode: "new", initial: null, busy: false })}
        onSubmit={handleSubmitMenu}
        submitText={t(menuModal.mode === "edit" ? "systemFeedback.dialog.save" : "systemFeedback.dialog.create")}
        busy={menuModal.busy}
      >
        <MenuForm form={menuForm} setForm={setMenuForm} errors={menuErrors} focusRevision={menuErrorFocusRevision} onFieldChange={clearMenuFieldError} mode={menuModal.mode} initial={menuModal.initial} onDelete={handleDeleteMenu} />
      </FormModal>
    </>
  );
}
