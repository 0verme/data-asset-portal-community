import { useEffect, useState } from "react";
import { requestRemote, type ApiHttpError } from "./http.ts";

export const categories = ["MATCH", "SQL_ONLY", "SCHEDULE_ONLY", "SUPPRESSED", "SELF_REFERENCE"] as const;
export type Kind = (typeof categories)[number];
export type Filter = Kind | "DIFFERENCES" | "NORMAL" | "ALL";
export interface Relation {
  relation_id: string;
  source_table: string;
  target_table: string;
  category: Kind | "NORMAL";
  raw_status: Kind;
  final_status: Kind;
  sql_present: boolean;
  schedule_present: boolean;
}
export interface Rows {
  target?: Evidence["target"] | null;
  items: Relation[];
  total: number;
  truncated: boolean;
}
interface Snapshot {
  batch_id: string;
  observed_at: string;
}
export interface Overview {
  state: "ready" | "outside_scope" | "unavailable" | "not_connected";
  batch: string;
  coverage: "FULL" | "TARGETS";
  visibility: "complete" | "catalog";
  summary: Record<Kind | "sql_actual" | "configured" | "consistent_targets" | "different_targets", number>;
  error:
    | "SQL_ACTIVE_SNAPSHOT_NOT_FOUND"
    | "SCHEDULE_ACTIVE_SNAPSHOT_NOT_FOUND"
    | "SQL_SNAPSHOT_INCOMPLETE"
    | "RECONCILIATION_SNAPSHOT_CHANGED"
    | null;
  snapshots: {
    environment: string;
    generated_at: string;
    sql_snapshot: Snapshot;
    schedule_snapshot: Snapshot;
    sql_source_profile: string;
    schedule_source_profile: string;
    classifier_version: string | null;
  } | null;
}
export interface Evidence {
  target: { name: string | null; identity: string; detail: string | null };
  source_table: string;
  category: Kind | "NORMAL";
  raw_status: Kind;
  final_status: Kind;
  provenance: {
    sql_fact_count: number;
    schedule_fact_count: number;
    sql_program_count: number;
    schedule_process_count: number;
    suppression_reason: string | null;
  } | null;
}
type Outcome<T> = { data: T; error?: never } | { data?: never; error: "changed" | "denied" | "failed" };

export function useComparison<T>(path: string | null, params: Record<string, unknown>, attempt: number) {
  const query = JSON.stringify(params);
  const key = JSON.stringify([path, query, attempt]);
  const [state, setState] = useState<{ key: string; outcome: Outcome<T> } | null>(null);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    void requestRemote<{ data: T }>("/lineage/reconciliation/" + path, {
      params: JSON.parse(query),
      signal: controller.signal,
      cache: "no-store",
    })
      .then(({ data }) => {
        if (!controller.signal.aborted) setState({ key, outcome: { data } });
      })
      .catch((err: ApiHttpError) => {
        if (!controller.signal.aborted)
          setState({
            key,
            outcome: {
              error:
                err.status === 409
                  ? "changed"
                  : err.status === 403 || err.status === 401
                    ? "denied"
                    : "failed",
            },
          });
      });
    return () => controller.abort();
  }, [path, query, key]);
  return state?.key === key ? state.outcome : null;
}
