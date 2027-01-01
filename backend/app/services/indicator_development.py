"""Publish a development result against current DAP indicator details."""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import Field, ValidationError

from ..application import RequestContext
from ..authorization.core import AuthorizationService, AuthorizationSubject
from ..contracts.indicator_development import (
    AdviceKind,
    AssetMatch,
    Candidate,
    CandidateAdvice,
    Coverage,
    DevelopmentContract,
    DevelopmentPlan,
    Evidence,
    FormulaBranch,
    FormulaPart,
    FormulaReference,
    IndicatorCitation,
    IndicatorDevelopmentRequest,
    IndicatorDevelopmentResult,
    OperandResult,
    Registration,
    SearchEvidence,
    expression_operands,
)
from ..fastapi.public_catalog import project_public_catalog_value
from ..settings import PublicCatalogProfile, get_public_catalog_profile
from .indicator_development_formula import (
    bind_formula_reference, contains_intact_excerpt, identifier_tokens, intact_excerpt_offset,
    is_derived_registration,
    registered_denominator, verify_target_operator, zero_policy,
)
from .indicator_service import IndicatorDataSourceError, IndicatorNotFoundError, indicator_service


@dataclass(frozen=True)
class RoleLookup:
    """Backend retrieval evidence for one role, in the session's visible catalog.

    candidate_ids contains relevant independent registrations, not the raw top-K
    pool. The retriever owns both coverage dimensions, never the comparison LLM.
    """

    coverage: Coverage = "insufficient_evidence"
    candidate_ids: tuple[str, ...] = ()
    formula_parent_ids: tuple[str, ...] = ()
    truncated: bool = False
    query_failed: bool = False
    details_complete: bool = True
    # A DAP-side unique literal across the approved projection, independent of Top-K.
    verified_literal: str | None = None


@dataclass(frozen=True)
class DevelopmentLookup:
    request_key: object = field(repr=False)
    directory: Coverage = "catalog_incomplete"
    operands: Mapping[str, RoleLookup] = field(default_factory=dict)
    # Each expression gets its own target search, including a complete negative.
    targets: Mapping[str, RoleLookup] = field(default_factory=dict)
    # Used only to intersect already verified formula parents, never to expand reads.
    target_pool: frozenset[str] = frozenset()


class AdviceProposal(DevelopmentContract):
    kind: AdviceKind
    evidence: Evidence

    def supported_by(self, row: Registration) -> bool:
        return contains_intact_excerpt(getattr(row, self.evidence.field), self.evidence.quote)


class ReferenceProposal(DevelopmentContract):
    parent_id: str
    part: FormulaPart
    fragment: str = Field(min_length=1, max_length=4000)
    quote: str = Field(min_length=1, max_length=4000)


class RoleProposal(DevelopmentContract):
    advice: dict[str, AdviceProposal] = Field(default_factory=dict, max_length=100)
    formula_reference: list[ReferenceProposal] = Field(default_factory=list, max_length=100)


class Comparison(DevelopmentContract):
    operands: dict[str, RoleProposal] = Field(default_factory=dict, max_length=26)
    targets: dict[str, RoleProposal] = Field(default_factory=dict, max_length=8)


def _ratio_roles(expression: str) -> dict[str, str]:
    """Bind role words only to a named operand on one side of this branch's outer division."""
    root = ast.parse(expression, mode="eval").body
    if not isinstance(root, ast.BinOp) or not isinstance(root.op, ast.Div):
        return {}
    roles = {}
    for side, other, role in ((root.left, root.right, "分子"), (root.right, root.left, "分母")):
        if isinstance(side, ast.Name) and not any(
            isinstance(n, ast.Name) and n.id == side.id for n in ast.walk(other)
        ):
            roles[side.id] = role
    return roles


