"""Search and publication DTOs for the frozen typed-indicator/1 contract."""

import json
from typing import Literal

from pydantic import Field, model_validator

from .catalog_snapshot import canonical_bytes, content_hash
from .typed_indicator_snapshot import Binding, CoverageByType, Digest, Entity, Ref, Wire, ref_key

Protocol = Literal["typed-indicator/1"]
ChunkType = Literal["main", "definition", "formula", "businessScope"]


def decode_wire(content: bytes):
    def unique_pairs(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError("duplicate JSON key")
            obj[key] = value
        return obj

    body = json.loads(content.decode("utf-8"), object_pairs_hook=unique_pairs)
    canonical_bytes(body)  # Reject surrogate code points and non-finite numbers.
    return body


class Publication(Wire):
    kind: Literal["publication"]
    protocol: Protocol
    binding: Binding
    indexGeneration: Digest
    modelRevision: Digest
    artifactDigest: Digest
    templateVersion: Literal["indicator-chunk/1"]
    entityCount: int = Field(ge=0, le=2147483647)
    chunkCount: int = Field(ge=0, le=2147483647)
    coverageByType: CoverageByType

    @model_validator(mode="after")
    def generation_digest(self):
        if content_hash(self.model_dump(mode="json", exclude={"indexGeneration"})) != self.indexGeneration:
            raise ValueError("invalid generation")
        return self


class SearchRequest(Wire):
    kind: Literal["search"] = "search"
    protocol: Protocol = "typed-indicator/1"
    query: str = Field(min_length=1, max_length=1024)
    entityTypes: list[Literal["indicator"]] = Field(min_length=1, max_length=1)
    topK: int = Field(ge=1, le=20)


class Chunk(Wire):
    chunkId: Digest
    chunkType: ChunkType
    ordinal: int = Field(ge=0, le=15)
    contentHash: Digest


class Hit(Wire):
    ref: Ref
    parentRef: None
    sourceVersion: Digest
    matchedChunks: list[Chunk] = Field(min_length=1, max_length=3)
    channels: list[Literal["exact", "bm25", "vector"]] = Field(min_length=1, max_length=3)
    rank: int = Field(ge=1, le=20)
    score: float = Field(allow_inf_nan=False)

    @model_validator(mode="after")
    def distinct_locators(self):
        chunks = self.matchedChunks
        if (len(set(self.channels)) != len(self.channels)
                or len({c.chunkId for c in chunks}) != len(chunks)
                or len({(c.chunkType, c.ordinal) for c in chunks}) != len(chunks)):
            raise ValueError("duplicate channel or source locator")
        return self


class PublishedCoverage(Wire):
    indicator: Literal["complete", "empty"]


class SearchResult(Wire):
    kind: Literal["result"]
    protocol: Protocol
    indexGeneration: Digest
    coverageByType: PublishedCoverage
    truncated: bool
    results: list[Hit] = Field(max_length=20)

    @model_validator(mode="after")
    def result_context(self):
        if self.coverageByType.indicator == "empty" and (self.results or self.truncated):
            raise ValueError("invalid empty projection result")
        refs = [ref_key(hit.ref) for hit in self.results]
        if len(set(refs)) != len(refs):
            raise ValueError("duplicate entity")
        previous = None
        for rank, hit in enumerate(self.results, 1):
            key = (-hit.score, ref_key(hit.ref))
            if hit.rank != rank or (previous is not None and previous > key):
                raise ValueError("invalid ranking")
            previous = key
        return self


ERROR_STATUS = {
    "invalid_request": 400, "unauthorized": 401, "forbidden": 403,
    "unsupported_version": 406, "unsupported_type": 422,
    "generation_conflict": 409, "stale": 409,
    "missing": 503, "unverified": 503, "incomplete": 503, "unavailable": 503,
    "busy": 429, "timeout": 504,
}


class SearchError(Wire):
    kind: Literal["error"]
    protocol: Protocol
    code: Literal[
        "invalid_request", "unauthorized", "forbidden", "unsupported_version", "unsupported_type",
        "generation_conflict", "stale", "missing", "unverified", "incomplete", "unavailable", "busy", "timeout",
    ]


def chunk_parts(entity: Entity) -> dict[tuple[ChunkType, int], str]:
    """Reconstruct exact source locators for verification; this does not search or index."""
    main = {"name": entity.name, "code": entity.code}
    parts = {}
    for role in ("definition", "formula", "businessScope"):
        value = getattr(entity, role)
        if value is None:
            continue
        if len(value) <= 256:
            main[role] = value
        elif role == "formula":
            parts[role, 0] = value
        else:
            for offset in range(0, len(value), 256):
                parts[role, offset // 256] = value[offset:offset + 256]
    parts["main", 0] = canonical_bytes(main).decode("utf-8")
    return parts


def verifies_chunks(hit: Hit, entity: Entity, template_version: str) -> bool:
    parts = chunk_parts(entity)
    for chunk in hit.matchedChunks:
        locator = (chunk.chunkType, chunk.ordinal)
        chunk_id = content_hash([template_version, entity.ref.wire(), *locator])
        if (locator not in parts or chunk.chunkId != chunk_id
                or chunk.contentHash != content_hash([chunk_id, entity.sourceVersion, parts[locator]])):
            return False
    return True
