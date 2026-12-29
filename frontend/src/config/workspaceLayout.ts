import type { ModuleId } from "../routing/types.ts";

export const WORKSPACE_LAYOUT = {
  upstream: "standard",
  dwm: "standard",
  mapping: "wide",
  lineage: "wide",
  root: "standard",
  indicator: "standard",
  codeTable: "standard",
  push: "standard",
  report: "standard",
  apiAsset: "standard",
  governanceTodos: "standard",
  system: "standard",
} as const satisfies Record<Exclude<ModuleId, "portal" | "notFound">, "standard" | "wide">;