def _branch_conditions(
    query: str, plan: DevelopmentPlan, expression: str, labels: Mapping[str, str | None],
) -> dict[str, str]:
    """Distribute original clauses to their branch and subject before comparing registrations."""
    sources = {key: operand.sourceQuote for key, operand in plan.operands.items()}
    sources["target"] = plan.target
    conditions = {key: [] for key in sources}
    roles = {role: key for key, role in _ratio_roles(expression).items()}
    roles.update({"目标": "target", "目标指标": "target"})
    subjects: dict[str, set[str]] = {}
    for key, source in sources.items():
        subjects.setdefault(source, set()).add(key)
        if label := labels.get(key):
            subjects.setdefault(label, set()).add(key)
    # Longest first distinguishes a specific name from another name contained in it.
    names = re.compile("|".join(re.escape(name) for name in sorted(subjects, key=len, reverse=True)))
    formulas = sorted({"".join(expr.split()) for expr in plan.expressions}, key=len, reverse=True)
    formula_patterns = [r"[ \t]*".join(map(re.escape, formula)) for formula in formulas]
    selector = re.compile(r"^(" + "|".join(formula_patterns) + r")(?![A-Za-z0-9_().+*/-])\s*[：:]?\s*")
    current = "".join(expression.split())

    def condition_tail(text: str) -> str:
        # Only consume a separator right after a recognized subject. Keep
        # question marks, negations and punctuation inside the condition.
        return re.sub(r"^[:：]\s*", "", text.strip())

    # Keep question marks on their clause, including the tail after a named
    # operand. A question cannot establish a mandatory inclusion.
    for clause in re.split(r"[，,。；;！!\n]|(?<=[？?])", query):
        clause = clause.strip()
        branch = selector.match(clause)
        if branch:
            if "".join(branch[1].split()) != current:
                continue
            clause = clause[branch.end() :]
        qualifier = re.match(r"(分子|分母|目标指标|目标)", clause)
        if qualifier:
            key = roles.get(qualifier[1])
            if key:
                conditions[key].append(condition_tail(clause[qualifier.end() :]))
            continue
        # A name in the object of a condition does not identify its subject.
        predicate = re.search(r"不要|排除|不含|不计入|不算|必须(?:包含|纳入|计入)", clause)
        mentions = list(names.finditer(clause, endpos=predicate.start() if predicate else len(clause)))
        owners = {key for mention in mentions for key in subjects[mention[0]]}
        if len(owners) == 1:
            key = next(iter(owners))
            # Keep conditions beyond a short sourceQuote, including a suffix
            # exclusion whose value follows the named subject.
            tail = clause[mentions[0].end() :].strip() if mentions[0].start() == 0 else ""
            conditions[key].append(clause)
            if tail:
                conditions[key].append(condition_tail(tail.removeprefix("的")))
        else:
            for key, source in sources.items():
                if clause in source or (not owners and len(plan.operands) == 1 and key != "target"):
                    conditions[key].append(clause)
                elif source in clause:
                    conditions[key].append(source)
    return {key: "，".join(clauses) for key, clauses in conditions.items()}


def _excluded_condition(query: str, caliber: str) -> str | None:
    # Generic, clause-local exclusion syntax. Return the actual condition to review.
    prefix = r"(?:我)?(?:要求|必须|需要|请)?(?:不要|排除|不含|不计入)\s*(\S+)"
    suffix = r"(\S+?)(?:一概|均|都)?(?:不算|不计入)"
    for clause in query.split("，"):
        clause = clause.strip()
        if clause.endswith(("？", "?")):
            continue
        for pattern in (prefix, suffix):
            match = re.fullmatch(pattern, clause)
            if not match:
                continue
            value = match[1]
            literal = re.escape(value)
            already_excluded = re.search(
                rf"(?:不要|排除|不含|不计入){literal}|{literal}(?:一概|均|都)?(?:不算|不计入)", caliber
            )
            if value in caliber and not already_excluded:
                return match.group()
    return None


