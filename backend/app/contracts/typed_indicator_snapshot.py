"""Producer DTOs for the frozen examples/typed_indicator_v1 exchange."""

from datetime import timedelta
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from ..metric_ids import UUID_PATTERN
from .catalog_snapshot import content_hash

MEDIA_TYPE = "application/vnd.dap.typed-indicator-v1+json"
PROJECTION_VERSION = "indicator-projection/1"
MAX_PAGE_SIZE = 100
SNAPSHOT_PREFIX = "typed-indicator-v1."

Label = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Text = Annotated[str, Field(min_length=1, max_length=4096)]
Coverage = Literal["complete", "empty", "partial", "unknown", "unsupported"]


class Wire(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    def wire(self):
        return self.model_dump(mode="json")


class Ref(Wire):
    catalogId: Label
    entityType: Literal["indicator"] = "indicator"
    entityId: Annotated[str, Field(pattern=UUID_PATTERN)]


class Entity(Wire):
    ref: Ref
    parentRef: None = None
    code: Annotated[str, Field(min_length=1, max_length=128)]
    name: Annotated[str, Field(min_length=1, max_length=256)]
    definition: Text | None
    formula: Text | None
    businessScope: Text | None
    lifecycle: Literal["active"] = "active"
    sourceVersion: Digest

    @model_validator(mode="after")
    def verify_digest(self):
        if content_hash(self.model_dump(mode="json", exclude={"sourceVersion"})) != self.sourceVersion:
            raise ValueError("invalid source version")
        return self


class Binding(Wire):
    catalogId: Label
    scopeId: Digest
    policyRevision: Digest
    dataRevision: Digest
    snapshotId: Label
    workloadId: Label
    purpose: Literal["snapshot-read"]
    projectionVersion: Literal["indicator-projection/1"]
    entityTypes: Annotated[list[Literal["indicator"]], Field(min_length=1, max_length=1)]


class Envelope(Wire):
    protocol: Literal["typed-indicator/1"] = "typed-indicator/1"
    binding: Binding
    expiresAt: AwareDatetime

    @model_validator(mode="after")
    def utc_expiry(self):
        if self.expiresAt.utcoffset() != timedelta(0):
            raise ValueError("non-UTC expiry")
        return self


class Grant(Envelope):
    kind: Literal["grant"] = "grant"
    proof: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$", repr=False)


class Observation(Envelope):
    observedAt: AwareDatetime

    @model_validator(mode="after")
    def lease_times(self):
        if self.observedAt.utcoffset() != timedelta(0) or self.observedAt >= self.expiresAt:
            raise ValueError("invalid observation time")
        return self


class Page(Observation):
    kind: Literal["page"] = "page"
    pageNumber: int = Field(ge=0, le=2147483647)
    items: list[Entity] = Field(max_length=MAX_PAGE_SIZE)
    nextCursor: Annotated[str, Field(min_length=1, max_length=128)] | None

    @model_validator(mode="after")
    def page_context(self):
        refs = [ref_key(item.ref) for item in self.items]
        if (not self.items and (self.pageNumber or self.nextCursor is not None)
                or any(key[0] != self.binding.catalogId for key in refs)
                or refs != sorted(set(refs))):
            raise ValueError("invalid page context")
        return self


class CoverageByType(Wire):
    indicator: Coverage


class Manifest(Observation):
    kind: Literal["manifest"] = "manifest"
    entityCount: int = Field(ge=0, le=2147483647)
    coverageByType: CoverageByType

    @model_validator(mode="after")
    def coverage_context(self):
        state = self.coverageByType.indicator
        if (state == "empty" and self.entityCount or state == "complete" and not self.entityCount):
            raise ValueError("invalid coverage")
        return self


def ref_key(ref):
    return ref.catalogId, ref.entityType, ref.entityId


def data_revision(binding, coverage, entities):
    coverage = CoverageByType(indicator=coverage).wire()
    keys = [ref_key(entity.ref) for entity in entities]
    if len(set(keys)) != len(keys) or any(key[0] != binding["catalogId"] for key in keys):
        raise ValueError("invalid projection refs")
    return content_hash([binding[k] for k in (
        "catalogId", "scopeId", "policyRevision", "projectionVersion"
    )] + [coverage, [entity.sourceVersion for entity in sorted(entities, key=lambda item: ref_key(item.ref))]])
