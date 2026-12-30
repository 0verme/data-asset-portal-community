import { expect, test } from "@playwright/test";

test("a field deep link, populated risk and edit round trip retain the asset identity", async ({ page, browserName }, info) => {
  test.skip(process.env["VITE_API_MODE"] !== "remote", "Uses intercepted HTTP responses.");
  const table = {
    assetId: 42, name: "order_items", schema: "commerce", cn: "Order items",
    domain: "Commerce", layer: "DWD", owner: "Warehouse team", fieldCount: 1,
    fields: [{ fieldId: 99, name: "order_id", cn: "Order identifier", type: "BIGINT", pk: true, nullable: false }],
    assetRisks: [{ severity: "warning", risk_source: "manual", rule_name: "Missing retention policy",
      rule_code: "RETENTION", asset_name: "commerce.order_items", message: "Retention period is missing." }],
  };
  const admin = { role: "admin", user: "reviewer", permissions: ["asset:read", "asset:write"] };
  let saveAttempts = 0;
  let failDDL = false;
  let failDetail = false;
  let removed = false;
  let ddl = "CREATE TABLE commerce.order_items (order_id BIGINT);";
  const requests: string[] = [];
  page.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith("/api/")) requests.push(`${request.method()} ${path}`);
  });
  await page.addInitScript((auth) => {
    localStorage.setItem("dap-language", "en-US");
    localStorage.setItem("dap_auth", JSON.stringify(auth));
  }, admin);
  await page.route(/^https?:\/\/[^/]+\/api\//, async (route) => {
    const path = new URL(route.request().url()).pathname;
    switch (path) {
      case "/api/auth/me": return route.fulfill({ json: { data: admin } });
      case "/api/system/menus": return route.fulfill({ json: { items: [{
        id: "1", code: "dwm", name: "数据仓库", path: "/data-warehouse", icon: "database",
        order: 1, status: "enabled", adminOnly: false, navPlacement: "primary",
      }] } });
      case "/api/public-catalog/config": return route.fulfill({ json: { profile: "internal", exportEnabled: false } });
      case "/api/assets/tables/order_items":
        // After loading a legacy bookmark, the name may be recycled.
        if (route.request().method() !== "GET") return route.fulfill({ status: 409, json: {} });
        return route.fulfill({ json: { data: table } });
      case "/api/assets/42":
        if (route.request().method() === "DELETE") {
          removed = true;
          return route.fulfill({ json: { ok: true } });
        }
        if (failDetail) return route.fulfill({ status: 503, json: { message: "Detail unavailable." } });
        if (route.request().method() === "PUT") {
          saveAttempts++;
          if (saveAttempts === 1) return route.fulfill({ status: 409, json: { message: "Please retry the update." } });
          const body = route.request().postDataJSON();
          expect(body.name).toBe(table.name);
          expect(body.domain).toBe("Commerce");
          expect(body.schema).toBe("commerce");
          if (saveAttempts === 3) return route.fulfill({ json: { data: { ...table, assetId: 43 } } });
          table.owner = body.owner;
          // Older servers may omit the ID in the update response.
          return route.fulfill({ json: { data: { ...table, assetId: null } } });
        }
        return route.fulfill({ json: { data: table } });
      case "/api/assets/42/ddl":
        if (failDDL) return route.fulfill({ status: 503, json: { message: "Statement unavailable." } });
        return route.fulfill({ json: { ddl } });
      case "/api/system/public-config": return route.fulfill({ json: { data: { site: { display_name: "DAP" } } } });
      case "/api/assets/domains": return route.fulfill({ json: { items: [{ name: "Commerce", count: 1 }] } });
      case "/api/assets/layers": return route.fulfill({ json: { items: [{ code: "DWD", cn: "Curated detail", count: 1 }] } });
      case "/api/assets/tables": return route.fulfill({
        json: removed ? { items: [], total: 0 } : { items: [table], total: 1 },
      });
      default: return route.fulfill({ json: { items: [] } });
    }
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/data-warehouse/order_items?assetId=42&fieldId=99");
  await expect(page.locator("#asset-field-99")).toBeFocused();
  const ddlRequests = () => requests.filter(path => path.endsWith("/ddl"));
  expect(ddlRequests()).toEqual([]);
  expect(requests).not.toContain("GET /api/assets/tables");
  expect(requests.filter(path => path === "GET /api/assets/42")).toHaveLength(1);
  const risk = page.getByRole("region", { name: "Asset risks" });
  await expect(risk).toContainText("Missing retention policy");
  await expect(risk).toContainText("Warning");
  await expect(risk).toContainText("Manual");
  await page.screenshot({ path: info.outputPath("warehouse-risk-field-link.png") });
  const field = page.locator("#asset-field-99");
  const detailUrl = page.url();
  const switchRequestIndex = requests.length;
  await page.getByRole("button", { name: "Switch language to Chinese" }).click();
  await expect(page.getByRole("region", { name: "资产风险" })).toContainText("Missing retention policy");
  await expect(field).toHaveAttribute("aria-current", "true");
  await expect(field).toContainText("Order identifier");
  await expect(field).toContainText("主键");
  await expect(field).toContainText("非空");
  await expect(page.getByRole("region", { name: "字段信息" })).toBeVisible();
  await expect(page).toHaveURL(detailUrl);
  await page.locator('button[data-locale-target="en-US"]:visible').click();
  await expect(risk).toContainText("Warning");
  expect(requests.slice(switchRequestIndex).filter(request => request !== "GET /api/system/public-config")).toEqual([]);
  await page.setViewportSize({ width: 390, height: 844 });
  const filter = page.getByRole("textbox", { name: "Filter fields in this table" });
  const fields = page.locator(".field-table-scroll");
  await filter.focus();
  await page.keyboard.press(browserName === "webkit" && process.platform === "darwin" ? "Alt+Tab" : "Tab");
  await expect(fields).toBeFocused();
  await expect(fields).toHaveRole("region");
  await expect(fields).toHaveAccessibleName("Fields");
  await expect(field).toContainText("PK");
  await expect(field).toContainText("NOT NULL");
  // Give WebKit a nonzero key hold while focus is scrolling into view.
  await page.keyboard.press("ArrowRight", { delay: 100 });
  await expect.poll(() => fields.evaluate((element) => element.scrollLeft)).toBeGreaterThan(0);
  await expect(field).toHaveAttribute("aria-current", "true");
  await expect(page).toHaveURL(detailUrl);
  await page.setViewportSize({ width: 1440, height: 900 });
  await filter.fill("absent_field");
  await expect(page.locator(".asset-field-empty-row")).toHaveText("No fields match “absent_field”.");
  const readinessReads = () => requests.filter(path => path === "GET /api/portal/readiness");
  expect(readinessReads()).toHaveLength(1);
  failDetail = true;
  await page.getByRole("button", { name: "Edit table" }).click();
  await expect(page.getByText("Could not load the editor")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save", exact: true })).toHaveCount(0);
  failDetail = false;
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.locator(".editor-sub")).toHaveText("Current table: commerce.order_items");
  const owner = page.getByRole("textbox", { name: "Owner" });
  await owner.fill("Catalog team");
  const save = page.getByRole("button", { name: "Save", exact: true });
  await save.click();
  await expect(page.getByText("Please retry the update.", { exact: false }).first()).toBeVisible();
  await expect(owner).toHaveValue("Catalog team");
  await save.click();
  await expect(page).toHaveURL(/order_items\?[^#]*assetId=42/);
  await expect(page.locator(".asset-detail-page .dh-meta")).toContainText("Catalog team");
  expect(saveAttempts).toBe(2);
  await expect.poll(readinessReads).toHaveLength(2);
  expect(requests.filter(path => path === "GET /api/assets/tables")).toHaveLength(1);

  expect(ddlRequests()).toEqual([]);
  const details = requests.filter(path => path === "GET /api/assets/42").length;
  failDDL = true;
  await page.getByRole("tab", { name: "Create statement" }).click();
  await expect(page.getByText("Could not load the create statement")).toBeVisible();
  await expect(risk).toContainText("Missing retention policy");
  failDDL = false;
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(page.locator(".ddl-code")).toHaveText(ddl);
  await page.getByRole("tab", { name: "Fields" }).click();
  await expect(page.locator(".field-table-scroll")).toBeVisible();
  await page.getByRole("tab", { name: "Create statement" }).click();
  await expect(page.locator(".ddl-code")).toHaveText(ddl);
  expect(ddlRequests()).toEqual(["GET /api/assets/42/ddl", "GET /api/assets/42/ddl"]);
  expect(requests.filter(path => path === "GET /api/assets/42")).toHaveLength(details);

  // A read-only transition must not refetch the current page or the global
  // readiness aggregate. Writes still invalidate both.
  await page.goto("/data-warehouse?layout=list");
  const open = page.getByRole("button", { name: "Open table details: order_items" }).first();
  await expect(open).toBeVisible();
  const catalogReads = () => requests.filter(path => [
    "GET /api/assets/tables", "GET /api/portal/readiness", "GET /api/assets/domains", "GET /api/assets/layers",
  ].includes(path));
  await expect.poll(readinessReads).toHaveLength(3);
  const beforeDetail = catalogReads();
  await open.click();
  await expect(risk).toBeVisible();
  await page.getByRole("button", { name: "Edit table" }).click();
  await expect(owner).toHaveValue("Catalog team");
  expect(catalogReads()).toEqual(beforeDetail);
  await save.click();
  await expect(page.getByText("The saved table ID does not match. Refresh to check the result.", { exact: false }).first()).toBeVisible();
  await expect(owner).toBeVisible();
  expect(requests).not.toContain("GET /api/assets/43");
  expect(saveAttempts).toBe(3);
  for (const legacy of [false, true]) {
    if (legacy) {
      removed = false;
      await page.goto("/data-warehouse/order_items/edit");
      await expect(owner).toHaveValue("Catalog team");
      expect(requests).toContain("GET /api/assets/tables/order_items");
    }
    await page.getByRole("button", { name: "Delete table" }).click();
    const dialog = page.getByRole("alertdialog");
    await dialog.getByRole("textbox").fill(table.name);
    const beforeDelete = readinessReads().length;
    await dialog.getByRole("button", { name: "Confirm deletion" }).click();
    await expect.poll(() => requests.filter(path => path.startsWith("DELETE ")))
      .toEqual(Array(legacy ? 2 : 1).fill("DELETE /api/assets/42"));
    await expect(page.locator(".asset-page .page-sub b")).toHaveText("0");
    await expect.poll(readinessReads).toHaveLength(beforeDelete + 1);
    await expect(open).toHaveCount(0);
  }

  removed = false;
  ddl = "";
  await page.goto(detailUrl);
  await page.getByRole("tab", { name: "Create statement" }).click();
  await expect(page.getByText("No DDL is available for this table.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Copy DDL" })).toBeDisabled();
  const ddlUrl = page.url();
  await page.getByRole("button", { name: "Switch language to Chinese" }).click();
  await expect(page.getByText("此表暂无建表语句。")).toBeVisible();
  await expect(page.getByRole("tab", { name: "建表语句" })).toHaveAttribute("aria-selected", "true");
  await expect(page).toHaveURL(ddlUrl);
  expect(saveAttempts).toBe(3);
});

