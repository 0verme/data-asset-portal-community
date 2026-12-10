import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const pagePath = fileURLToPath(new URL("./UserManagementPage.tsx", import.meta.url));

test("password reset uses a non-danger confirmation without exposing a password", async () => {
  const source = await readFile(pagePath, "utf8");

  assert.match(source, /title: t\("adminDirectory\.user\.resetTitle"\)/);
  assert.match(source, /content: t\("adminDirectory\.user\.resetHint"\)/);
  assert.match(source, /confirmText: t\("adminDirectory\.user\.confirmReset"\)/);
  assert.doesNotMatch(source, /tempPassword|新密码/);
});