def _inclusion_conflict(conditions: str, caliber: str) -> str | None:
    # Only an explicit requirement and a complete exclusion of the same
    # object prove a contradiction. A mention, question or substring cannot.
    exclusions = set()
    for clause in re.split(r"[，,。；;！？!?\n]", caliber):
        match = re.fullmatch(r"(?:不含|不包含|不计入|排除)\s*(.+)", clause.strip())
        if match:
            exclusions.add(match[1])
    for clause in conditions.split("，"):
        if clause.endswith(("？", "?")):
            continue
        required = re.fullmatch(r"必须(?:包含|纳入|计入)\s*(.+)", clause.strip())
        if required and required[1] in exclusions:
            return required[0]
    return None


def _advice(
    row: Registration, proposal: AdviceProposal | None, query: str, requirement: str, conditions: str
) -> CandidateAdvice:
    evidence = proposal.evidence if proposal and proposal.supported_by(row) else None
    kind = proposal.kind if proposal and evidence else "confirm_conditions"
    conflict = _excluded_condition(conditions, row.caliber) or _inclusion_conflict(conditions, row.caliber)
    if conflict:
        kind = "caliber_differs"
        evidence = Evidence(field="caliber", quote=row.caliber)
    elif kind == "evaluate_reuse":
        # The registration proves existence. More specific free-text conditions
        # than the quoted registration can establish stay open for review.
        if (
            row.status != "enabled"
            or row.semanticState != "certified"
            or not row.caliber
            or (query != row.name and not contains_intact_excerpt(evidence.quote, requirement))
        ):
            kind = "confirm_conditions"
    return CandidateAdvice(kind=kind, evidence=evidence, requirement=conflict or requirement)


_LITERAL_ID = r"[A-Za-z][A-Za-z0-9_.-]*"
_EXPLICIT_CODE = re.compile(r"(?:编码|编号|代码)\s*[:：]?\s*(" + _LITERAL_ID + r")")
# Without a marker, require a letter-led identifier containing a digit.
# Ordinary units, abbreviations and years in parentheses are not codes.
_BARE_CODE = re.compile(r"(?=[A-Za-z0-9_.-]*[0-9])[A-Za-z][A-Za-z0-9_]*(?:[.-][A-Za-z0-9_]+)*")
# Notice the whole parenthesis even if the user lists multiple codes.
# Only a single complete marker is eligible for positive binding below.
_CODE_QUALIFIER = re.compile(
    r"[（(]\s*(?:" + _EXPLICIT_CODE.pattern + "|" + _BARE_CODE.pattern + r")(?![A-Za-z0-9_.-])[^()（）]*[)）]"
)


def registration_pair(source: str) -> tuple[str, str] | None:
    """Read the name and code from a single qualified target or operand."""
    opening = {"）": "（", ")": "("}.get(source[-1:])
    if not opening:
        return None
    name, _, marker = source[:-1].rpartition(opening)
    name, marker = name.rstrip(), marker.strip()
    if not name or _EXPLICIT_CODE.search(name) or _CODE_QUALIFIER.search(name):
        return None
    if match := _EXPLICIT_CODE.fullmatch(marker):
        return name, match[1]
    if _BARE_CODE.fullmatch(marker):
        return name, marker
    return None


def _qualified_name_start(prefix: str) -> bool:
    # Chinese names need not have a word separator. Accept an entire clause
    # lead or an explicit formula boundary, never a suffix of an arbitrary name.
    lead = re.split(r'[，,。；;：:！？!?、“「"\n]', prefix)[-1].strip()
    if not lead or lead.endswith(("除以", "乘以", "加上", "减去", "÷", "×", "/", "*", "+")):
        return True
    return re.fullmatch(
        r"(?:请(?:帮我)?|帮我|我想|我要|我需要)?(?:研发|设计|开发|构建|计算|核对|核验)(?:一个)?"
        r"|(?:目标指标|目标|分子|分母)(?:分别)?(?:为|是|用|取)|用|以|按|取", lead,
    ) is not None