test("long domain names leave the layer and group count readable on mobile", async ({ page }) => {
  test.skip(process.env["VITE_API_MODE"] !== "remote", "Uses intercepted HTTP responses.");
  const domain = "CrossBorderRetailOrderFulfillmentAndPartnerInvoiceReconciliation";
  await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
  const table = {
    assetId: 42, name: "order_items", schema: "commerce", cn: "Order items",
    domain, layer: "DWD", owner: "Warehouse team", fieldCount: 0, fields: [],
  };
  await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
    switch (new URL(route.request().url()).pathname) {
      case "/api/auth/me": return route.fulfill({ status: 401, json: {} });
      case "/api/system/public-config": return route.fulfill({ json: { data: { site: { display_name: "DAP" } } } });
      case "/api/public-catalog/config": return route.fulfill({ json: { profile: "strict", exportEnabled: false } });
      case "/api/assets/tables": return route.fulfill({ json: { items: [table], total: 1 } });
      case "/api/assets/domains": return route.fulfill({ json: { items: [{ name: domain, count: 1 }] } });
      case "/api/assets/layers": return route.fulfill({ json: { items: [{ code: "DWD", cn: "Detail", count: 1 }] } });
      case "/api/assets/42": return route.fulfill({ json: { data: table } });
      case "/api/assets/42/ddl": return route.fulfill({ json: { ddl: "" } });
      default: return route.fulfill({ json: { items: [] } });
    }
  });
  await page.setViewportSize({ width: 390, height: 844 });
  for (const [path, selector, neighbor] of [
    ["?layout=list", ".mobile-card-table tbody tr", ".badge-layer"],
    ["?layout=card", ".tcard", ".badge-layer"],
    ["?layout=group", ".group-head", ".gcount"],
    ["/order_items?assetId=42", ".detail-head", ".badge-layer"],
  ] as const) {
    await page.goto(`/data-warehouse${path}`);
    const frame = page.locator(selector);
    const label = frame.getByText(domain, { exact: true });
    await expect(label).toBeVisible();
    await expect(frame.locator(neighbor)).toBeVisible();
    const { overflow, lines } = await label.evaluate((element, { selector, neighbor }) => {
      const box = element.closest(selector)!;
      const sibling = box.querySelector(neighbor)!;
      const text = document.createRange();
      text.selectNodeContents(sibling);
      const overflow = Math.max(
        element.scrollWidth - element.clientWidth, element.scrollHeight - element.clientHeight,
        box.scrollWidth - box.clientWidth, box.getBoundingClientRect().right - window.innerWidth,
        sibling.getBoundingClientRect().right - box.getBoundingClientRect().right,
      );
      return { overflow, lines: text.getClientRects().length };
    }, { selector, neighbor });
    expect.soft(overflow, path).toBeLessThanOrEqual(1);
    expect.soft(lines, path).toBe(1);
  }
});

