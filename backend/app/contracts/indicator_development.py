"""Internal, single-turn indicator development branch. Internal Ask AI transport."""

from __future__ import annotations

import ast
import re
from math import isfinite
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, ConfigDict, Field, StringConstraints, model_validator

from .ai_ask import AiAskCitation, AiAskReason, StableTypedAssetId
from .models import ContractModel


class DevelopmentContract(ContractModel):
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=True)


QueryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
OperandKey = Annotated[str, Field(pattern=r"^[a-z]$")]
Coverage = Literal[
    "complete",
    "catalog_incomplete",
    "candidates_truncated",
    "retrieval_failed",
    "verification_incomplete",
    "insufficient_evidence",
]
AdviceKind = Literal["evaluate_reuse", "caliber_differs", "confirm_conditions", "avoid_direct_reuse"]
EvidenceField = Literal["caliber", "caliberFormula", "meaning"]
FormulaPart = Literal["numerator", "denominator", "left", "right"]


class IndicatorDevelopmentRequest(DevelopmentContract):
    intent: Literal["indicator_development"]
    query: QueryText


def expression_operands(expression: str) -> tuple[str, ...]:
    """Extract variables from bounded arithmetic without evaluating the expression."""
    if not re.fullmatch(r"[a-z0-9.()+*/ -]{1,128}", expression):
        raise ValueError("invalid indicator expression")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as error:
        raise ValueError("invalid indicator expression") from error
    nodes = list(ast.walk(tree))
    allowed = (
        ast.Expression,
        ast.BinOp,
        ast.UnaryOp,
        ast.Name,
        ast.Load,
        ast.Constant,
        ast.Add,
        ast.Sub,
        ast.Mult,
        ast.Div,
        ast.UAdd,
        ast.USub,
    )
    if len(nodes) > 64 or any(not isinstance(node, allowed) for node in nodes):
        raise ValueError("only bounded arithmetic is supported")
    if any(
        isinstance(n, ast.Constant) and (type(n.value) not in (int, float) or not isfinite(n.value))
        for n in nodes
    ):
        raise ValueError("invalid numeric operand")
    names = sorted((n for n in nodes if isinstance(n, ast.Name)), key=lambda n: n.col_offset)
    keys = tuple(dict.fromkeys(n.id for n in names))
    if not keys or any(len(key) != 1 for key in keys):
        raise ValueError("an expression needs named operands")
    return keys


class PlannedOperand(DevelopmentContract):
    # The query-only planner may infer an unnamed business concept. The source
    # excerpt is kept alongside the inference throughout review.
    label: QueryText
    sourceQuote: QueryText
    searchTerms: list[QueryText] = Field(default_factory=list, max_length=3)


class DevelopmentPlan(DevelopmentContract):
    """Query-only planning stage, created before candidate details are supplied."""

    target: QueryText
    targetTerms: list[QueryText] = Field(default_factory=list, max_length=3)
    conditions: list[QueryText] = Field(default_factory=list, max_length=16)
    pending: list[Literal["scope", "grain", "unit", "business_rule"]] = Field(default_factory=list, max_length=4)
    operands: dict[OperandKey, PlannedOperand] = Field(min_length=1, max_length=26)
    expressions: list[str] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def check_branches(self) -> Self:
        used = {key for expr in self.expressions for key in expression_operands(expr)}
        if used != self.operands.keys() or len(set(self.expressions)) != len(self.expressions):
            raise ValueError("each branch must resolve its operands and each operand must be used")
        return self


class IndicatorCitation(AiAskCitation):
    asset_type: Literal["indicator"] = Field(default="indicator", alias="assetType")
    asset_id: StableTypedAssetId = Field(alias="assetId")


class Registration(DevelopmentContract):
    citation: IndicatorCitation
    verifiedAt: AwareDatetime
    name: str = Field(min_length=1)
    caliber: str
    caliberFormula: str
    meaning: str
    aggregation: str | None
    semanticState: str
    status: str


class Evidence(DevelopmentContract):
    field: EvidenceField
    quote: str = Field(min_length=1, pattern=r"\S")


class CandidateAdvice(DevelopmentContract):
    kind: AdviceKind
    evidence: Evidence | None = None
    # A condition to compare with the registration, copied from the user's query.
    requirement: str


class Candidate(DevelopmentContract):
    registration: Registration
    advice: CandidateAdvice

    @model_validator(mode="after")
    def check_registration_quote(self) -> Self:
        evidence = self.advice.evidence
        if evidence and evidence.quote not in getattr(self.registration, evidence.field):
            raise ValueError("advice must quote the candidate's registered field")
        if self.advice.kind != "confirm_conditions" and not evidence:
            raise ValueError("a specific recommendation requires registered evidence")
        return self


