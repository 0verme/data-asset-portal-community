import { expect, test } from "@playwright/test";
import { observeLocaleSwitch } from "./fixtures/locale-switch";
import { mockManualCodeTableApi, openCodeTablePage } from "./fixtures/manual-code-tables";

const remote = process.env["VITE_API_MODE"] === "remote";
const viewport = { width: 1440, height: 900 };

test("Mock: an entry draft and its validation survive a language change", async ({ page }) => {
  test.skip(remote, "Uses the Mock code table catalog.");
  const switchLocale = await observeLocaleSwitch(page, false);
  await openCodeTablePage(page, viewport);
  await page.getByRole("button", { name: /^维度字典/ }).click();
  await expect(page.getByRole("button", { name: "清除样式筛选：维度字典" })).toBeVisible();
  await switchLocale("en-US", async () => {
    await expect(page.getByRole("button", { name: /^Dimension dictionary/, pressed: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Clear style filter: Dimension dictionary" })).toBeVisible();
    await expect(page.getByRole("row").filter({ hasText: "DIM_MEMBER_LEVEL" })).toContainText("会员等级字典");
  });
  const table = page.getByRole("row").filter({ hasText: "DIM_MEMBER_LEVEL" });
  await table.getByRole("button", { name: "Disable", exact: true }).click();
  const toggle = page.getByRole("alertdialog");
  await expect(toggle).toHaveAccessibleName("Disable");
  await switchLocale("zh-CN", async () => {
    await expect(toggle).toHaveAccessibleName("禁用");
    await expect(toggle).toContainText("会员等级字典");
  }, { modalOpen: true });
  await toggle.getByRole("button", { name: "取消", exact: true }).click();
  await expect(page.getByRole("button", { name: /^维度字典/, pressed: true })).toBeVisible();
  await table.getByRole("button", { name: "查看" }).click();
  await page.getByRole("button", { name: "新增条目" }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("条目名称", { exact: true }).fill("等级 XL / ００１");
  await dialog.getByRole("button", { name: "创建条目" }).click();
  await expect(dialog.getByLabel("条目编码", { exact: true })).toHaveAttribute("aria-invalid", "true");

  await switchLocale("en-US", async () => {
    await expect(dialog).toHaveAccessibleName("New code entry");
    await expect(dialog.getByLabel("Entry code", { exact: true })).toHaveAccessibleDescription(/Entry codes must start with a letter/);
    await expect(dialog.getByLabel("Entry name", { exact: true })).toHaveValue("等级 XL / ００１");
    await expect(dialog.getByLabel("Entry status", { exact: true })).toContainText("Enabled");
  }, { modalOpen: true });
  await dialog.getByLabel("Entry code", { exact: true }).fill("LEVEL_XL");
  await dialog.getByRole("button", { name: "Create entry" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("row").filter({ hasText: "LEVEL_XL" })).toContainText("等级 XL / ００１");
});

test("Remote: field errors change language in place and retry preserves the PUT payload", async ({ page }) => {
  test.skip(!remote, "Uses a Remote HTTP fixture.");
  const item = { id: "42", tableCode: "DIM_TEST", tableName: "等级 XL / ００１", style: "enum",
    owner: "数据组", remark: "维护备注", status: "enabled", updatedAt: "2026-10-29 08:00:00" };
  const api = await mockManualCodeTableApi(page, (_path, _method, _payload, count) => count === 1 ? {
    status: 422, payload: { error: { details: [{ field: "tableName", message: "private diagnostic" }] } },
  } : null, [item]);
  const switchLocale = await observeLocaleSwitch(page, true);
  await openCodeTablePage(page, viewport);
  await page.getByRole("row").filter({ hasText: "DIM_TEST" }).getByRole("button", { name: "编辑" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "保存修改" }).click();
  await expect(dialog.getByLabel("表名称", { exact: true })).toHaveAccessibleDescription("服务端校验未通过，请检查此字段。");
  await page.waitForLoadState("networkidle");
  await switchLocale("en-US", async () => {
    await expect(dialog).toHaveAccessibleName("Edit code table");
    await expect(dialog.getByLabel("Table name", { exact: true })).toHaveValue(item.tableName);
    await expect(dialog.getByLabel("Table name", { exact: true })).toHaveAccessibleDescription("Server validation failed. Check this field.");
    await expect(dialog.getByLabel("Table style", { exact: true })).toContainText("Standard enumeration");
    await expect(dialog).not.toContainText("private diagnostic");
  }, { modalOpen: true });

  await dialog.getByRole("button", { name: "Delete code table" }).click();
  const confirm = page.getByRole("alertdialog");
  await confirm.getByRole("textbox").fill("DIM_");
  await switchLocale("zh-CN", async () => {
    await expect(confirm.getByLabel("请输入表编码二次确认")).toHaveValue("DIM_");
    await expect(confirm.getByRole("button", { name: "确认删除" })).toBeDisabled();
    await expect(confirm).toContainText("删除后该码表的表级登记信息将不可恢复。");
  }, { modalOpen: true });
  await confirm.getByRole("button", { name: "取消" }).click();
  await dialog.getByRole("button", { name: "保存修改" }).click();
  await expect(dialog).toBeHidden();
  const expected = { path: "/manual-code-tables/42", method: "PUT", payload: {
    tableCode: item.tableCode, tableName: item.tableName, owner: item.owner, remark: item.remark, style: "enum", status: "enabled",
  } };
  expect(api.saves).toEqual([expected, expected]);
});
