import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin" }));
  });
});

test("Mock: an unlinked to-do goes through review, rejection, deletion and recovery with paged history", async ({ page }) => {
  await page.goto("/governance-todos?lang=zh-CN");
  const title = "复核门店营业日期";
  const detail = page.getByRole("dialog", { name: "待办详情" });
  async function transition(action: string, reason?: string, resolution?: string) {
    await detail.getByRole("button", { name: action, exact: true }).click();
    const prompt = page.getByRole("alertdialog", { name: action });
    const confirm = prompt.getByRole("button", { name: action, exact: true });
    if (reason) {
      await confirm.click();
      await expect(prompt.getByText("请填写操作原因")).toBeVisible();
      await prompt.getByRole("textbox", { name: "操作原因" }).fill(reason);
    }
    if (resolution) await prompt.getByRole("textbox", { name: "整改说明" }).fill(resolution);
    await confirm.click();
    await expect(prompt).toHaveCount(0);
  }

  await expect(page.locator(".todo-table tbody tr").first()).toBeVisible();
  await page.screenshot({ path: test.info().outputPath("governance-list.png"), animations: "disabled" });
  await page.getByRole("button", { name: "新增待办" }).click();
  const editor = page.getByRole("dialog", { name: "新增待办" });
  await editor.getByRole("textbox", { name: "标题" }).fill(title);
  await editor.getByLabel("截止日期").fill("2020-03-10");
  await editor.getByRole("button", { name: "保存" }).click();
  await expect(detail.getByText("无关联资产")).toBeVisible();
  await expect(detail.getByText(/已逾期/)).toBeVisible();
  await transition("开始处理");
  await transition("提交复核", undefined, "已核对交易时间");
  await transition("退回", "需要补充时区");
  await transition("提交复核", undefined, "已补充当地时区");
  await transition("确认完成");
  await expect(detail.locator(".todo-detail > .todo-row").first()).toContainText("已完成");
  await expect(detail.getByText(/已逾期/)).toHaveCount(0);
  await page.screenshot({ path: test.info().outputPath("governance-review.png"), animations: "disabled" });
  await transition("重新打开", "补充检查");
  await transition("忽略", "重复登记");
  await transition("重新打开", "门店范围不同");
  await transition("删除", "已归档");
  await page.getByRole("tab", { name: /回收站/ }).click();
  await page.getByRole("button", { name: title, exact: true }).click();
  await expect(detail.getByRole("button", { name: "编辑" })).toHaveCount(0);
  await transition("恢复");
  await expect(detail.getByText("需要补充时区")).toBeVisible();
  await expect(detail.locator(".todo-history li")).toHaveCount(10);
  await detail.getByRole("button", { name: "下一页" }).click();
  await expect(detail.locator(".todo-history li")).toHaveCount(1);
  await expect(detail.locator(".todo-history summary")).toContainText("版本 1 ");
});

test("Mock: bulk edits on mobile preserve selection scope and export the filtered list", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/governance-todos?lang=en-US");
  const rows = page.locator(".todo-table tbody tr");
  await rows.nth(0).getByRole("checkbox").click();
  await rows.nth(1).getByRole("checkbox").click();
  await page.getByRole("button", { name: "Bulk edit" }).click();
  const bulk = page.getByRole("dialog", { name: "Bulk edit" });
  await bulk.getByRole("checkbox", { name: "Assignee" }).click();
  await bulk.getByRole("button", { name: /Unassigned/ }).click();
  await page.locator(".todo-people").getByRole("button", { name: /admin/ }).click();
  await bulk.getByRole("combobox", { name: "Priority" }).click();
  await page.getByRole("option", { name: "Urgent" }).click();
  await bulk.getByRole("button", { name: "Apply changes" }).click();
  await expect(bulk).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Bulk edit" })).toBeDisabled();
  await page.getByRole("combobox", { name: "Priority" }).click();
  await page.getByRole("option", { name: "Urgent" }).click();
  await expect(rows).toHaveCount(3);
  await expect(rows.filter({ hasText: "admin" })).toHaveCount(3);
  await page.screenshot({ path: test.info().outputPath("governance-mobile.png"), animations: "disabled" });
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export CSV" }).click();
  const csv = await (await download).createReadStream();
  let content = "";
  for await (const chunk of csv) content += chunk.toString();
  expect(content.trim().split(/\r?\n/)).toHaveLength(4);
  expect(content.match(/urgent/g)).toHaveLength(3);
});

test("Mock: clear a filter or a selection without resetting the whole view", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1600, height: 960 });
  await page.goto("/governance-todos?lang=zh-CN");
  const rows = page.locator(".todo-table tbody tr");
  await expect(rows.first()).toBeVisible();
  await expect(rows.filter({ hasText: "核对销售额与净销售额的退款统计范围" }).locator(".todo-first-asset")).toHaveText("销售额");
  const before = await rows.count();
  await page.screenshot({ path: testInfo.outputPath("governance-board.png"), animations: "disabled" });
  await rows.first().getByRole("checkbox").click();
  await page.getByRole("button", { name: "取消选择" }).click();
  await expect(rows.first().getByRole("checkbox")).not.toBeChecked();
  await page.getByRole("combobox", { name: "优先级" }).click();
  await page.getByRole("option", { name: "紧急" }).click();
  await expect(rows.first()).toContainText("紧急");
  await page.getByRole("button", { name: "移除筛选 紧急" }).click();
  await expect(rows).toHaveCount(before);
});
