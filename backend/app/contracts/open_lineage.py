"""Grants for the reviewed subset of an ingested table-lineage snapshot."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .metadata_ingestion import MetadataSource, metadata_source_key
from .open_catalog_types import Digest, Id, Wire


Direction = Literal["upstream", "downstream", "both"]
RecordId = Annotated[str, Field(min_length=1, max_length=256)]
SnapshotKey = Annotated[str, Field(min_length=1, max_length=128)]
Alias = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$", min_length=1, max_length=64)]
Generator = Annotated[str, Field(min_length=1, max_length=128)]
Timestamp = Annotated[str, Field(min_length=1, max_length=40, json_schema_extra={"format": "date-time"})]


class LineageRootGrant(Wire):
    assetId: Id
    sourceKey: Digest


class LineageNodeGrant(Wire):
    recordId: RecordId
    assetId: Id
    assetExternalId: RecordId | None = None
    dwfBoundary: bool = False


class LineageEdgeGrant(Wire):
    recordId: RecordId
    source: RecordId
    target: RecordId
    program: RecordId


class LineageSnapshotGrant(Wire):
    recordId: SnapshotKey
    sourceKey: Digest
    source: MetadataSource
    contentHash: Digest
    generatedAt: Timestamp | None = None
    generator: Generator | None = None
    nodes: list[LineageNodeGrant] = Field(max_length=128)
    programs: list[RecordId] = Field(default_factory=list, max_length=256)
    edges: list[LineageEdgeGrant] = Field(default_factory=list, max_length=256)

    @model_validator(mode="after")
    def distinct_records(self):
        if not self.source.namespace or metadata_source_key(self.source) != self.sourceKey:
            raise ValueError("lineage source scope does not match its ingestion key")
        nodes = {item.recordId for item in self.nodes}
        programs = set(self.programs)
        if (len(nodes) != len(self.nodes) or len(programs) != len(self.programs)
                or nodes & programs or len({item.recordId for item in self.edges}) != len(self.edges)):
            raise ValueError("duplicate lineage record grant")
        # A dangling edge grant carries no authority. Reject incomplete approvals at activation.
        if any(e.source not in nodes or e.target not in nodes or e.program not in programs for e in self.edges):
            raise ValueError("lineage edge requires both endpoints and program permission")
        return self
