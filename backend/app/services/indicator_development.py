"""Publish an internal B+ development result against current DAP indicator details."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import Field, ValidationError

from ..application import RequestContext
from ..authorization.core import AuthorizationService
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
    expression_operands,
)
from ..fastapi.public_catalog import project_public_catalog_value
from ..settings import get_public_catalog_profile
from .indicator_development_formula import bind_formula_reference, zero_policy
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


@dataclass(frozen=True)
class DevelopmentLookup:
    request_key: object = field(repr=False)
    directory: Coverage = "catalog_incomplete"
    operands: Mapping[str, RoleLookup] = field(default_factory=dict)
    # Each expression gets its own target search, including a complete negative.
    targets: Mapping[str, RoleLookup] = field(default_factory=dict)


class AdviceProposal(DevelopmentContract):
    kind: AdviceKind
    evidence: Evidence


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


def _excluded_condition(query: str, caliber: str) -> str | None:
    # Generic, clause-local exclusion syntax. Return the actual condition to review.
    prefix = r"(?:不要|排除|不含|不计入)([^，,。；;？！\s]+)"
    suffix = r"(?:^|[，,。；;\s])([^，,。；;？！\s]+?)(?:一概|均|都)?(?:不算|不计入)"
    for pattern in (prefix, suffix):
        for match in re.finditer(pattern, query):
            value = match[1]
            if value in caliber and not re.search(r"(?:排除|不含|不计入)" + re.escape(value), caliber):
                return match.group().strip("，,。；; ")
    return None


def _advice(
    row: Registration, proposal: AdviceProposal | None, query: str, requirement: str
) -> CandidateAdvice:
    evidence = proposal.evidence if proposal else None
    if evidence and evidence.quote not in getattr(row, evidence.field):
        evidence = None
    kind = proposal.kind if proposal and evidence else "confirm_conditions"
    conflict = _excluded_condition(query, row.caliber)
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
            or (query != row.name and requirement not in evidence.quote)
        ):
            kind = "confirm_conditions"
    return CandidateAdvice(kind=kind, evidence=evidence, requirement=conflict or requirement)


def _only_formula_source(row: Registration, parents: set[str], label: str, requirement: str) -> bool:
    derived = (
        row.citation.asset_id in parents
        or row.aggregation in {"AVG", "RATIO"}
        or any(c in row.caliberFormula for c in "/÷")
    )
    explicitly_requested = label in (row.name, row.citation.asset_id) and label in requirement
    return derived and not explicitly_requested


def _resolve_role(
    *,
    label: str,
    requirement: str,
    query: str,
    lookup: RoleLookup,
    directory: Coverage,
    proposed: RoleProposal,
    rows: dict[str, Registration],
    operand: bool,
):
    coverage = directory if directory != "complete" else lookup.coverage
    ids = set(lookup.candidate_ids)
    parents = set(lookup.formula_parent_ids)
    if (ids | parents) - rows.keys() or proposed.advice.keys() - ids:
        coverage = "verification_incomplete"
    candidates = []
    for code in dict.fromkeys(lookup.candidate_ids):
        row = rows.get(code)
        if (
            row
            and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", requirement)
            and re.search(r"[0-9_]", requirement)
            and code != requirement
        ):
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
                    advice=_advice(row, proposed.advice.get(code), query, requirement),
                )
            )
    refs: list[FormulaReference] = []
    for ref in proposed.formula_reference:
        if ref.parent_id not in parents:
            coverage = "verification_incomplete"
            continue
        if operand and label in requirement and ref.parent_id in rows:
            bound = bind_formula_reference(
                rows[ref.parent_id],
                operand=label,
                part=ref.part,
                fragment=ref.fragment,
                quote=ref.quote,
            )
            if bound and bound not in refs:
                refs.append(bound)
    status = "REGISTERED" if candidates else ("NOT_FOUND" if coverage == "complete" else "UNKNOWN")
    return AssetMatch(
        status=status,
        coverage=coverage,
        candidates=candidates,
        suggestion="evaluate_new" if status == "NOT_FOUND" else None,
    ), refs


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
        for item in plan.operands.values():
            # Only the user's own wording or a verified citation may carry an ID.
            identifiers = re.findall(r"[A-Za-z][A-Za-z0-9_]*", item.label)
            if any(
                token not in request.query and (token.isupper() or re.search(r"[0-9_]", token))
                for token in identifiers
            ):
                raise ValueError("unbound identifier in inferred label")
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
    ) -> DevelopmentLookup:
        """Seal retrieval outcomes for this request before passing evidence to comparison."""
        return DevelopmentLookup(self._request_key, directory, dict(operands or {}), dict(targets or {}))

    def _current_access(self):
        try:
            decision = self.authorization.authorize(self.context.identity, "indicator:read")
            if decision.allowed:
                profile = "internal" if decision.authenticated else get_public_catalog_profile()
                if profile != "disabled":
                    return profile, decision.subject
        except Exception:
            # Authorization backend unavailable. Publish no catalog-derived information.
            pass
        return None

    def _read_rows(self, codes: set[str], profile) -> dict[str, Registration]:
        rows = {}
        for code in codes:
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
        return rows

    def publish(self, lookup: DevelopmentLookup, comparison: Comparison) -> IndicatorDevelopmentResult:
        """Only server-scoped IDs may cause a detail read; model IDs never expand the pool."""
        if lookup.request_key is not self._request_key:
            raise ValueError("lookup belongs to a different development request")
        rows = {}
        readable = self.access is not None and self._current_access() == self.access
        if readable:
            scopes = [lookup.operands[k] for k in self.plan.operands if k in lookup.operands]
            scopes.extend(lookup.targets[e] for e in self.plan.expressions if e in lookup.targets)
            codes = {c for scope in scopes for c in (*scope.candidate_ids, *scope.formula_parent_ids)}
            rows = self._read_rows(codes, self.access[0])
        if not readable or self._current_access() != self.access:
            lookup = self.lookup(directory="verification_incomplete")
            comparison, rows = Comparison(), {}

        def resolve(label, requirement, role, proposal, operand=False):
            return _resolve_role(
                label=label,
                requirement=requirement,
                query=self.request.query,
                lookup=role or RoleLookup(),
                directory=lookup.directory,
                proposed=proposal or RoleProposal(),
                rows=rows,
                operand=operand,
            )

        operands = {}
        for key, concept in self.plan.operands.items():
            match, refs = resolve(
                concept.label,
                concept.sourceQuote,
                lookup.operands.get(key),
                comparison.operands.get(key),
                True,
            )
            operands[key] = OperandResult(
                label=concept.label,
                requirement=concept.sourceQuote,
                sourceOffset=self.request.query.index(concept.sourceQuote),
                match=match,
                formula_reference=refs,
            )

        branches = []
        for expr in self.plan.expressions:
            target, _ = resolve(
                self.plan.target, self.plan.target, lookup.targets.get(expr), comparison.targets.get(expr)
            )
            branches.append(
                FormulaBranch(
                    expression=expr,
                    operands={key: operands[key] for key in expression_operands(expr)},
                    target=target,
                    zeroDenominator=zero_policy(
                        expr, target, self.request.query, multi_branch=len(self.plan.expressions) > 1
                    ),
                )
            )
        branches.sort(key=lambda b: b.target.status != "REGISTERED")
        return IndicatorDevelopmentResult(
            query=self.request.query, target=self.plan.target, branches=branches
        )
