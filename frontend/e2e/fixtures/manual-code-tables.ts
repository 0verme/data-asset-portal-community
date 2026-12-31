import { expect, type Page } from "@playwright/test";

interface MockFailure {
  status?: number;
  payload?: unknown;
  abort?: boolean;
}

type SaveHandler = (
  path: string,
  method: string,
  payload: unknown,
  count: number,
) => Promise<MockFailure | null> | MockFailure | null;

interface SavedRequest {
  path: string;
  method: string;
  payload: unknown;
}

export async function mockManualCodeTableApi(
  page: Page,
  onSave: SaveHandler,
  items: Array<Record<string, unknown>> = [],
) {
  const saves: SavedRequest[] = [];
  await page.route(/^https?:\/\/[^/]+\/api(?:\/|$)/, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^\/api/, "");
    const method = request.method().toUpperCase();

    if (path === "/auth/me") {
      await route.fulfill({
        json: {
          data: {
            role: "admin",
            user: "admin",
            name: "管理员",
            permissions: ["code_table:read", "code_table:write"],
          },
        },
      });
      return;
    }
    if (path === "/public-catalog/config") {
      await route.fulfill({ json: { profile: "internal", exportEnabled: false } });
      return;
    }

    if (["POST", "PUT", "PATCH"].includes(method) && path.startsWith("/manual-code-tables")) {
      const payload = request.postDataJSON();
      saves.push({ path, method, payload });
      const failure = await onSave(path, method, payload, saves.length);
      if (failure?.abort) {
        await route.abort("failed");
        return;
      }
      if (failure) {
        await route.fulfill({
          status: failure.status || 500,
          contentType: "application/json",
          body: JSON.stringify(failure.payload ?? { error: { message: "private server response" } }),
        });
        return;
      }
      const id = path.split("/")[2];
      const data = method === "POST" ? payload : { ...items.find(item => item["id"] === id), ...payload, id };
      await route.fulfill({ status: method === "POST" ? 201 : 200, json: { data } });
      return;
    }

    if (path === "/manual-code-tables/page" && method === "GET") {
      await route.fulfill({ json: {
        items, total: items.length, page: 1, pageSize: 20,
        stats: {
          total: items.length,
          enabled: items.filter((item) => item["status"] === "enabled").length,
          disabled: items.filter((item) => item["status"] === "disabled").length,
          styleCount: new Set(items.map((item) => String(item["style"] || ""))).size,
        },
        facets: {
          styleTotal: items.length,
          styles: Object.fromEntries([...new Set(items.map((item) => String(item["style"] || "")))].map((style) => [style, items.filter((item) => item["style"] === style).length])),
          statusTotal: items.length,
          statuses: {
            enabled: items.filter((item) => item["status"] === "enabled").length,
            disabled: items.filter((item) => item["status"] === "disabled").length,
          },
        },
      } });
      return;
    }
    if (path === "/manual-code-tables" && method === "GET") {
      await route.fulfill({ json: { items } });
      return;
    }
    await route.fulfill({ json: { items: [] } });
  });
  return { saves };
}

export async function openCodeTablePage(
  page: Page,
  viewport: { width: number; height: number },
): Promise<void> {
  await page.setViewportSize(viewport);
  await page.addInitScript(() => {
    localStorage.setItem("dap_auth", JSON.stringify({ role: "admin", user: "admin", name: "管理员" }));
  });
  await page.goto("/code-table-maintenance");
  await expect(page.locator(".code-table-page .page-title")).toContainText("手工码表管理", {
    timeout: 20_000,
  });
}