def clipped_qualification(query: str, excerpt: str, *, qualified: bool) -> bool:
    # Use the same original span as sourceOffset. Neither a bare name next
    # to a qualifier nor an excerpt inside it preserves the user's identity.
    start = intact_excerpt_offset(query, excerpt)
    if start is None or (qualified and not _qualified_name_start(query[:start])):
        return True
    end = start + len(excerpt)
    return any(
        (start < marker.end() and end > marker.start() and not (qualified and marker.end() == end))
        or (end <= marker.start() and not query[end:marker.start()].strip())
        for marker in _CODE_QUALIFIER.finditer(query)
    )


def quotes_registration_pair(row: Registration, label: str, source: str | None) -> bool:
    """The complete role must quote the registered name and its own code."""
    return label == source and label.startswith(row.name) and registration_pair(label) == (
        row.name.rstrip(), row.citation.asset_id
    )


def _names_registration(row: Registration, label: str, requirement: str) -> bool:
    return label in (row.name, row.citation.asset_id) or quotes_registration_pair(row, label, requirement)


def requests_registration(row: Registration, label: str, requirement: str) -> bool:
    if label not in requirement:
        return False
    if _names_registration(row, label, requirement):
        return True
    # An explicit time-qualified ratio can be an operand in its own right.
    return label.endswith(row.name) and bool(re.fullmatch(r"(?:当|本|该|每|上)[日周月季年]", label.removesuffix(row.name)))


def _only_formula_source(row: Registration, parents: set[str], label: str, requirement: str) -> bool:
    derived = row.citation.asset_id in parents or is_derived_registration(row)
    return derived and not requests_registration(row, label, requirement)


def _requested_codes(text: str) -> set[str]:
    if pair := registration_pair(text):
        return {pair[1]}
    if re.fullmatch(_LITERAL_ID, text) and re.search(r"[0-9_]", text):
        return {text}
    return set(_EXPLICIT_CODE.findall(text))


def _operand_codes(source: str) -> set[str]:
    # A sentence-final period is not part of an operand code. Keep internal dots and suffixes.
    return {code.rstrip(".") for code in _requested_codes(source)}


def bind_proposed_reference(
    parent: Registration, ref: ReferenceProposal, *, label: str, source: str | None,
) -> FormulaReference | None:
    """Use the same operand identity for search coverage and publication."""
    if not source or label not in source:
        return None
    codes = _operand_codes(source)
    if len(codes) > 1:
        return None
    code = next(iter(codes), None)
    if label == code and (pair := registration_pair(source)):
        # A code-only search label must not erase the name supplied alongside it.
        label = pair[0]
    return bind_formula_reference(
        parent, operand=label, code=code,
        part=ref.part, fragment=ref.fragment, quote=ref.quote,
    )


def _bound_label(
    label: str, source: str, scope: RoleLookup, rows: dict[str, Registration],
) -> str | None:
    # A code elsewhere in the question cannot name this operand or claim its conditions.
    codes = _requested_codes(label)
    if not codes or label == source:
        return label
    requested = _operand_codes(source)
    if codes.issubset(requested or identifier_tokens(source)):
        return label
    # A name like UV_7D can itself look like a code. Only a verified registration
    # from this operand's pool can bind that name to a different explicit code.
    for code in requested.intersection(scope.candidate_ids):
        if code in rows and rows[code].name == label:
            return label
    return None


