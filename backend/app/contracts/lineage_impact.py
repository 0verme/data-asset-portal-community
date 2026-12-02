"""Read contract for one bounded downstream assessment."""
from typing import Literal

from pydantic import BaseModel, Field


ImpactKind = Literal["table", "indicator", "report", "push", "api"]


class ImpactAsset(BaseModel):
    id: str
    kind: ImpactKind
    name: str
    title: str
    schema_name: str | None = Field(default=None, alias="schema")
    layer: str | None
    distance: int
    detail: str | None


class ImpactEvidence(BaseModel):
    kind: str
    id: str
    programId: str | None = None
    program: str | None = None
    confidence: str | None = None


class ImpactStep(BaseModel):
    source: str
    target: str
    evidence: list[ImpactEvidence]


class ImpactConsumerCount(BaseModel):
    status: Literal["restricted", "unbound", "partial", "registered", "observed"]
    count: int | None


class ImpactSummary(BaseModel):
    direct: int | None
    indirect: int | None
    maxDepth: int | None
    layers: dict[str, int]
    consumers: dict[str, ImpactConsumerCount]


class ImpactSnapshot(BaseModel):
    id: str
    generatedAt: str
    scope: dict[str, str | None]


class ImpactVisibility(BaseModel):
    profile: str
    restricted: bool


class ImpactData(BaseModel):
    root: ImpactAsset
    snapshot: ImpactSnapshot
    catalogObservedAt: str
    coverage: Literal["snapshot", "local", "unverified"]
    tableCountsComplete: bool
    truncated: bool
    reasons: list[str]
    visibility: ImpactVisibility
    summary: ImpactSummary
    assets: list[ImpactAsset]
    paths: list[ImpactStep]
    items: list[str]


class ImpactResponse(BaseModel):
    data: ImpactData

