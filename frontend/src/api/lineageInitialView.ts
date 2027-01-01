import type { LineageInitialViewResult, LineageSubgraph } from "./lineage.ts";

export type DisplayedBootstrap = Pick<LineageInitialViewResult, "bootstrap" | "bootstrapVersion">;
export type InitialViewResponse = LineageInitialViewResult | {
  bootstrapUnchanged: true;
  bootstrapVersion: string;
  graph: LineageSubgraph;
  noticeCode: null;
};

// A partial response is meaningful only to the page that supplied the version.
// Never combine graph and bootstrap across publications, even on history navigation.
export function resolveInitialView(
  data: InitialViewResponse,
  rootId: string | undefined,
  displayed: DisplayedBootstrap | null,
): LineageInitialViewResult {
  if (!("bootstrapUnchanged" in data)) return data;
  if (
    data.bootstrapUnchanged !== true || !rootId || data.graph?.rootId !== rootId ||
    !displayed?.bootstrapVersion || data.bootstrapVersion !== displayed.bootstrapVersion ||
    displayed.bootstrap.status !== "ready" || !displayed.bootstrap.snapshotId ||
    data.graph.snapshot?.snapshotId !== displayed.bootstrap.snapshotId
  ) {
    throw new Error(); // The page shows its localized load error and drops the version.
  }
  return {
    graph: data.graph,
    bootstrap: displayed.bootstrap,
    bootstrapVersion: data.bootstrapVersion,
    noticeCode: data.noticeCode,
  };
}