test("a late create statement cannot replace one for the same name in a different schema", async ({ page }) => {
  test.skip(process.env["VITE_API_MODE"] !== "remote", "Uses intercepted HTTP responses.");
  await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
  const ddl: string[] = [];
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/me") return route.fulfill({ status: 401, json: {} });
    if (path === "/api/public-catalog/config") return route.fulfill({ json: { profile: "strict", exportEnabled: false } });
    if (path === "/api/system/public-config") return route.fulfill({ json: { data: { site: { display_name: "DAP" } } } });
    if (path === "/api/assets/42" || path === "/api/assets/43") {
      const assetId = path.endsWith("42") ? 42 : 43;
      return route.fulfill({ json: { data: {
        assetId, name: "orders", schema: assetId === 42 ? "north" : "south",
        layer: "DWD", fieldCount: 0, fields: [],
      } } });
    }
    if (path.endsWith("/ddl")) {
      ddl.push(path);
      if (path === "/api/assets/42/ddl") await held;
      const schema = path === "/api/assets/43/ddl" ? "south" : "north";
      return route.fulfill({ json: { ddl: `CREATE TABLE ${schema}.orders (id INT);` } });
    }
    return route.fulfill({ json: { items: [] } });
  });
  await page.goto("/data-warehouse/orders?assetId=42&tab=ddl");
  try {
    await expect(page.getByText("Loading create statement")).toBeVisible();
    await expect.poll(() => ddl).toEqual(["/api/assets/42/ddl"]);
    await page.evaluate(() => {
      history.pushState({}, "", "/data-warehouse/orders?assetId=43&tab=ddl");
      dispatchEvent(new PopStateEvent("popstate"));
    });
    await expect(page.locator(".ddl-code")).toContainText("south.orders");
  } finally {
    release();
  }
  await page.getByRole("tab", { name: "Fields" }).click();
  await page.getByRole("tab", { name: "Create statement" }).click();
  await expect(page.locator(".ddl-code")).toContainText("south.orders");
  expect(ddl).toEqual(["/api/assets/42/ddl", "/api/assets/43/ddl"]);
});

