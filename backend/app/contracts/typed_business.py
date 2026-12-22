"""Closed, bounded messages for the proposed business profile. No indicator wire changes."""

from __future__ import annotations

import math
import re
import unicodedata
from datetime import UTC, datetime
from typing import Annotated, Literal, get_args

from pydantic import Field, model_validator

from ..metric_ids import UUID_PATTERN
from .catalog_snapshot import canonical_bytes, content_hash
from .typed_indicator_snapshot import Digest, Wire

PROTOCOL = "typed-business/1"
TEMPLATE = "business-chunk/1"
Kind = Literal["report", "api", "root", "code_table"]
KINDS = get_args(Kind)
Identity = Annotated[str, Field(pattern=UUID_PATTERN)]
Label = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")]
Time = Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")]


def clean(value):
    return value.strip() == value and bool(value) and not any(
        unicodedata.category(c) in {"Cc", "Cs"} for c in value
    )


class Reference(Wire):
    catalogId: Label
    entityType: Kind
    entityId: Identity


class SystemRef(Wire):
    catalogId: Label
    entityType: Literal["system"]
    entityId: Identity


class Entity(Wire):
    ref: Reference
    parentRef: SystemRef | None
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=96)
    summary: str | None = Field(min_length=1, max_length=256)
    sourceVersion: Digest

    @model_validator(mode="after")
    def verify(self):
        pattern = r"[a-z0-9]{1,64}" if self.ref.entityType == "root" else r"[A-Z][A-Z0-9_-]{2,63}"
        if self.ref.entityType == "code_table":
            if self.summary is not None:
                raise ValueError("code tables carry no summary")
            pattern = r"[A-Z][A-Z0-9_]{1,63}"
        if not re.fullmatch(pattern, self.code):
            raise ValueError("invalid business code")
        if ((self.ref.entityType == "api") != (self.parentRef is not None)
                or self.parentRef and self.parentRef.catalogId != self.ref.catalogId):
            raise ValueError("invalid parent")
        if (not clean(self.name) or self.summary is not None and not clean(self.summary)
                or self.sourceVersion != content_hash(self.model_dump(exclude={"sourceVersion"}))):
            raise ValueError("invalid business entity")
        return self


class Binding(Wire):
    catalogId: Label
    workloadId: Label
    entityType: Kind
    scopeId: Digest
    policyRevision: Digest
    dataRevision: Digest
    grantId: str = Field(pattern=r"^[0-9a-f]{32}$")
    issuedAt: Time
    expiresAt: Time

    def live(self):
        issued, expires = map(datetime.fromisoformat, (self.issuedAt, self.expiresAt))
        return issued <= datetime.now(UTC) < expires and (expires - issued).total_seconds() <= 300


class Publication(Wire):
    protocol: Literal["typed-business/1"]
    kind: Literal["publication"]
    binding: Binding
    entityCount: int = Field(ge=0, le=100)
    chunkCount: int = Field(ge=0, le=200)
    coverageByType: dict[Kind, Literal["complete", "empty"]]
    templateVersion: Literal["business-chunk/1"]
    modelRevision: Digest
    artifactDigest: Digest
    indexGeneration: Digest

    @model_validator(mode="after")
    def verify(self):
        if (self.coverageByType != {self.binding.entityType: "complete" if self.entityCount else "empty"}
                or self.indexGeneration != content_hash(self.model_dump(exclude={"indexGeneration"}))):
            raise ValueError("invalid publication")
        return self


class Proof(Wire):
    chunkType: Literal["main", "summary"]
    chunkId: Digest
    ordinal: int = Field(ge=0, le=0)
    contentHash: Digest

    def matches(self, item):
        cid = content_hash([TEMPLATE, item.ref.wire(), self.chunkType, 0])
        text = item.summary if self.chunkType == "summary" else canonical_bytes(
            {"code": item.code, "name": item.name}
        ).decode()
        return text is not None and cid == self.chunkId and self.contentHash == content_hash(
            [cid, item.sourceVersion, text]
        )


class Hit(Wire):
    ref: Reference
    parentRef: SystemRef | None
    sourceVersion: Digest
    matchedChunks: list[Proof] = Field(min_length=1, max_length=2)
    rank: int = Field(ge=1, le=20)
    score: float = Field(allow_inf_nan=False)
    channels: list[Literal["exact", "bm25", "vector"]] = Field(min_length=1, max_length=3)

    def matches(self, item):
        return (item and item.ref == self.ref and self.parentRef == item.parentRef
                and item.sourceVersion == self.sourceVersion
                and len(set(self.channels)) == len(self.channels)
                and len({p.chunkType for p in self.matchedChunks}) == len(self.matchedChunks)
                and all(p.matches(item) for p in self.matchedChunks))


class SearchResult(Wire):
    protocol: Literal["typed-business/1"]
    kind: Literal["result"]
    indexGeneration: Digest
    coverageByType: dict[Kind, Literal["complete", "empty"]]
    truncated: bool
    results: list[Hit] = Field(max_length=20)

    def verify(self, publication, items, limit):
        by_id = {e.ref.entityId: e for e in items}
        if (self.indexGeneration != publication.indexGeneration or not publication.binding.live()
                or self.coverageByType != publication.coverageByType or len(self.results) > limit
                or len(self.results) != len({hit.ref.entityId for hit in self.results})
                or not items and self.truncated):
            raise ValueError("wrong release")
        previous = (-math.inf, "")
        for rank, hit in enumerate(self.results, 1):
            key = (-hit.score, hit.ref.entityId)
            if hit.rank != rank or key < previous or not hit.matches(by_id.get(hit.ref.entityId)):
                raise ValueError("unverified business evidence")
            previous = key
        return [by_id[hit.ref.entityId] for hit in self.results]
