import assert from "node:assert/strict";
import test from "node:test";

import {
  getEffectivePermissions,
  hasAnyPermission,
  hasPermission,
  MOCK_ROLE_PERMISSIONS,
  normalizePermissions,
  normalizeRolePermissionCodes,
  PUBLIC_PERMISSION_CODES,
} from "./permissions.ts";

test("normalizePermissions keeps registered codes sorted and unique", () => {
  assert.deepEqual(
    normalizePermissions(["indicator:write", "asset:read", "indicator:write", "unknown:write"]),
    ["asset:read", "indicator:write"],
  );
});

test("hasPermission is the single permission predicate", () => {
  const auth = { role: "indicator-maintainer", permissions: getEffectivePermissions(["indicator:read", "operation_log:read"]) };
  assert.equal(hasPermission(auth, "indicator:read"), true);
  assert.equal(hasPermission(auth, "asset:read"), true);
  assert.equal(hasPermission(auth, "indicator:write"), false);
  assert.equal(hasAnyPermission(auth, ["system:user:write", "operation_log:read"]), true);
});

test("public permissions are inherited while role payloads keep only deltas", () => {
  const effective = getEffectivePermissions(["asset:write"]);
  const publicPermissions = new Set<string>(PUBLIC_PERMISSION_CODES);
  assert.deepEqual(effective.filter((code) => publicPermissions.has(code)), [...PUBLIC_PERMISSION_CODES].sort());
  assert.deepEqual(normalizeRolePermissionCodes(["asset:read", "asset:write"]), ["asset:write"]);
});

test("mock built-in maps remain deterministic while remote state stays explicit", () => {
  assert.equal(MOCK_ROLE_PERMISSIONS.admin.includes("system:user:write"), true);
  const maintainerPermissions: readonly string[] = MOCK_ROLE_PERMISSIONS.maintainer;
  assert.equal(maintainerPermissions.includes("system:user:write"), false);
  assert.equal(maintainerPermissions.includes("asset:read"), false);
  const guest = { permissions: getEffectivePermissions([]) };
  assert.equal(hasPermission(guest, "asset:read"), true);
  assert.equal(hasPermission(guest, "asset:write"), false);
});

test("mapping reference writes use the current remote grant", () => {
  assert.equal(hasPermission({ permissions: normalizePermissions(["field_mapping:write"]) }, "field_mapping:write"), true);
  assert.equal(hasPermission({ permissions: getEffectivePermissions([]) }, "field_mapping:write"), false);
});

test("governance grants are incremental and bulk, delete and export are independent", () => {
  const permissions = ["governance_todo:read", "governance_todo:write",
    "governance_todo:delete:write", "governance_todo:batch:write", "governance_todo:export:read"];
  const granted = (role: readonly string[]) => permissions.filter((code) => hasPermission({ permissions: role }, code));
  assert.deepEqual(granted(getEffectivePermissions([])), []);
  assert.deepEqual(granted(MOCK_ROLE_PERMISSIONS.maintainer), permissions.slice(0, 2));
  assert.deepEqual(granted(MOCK_ROLE_PERMISSIONS.admin), permissions);
  assert.deepEqual(granted(normalizeRolePermissionCodes(permissions)), permissions);
});