test("a field citation needs a verified parent even if its field reports the requested ID", async ({ page }) => {
  test.skip(process.env["VITE_API_MODE"] !== "remote", "Uses intercepted HTTP responses.");
  await page.addInitScript(() => localStorage.setItem("dap-language", "en-US"));
  const ids = [null, 43, 42];
  await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/me") return route.fulfill({ status: 401, json: {} });
    if (path === "/api/public-catalog/config") return route.fulfill({ json: { profile: "strict", exportEnabled: false } });
    if (path === "/api/system/public-config") return route.fulfill({ json: { data: { site: { display_name: "DAP" } } } });
    if (path === "/api/assets/42") return route.fulfill({ json: { data: {
      assetId: ids.shift(), name: "orders", layer: "DWD", fieldCount: 1,
      fields: [{ assetId: 42, fieldId: 99, name: "order_id", type: "BIGINT" }],
    } } });
    return route.fulfill({ json: { items: [] } });
  });
  await page.goto("/data-warehouse/orders?assetId=42&fieldId=99");
  const error = page.locator(".dap-ui-error-state");
  await expect(error).toContainText("Referenced field unavailable");
  await expect(page.locator("table.fields")).toHaveCount(0);
  await page.goto("/data-warehouse/orders?assetId=42");
  await expect(error).toContainText("Could not load table details");
  await expect(page.locator("table.fields")).toHaveCount(0);
  await error.getByRole("button").click();
  await expect(page.locator("table.fields")).toContainText("order_id");
});

