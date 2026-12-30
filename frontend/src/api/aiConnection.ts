import { z } from "zod";

import { API_MODE } from "../config/apiMode.ts";
import { requestRemote, RemoteDiagnosticError } from "./http.ts";

type Probe =
  | { baseUrl: string; model: string; action: "models" | "test"; disableThinking: boolean; credential?: string }
  | { serviceUrl: string; credential?: string };

const result = z.object({
  ok: z.literal(true),
  latencyMs: z.number().nonnegative(),
  models: z.array(z.string().min(1).max(128)).optional(),
});

export type ProbeResult = z.infer<typeof result>;

export const probeCodes = z.enum([
  "INVALID_REQUEST", "INVALID_ENDPOINT", "CREDENTIAL_REQUIRED", "INVALID_CREDENTIAL", "AUTH_FAILED",
  "MODEL_REQUIRED", "MODEL_UNAVAILABLE", "QUOTA_EXCEEDED", "RATE_LIMITED", "CONNECTION_TIMEOUT",
  "CONNECTION_FAILED", "INVALID_RESPONSE", "REMOTE_UNAVAILABLE", "FORCED_OFF", "BUSY",
  "MODELS_UNAVAILABLE", "RAG_NOT_READY", "DAILY_QUOTA_UNAVAILABLE", "DAILY_QUOTA_EXCEEDED",
]);

export function probeError(cause: unknown): z.infer<typeof probeCodes> {
  if (cause instanceof RemoteDiagnosticError && cause.diagnostic.code === "timeout") return "CONNECTION_TIMEOUT";
  const parsed = z.object({ payload: z.object({ code: probeCodes }) }).safeParse(cause);
  return parsed.success ? parsed.data.payload.code : "CONNECTION_FAILED";
}

export async function testAiConnection(body: Probe, signal: AbortSignal): Promise<ProbeResult> {
  if (API_MODE !== "remote") throw new Error("A server is required for connection tests");
  const path = "serviceUrl" in body ? "rag-search-config" : "ai-llm-daily-quota";
  const response = await requestRemote(`/system/${path}/test`, {
    method: "POST", body, signal, cache: "no-store", timeoutMs: 30000, suppressTimeoutPayloadLogging: true, redirect: "error",
  });
  const parsed = z.object({ data: result }).safeParse(response);
  if (!parsed.success) throw new Error("Invalid connection test response");
  return parsed.data.data;
}
