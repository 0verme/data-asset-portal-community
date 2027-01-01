/// <reference types="vite/client" />

import { z } from "zod";

import { API_MODE } from "../config/apiMode.ts";
import { requestRemote } from "./http.ts";

const settings = z.object({
  // Only older servers can return the retired mode. Never write it back.
  retrievalMode: z.enum(["local", "external", "hybrid"]),
  legacyHybrid: z.boolean().optional(),
  requireIndexProof: z.boolean().optional(),
  enabled: z.boolean(),
  serviceUrl: z.string(),
  strategy: z.enum(["auto", "keyword", "vector", "hybrid"]),
  topK: z.number().int().min(1).max(20),
  timeoutMs: z.number().int().min(250).max(10000),
  tokenConfigured: z.boolean(),
  credentialEditable: z.boolean().optional(),
});
export type RagSearchConfig = z.infer<typeof settings>;

export interface IndexConsistency {
  reason: string | null;
  indexGeneration?: string;
  sourceRevision?: string;
  indexedTables?: number;
  sourceTables?: number;
  indexedFields?: number;
  sourceFields?: number;
  modelId?: string;
  modelDimension?: number;
  verifiedAt?: string;
  builtAt?: string;
  published?: boolean;
  modelVerified?: boolean;
}

export interface RagSearchDiagnostics {
  indexConsistency?: IndexConsistency;
  modelStatus?: "configured" | "disabled" | "not_configured" | "unavailable";
  catalogAsk?: "configured" | "disabled" | "unauthorized" | "retrieval_unavailable" | "model_unavailable";
  dapMode?: RagSearchConfig["retrievalMode"];
  eligibleBranches?: ("local" | "external")[];
  externalStrategy?: RagSearchConfig["strategy"];
  externalBlockReason?: string | null;
  status: "disabled" | "ready" | "unavailable" | "not_checked";
  reasonCode?: string | null;
  health?: "ok" | "unknown" | "unavailable";
  ready?: boolean;
  tokenConfigured?: boolean;
}

export const DEFAULT_RAG_SEARCH_CONFIG: RagSearchConfig = {
  retrievalMode: "local",
  enabled: false,
  serviceUrl: "",
  strategy: "auto",
  topK: 5,
  timeoutMs: 2000,
  tokenConfigured: false,
};

export function supportsRagSearchConfig(): boolean {
  return API_MODE === "remote";
}

function unwrap<T>(payload: unknown): T {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    throw new Error("RAG 配置接口返回格式无效。");
  }
  const data = (payload as Record<string, unknown>)["data"];
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    throw new Error("RAG 配置接口缺少 data。");
  }
  return data as T;
}

function readSettings(response: unknown): RagSearchConfig {
  const parsed = settings.safeParse(unwrap(response));
  if (!parsed.success) throw new Error("RAG 配置接口返回格式无效。");
  return parsed.data;
}

export async function getRagSearchConfig(): Promise<RagSearchConfig> {
  if (!supportsRagSearchConfig()) return { ...DEFAULT_RAG_SEARCH_CONFIG };
  return readSettings(await requestRemote("/system/rag-search-config"));
}

export async function updateRagSearchConfig(
  config: (RagSearchConfig & { retrievalMode: "local" | "external"; credential?: string | null }) | { enabled: boolean },
): Promise<RagSearchConfig> {
  if (!supportsRagSearchConfig()) {
    throw new Error("模拟模式不支持持久化 RAG 配置。");
  }
  return readSettings(
    await requestRemote("/system/rag-search-config", {
      method: "PUT",
      suppressTimeoutPayloadLogging: true, redirect: "error",
      body: "retrievalMode" in config ? {
        retrievalMode: config.retrievalMode,
        ...(config.credentialEditable ? {} : { enabled: config.enabled }),
        ...(config.serviceUrl || config.credentialEditable ? { serviceUrl: config.serviceUrl } : {}),
        ...(config.credential !== undefined ? { credential: config.credential } : {}),
        strategy: config.strategy,
        topK: config.topK,
        timeoutMs: config.timeoutMs,
      } : { enabled: config.enabled },
    }),
  );
}

export async function getRagSearchDiagnostics(): Promise<RagSearchDiagnostics> {
  if (!supportsRagSearchConfig()) {
    return {
      status: "disabled",
      reasonCode: "disabled",
      health: "unknown",
      ready: false,
      tokenConfigured: false,
    };
  }
  return unwrap<RagSearchDiagnostics>(
    await requestRemote("/system/rag-search-config/diagnostics"),
  );
}
