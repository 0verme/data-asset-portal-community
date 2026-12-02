import type lineage from "../i18n/locales/en-US/lineage.json";

type Labels = typeof lineage.parserCoverage;
export interface CoverageReport {
  state: "ready" | "unavailable";
  batch: string;
  source: {
    environment: string;
    source_profile: string;
    batch_id: string | null;
    pipeline_version: string | null;
    observed_at: string | null;
    generated_at: string;
    coverage_scope: "ALL_PROGRAMS" | "REBUILT_PROGRAMS" | "UNVERIFIED";
    complete: boolean;
  };
  business_snapshot_id: string | null;
  source_program_count: number | null;
  denominator: number | null;
  numerator: number | null;
  ratio: number | null;
  unavailable_reason: keyof Labels["errors"] | null;
  stages: {
    stage: keyof Labels["stages"];
    programs: number | null;
    count: number | null;
    unit: keyof Labels["units"];
  }[];
  reasons: {
    group: "failure_reasons" | "lineage_failure_reasons";
    code: keyof Labels["reasons"];
    count: number;
    unit: "programs";
  }[];
  diagnostics: { metric: keyof Labels["diagnostics"]; count: number | null; unit: keyof Labels["units"] }[];
}