def _resolve_role(
    *,
    label: str | None,
    requirement: str,
    query: str,
    conditions: str,
    lookup: RoleLookup,
    directory: Coverage,
    proposed: RoleProposal,
    rows: dict[str, Registration],
    operand: bool,
) -> tuple[AssetMatch, list[FormulaReference]]:
    coverage = lookup.coverage if lookup.coverage != "complete" else directory
    ids = set(lookup.candidate_ids)
    parents = set(lookup.formula_parent_ids)
    if (ids | parents) - rows.keys() or proposed.advice.keys() - ids:
        coverage = "verification_incomplete"
    search = SearchEvidence(
        directory=directory, role=lookup.coverage,
        truncated=lookup.truncated or lookup.coverage == "candidates_truncated",
        queryFailed=lookup.query_failed or lookup.coverage == "retrieval_failed",
        detailsComplete=lookup.details_complete and not ((ids | parents) - rows.keys())
        and directory != "verification_incomplete",
    )
    # Even a complete lookup under the wrong code cannot establish absence.
    pair = registration_pair(requirement)
    if label is None or clipped_qualification(query, requirement, qualified=pair is not None):
        if coverage == "complete":
            coverage = "insufficient_evidence"
        return AssetMatch(status="UNKNOWN", coverage=coverage, search=search, candidates=[]), []

    candidates = []
    # Both parts of a user-supplied registration must agree. A grounded
    # quote or a shorter planner label cannot override a conflicting name.
    requested_codes = _requested_codes(label)
    if operand:
        requested_codes = _operand_codes(requirement) or requested_codes
    for code in dict.fromkeys(lookup.candidate_ids):
        row = rows.get(code)
        if row and pair and pair != (row.name.rstrip(), row.citation.asset_id):
            coverage = "insufficient_evidence"
            continue
        if row and requested_codes and code not in requested_codes:
            coverage = "insufficient_evidence"
            continue
        if row and operand and _only_formula_source(row, parents, label, requirement):
            if code not in parents:
                coverage = "insufficient_evidence"
            continue
        if row:
            candidates.append(
                Candidate(
                    registration=row,
                    advice=_advice(row, proposed.advice.get(code), query, requirement, conditions),
                )
            )
    refs: list[FormulaReference] = []
    for ref in proposed.formula_reference:
        if ref.parent_id not in parents:
            coverage = "verification_incomplete"
            continue
        if operand and ref.parent_id in rows:
            bound = bind_proposed_reference(rows[ref.parent_id], ref, label=label, source=requirement)
            if bound and bound not in refs:
                refs.append(bound)
    status = "REGISTERED" if candidates else ("NOT_FOUND" if coverage == "complete" else "UNKNOWN")
    return AssetMatch(
        status=status,
        coverage=coverage,
        search=search,
        candidates=candidates,
        suggestion="evaluate_new" if status == "NOT_FOUND" else None,
    ), refs


def comparison_evidence(rows, metadata):
    """Snapshot all projected evidence used for role selection, excluding the read timestamp."""
    return {code: (row.model_dump(exclude={"verifiedAt"}), metadata[code]) for code, row in rows.items()}


def _denominator_reference(lookup, rows, plan, key, match):
    """Read only the intersection of the two role pools after the final recheck."""
    concept = plan.operands[key]
    if concept.sourceQuote != concept.label:
        return None
    scope = lookup.operands.get(key, RoleLookup())
    parents = [
        rows[code] for code in lookup.target_pool.intersection(scope.formula_parent_ids)
        if code in rows and plan.target in (code, rows[code].name)
    ]
    exact = [
        c.registration for c in match.candidates
        if _names_registration(c.registration, concept.label, concept.sourceQuote)
    ]
    if len(parents) != 1 or len(exact) != 1:
        return None
    ref = registered_denominator(parents[0], exact[0])
    # A different name on the numerator side must not conceal the same code.
    if ref and exact[0].citation.asset_id in identifier_tokens(ref.parent.caliber[:ref.evidenceOffset]):
        return None
    return ref


IndicatorCatalogAccess = tuple[PublicCatalogProfile, AuthorizationSubject | None]


def indicator_catalog_access(
    context: RequestContext, authorization: AuthorizationService,
) -> IndicatorCatalogAccess | None:
    """Resolve the current indicator read grant and its catalog projection."""
    try:
        decision = authorization.authorize(context.identity, "indicator:read")
        if not decision.allowed:
            return None
        if decision.authenticated and decision.subject is not None:
            return "internal", decision.subject
        if context.identity is None:
            profile = get_public_catalog_profile()
            if profile != "disabled":
                return profile, None
    except Exception:
        # An unverified signed session cannot fall back to anonymous evidence.
        pass
    return None


