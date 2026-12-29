"""Narrow machine operations on health findings. No mutable todo fields on the wire."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from .governance_todos import Status
from .open_catalog_types import Id, Label, Wire
from .open_health import Module, Rule

SUBMIT = "catalog.health.report"
TODOS = "catalog.health.todos"
RESULTS = "catalog.health.results"
GOVERNANCE_SCOPES = (SUBMIT, TODOS, RESULTS)
Source = Literal["ai", "system"]
Uuid = Annotated[str, Field(pattern=r"^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$", max_length=36)]
Position = Annotated[int, Field(ge=1, le=20)]
PlainText = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^\x00]*$")]


def governance_mask(scopes):
    """Bits are part of the issued credential format. Keep their order stable."""
    return sum(1 << i for i, scope in enumerate(GOVERNANCE_SCOPES) if scope in scopes)


class Check(Wire):
    module: Module
    ref: Label
    ruleCode: Rule | None = None
    recommendation: PlainText = Field(default="", max_length=500)


class Submission(Wire):
    requestId: Uuid
    policyRevision: Id
    dryRun: bool = True


class ReportSubmission(Submission):
    title: PlainText = Field(min_length=1, max_length=160)
    summary: PlainText = Field(min_length=1, max_length=1200)
    checks: list[Check] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def unique_checks(self):
        if len({(c.module, c.ref, c.ruleCode) for c in self.checks}) != len(self.checks):
            raise ValueError("duplicate checks")
        return self


class TodoSubmission(Submission):
    reportId: Uuid
    positions: list[Position] = Field(min_length=1, max_length=20, json_schema_extra={"uniqueItems": True})

    @model_validator(mode="after")
    def unique_positions(self):
        if len(set(self.positions)) != len(self.positions):
            raise ValueError("duplicate positions")
        return self


class ResultsQuery(Wire):
    reportId: Uuid
    policyRevision: Id


class GovernanceItem(Wire):
    position: Position
    outcome: Literal["verified", "recorded", "would_create", "created", "reused", "skipped", "tracked", "untracked"]
    todoId: Uuid | None
    status: Status | None
    recheck: Literal["observed", "not_observed", "unknown"]


class GovernanceResult(Wire):
    catalogId: Label
    policyRevision: Id
    reportId: Uuid | None
    dryRun: bool
    source: Source
    items: list[GovernanceItem] = Field(max_length=20)


class GovernanceResponse(Wire):
    ok: Literal[True]
    schemaVersion: Literal["1.0"]
    observedAt: str
    data: GovernanceResult


class GovernanceErrorDetail(Wire):
    code: Literal[
        "UNAUTHENTICATED", "SCOPE_DENIED", "NOT_FOUND", "CURSOR_STALE", "IDEMPOTENCY_CONFLICT",
        "INVALID_ARGUMENT", "RATE_LIMITED", "BUDGET_EXCEEDED", "SOURCE_UNAVAILABLE",
    ]
    retryable: bool


class GovernanceErrorResponse(Wire):
    ok: Literal[False] = False
    requestId: str
    error: GovernanceErrorDetail
