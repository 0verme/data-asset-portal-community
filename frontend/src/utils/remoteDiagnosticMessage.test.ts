import assert from "node:assert/strict";
import test from "node:test";

import { RemoteDiagnosticError, requestRemote } from "../api/http.ts";
import { mappingErrorMessage } from "../components/fieldMapping/mappingErrorMessage.ts";
import { changeLanguage, i18n, i18nReady } from "../i18n/index.ts";
import { rootErrorMessage } from "./rootErrors.ts";

test("root and mapping views relocalize retained transport diagnostics and preserve identical server messages", async (ctx) => {
  await i18nReady;
  const htmlMessage = "接口返回的是 HTML 页面而不是 JSON，请检查 Vite /api 代理或后端服务是否已启动。";
  const timeoutMessage = "接口请求超时（5ms），可能是查询数据量较大或后端处理较慢，请稍后重试。";
  const fetch = ctx.mock.method(globalThis, "fetch", async (url: string, init: RequestInit) => {
    if (url.endsWith("/timeout")) {
      return new Promise<Response>((_, reject) => {
        init.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
      });
    }
    if (url.endsWith("/html")) return new Response("<html></html>");
    if (url.endsWith("/status")) return new Response(null, { status: 503, statusText: "Service Unavailable" });
    const message = url.endsWith("/html-collision") ? htmlMessage : url.endsWith("/status-collision")
      ? "请求失败: 503 Service Unavailable" : timeoutMessage;
    return Response.json({ error: { code: "timeout", message } }, { status: 500 });
  });
  ctx.mock.method(console, "warn", () => {});
  const initialLanguage = i18n.language;
  try {
    for (const [path, legacy, english] of [
      ["html", htmlMessage, "The API returned HTML instead of JSON. Check the Vite /api proxy or make sure the backend is running."],
      ["status", "请求失败: 503 Service Unavailable", "Request failed: 503 Service Unavailable"],
      ["timeout", timeoutMessage, "The API request timed out after 5 ms. The query may be large or the backend may be slow. Please try again later."],
    ] as const) {
      const local = await requestRemote("/" + path, { timeout: 5 }).catch((cause: unknown) => cause);
      const server = await requestRemote("/" + path + "-collision").catch((cause: unknown) => cause);
      assert.ok(local instanceof RemoteDiagnosticError);
      assert.ok(server instanceof Error && !(server instanceof RemoteDiagnosticError));
      assert.equal(local.message, legacy);
      const expectedDiagnostic = { html: { code: "htmlInsteadOfJson" }, timeout: { code: "timeout", timeoutMs: 5 },
        status: { code: "httpStatus", status: 503, statusText: "Service Unavailable" } };
      assert.deepEqual(local.diagnostic, expectedDiagnostic[path]);
      for (const lng of ["en-US", "zh-CN", "en-US"] as const) {
        await changeLanguage(lng);
        const expected = lng === "zh-CN" ? legacy : english;
        const t = i18n.getFixedT(null, "fieldMapping");
        assert.equal(mappingErrorMessage(local, t), expected);
        assert.equal(rootErrorMessage(local, "loadFailed"), expected);
        assert.equal(mappingErrorMessage(server, t), legacy);
        assert.equal(rootErrorMessage(server, "loadFailed"), legacy);
      }
    }
    assert.equal(fetch.mock.callCount(), 6);
    const seconds = new RemoteDiagnosticError({ code: "timeout", timeoutMs: 60000 });
    assert.match(rootErrorMessage(seconds, "detailFailed"), /after 60 s\./);
  } finally {
    await changeLanguage(initialLanguage);
  }
});
