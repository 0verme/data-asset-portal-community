import { z } from "zod";
import { containsControlCharacters } from "./aiAsk.ts";

const text = z.string();
const excerpt = text.min(1).refine(value => [...value].length <= 500);
const offset = z.int().nonnegative();
const coverage = z.enum(["complete", "catalog_incomplete", "candidates_truncated", "retrieval_failed",
  "verification_incomplete", "insufficient_evidence"]);
const citation = z.strictObject({
  indicatorReference: z.string().regex(/^[0-9a-f]{64}$/).optional(),
  assetType: z.literal("indicator"), source: z.literal("dap_catalog"), fieldId: z.null(),
  assetId: text.min(1).max(128).refine(value => !!value.trim() && !containsControlCharacters(value)),
});
const registration = z.strictObject({
  citation, verifiedAt: z.iso.datetime({ offset: true }), name: text.min(1), caliber: text,
  caliberFormula: text, meaning: text, aggregation: text.nullable(), semanticState: text, status: text,
});
const evidence = z.strictObject({
  field: z.enum(["caliber", "caliberFormula", "meaning"]), quote: text.regex(/\S/),
});
const candidate = z.strictObject({
  registration,
  advice: z.strictObject({
    kind: z.enum(["evaluate_reuse", "confirm_conditions", "caliber_differs", "avoid_direct_reuse"]),
    requirement: text, evidence: evidence.nullable(),
  }),
}).refine(({ registration: fact, advice }) => advice.evidence
  ? fact[advice.evidence.field].includes(advice.evidence.quote) : advice.kind === "confirm_conditions");
const searchEvidence = z.strictObject({
  scope: z.literal("visible_indicator_catalog"), directory: coverage, role: coverage,
  truncated: z.boolean(), queryFailed: z.boolean(), detailsComplete: z.boolean(),
});
const match = z.strictObject({
  status: z.enum(["REGISTERED", "NOT_FOUND", "UNKNOWN"]), coverage, search: searchEvidence.nullable(),
  candidates: z.array(candidate), suggestion: z.literal("evaluate_new").nullable(),
}).refine(value => {
  const expected = value.candidates.length ? "REGISTERED" : value.coverage === "complete" ? "NOT_FOUND" : "UNKNOWN";
  const search = value.search;
  if (value.coverage === "complete" && search && (search.directory !== "complete" || search.role !== "complete"
    || search.queryFailed || search.truncated || !search.detailsComplete)) return false;
  return value.status === expected && (value.suggestion === "evaluate_new") === (expected === "NOT_FOUND");
});

// The server locates excerpts by Unicode code point, including in mixed-script queries.
function at(source: string, quote: string, start: number) {
  return [...source].slice(start, start + [...quote].length).join("") === quote;
}
const reference = z.strictObject({
  parent: registration, part: z.enum(["numerator", "denominator", "left", "right"]),
  fragment: text.min(1), formulaOffset: offset, evidence, evidenceOffset: offset,
}).refine(ref => at(ref.parent.caliberFormula, ref.fragment, ref.formulaOffset)
  && ref.evidence.field === "caliber" && at(ref.parent.caliber, ref.evidence.quote, ref.evidenceOffset));
const operand = z.strictObject({
  label: excerpt, requirement: excerpt, sourceOffset: offset, match, formula_reference: z.array(reference),
});
const zeroDenominator = z.strictObject({
  status: z.enum(["not_applicable", "pending", "user_specified", "registered", "conflict"]),
  userRequirement: text.nullable(), registeredEvidence: evidence.nullable(), parent: citation.nullable(),
});

