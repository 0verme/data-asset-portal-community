import seedHeaders from "../../../demo/datasets/manual_code_tables.json" with { type: "json" };
import type { Registration } from "../api/manualGovernance.ts";

export interface MockManualCodeTable {
  id: string;
  governance?: Registration;
  bindingState?: "BOUND" | "UNBOUND" | "LEGACY";
  tableCode: string;
  tableName: string;
  style: string;
  owner: string;
  status: string;
  remark: string;
  updatedAt: string;
}

// Mock shares the seed headers. Physical identities and governance are Remote-only.
export const MANUAL_CODE_TABLES: readonly MockManualCodeTable[] = seedHeaders;
