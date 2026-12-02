import { requestRemote } from "./http.ts";

export const consumerKinds = ["indicator", "report", "push", "api"] as const;
export type ConsumerKind = typeof consumerKinds[number];
export type ImpactKind = "table" | ConsumerKind;
export interface ImpactAsset {
  id: string; kind: ImpactKind; title: string; name: string;
  schema?: string; distance: number; layer: string | null; detail: string | null;
}
export type ImpactRelation = "business_fact_v1" | "snapshot_indicator" | "indicator_source" | "indicator_legacy_source" | "report_table" | "report_indicator" | "push_registration" | "api_table_registration";
export interface ImpactStep {
  source: string; target: string;
  evidence: { id: string; kind: ImpactRelation; program?: string; programId?: string; confidence?: string }[];
}
export interface ImpactResult {
  root: ImpactAsset;
  snapshot: { id: string; generatedAt: string; scope: { environment?: string; sourceProfile?: string } };
  catalogObservedAt: string;
  coverage: "snapshot" | "local" | "unverified";
  tableCountsComplete: boolean;
  truncated: boolean;
  reasons: ("depth" | "maxNodes" | "edgeBudget" | "catalogBudget")[];
  visibility: { profile: string; restricted: boolean };
  summary: {
    direct: number | null; indirect: number | null; maxDepth: number | null; layers: Record<string, number>;
    consumers: Record<ConsumerKind, { count: number | null; status: "restricted" | "unbound" | "partial" | "registered" | "observed" }>;
  };
  assets: ImpactAsset[];
  paths: ImpactStep[];
  items: string[];
}

export async function queryImpact(rootId: string, snapshotId: string, depth: number, maxNodes: number, signal: AbortSignal) {
  const result = await requestRemote<{ data: ImpactResult }>("/lineage/impact", {
    params: { rootId, snapshotId, depth, maxNodes }, signal, cache: "no-store",
  });
  return result.data;
}