test("field links retain large catalog IDs and require both a stable field and a matching table", async ({ page }) => {
  test.skip(process.env["VITE_API_MODE"] !== "remote", "Uses intercepted HTTP responses.");
  const assetId = "9223372036854775806";
  const fieldId = "9223372036854775807";
  await page.addInitScript(() => {
    localStorage.setItem("dap-language", "en-US");
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: async (value: string) => sessionStorage.setItem("copied-field-url", value) },
    });
  });
  await page.route((url) => url.pathname.startsWith("/api/"), async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/me") return route.fulfill({ status: 401, json: {} });
    if (path === "/api/public-catalog/config") return route.fulfill({ json: { profile: "strict", exportEnabled: false } });
    if (path === "/api/system/public-config") return route.fulfill({ json: { data: { site: { display_name: "DAP" } } } });
    if (path === "/api/assets/" + assetId) return route.fulfill({ json: { data: {
      assetId, name: "orders", layer: "DWD", fieldCount: 3,
      fields: [
        { assetId, fieldId, name: "order_id", type: "BIGINT" },
        { assetId, name: "old_code", type: "TEXT" },
        { assetId: 43, fieldId: 88, name: "foreign_code", type: "TEXT" },
      ],
    } } });
    return route.fulfill({ json: { items: [] } });
  });
  await page.goto("/data-warehouse/orders?assetId=" + assetId);
  const copyLink = page.getByRole("button", { name: "Copy field link" });
  const dialog = page.getByRole("dialog", { name: "Field details" });
  for (const field of ["old_code", "foreign_code"]) {
    await page.getByRole("button", { name: "View details for " + field }).click();
    await expect(dialog).toContainText(field);
    await expect(copyLink).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
  }
  await page.getByRole("button", { name: "View details for order_id" }).click();
  await copyLink.click();
  await expect.poll(() => page.evaluate(() => sessionStorage.getItem("copied-field-url")))
    .toBe(new URL(page.url()).origin + "/data-warehouse/orders?assetId=" + assetId + "&fieldId=" + fieldId);
});
