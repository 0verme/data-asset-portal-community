// Copyright 2025 Jearhe
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

import {
  REQUEST_TIMEOUT,
  formatTimeoutLabel,
  resolveRequestTimeout,
  summarizeRequestPayload,
} from '../config/request.ts';
import { type CatalogIdMode, parseCatalogJson } from '../utils/catalogId.ts';
import { createInFlightGetRequestGroup } from './inFlightRequests.ts';

const API_BASE_URL = (
  typeof import.meta !== 'undefined' && import.meta.env?.['VITE_API_BASE_URL']
    ? String(import.meta.env['VITE_API_BASE_URL'])
    : '/api'
).replace(/\/$/, '');

const runInFlightGetRequest = createInFlightGetRequestGroup();

export function clearInFlightGetRequests(): void {
  runInFlightGetRequest.clear();
}

export interface RemoteRequestOptions {
  method?: string | undefined;
  params?: Record<string, unknown> | undefined;
  body?: unknown | undefined;
  timeout?: number | undefined;
  timeoutMs?: number | undefined;
  credentials?: RequestCredentials | undefined;
  suppressUnauthorizedEvent?: boolean | undefined;
  /** Omit request bodies and query strings from timeout diagnostics. */
  suppressTimeoutPayloadLogging?: boolean | undefined;
  signal?: AbortSignal | null | undefined;
  headers?: Record<string, string> | undefined;
  cache?: RequestCache | undefined;
  redirect?: RequestRedirect | undefined;
  /** Keep the original decimal token for catalog keys outside the JS safe integer range. */
  exactCatalogIds?: CatalogIdMode | undefined;
}

export interface ApiHttpError extends Error {
  status?: number | undefined;
  payload?: unknown | undefined;
}

type RemoteDiagnostic =
  | { code: 'timeout'; timeoutMs: number }
  | { code: 'htmlInsteadOfJson' }
  | { code: 'httpStatus'; status: number; statusText: string };

export class RemoteDiagnosticError extends Error {
  readonly diagnostic: RemoteDiagnostic;

  constructor(diagnostic: RemoteDiagnostic) {
    super(diagnostic.code === 'httpStatus'
      ? `请求失败: ${diagnostic.status} ${diagnostic.statusText}`
      : diagnostic.code === 'timeout'
      ? `接口请求超时（${formatTimeoutLabel(diagnostic.timeoutMs)}），可能是查询数据量较大或后端处理较慢，请稍后重试。`
      : '接口返回的是 HTML 页面而不是 JSON，请检查 Vite /api 代理或后端服务是否已启动。');
    this.diagnostic = diagnostic;
  }
}

export function buildUrl(path: string, params?: Record<string, unknown> | null): string {
  const origin = typeof window !== 'undefined' && window.location?.origin ? window.location.origin : 'http://localhost';
  const url = new URL(`${API_BASE_URL}${path}`, origin);

  if (params) {
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== '') {
        url.searchParams.set(key, String(value));
      }
    });
  }

  return `${url.pathname}${url.search}`;
}

export function isUnauthorizedError(error: unknown): boolean {
  return Boolean(error && typeof error === 'object' && (error as { status?: unknown }).status === 401);
}

function resolveNow(): number {
  return (typeof performance !== 'undefined' && performance.now?.()) || Date.now();
}

export interface RemoteServerSentEvent {
  event: string;
  data: string;
}

async function readPayload(response: Response, exactCatalogIds: CatalogIdMode = false): Promise<unknown> {
  if (!response.headers.get('content-type')?.includes('application/json')) return response.text();
  if (exactCatalogIds) return parseCatalogJson(await response.text(), exactCatalogIds === 'withId');
  return response.json();
}

export async function requestRemoteEventStream(
  path: string,
  options: RemoteRequestOptions = {},
  onEvent: (event: RemoteServerSentEvent) => void,
): Promise<void> {
  const timeoutMs = resolveRequestTimeout(options.timeout ?? options.timeoutMs, REQUEST_TIMEOUT);
  const requestUrl = buildUrl(path, options.params);
  const method = String(options.method || "GET").toUpperCase();
  const controller = new AbortController();
  const abortFromCaller = (): void => controller.abort();
  if (options.signal?.aborted) controller.abort();
  else options.signal?.addEventListener("abort", abortFromCaller, { once: true });
  const startedAt = resolveNow();
  let timedOut = false;
  const timeoutId = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;

  const dispatchFrame = (frame: string): void => {
    let event = "message";
    const data: string[] = [];
    for (const line of frame.split(/\r\n|\r|\n/)) {
      if (line.startsWith("event:")) event = line.slice(6).trimStart();
      else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }
    if (data.length) onEvent({ event, data: data.join("\n") });
  };

  try {
    const fetchInit: RequestInit = {
      method,
      credentials: options.credentials || "include",
      headers: {
        Accept: "text/event-stream",
        ...(options.body !== undefined ? { "Content-Type": "application/json" } : {}),
        ...(options.headers || {}),
      },
      signal: controller.signal,
    };
    if (options.body !== undefined) fetchInit.body = JSON.stringify(options.body);
    const response = await fetch(requestUrl, fetchInit);
    if (!response.ok) {
      const contentType = response.headers.get("content-type") || "";
      const payload: unknown = contentType.includes("application/json")
        ? await response.json()
        : await response.text();
      const record = payload as Record<string, unknown> | null | undefined;
      const errorObj = record?.["error"] as Record<string, unknown> | undefined;
      const message =
        (typeof errorObj?.["message"] === "string" ? errorObj["message"] : undefined)
        || (typeof record?.["message"] === "string" ? record["message"] : undefined)
        || `请求失败: ${response.status} ${response.statusText}`;
      const error = new Error(message) as ApiHttpError;
      error.status = response.status;
      error.payload = payload;
      if (response.status === 401 && !options.suppressUnauthorizedEvent && typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("app:unauthorized"));
      }
      throw error;
    }
    if (!(response.headers.get("content-type") || "").includes("text/event-stream") || !response.body) {
      throw new Error("服务器未返回 AI 问答进度流。");
    }

    reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      if (buffer.length > 1_000_000) throw new Error("AI 问答进度响应超出大小限制。");
      const boundary = /\r\n\r\n|\n\n|\r\r/;
      let match: RegExpExecArray | null;
      while ((match = boundary.exec(buffer)) !== null) {
        dispatchFrame(buffer.slice(0, match.index));
        buffer = buffer.slice(match.index + match[0].length);
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) dispatchFrame(buffer);
  } catch (error: unknown) {
    // A parser failure also ends the fetch, including any unread response body.
    controller.abort();
    if (error instanceof DOMException && error.name === "AbortError") {
      if (!timedOut) throw error;
      const durationMs = Math.round(resolveNow() - startedAt);
      console.warn("[request-timeout]", {
        method,
        url: options.suppressTimeoutPayloadLogging ? requestUrl.split('?')[0] : requestUrl,
        timeoutMs,
        durationMs,
        payload: options.suppressTimeoutPayloadLogging
          ? "[redacted]"
          : undefined,
      });
      throw new Error(`AI 问答请求超时（${formatTimeoutLabel(timeoutMs)}），请重试。`);
    }
    throw error;
  } finally {
    clearTimeout(timeoutId);
    options.signal?.removeEventListener("abort", abortFromCaller);
    try {
      reader?.releaseLock();
    } catch {
      // The fetch abort already released the stream reader.
    }
  }
}

