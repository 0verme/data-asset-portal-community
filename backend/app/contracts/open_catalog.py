"""P1a wire contracts and reviewed grants. IDs are scoped to one catalog."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, model_validator

from ..metric_ids import UUID_PATTERN

from .open_catalog_types import Digest, Id, Label, Name, Wire
from .open_governance import GOVERNANCE_SCOPES, RESULTS, SUBMIT, TODOS, Source, governance_mask
from .open_health import HEALTH, HealthEvidence, HealthGrant, HealthIssues, HealthSummary
from .open_lineage import Alias, Direction, Generator, LineageRootGrant, LineageSnapshotGrant, Timestamp

MAX_METRIC_SOURCES = 256
METRIC = "catalog.metric.definition"
LINEAGE = "catalog.lineage"
SCOPES = ("catalog.search", "catalog.table.schema", METRIC, LINEAGE, HEALTH)
Scope = Literal["catalog.search", "catalog.table.schema", METRIC, LINEAGE, HEALTH, SUBMIT, TODOS, RESULTS]
MetricId = Annotated[str, Field(pattern=UUID_PATTERN)]

class FieldGrant(Wire):
    fieldId: Id
    name: Name
    searchable: bool = False
    dataType: Annotated[str, Field(min_length=1, max_length=128)] | None = None


class TableGrant(Wire):
    assetId: Id
    name: Name
    searchable: bool = False
    domain: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    qualifiedName: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    fields: list[FieldGrant] = Field(max_length=512)


class MetricSourceGrant(Wire):
    assetId: Id
    fieldId: Id | None = None

    def key(self):
        return self.assetId, self.fieldId or 0


class AttributeGrant(Wire):
    digest: Digest
    dependencies: list[MetricSourceGrant] = Field(default_factory=list, max_length=32)


MetricAttribute = Literal["code", "name", "meaning", "caliber", "formula", "aggregation", "semanticState"]


class MetricGrant(Wire):
    metricId: MetricId
    attributes: dict[MetricAttribute, AttributeGrant] = Field(default_factory=dict)
    sources: list[MetricSourceGrant] = Field(default_factory=list, max_length=256)


class Credential(Wire):
    keyId: Label
    digest: Digest
    issuedAt: int
    expiresAt: int
    scopes: list[Scope] = Field(min_length=1, max_length=len(SCOPES) + len(GOVERNANCE_SCOPES))

    @property
    def governance_mask(self):
        return governance_mask(self.scopes)

    @model_validator(mode="after")
    def bounded_lifetime(self):
        if not 0 < self.expiresAt - self.issuedAt <= 30 * 86400:
            raise ValueError("invalid credential lifetime")
        if self.governance_mask and HEALTH not in self.scopes:
            raise ValueError("governance operations require catalog.health")
        return self


class Account(Wire):
    subject: Label
    role: Label
    tables: list[TableGrant] = Field(max_length=128)
    metrics: list[MetricGrant] = Field(default_factory=list, max_length=64)
    lineageRoots: list[LineageRootGrant] = Field(default_factory=list, max_length=128)
    lineageSnapshots: list[LineageSnapshotGrant] = Field(default_factory=list, max_length=16)
    health: list[HealthGrant] = Field(default_factory=list, max_length=128)
    governanceSource: Source | None = None
    tokens: list[Credential] = Field(max_length=8)

    @model_validator(mode="after")
    def distinct_grants(self):
        if not self.governanceSource and any(t.governance_mask for t in self.tokens):
            raise ValueError("governance source requires explicit approval")
        tables = {t.assetId for t in self.tables}
        fields = [f.fieldId for t in self.tables for f in t.fields]
        if len(tables) != len(self.tables) or len(set(fields)) != len(fields) or len(fields) > 512:
            raise ValueError("invalid grant set")
        metric_ids = {m.metricId for m in self.metrics}
        sources = [(m.metricId, source.key()) for m in self.metrics for source in m.sources]
        allowed = {(t.assetId, 0) for t in self.tables} | {
            (t.assetId, f.fieldId) for t in self.tables for f in t.fields
        }
        if len(metric_ids) != len(self.metrics) or len(sources) != len(set(sources)) or len(sources) > MAX_METRIC_SOURCES:
            raise ValueError("invalid metric grant set")
        for metric in self.metrics:
            refs = [source.key() for source in metric.sources]
            for grant in metric.attributes.values():
                refs.extend(dep.key() for dep in grant.dependencies)
                if len({dep.key() for dep in grant.dependencies}) != len(grant.dependencies):
                    raise ValueError("duplicate metric attribute dependency")
            if not allowed.issuperset(refs):
                raise ValueError("metric reference requires a table or field grant")
        if (len({root.assetId for root in self.lineageRoots}) != len(self.lineageRoots)
                or len({snap.recordId for snap in self.lineageSnapshots}) != len(self.lineageSnapshots)
                or sum(len(snap.nodes) for snap in self.lineageSnapshots) > 128
                or sum(len(snap.edges) for snap in self.lineageSnapshots) > 256
                or sum(len(snap.programs) for snap in self.lineageSnapshots) > 256):
            raise ValueError("invalid lineage grant set")
        if any(root.assetId not in tables for root in self.lineageRoots) or any(
            node.assetId not in tables for snap in self.lineageSnapshots for node in snap.nodes
        ):
            raise ValueError("lineage bindings require table grants")
        approved = {table.assetId: table.name for table in self.tables}
        bindings = [g.bindingId for g in self.health if g.bindingId]
        if (len(bindings) != len(set(bindings))
                or len({(g.module, g.ref) for g in self.health}) != len(self.health)
                or len({(g.module, g.recordId) for g in self.health}) != len(self.health)):
            raise ValueError("duplicate health grant")
        for grant in self.health:
            if grant.module in ("dwm", "lineage") and approved.get(grant.recordId) != grant.key:
                raise ValueError("health check requires a matching table grant")
            if grant.module == "lineage" and not any(
                t.assetId == grant.recordId and t.qualifiedName for t in self.tables
            ):
                raise ValueError("audit target requires a qualified table grant")
            if grant.module == "indicator" and grant.key not in metric_ids:
                raise ValueError("health check requires a matching metric grant")
        return self


class Policy(Wire):
    epoch: Digest
    catalogId: Label
    revision: Id
    lineageAliasKey: Digest | None = None
    accounts: list[Account] = Field(max_length=32)

    @model_validator(mode="after")
    def distinct_accounts(self):
        subjects = {a.subject for a in self.accounts}
        tokens = [t for a in self.accounts for t in a.tokens]
        if (
            len(subjects) != len(self.accounts)
            or len({t.digest for t in tokens}) != len(tokens)
            or len({t.keyId for t in tokens}) != len(tokens)
        ):
            raise ValueError("duplicate machine identity")
        headers = {}
        forward = {}
        reverse = {}
        for account in self.accounts:
            for snap in account.lineageSnapshots:
                if self.lineageAliasKey is None:
                    raise ValueError("lineage aliases require a catalog key")
                header = snap.sourceKey, snap.contentHash
                if headers.setdefault(snap.recordId, header) != header:
                    raise ValueError("conflicting snapshot publication")
                by_asset = {}
                for node in snap.nodes:
                    key = snap.recordId, node.recordId
                    value = node.assetId, node.assetExternalId, node.dwfBoundary
                    if forward.setdefault(key, value) != value:
                        raise ValueError("conflicting node publication")
                    by_asset.setdefault(node.assetId, set()).add(node.recordId)
                for asset, candidates in by_asset.items():
                    key = snap.recordId, asset
                    if reverse.setdefault(key, candidates) != candidates:
                        raise ValueError("conflicting reverse publication")
        return self


class TableRef(Wire):
    catalogId: Label
    kind: Literal["table"] = "table"
    assetId: Id


class FieldRef(Wire):
    catalogId: Label
    kind: Literal["field"] = "field"
    assetId: Id
    fieldId: Id


class Hit(Wire):
    ref: TableRef
    label: Name
    matchKind: Literal["domain", "keyword", "keyword_and_domain"]
    evidenceKind: Literal["retrieval_match"] = "retrieval_match"


class Matches(Wire):
    items: list[Hit] = Field(max_length=20)
    truncated: bool
    coverage: Literal["complete_for_query", "top_k"]
    evidenceKind: Literal["retrieval_match"] = "retrieval_match"


class Column(Wire):
    ref: FieldRef
    name: Name
    dataType: str | None
    description: None = None


class Page(Wire):
    mode: Literal["live_keyset"] = "live_keyset"
    truncated: bool
    nextCursor: str | None


class Schema(Wire):
    ref: TableRef
    name: Name
    qualifiedName: str | None
    fields: list[Column] = Field(max_length=50)
    page: Page
    evidenceKind: Literal["catalog_record"] = "catalog_record"


class MetricRef(Wire):
    catalogId: Label
    kind: Literal["metric"] = "metric"
    metricId: MetricId


class MetricSource(Wire):
    table: TableRef
    field: FieldRef | None
    evidenceKind: Literal["catalog_record"] = "catalog_record"

    def key(self):
        return self.table.assetId, self.field.fieldId if self.field else 0


class MetricDefinition(Wire):
    ref: MetricRef
    code: Annotated[str, Field(min_length=1, max_length=64)] | None
    name: Name | None
    meaning: Annotated[str, Field(min_length=1, max_length=4000)] | None
    caliber: Annotated[str, Field(min_length=1, max_length=1000)] | None
    formula: Annotated[str, Field(min_length=1, max_length=4000)] | None
    aggregation: Annotated[str, Field(min_length=1, max_length=32)] | None
    semanticState: Annotated[str, Field(min_length=1, max_length=32)] | None
    sourceUpdatedAt: None = None
    sources: list[MetricSource] = Field(max_length=20)
    resultField: None = None
    referenceState: Literal["verified", "unknown"]
    page: Page
    evidenceKind: Literal["catalog_record"] = "catalog_record"


class LineageWire(Wire):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class LineageSnapshot(LineageWire):
    id: Alias
    generatedAt: Timestamp | None
    generator: Generator | None


class LineageNode(LineageWire):
    nodeId: Alias
    asset: TableRef


class LineageEvidence(LineageWire):
    kind: Literal["business_fact_program"] = "business_fact_program"
    programId: Alias


class LineageEdge(LineageWire):
    edgeId: Alias
    fromId: Alias = Field(serialization_alias="from")
    toId: Alias = Field(serialization_alias="to")
    relation: Literal["business_fact_v1"] = "business_fact_v1"
    evidence: LineageEvidence
    evidenceKind: Literal["imported_lineage"] = "imported_lineage"


class Lineage(LineageWire):
    model_config = ConfigDict(json_schema_extra={"allOf": [
        {"if": {"properties": {"snapshot": {"type": "null"}}},
         "then": {"properties": {"nodes": {"maxItems": 0}, "edges": {"maxItems": 0},
                                  "factState": {"const": "unknown"}, "coverage": {"const": "unknown"},
                                  "boundaries": {"maxItems": 0}, "truncated": {"const": False}}},
         "else": {"properties": {"nodes": {"minItems": 1},
                                  "factState": {"enum": ["explicit", "unverified"]}}}},
        {"if": {"properties": {"edges": {"minItems": 1}}},
         "then": {"properties": {"factState": {"const": "explicit"}}},
         "else": {"properties": {"factState": {"enum": ["unverified", "unknown"]}}}},
        {"if": {"properties": {"truncated": {"const": True}}},
         "then": {"properties": {"coverage": {"const": "bounded"},
                                  "boundaries": {"contains": {"const": "visible_budget"}}}},
         "else": {"properties": {"coverage": {"enum": ["unknown", "within_visible_boundary"]},
                                  "boundaries": {"not": {"contains": {"const": "visible_budget"}}}}}},
        {"if": {"properties": {"truncated": {"const": False}, "factState": {"const": "explicit"}}},
         "then": {"properties": {"coverage": {"const": "within_visible_boundary"}}}},
        {"if": {"properties": {"truncated": {"const": False}, "edges": {"maxItems": 0}}},
         "then": {"properties": {"coverage": {"const": "unknown"}}}},
        {"if": {"properties": {"depth": {"const": 0}}},
         "then": {"properties": {"nodes": {"maxItems": 1}, "edges": {"maxItems": 0},
                                  "truncated": {"const": False}}}},
    ]})
    root: TableRef
    snapshot: LineageSnapshot | None
    direction: Direction
    depth: Annotated[int, Field(ge=0, le=2)]
    nodes: list[LineageNode] = Field(max_length=25)
    edges: list[LineageEdge] = Field(max_length=50)
    factState: Literal["explicit", "unverified", "unknown"]
    coverage: Literal["within_visible_boundary", "bounded", "unknown"]
    boundaries: list[Literal["requested_depth", "dwf_boundary", "visible_budget"]] = Field(max_length=3, json_schema_extra={"uniqueItems": True})
    truncated: bool
    evidenceKind: Literal["imported_lineage"] = "imported_lineage"


class Success(Wire):
    ok: Literal[True] = True
    schemaVersion: Literal["1.0"] = "1.0"
    observedAt: str
    data: Matches | Schema | MetricDefinition | Lineage | HealthSummary | HealthIssues | HealthEvidence
