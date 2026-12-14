import type { DevelopmentAnswer, DevelopmentMatch } from "../api/indicatorDevelopment.ts";

type Issue = Exclude<DevelopmentMatch["coverage"], "complete"> | "details_incomplete";

export function coverageIssues(match: DevelopmentMatch, scope: "overall" | "role" = "overall"): Issue[] {
  const issues = new Set<Issue>();
  const { search } = match;
  const states = scope === "role" ? [search?.role] : [match.coverage, search?.directory, search?.role];
  for (const state of states) {
    if (!state || state === "complete") continue;
    // An unverified comparison or formula can still have complete registration details.
    issues.add(state === "verification_incomplete" && search?.detailsComplete === false ? "details_incomplete" : state);
  }
  if (!search) issues.add("insufficient_evidence");
  if (search?.truncated) issues.add("candidates_truncated");
  if (search?.queryFailed) issues.add("retrieval_failed");
  if (search && !search.detailsComplete) issues.add("details_incomplete");
  return [...issues];
}

export function developmentOverview(result: DevelopmentAnswer["development"]) {
  const issues = new Set<Issue>();
  const seen = new Set<string>();
  const reviewable = new Set<string>();
  let total = 0;
  let incomplete = 0;

  // Each branch has its own target and operand decisions. Collapse only subsequent
  // negative recommendations, keeping their role-specific evidence in place.
  function inspect(match: DevelopmentMatch, operand: boolean) {
    total++;
    const reasons = coverageIssues(match);
    if (reasons.length) incomplete++;
    for (const reason of reasons) issues.add(reason);
    const repeated = new Set<number>();
    match.candidates.forEach(({ registration, advice }, index) => {
      const id = registration.citation.assetId;
      if (operand && advice.kind === "evaluate_reuse") reviewable.add(id);
      if (advice.kind !== "avoid_direct_reuse" && advice.kind !== "caliber_differs") return;
      const key = advice.kind + "/" + id;
      if (seen.has(key)) repeated.add(index);
      seen.add(key);
    });
    return repeated;
  }

  // Inspect in render order without changing the server's formula order.
  const targets = result.branches.map((b, i) => ({ b, i }))
    .sort((a, b) => Number(b.b.target.candidates.length > 0) - Number(a.b.target.candidates.length > 0))
    .map(({ b, i }) => ({ b, i, repeated: inspect(b.target, false) }));
  const branches = result.branches.map((b, i) => ({
    b, i,
    operands: Object.entries(b.operands).map(([key, op]) => ({ key, op, repeated: inspect(op.match, true) })),
  }));
  // A shorter excerpt can omit a negation. Keep its full context when the
  // original question identifies one occurrence. Repeated text may refer to different roles.
  const conditions = result.conditions.filter((text, index, all) => {
    if (result.query.indexOf(text) !== result.query.lastIndexOf(text)) return true;
    return all.indexOf(text) === index && !all.some(other => other !== text && other.includes(text));
  });
  return { targets, branches, conditions, total, incomplete, issues: [...issues], reviewable: reviewable.size };
}
