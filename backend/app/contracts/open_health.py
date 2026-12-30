"""Reviewed metadata checks. No free-form catalog values or audit payloads on the wire."""
from typing import Annotated, Literal

from pydantic import Field, model_validator

from ..metric_ids import UUID_PATTERN
from .open_catalog_types import Digest, Id, Label, Name, Wire

HEALTH = "catalog.health"
Module = Literal["dwm", "indicator", "report", "apiAsset", "upstream", "mapping", "root",
                 "push", "codeTable", "lineage"]
Status = Literal["checked", "partial", "unknown", "unauthorized"]
Rule = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]{0,63}$")]
Count = Annotated[int, Field(ge=0, le=9007199254740991)]


class HealthGrant(Wire):
    module: Module
    ref: Label
    recordId: Id
    key: Name
    parentId: Id | None = None
    parentKey: Name | None = None
    auditBatch: Digest | None = None
    bindingId: Annotated[str, Field(pattern=UUID_PATTERN)] | None = None

    @model_validator(mode="after")
    def check_identity(self):
        if (self.module == "lineage") != (self.auditBatch is not None):
            raise ValueError("pin an audit batch for lineage only")
        if self.module in ("mapping", "push"):
            if not self.parentId or not self.parentKey or not self.parentKey.strip() or "\0" in self.parentKey:
                raise ValueError("approved parent required")
        elif self.parentId is not None or self.parentKey is not None:
            raise ValueError("unexpected parent")
        if not self.key.strip() or "\0" in self.key:
            raise ValueError("invalid reviewed key")
        return self


class SummaryQuery(Wire):
    pass


class IssuesQuery(Wire):
    module: Module
    limit: Annotated[int, Field(ge=1, le=20)] = 10
    cursor: Annotated[str, Field(min_length=1, max_length=512)] | None = None


class EvidenceQuery(Wire):
    module: Module
    ref: Label
    ruleCode: Rule


class HealthResult(Wire):
    catalogId: Label
    policyRevision: Id
    coverage: Literal["reviewed_only"] = "reviewed_only"


class ModuleStats(Wire):
    module: Module
    status: Status
    checked: Count | None
    affected: Count | None
    issues: Count | None
    excluded: Count | None
    unknown: Count | None

    @model_validator(mode="after")
    def protect_counts(self):
        counts = (self.checked, self.affected, self.issues, self.excluded, self.unknown)
        if any((n is None) != (self.status == "unauthorized") for n in counts):
            raise ValueError("inconsistent coverage")
        return self


class HealthSummary(HealthResult):
    modules: list[ModuleStats] = Field(max_length=10)


class HealthIssue(Wire):
    module: Module
    ref: Label
    assetId: Id | None
    ruleCode: Rule
    severity: Literal["warning", "error"]
    count: Id


class HealthPage(Wire):
    mode: Literal["live_keyset"] = "live_keyset"
    truncated: bool
    nextCursor: str | None


class HealthIssues(HealthResult):
    moduleStatus: Status
    items: list[HealthIssue] = Field(max_length=20)
    page: HealthPage


class HealthImpact(Wire):
    coverage: Literal["unknown", "within_visible_boundary", "bounded", "unauthorized"]
    downstreamCount: Count | None = None
    truncated: bool = False
    snapshotId: Label | None = None


class HealthEvidence(HealthResult):
    issue: HealthIssue
    moduleStatus: Status
    evidenceKind: Literal["catalog_record", "approved_fields", "public_audit"]
    missingFields: list[Annotated[str, Field(pattern=r"^[a-z][a-z_]{0,39}$")]] = Field(max_length=4)
    relatedRuleCodes: list[Rule] = Field(max_length=32)
    impact: HealthImpact
