import assert from "node:assert/strict";
import test from "node:test";

import { requestRemote, requestRemoteEventStream } from "./http.ts";

test("SSE request parses fragmented progress and final result frames without token streaming", async () => {
  const originalFetch = globalThis.fetch;
  const encoder = new TextEncoder();
  globalThis.fetch = ((_input: RequestInfo | URL, init?: RequestInit) => {
    assert.equal(init?.method, "POST");
    assert.equal(init?.credentials, "include");
    assert.equal(new Headers(init?.headers).get("accept"), "text/event-stream");
    const progressFrame = `event: progress\r\ndata: ${JSON.stringify({ id: "generating", status: "running", elapsedMs: 42 })}\r\n\r\n`;
    const chunks = [
      progressFrame.slice(0, 24),
      progressFrame.slice(24),
      `event: result\ndata: ${JSON.stringify({ answer: "完整答案" })}\n\n`,
    ];
    return Promise.resolve(new Response(new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
        controller.close();
      },
    }), { headers: { "Content-Type": "text/event-stream; charset=utf-8" } }));
  }) as typeof fetch;
  const events: Array<{ event: string; data: string }> = [];

  try {
    await requestRemoteEventStream("/ai/ask/progress", {
      method: "POST", body: { query: "synthetic" },
    }, (event) => events.push(event));
    assert.deepEqual(events.map((event) => event.event), ["progress", "result"]);
    assert.match(events[0]?.data || "", /generating/);
    assert.match(events[1]?.data || "", /完整答案/);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("SSE caller abort is propagated rather than reported as a timeout", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = ((_input: RequestInfo | URL, init?: RequestInit) => new Promise<Response>((_resolve, reject) => {
    init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")), { once: true });
  })) as typeof fetch;
  const controller = new AbortController();
  try {
    const request = requestRemoteEventStream("/ai/ask/progress", { signal: controller.signal }, () => {});
    controller.abort();
    await assert.rejects(request, (error: unknown) => error instanceof DOMException && error.name === "AbortError");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("request timeout redacts private payloads and URL parameters from diagnostics", async () => {
  const originalFetch = globalThis.fetch;
  const originalWarn = console.warn;
  const warnings: unknown[][] = [];
  globalThis.fetch = ((_input: RequestInfo | URL, init?: RequestInit) => new Promise<Response>((_resolve, reject) => {
    const signal = init?.signal;
    if (!signal) {
      reject(new Error("expected an abort signal"));
      return;
    }
    signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")), { once: true });
  })) as typeof fetch;
  console.warn = (...args: unknown[]) => warnings.push(args);

  try {
    await assert.rejects(
      requestRemote("/ai/ask", {
        method: "POST",
        body: { query: "synthetic-private-question-do-not-log" },
        timeout: 5,
        suppressTimeoutPayloadLogging: true,
      }),
      /超时/,
    );
    assert.equal(warnings.length, 1);
    assert.equal(JSON.stringify(warnings).includes("synthetic-private-question-do-not-log"), false);
    assert.equal(JSON.stringify(warnings).includes("[redacted]"), true);

    await assert.rejects(
      requestRemote("/reports/references/values", {
        params: { kind: "people", keyword: "synthetic-private-search" },
        timeout: 5,
        suppressTimeoutPayloadLogging: true,
      }),
      /超时/,
    );
    assert.equal(warnings.length, 2);
    const log = JSON.stringify(warnings[1]);
    assert.ok(log.includes("/reports/references/values"));
    assert.ok(log.includes("[redacted]"));
    assert.equal(log.includes("synthetic-private-search"), false);
    assert.equal(log.includes("keyword="), false);

    await assert.rejects(
      requestRemoteEventStream("/ai/ask/progress", {
        method: "POST",
        params: { trace: "synthetic-private-tag" },
        timeout: 5,
        suppressTimeoutPayloadLogging: true,
      }, () => {}),
      /超时/,
    );
    assert.equal(warnings.length, 3);
    assert.ok(JSON.stringify(warnings[2]).includes("/ai/ask/progress"));
    assert.equal(JSON.stringify(warnings[2]).includes("synthetic-private-tag"), false);
  } finally {
    globalThis.fetch = originalFetch;
    console.warn = originalWarn;
  }
});

test('requestRemote sends FormData without overriding the multipart boundary', async () => {
  const originalFetch = globalThis.fetch;
  const form = new FormData();
  form.set('file', new Blob(['synthetic image']), 'brand.png');
  globalThis.fetch = ((input: RequestInfo | URL, init?: RequestInit) => {
    assert.match(String(input), /\/api\/system\/branding-config\/assets\/logo$/);
    assert.equal(init?.method, 'POST');
    assert.equal(init?.body, form);
    assert.equal(new Headers(init?.headers).has('content-type'), false);
    return Promise.resolve(new Response(JSON.stringify({ data: { url: '/static/branding/asset.png' } }), {
      headers: { 'Content-Type': 'application/json' },
    }));
  }) as typeof fetch;

  try {
    const payload = await requestRemote('/system/branding-config/assets/logo', { method: 'POST', body: form });
    assert.deepEqual(payload, { data: { url: '/static/branding/asset.png' } });
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("exact catalog reads share only identical decoding and retain integer wire tokens", async () => {
  const originalFetch = globalThis.fetch;
  const wire = '{"items":[{"assetId":9007199254740992},{"assetId":9007199254740993,' +
    '"fieldId":9223372036854775807,"name":"assetId:9007199254740993","relationId":11}],"total":2}';
  let count = 0;
  globalThis.fetch = async () => {
    count += 1;
    return new Response(wire, { headers: { "Content-Type": "application/json" } });
  };
  try {
    const exact = () => requestRemote("/reports", { exactCatalogIds: true });
    const [ordinary, first, second] = await Promise.all([requestRemote("/reports"), exact(), exact()]);
    assert.equal(count, 2);
    assert.deepEqual(ordinary, JSON.parse(wire));
    assert.deepEqual(first, second);
    assert.deepEqual(first, { items: [
      { assetId: "9007199254740992" },
      { assetId: "9007199254740993", fieldId: "9223372036854775807", name: "assetId:9007199254740993", relationId: 11 },
    ], total: 2 });
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("engines without JSON source context can read exact catalog IDs after a committed write", async t => {
  const parse = JSON.parse;
  t.mock.method(JSON, "parse", (text: string, reviver?: (key: string, value: unknown) => unknown) =>
    parse(text, reviver ? (key, value: unknown) => reviver(key, value) : undefined));
  const label = 'verbatim \\ "assetId":9007199254740993, {"fieldId":12345678901234567}';
  const wire = '{"data":{"label":' + JSON.stringify(label) + ',"sources":[{"assetId":42, ' +
    '"field\\u0049d" : 9007199254740993 , "relationId":-9007199254740995}],"total":9007199254740992}}';
  const methods: string[] = [];
  t.mock.method(globalThis, "fetch", async (_input: unknown, init: RequestInit) => {
    methods.push(init.method!);
    return new Response(wire, { status: init.method === "POST" ? 201 : 200, headers: { "Content-Type": "application/json" } });
  });
  for (const method of ["POST", "PUT", "GET"]) {
    const payload = await requestRemote("/reports", { method, exactCatalogIds: true });
    assert.deepEqual(payload, { data: {
      label, sources: [{ assetId: 42, fieldId: "9007199254740993", relationId: "-9007199254740995" }],
      total: 9007199254740992,
    } });
  }
  assert.deepEqual(methods, ["POST", "PUT", "GET"]);
});

test("edition reads preserve numeric id tokens without changing other in-flight decoders", async t => {
  const wire = '{"items":[{"id":9007199254740993,"tableId":9223372036854775807,"version":1}]}';
  const fetch = t.mock.method(globalThis, "fetch", async () =>
    new Response(wire, { headers: { "Content-Type": "application/json" } }));
  const path = "/manual-code-tables/registrations/7/standards";
  const [normal, editions] = await Promise.all([
    requestRemote(path, { exactCatalogIds: true }),
    requestRemote(path, { exactCatalogIds: "withId" }),
  ]);
  assert.equal(fetch.mock.callCount(), 2);
  assert.deepEqual(normal, { items: [{ id: 2 ** 53, tableId: "9223372036854775807", version: 1 }] });
  assert.deepEqual(editions, { items: [{ id: "9007199254740993", tableId: "9223372036854775807", version: 1 }] });
});