class DevelopmentReview:
    """Request-local authority boundary created before retrieval, never a shared cache."""

    def __init__(
        self,
        request: IndicatorDevelopmentRequest,
        plan: DevelopmentPlan,
        *,
        context: RequestContext,
        authorization: AuthorizationService,
        read_detail: Callable[[str], dict] = indicator_service.get_indicator_detail,
    ):
        if plan.target not in request.query or any(
            item.sourceQuote not in request.query for item in plan.operands.values()
        ):
            raise ValueError("development plan needs a source excerpt for each role")
        query_tokens = identifier_tokens(request.query)
        labels = [plan.target, *(item.label for item in plan.operands.values()),
                  *(item.sourceQuote for item in plan.operands.values())]
        for label in labels:
            if any(token not in query_tokens and (token.isupper() or re.search(r"[0-9_]", token))
                   for token in identifier_tokens(label)):
                raise ValueError("unbound identifier in development plan")
        if any(condition not in request.query for condition in plan.conditions):
            raise ValueError("conditions must quote the original request")
        self.request = request.model_copy(deep=True)
        self.plan = plan.model_copy(deep=True)
        self.context = context
        self.authorization = authorization
        self.read_detail = read_detail
        self._request_key = object()
        self.access = self._current_access()

    def lookup(
        self,
        directory: Coverage = "catalog_incomplete",
        operands: Mapping[str, RoleLookup] | None = None,
        targets: Mapping[str, RoleLookup] | None = None,
        *,
        target_pool: tuple[str, ...] = (),
    ) -> DevelopmentLookup:
        """Seal retrieval outcomes for this request before passing evidence to comparison."""
        return DevelopmentLookup(
            self._request_key, directory, dict(operands or {}), dict(targets or {}), frozenset(target_pool),
        )

    def _current_access(self):
        return indicator_catalog_access(self.context, self.authorization)

    def access_is_current(self) -> bool:
        return self.access is not None and self._current_access() == self.access

    def read_evidence(self, codes: set[str], *, check_cancelled=lambda: None):
        """Read projected registrations and comparison-only metadata under the same grant."""
        if not self.access_is_current():
            return {}, {}
        rows, metadata = self._read_rows(codes, self.access[0], check_cancelled)
        return (rows, metadata) if self.access_is_current() else ({}, {})

    def _read_rows(self, codes, profile, check_cancelled):
        rows = {}
        metadata = {}
        for code in sorted(codes):
            check_cancelled()
            try:
                raw = self.read_detail(code)
                if not isinstance(raw, dict) or raw.get("id") != code:
                    continue
                detail = project_public_catalog_value(raw, profile=profile)
                rows[code] = Registration(
                    citation=IndicatorCitation(assetId=code),
                    verifiedAt=datetime.now(UTC),
                    name=detail["name"],
                    meaning=detail.get("meaning", ""),
                    caliber=detail.get("caliber", ""),
                    caliberFormula=detail.get("caliberFormula", ""),
                    aggregation=detail.get("aggregation"),
                    semanticState=detail.get("semanticState", ""),
                    status=detail.get("status", ""),
                )
                metadata[code] = {}
                if self.access[1] is None:
                    continue
                metadata[code] = {key: detail.get(key) for key in ("caliberSql", "resultTableName", "resultFieldName")}
                metadata[code]["sources"] = [
                    {k: str(source.get(k) or "")[:128] for k in ("tableName", "fieldName")}
                    for source in detail.get("sources", [])[:8]
                    if isinstance(source, dict) and source.get("availability") == "available"
                ]
            except (
                IndicatorDataSourceError,
                IndicatorNotFoundError,
                PermissionError,
                TimeoutError,
                ConnectionError,
                KeyError,
                ValidationError,
            ):
                continue
        return rows, metadata

    def publish(self, lookup: DevelopmentLookup, comparison: Comparison, *, baseline=None, check_cancelled=lambda: None) -> IndicatorDevelopmentResult:
        """Only server-scoped IDs may cause a detail read; model IDs never expand the pool."""
        if lookup.request_key is not self._request_key:
            raise ValueError("lookup belongs to a different development request")
        rows = {}
        readable = self.access is not None and self._current_access() == self.access
        if readable:
            scopes = [lookup.operands[k] for k in self.plan.operands if k in lookup.operands]
            scopes.extend(lookup.targets[e] for e in self.plan.expressions if e in lookup.targets)
            codes = {c for scope in scopes for c in (*scope.candidate_ids, *scope.formula_parent_ids)}
            rows, metadata = self._read_rows(codes, self.access[0], check_cancelled)
            if baseline is not None:
                current = comparison_evidence(rows, metadata)
                rows = {code: row for code, row in rows.items() if current[code] == baseline.get(code)}
        if not readable or self._current_access() != self.access:
            lookup = self.lookup(directory="verification_incomplete")
            comparison, rows = Comparison(), {}

        def resolve(label, requirement, lookup_role, proposal, conditions, operand=False):
            return _resolve_role(
                label=label,
                requirement=requirement,
                query=self.request.query,
                conditions=conditions,
                lookup=lookup_role or RoleLookup(),
                directory=lookup.directory,
                proposed=proposal or RoleProposal(),
                rows=rows,
                operand=operand,
            )

        labels = {
            k: _bound_label(item.label, item.sourceQuote, lookup.operands.get(k, RoleLookup()), rows)
            for k, item in self.plan.operands.items()
        }
        branches = []
        for expr in self.plan.expressions:
            conditions = _branch_conditions(self.request.query, self.plan, expr, labels)
            roles = _ratio_roles(expr)
            operands = {}
            for key in expression_operands(expr):
                concept = self.plan.operands[key]
                label = labels[key]
                match, refs = resolve(
                    label,
                    concept.sourceQuote,
                    lookup.operands.get(key),
                    comparison.operands.get(key),
                    conditions[key],
                    operand=True,
                )
                if label and roles.get(key) == "分母":
                    ref = _denominator_reference(lookup, rows, self.plan, key, match)
                    if ref and not any(r.parent == ref.parent and r.part == ref.part for r in refs):
                        refs.append(ref)
                offset = intact_excerpt_offset(self.request.query, concept.sourceQuote)
                operands[key] = OperandResult(
                    label=label or concept.sourceQuote,
                    requirement=concept.sourceQuote,
                    sourceOffset=offset if offset is not None else self.request.query.index(concept.sourceQuote),
                    match=match,
                    formula_reference=refs,
                )
            target, _ = resolve(
                self.plan.target,
                self.plan.target,
                lookup.targets.get(expr),
                comparison.targets.get(expr),
                conditions["target"],
            )
            verify_target_operator(target, expr, operands, lookup.operands, self.request.query)
            branches.append(
                FormulaBranch(
                    expression=expr,
                    operands=operands,
                    target=target,
                    zeroDenominator=zero_policy(
                        expr, target, self.request.query, multi_branch=len(self.plan.expressions) > 1
                    ),
                )
            )
        branches.sort(key=lambda b: b.target.status != "REGISTERED")
        # Keep explicit restrictions even when the query-only model omits them.
        conditions = list(self.plan.conditions)
        for clause in re.split(r"[。；;！？!?\n]", self.request.query):
            clause = clause.strip()
            if clause and re.search(r"仅|只|不|除外|排除|剔除|包含|含|必须|限定", clause):
                if clause not in conditions:
                    conditions.append(clause)
        if len(conditions) > 16:
            conditions = [self.request.query]
        return IndicatorDevelopmentResult(
            query=self.request.query, target=self.plan.target, branches=branches,
            conditions=conditions, pending=self.plan.pending
        )
