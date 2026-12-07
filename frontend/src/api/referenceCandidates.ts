import { requestRemote } from "./http.ts";

const base = "/reference-candidates";
export const candidatePageSize = 20;
export const classifications = {
  MANUAL_TABLE: "手工码表",
  STATIC_REFERENCE: "静态参考表",
  EXTERNAL_INPUT: "外部输入",
  OTHER: "其他辅助资产",
};

export type Classification = keyof typeof classifications;
export type Candidate = {
  key: string;
  sourceTable: string;
  sourceAssetId: number | null;
  relationCount: number;
  reviewState: "PENDING" | "CONFIRMED" | "NEEDS_REVIEW" | "REVOKED";
  version: number;
  canConfirm: boolean;
  classification: Classification | null;
  evidenceRevision: string;
};
type Snapshot = { batch_id: string; observed_at: string };
export type Relation = {
  batchKey: string;
  publicationId: string;
  relationId: string;
  targetTable: string;
  targetAssetId: number | null;
  coverage: "FULL" | "TARGETS";
  reason: string;
  state: "READY" | "CONFLICT" | "AMBIGUOUS_ASSET" | "ASSET_UNAVAILABLE" | "UNAVAILABLE" | "EXPIRED" | "UNPAIRED";
  sql: Snapshot;
  schedule: Snapshot;
  sqlProgramCount: number;
  programs: { programName: string; programId: string; factId: string }[];
};
export type CandidateDetail = Candidate & { evidence: Relation[] };
export type History = {
  version: number;
  classification: Classification | null;
  reason: string;
  actor: string;
  decidedAt: string;
  assetId: number;
};
type HistoricalEvidence = {
  relationId: string;
  factId: string;
  programId: string;
  programName: string | null;
  targetTable: string;
  batchKey: string;
  publication: { publication_id: string } | null;
};
type CandidatePage = {
  state: "NOT_CONFIGURED" | "NOT_CONNECTED" | "READY" | "UNAVAILABLE";
  scope: {
    environment: string; sqlProfile: string; scheduleProfile: string; catalog: string | null;
    database: string | null; schemas: string[]; maxAgeHours: number;
  } | null;
  items: Candidate[];
  total: number;
};
const read = async <T>(path: string, page: number) =>
  (await requestRemote<{ data: T }>(base + path, { params: { page, size: candidatePageSize } })).data;

export const candidates = (page: number) => read<CandidatePage>("", page);
export const candidateDetail = (key: string, page: number) => read<CandidateDetail>("/" + key, page);
export const candidateHistory = (key: string, page: number) =>
  read<{ items: History[]; total: number }>("/" + key + "/history", page);
export const reviewEvidence = (key: string, version: number, page: number) =>
  read<{ items: HistoricalEvidence[]; total: number }>("/" + key + "/history/" + version + "/evidence", page);
export function reviewCandidate(key: string, body: object, requestKey: string) {
  return requestRemote<{ data: History }>(base + "/" + key + "/decision", {
    method: "PUT", body, headers: { "Idempotency-Key": requestKey },
  });
}
