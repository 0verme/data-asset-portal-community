import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import test from "node:test";

const here = fileURLToPath(new URL(".", import.meta.url));
const readSource = (name: string) => readFile(`${here}/${name}`, "utf8");

test("role management consumes role and permission APIs", async () => {
  const [api, hook, page] = await Promise.all([
    readFile(`${here}/../../api/systemRoles.ts`, "utf8"),
    readFile(`${here}/../../hooks/useRoleModule.ts`, "utf8"),
    readFile(`${here}/RoleManagementPage.tsx`, "utf8"),
  ]);
  assert.match(api, /\/system\/roles/);
  assert.match(api, /getRolesPage/);
  assert.match(api, /\/system\/permissions/);
  assert.match(api, /assignableOnly/);
  assert.match(api, /getRoleAssignablePermissions/);
  assert.match(api, /Built-in role cannot be deleted/);
  assert.match(api, /method:\s*["']DELETE["']/);
  assert.match(hook, /getRoleAssignablePermissions/);
  assert.match(hook, /getRolesPage/);
  assert.match(hook, /normalizeRolePermissionCodes/);
  assert.match(hook, /system:role:write/);
  assert.match(hook, /deleteRole\(code\)/);
  assert.match(page, /!role\.builtin/);
  assert.match(page, /assignablePermissions/);
  assert.match(page, /permissionCodes/);
});

test("role form hides public permissions and explains inherited read access", async () => {
  const source = await readSource("RoleManagementPage.tsx");
  assert.match(source, /isPublicPermission/);
  assert.match(source, /t\("adminDirectory\.role\.selected", \{ number: selected\.size \}\)/);
  assert.match(source, /t\("adminDirectory\.role\.publicHint"\)/);
});

test("custom role rows expose a confirmed delete action while builtin rows do not", async () => {
  const page = await readSource("RoleManagementPage.tsx");
  assert.match(page, /function requestRoleDeletion/);
  assert.match(page, /title: t\("adminDirectory\.role\.delete"\)/);
  assert.match(page, /t\("adminDirectory\.role\.unassignCheck"\)/);
  assert.match(page, /extraActions=\{\s*canEdit && !role\.builtin\s*\?/);
  assert.match(page, /label: t\("adminDirectory\.delete"\)/);
  assert.match(
    page,
    /onClick:\s*\(\)\s*=>\s*requestRoleDeletion\(role, onDelete\)/,
  );
  assert.match(page, /confirmKeyword: role\.roleCode/);
});

test("role deletion refreshes state, reports success, and preserves backend errors", async () => {
  const [hook, systemPage] = await Promise.all([
    readFile(`${here}/../../hooks/useRoleModule.ts`, "utf8"),
    readFile(`${here}/SystemManagementPage.tsx`, "utf8"),
  ]);
  assert.match(hook, /setDeletingRoleCode/);
  assert.match(hook, /setRoles\(\(current\) => current\.filter/);
  assert.match(hook, /const queryRef = React\.useRef\(query\)/);
  assert.match(hook, /const pageRef = React\.useRef\(page\)/);
  assert.match(hook, /const pageSizeRef = React\.useRef\(pageSize\)/);
  assert.match(hook, /const requestedQuery = queryRef\.current/);
  assert.match(hook, /const requestedPage = pageRef\.current/);
  assert.match(hook, /const requestedPageSize = pageSizeRef\.current/);
  assert.match(hook, /\[active, load, page, pageSize, query\]/);
  assert.match(hook, /await load\(\)/);
  assert.match(hook, /toast\.success\(i18n\.t\('adminDirectory\.role\.deleted', \{ name: role\?\.name \|\| code \}/);
  assert.match(hook, /toast\.error\(getErrorMessage\(nextError/);
  assert.match(hook, /throw nextError/);
  assert.match(systemPage, /onDelete=\{roleModule\.remove\}/);
  assert.match(systemPage, /deletingRoleCode=\{roleModule\.deletingRoleCode\}/);
});

test("role route is addressable without changing the public module registry", async () => {
  const source = await readFile(`${here}/../../routing/location.ts`, "utf8");
  assert.match(source, /segments\[1\] === "roles"/);
  assert.match(source, /system-management\/roles/);
});

test("user form exposes custom roles while preserving builtin fallback", async () => {
  const source = await readSource("UserForm.tsx");
  assert.match(source, /roleOptions[^=]*= canViewRoles \? choices\.items/);
  assert.match(source, /roleCode: "admin"/);
  assert.match(source, /roleCode: "maintainer"/);
  assert.match(source, /role\.roleCode/);
  assert.match(source, /role\.enabled !== "disabled"/);
});