class SearchEvidence(DevelopmentContract):
    scope: Literal["visible_indicator_catalog"] = "visible_indicator_catalog"
    directory: Coverage
    role: Coverage
    truncated: bool
    queryFailed: bool
    detailsComplete: bool


class AssetMatch(DevelopmentContract):
    status: Literal["REGISTERED", "NOT_FOUND", "UNKNOWN"]
    coverage: Coverage
    search: SearchEvidence | None = None
    candidates: list[Candidate]
    suggestion: Literal["evaluate_new"] | None = None

    @model_validator(mode="after")
    def check_match(self) -> Self:
        expected = (
            "REGISTERED" if self.candidates else ("NOT_FOUND" if self.coverage == "complete" else "UNKNOWN")
        )
        if self.status != expected or (self.suggestion == "evaluate_new") != (expected == "NOT_FOUND"):
            raise ValueError("match contradicts verified candidates or search coverage")
        return self


class FormulaReference(DevelopmentContract):
    parent: Registration
    part: FormulaPart
    fragment: str = Field(min_length=1)
    formulaOffset: int = Field(ge=0)
    evidence: Evidence
    evidenceOffset: int = Field(ge=0)

    @model_validator(mode="after")
    def check_offsets(self) -> Self:
        if not self.parent.caliberFormula.startswith(self.fragment, self.formulaOffset) or (
            self.evidence.field != "caliber"
            or not self.parent.caliber.startswith(self.evidence.quote, self.evidenceOffset)
        ):
            raise ValueError("formula reference must locate both excerpts in the same registration")
        return self


class OperandResult(DevelopmentContract):
    label: QueryText
    requirement: QueryText
    sourceOffset: int = Field(ge=0)
    match: AssetMatch
    formula_reference: list[FormulaReference]


class ZeroDenominatorPolicy(DevelopmentContract):
    status: Literal["not_applicable", "pending", "user_specified", "registered", "conflict"]
    userRequirement: str | None = None
    # A policy in a registration belongs only to that candidate.
    registeredEvidence: Evidence | None = None
    parent: IndicatorCitation | None = None


class FormulaBranch(DevelopmentContract):
    expression: str
    operands: dict[OperandKey, OperandResult]
    target: AssetMatch
    zeroDenominator: ZeroDenominatorPolicy

    @model_validator(mode="after")
    def check_operands(self) -> Self:
        if set(expression_operands(self.expression)) != self.operands.keys():
            raise ValueError("branch is missing an operand or contains an unrelated operand")
        zero = self.zeroDenominator
        if zero.status in ("registered", "conflict"):
            if not zero.parent or not zero.registeredEvidence:
                raise ValueError("registered zero policy requires a cited target and evidence")
            if not any(
                c.registration.citation == zero.parent
                and zero.registeredEvidence.quote in getattr(c.registration, zero.registeredEvidence.field)
                for c in self.target.candidates
            ):
                raise ValueError("zero policy must quote a registration from this branch")
        elif zero.parent or zero.registeredEvidence:
            raise ValueError("unverified zero policy cannot carry a registered rule")
        if (zero.status == "user_specified" and not zero.userRequirement) or (
            zero.status in ("not_applicable", "pending") and zero.userRequirement
        ):
            raise ValueError("user policy requires an explicit requirement")
        return self


class IndicatorDevelopmentResult(DevelopmentContract):
    intent: Literal["indicator_development"] = "indicator_development"
    query: QueryText
    target: QueryText
    conditions: list[QueryText] = Field(default_factory=list, max_length=16)
    pending: list[Literal["scope", "grain", "unit", "business_rule"]] = Field(default_factory=list, max_length=4)
    branches: list[FormulaBranch] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def check_requirement_sources(self) -> Self:
        if self.target not in self.query or len({b.expression for b in self.branches}) != len(self.branches):
            raise ValueError("invalid target or duplicate branch")
        if any(condition not in self.query for condition in self.conditions):
            raise ValueError("condition must quote the original request")
        for branch in self.branches:
            if (
                branch.zeroDenominator.userRequirement
                and branch.zeroDenominator.userRequirement not in self.query
            ):
                raise ValueError("user policy must quote the original query")
            if any(
                not self.query.startswith(operand.requirement, operand.sourceOffset)
                for operand in branch.operands.values()
            ):
                raise ValueError("operand must locate its requirement in the original query")
        return self


class DevelopmentAnswer(DevelopmentContract):
    """Successful internal SSE answer. Ordinary failures retain the Ask AI envelope."""

    status: Literal["answered", "partial_answer"]
    reason_code: AiAskReason | None = Field(default=None, alias="reasonCode")
    development: IndicatorDevelopmentResult