// Recognize bounded arithmetic without evaluating it. Unary signs and numeric literals
// belong to the expression, and only single-letter variables can reference operands.
function bindsOperands(expression: string, operands: Record<string, unknown>): boolean {
  const tokens = expression.match(/0x[0-9a-f]+|0o[0-7]+|0b[01]+|(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?|[a-z()+*/-]/g) ?? [];
  if (tokens.join("") !== expression.replaceAll(" ", "")) return false;
  const used = new Set<string>();
  let depth = 0;
  let needsValue = true;
  for (const token of tokens) {
    if (needsValue) {
      if (token === "(") depth++;
      else if (token !== "+" && token !== "-") {
        if (/^[a-z]$/.test(token)) used.add(token);
        else if (!Number.isFinite(Number(token))) return false;
        needsValue = false;
      }
    } else if (token === ")" && depth > 0) depth--;
    else if (["+", "-", "*", "/"].includes(token)) needsValue = true;
    else return false;
  }
  return !needsValue && depth === 0 && used.size > 0 && used.size === Object.keys(operands).length
    && [...used].every(key => Object.hasOwn(operands, key));
}

const branch = z.strictObject({
  expression: text.min(1).max(128), operands: z.record(text.regex(/^[a-z]$/), operand),
  target: match, zeroDenominator,
}).refine(({ expression, operands, target, zeroDenominator: zero }) => {
  if (!bindsOperands(expression, operands)) return false;
  const registered = zero.status === "registered" || zero.status === "conflict";
  const quote = zero.registeredEvidence;
  if (registered) {
    if (!quote || !target.candidates.some(({ registration: fact }) =>
      fact.citation.assetId === zero.parent?.assetId && fact.citation.indicatorReference === zero.parent?.indicatorReference
      && fact[quote.field].includes(quote.quote))) return false;
  } else if (quote || zero.parent) return false;
  if (zero.status === "user_specified") return !!zero.userRequirement;
  return registered || zero.userRequirement === null;
});
const development = z.strictObject({
  intent: z.literal("indicator_development"), query: excerpt, target: excerpt,
  conditions: z.array(excerpt).max(16), pending: z.array(z.enum(["scope", "grain", "unit", "business_rule"])).max(4),
  branches: z.array(branch).min(1).max(8),
}).refine(value => value.query.includes(value.target) && value.conditions.every(c => value.query.includes(c))
  && new Set(value.branches.map(b => b.expression)).size === value.branches.length
  && value.branches.every(b => (!b.zeroDenominator.userRequirement || value.query.includes(b.zeroDenominator.userRequirement))
    && Object.values(b.operands).every(op => at(value.query, op.requirement, op.sourceOffset))));

const answer = z.strictObject({
  status: z.enum(["answered", "partial_answer"]),
  reasonCode: z.enum(["ai_disabled", "llm_not_configured", "retrieval_disabled", "retrieval_timeout",
    "retrieval_unavailable", "asset_verification_unavailable", "retrieval_degraded_without_evidence",
    "partial_results", "insufficient_evidence", "llm_timeout", "llm_busy", "llm_unavailable",
    "llm_daily_quota_exceeded", "llm_quota_unavailable", "invalid_model_output", "invalid_citation",
    "ambiguous_scope", "metadata_count_unavailable"]).nullish(),
  development,
});

export type DevelopmentAnswer = z.infer<typeof answer>;
export type DevelopmentMatch = z.infer<typeof match>;
export type IndicatorRegistration = z.infer<typeof registration>;

export function parseDevelopmentAnswer(value: unknown, query: string): DevelopmentAnswer {
  const parsed = answer.safeParse(value);
  if (!parsed.success || parsed.data.development.query !== query) throw new Error("指标研发结果与请求契约不一致。");
  return parsed.data;
}

export function developmentCounts(result: DevelopmentAnswer["development"]) {
  const variables = new Set<string>();
  const assets = new Set<string>();
  let missing = 0;
  let unknown = 0;
  for (const b of result.branches) {
    for (const [key, op] of Object.entries(b.operands)) {
      variables.add(key);
      for (const c of op.match.candidates) assets.add(c.registration.citation.assetId);
      if (op.match.status === "NOT_FOUND") missing++;
      if (op.match.status === "UNKNOWN") unknown++;
    }
  }
  return { variables: variables.size, assets: assets.size, missing, unknown };
}
