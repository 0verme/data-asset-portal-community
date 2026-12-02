"""Wire contract for a Toolkit ACTIVE lineage_issue publication."""

from pathlib import PurePosixPath
import re
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StringConstraints, model_validator

from .reconciliation import Contract, Count, Digest, Snapshot, TableKey, Token, digest, instant

IssueType = Literal[
    "ORPHAN_BRANCH",
    "MULTI_SINK_CANDIDATE",
    "TARGET_NOT_FOUND",
    "TARGET_MISMATCH",
    "CYCLE_DETECTED",
    "SELF_REFERENCE",
    "LINEAGE_BRANCH_BROKEN",
    "STATIC_EMPTY_QUERY",
    "UNCLASSIFIED_FORMAL_SOURCE",
    "UNCLASSIFIED_FORMAL_SINK",
    "DYNAMIC_WRITE_TARGET_UNRESOLVED",
]
Disposition = Literal["OPEN", "ACCEPTED", "FALSE_POSITIVE", "RESOLVED"]
Confidence = Literal["HIGH", "MEDIUM", "LOW", "UNKNOWN"]
Locator = Annotated[
    str,
    StringConstraints(
        max_length=250,
        pattern=r"^(?:[A-Za-z0-9_$#]+(?:\.[A-Za-z0-9_$#]+)?|statement:[0-9]+(?:/query_block:[0-9]+)?)$",
    ),
]
NodeId = Annotated[str, StringConstraints(max_length=256, pattern=r"^[A-Za-z0-9_][A-Za-z0-9_$#.:-]*$")]
BRANCH_TYPES = {"ORPHAN_BRANCH", "LINEAGE_BRANCH_BROKEN"}
NODE_TYPES = {
    "SELF_REFERENCE",
    "STATIC_EMPTY_QUERY",
    "UNCLASSIFIED_FORMAL_SOURCE",
    "UNCLASSIFIED_FORMAL_SINK",
    "DYNAMIC_WRITE_TARGET_UNRESOLVED",
}


SUBVERSION_PROGRAM_PREFIX = "SVN/"


def validate_program_identity(value):
    if re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:-]*", value):
        return value
    if value.startswith(SUBVERSION_PROGRAM_PREFIX):
        relative = value.removeprefix(SUBVERSION_PROGRAM_PREFIX)
        parts = relative.split("/")
        if (
            relative == relative.casefold()
            and PurePosixPath(relative).suffix == ".py"
            and all(part not in (".", "..") and re.fullmatch(r"[\w .()-]+", part) for part in parts)
        ):
            return value
    raise ValueError("unsupported program identity")


Program = Annotated[str, StringConstraints(max_length=512), AfterValidator(validate_program_identity)]


class Evidence(Contract):
    cycle_nodes_count: Count | None = None
    branch_nodes_count: Count | None = None
    actual_business_sinks_count: Count | None = None
    written_targets_count: Count | None = None
    statement_index: Count | None = None
    query_block_index: Count | None = None
    sink_count: Count | None = None
    in_degree: Count | None = None
    out_degree: Count | None = None


class Fact(Contract):
    stable_key: Digest
    issue_type: IssueType
    program: Program
    severity: Token
    confidence: Confidence
    disposition: Disposition
    rule_version: Token
    policy_version: Token
    node_key: Locator | None
    branch_sink: Locator | None
    cycle_nodes: list[Locator] = Field(max_length=512)
    target_table: TableKey | None
    evidence: Evidence

    def identity(self, environment, source_profile):
        if sum(map(len, self.cycle_nodes)) > 32768:
            raise ValueError("cycle identity exceeds portable evidence capacity")
        cycle = self.issue_type == "CYCLE_DETECTED"
        if (
            (self.issue_type in BRANCH_TYPES) != bool(self.branch_sink)
            or (self.issue_type in NODE_TYPES) != bool(self.node_key)
            or cycle != bool(self.cycle_nodes)
            or cycle
            and (len(self.cycle_nodes) < 2 or self.cycle_nodes != sorted(set(self.cycle_nodes)))
        ):
            raise ValueError("invalid scoped fact locator")
        identity = dict(
            environment=environment,
            source_profile=source_profile,
            program_name=self.program,
            issue_type=self.issue_type,
            scope="program",
        )
        if self.branch_sink:
            identity.update(scope="branch", branch_sink=self.branch_sink)
        elif self.node_key:
            identity.update(scope="node", node_key=self.node_key)
        elif cycle:
            identity.update(scope="cycle", cycle_nodes=self.cycle_nodes)
        return digest(identity)


class Package(Contract):
    contract_version: Literal["1"]
    collector: Literal["lakehouse-toolkit"]
    publication_id: Token
    environment: Token
    source_profile: Token
    generated_at: Annotated[str, Field(max_length=40)]
    program_scope: Program | None
    history: Literal["NOT_PROVIDED"]
    lifecycle: Literal["NOT_PROVIDED"]
    snapshot: Snapshot | None
    error: (
        Literal["ACTIVE_NOT_FOUND", "SCOPE_UNVERIFIED", "SNAPSHOT_CHANGED", "COLLECTION_FAILED"] | None
    )
    row_count: Count
    rows_sha256: Digest
    rows: list[Fact] = Field(max_length=50_000)

    @model_validator(mode="after")
    def verify(self):
        instant(self.generated_at)
        if bool(self.snapshot) == bool(self.error) or (self.error and self.rows):
            raise ValueError("inconsistent audit snapshot")
        seen = set()
        for row in self.rows:
            if (
                row.stable_key != row.identity(self.environment, self.source_profile)
                or row.stable_key in seen
                or self.program_scope
                and self.program_scope != row.program
            ):
                raise ValueError("invalid audit scope or stable identity")
            seen.add(row.stable_key)
        ordered = sorted(
            (r.model_dump(exclude_unset=True) for r in self.rows), key=lambda r: r["stable_key"]
        )
        if self.row_count != len(ordered) or self.rows_sha256 != digest(ordered):
            raise ValueError("audit manifest mismatch")
        return self


class Publication(Contract):
    package: Package
    catalog_visible: bool = False
    public_facts: list[Digest] = Field(default_factory=list, max_length=50_000)
    catalog_bindings: dict[TableKey, Annotated[int, Field(gt=0, le=2147483647)]] = Field(
        default_factory=dict, max_length=50_000
    )
    graph_snapshot: Token | None = None
    graph_bindings: dict[str, NodeId] = Field(default_factory=dict, max_length=100_000)

    @model_validator(mode="after")
    def verify_release(self):
        rows = self.package.rows
        public = set(self.public_facts)
        tables = {r.target_table for r in rows if r.target_table}
        graph_keys = {"table:" + name for name in tables} | {"task:" + r.program for r in rows}
        if (
            public
            and not self.catalog_visible
            or len(public) != len(self.public_facts)
            or not public <= {r.stable_key for r in rows}
            or not self.catalog_bindings.keys() <= tables
            or bool(self.graph_bindings) != bool(self.graph_snapshot)
            or not self.graph_bindings.keys() <= graph_keys
        ):
            raise ValueError("invalid release or binding")
        return self