export async function requestRemote<T = unknown>(path: string, options: RemoteRequestOptions = {}): Promise<T> {
  const timeoutMs = resolveRequestTimeout(options.timeout ?? options.timeoutMs, REQUEST_TIMEOUT);
  const requestUrl = buildUrl(path, options.params);
  const method = String(options.method || 'GET').toUpperCase();
  const credentials = options.credentials || 'include';

  return runInFlightGetRequest<T>(
    {
      method,
      requestUrl,
      credentials,
      timeoutMs,
      suppressUnauthorizedEvent: options.suppressUnauthorizedEvent,
      signal: options.signal,
      hasBody: options.body !== undefined,
      exactCatalogIds: options.exactCatalogIds,
    },
    async () => {
      const controller = new AbortController();
      const abortFromCaller = (): void => controller.abort();
      if (options.signal?.aborted) controller.abort();
      else options.signal?.addEventListener('abort', abortFromCaller, { once: true });
      const startedAt = resolveNow();
      let timedOut = false;
      const timeoutId = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, timeoutMs);

      try {
        const isFormData = typeof FormData !== 'undefined' && options.body instanceof FormData;
        const fetchInit: RequestInit = {
          method,
          credentials,
          headers: {
            Accept: 'application/json, text/plain;q=0.9, */*;q=0.8',
            ...(options.body !== undefined && !isFormData ? { 'Content-Type': 'application/json' } : {}),
            ...(options.headers || {}),
          },
          signal: controller.signal,
          ...(options.cache ? { cache: options.cache } : {}),
          ...(options.redirect ? { redirect: options.redirect } : {}),
        };
        if (options.body !== undefined) {
          fetchInit.body = isFormData ? options.body as FormData : JSON.stringify(options.body);
        }
        const response = await fetch(requestUrl, fetchInit);

        const payload = await readPayload(response, options.exactCatalogIds);

        if (typeof payload === 'string') {
          const trimmed = payload.trim();
          const looksLikeHtml =
            response.headers.get('content-type')?.includes('text/html') ||
            /^<!doctype html/i.test(trimmed) ||
            /^<html[\s>]/i.test(trimmed);

          if (looksLikeHtml) {
            throw new RemoteDiagnosticError({ code: 'htmlInsteadOfJson' });
          }
        }

        if (!response.ok) {
          const record = payload as Record<string, unknown> | null | undefined;
          const errorObj = record?.['error'] as Record<string, unknown> | undefined;
          const message =
            (typeof errorObj?.['message'] === 'string' ? errorObj['message'] : undefined) ||
            (typeof record?.['message'] === 'string' ? record['message'] : undefined);

          const error: ApiHttpError = message ? new Error(message) : new RemoteDiagnosticError({
            code: 'httpStatus', status: response.status, statusText: response.statusText,
          });
          error.status = response.status;
          error.payload = payload;
          if (response.status === 401 && !options.suppressUnauthorizedEvent) {
            if (typeof window !== 'undefined') {
              window.dispatchEvent(new CustomEvent('app:unauthorized'));
            }
          }
          throw error;
        }

        return payload as T;
      } catch (error: unknown) {
        if (error instanceof DOMException && error.name === 'AbortError') {
          if (!timedOut) {
            throw error;
          }
          const durationMs = Math.round(resolveNow() - startedAt);
          console.warn('[request-timeout]', {
            method,
            url: options.suppressTimeoutPayloadLogging ? requestUrl.split('?')[0] : requestUrl,
            timeoutMs,
            durationMs,
            ...(options.suppressTimeoutPayloadLogging
              ? { payload: '[redacted]' }
              : {
                  params: summarizeRequestPayload(options.params),
                  body: summarizeRequestPayload(options.body),
                }),
          });
          throw new RemoteDiagnosticError({ code: 'timeout', timeoutMs });
        }
        throw error;
      } finally {
        clearTimeout(timeoutId);
        options.signal?.removeEventListener('abort', abortFromCaller);
      }
    },
  );
}
