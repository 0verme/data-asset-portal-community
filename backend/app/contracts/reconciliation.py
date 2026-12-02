"""Offline Toolkit reconciliation V1. Unknown fields never enter the read model."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Token = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$")]
TableKey = Annotated[str, StringConstraints(max_length=250, pattern=r"^[A-Z0-9_$#]+\.[A-Z0-9_$#]+$")]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Count = Annotated[int, Field(ge=0, le=2147483647)]
RawStatus = Literal["MATCH", "SQL_ONLY", "SCHEDULE_ONLY"]
FinalStatus = Literal["MATCH", "SQL_ONLY", "SCHEDULE_ONLY", "SUPPRESSED"]
Category = Literal["NORMAL", "SUPPRESSED", "SELF_REFERENCE"]
ErrorCode = Literal[
    "SQL_ACTIVE_SNAPSHOT_NOT_FOUND",
    "SCHEDULE_ACTIVE_SNAPSHOT_NOT_FOUND",
    "SQL_SNAPSHOT_INCOMPLETE",
    "RECONCILIATION_SNAPSHOT_CHANGED",
]


def digest(value) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def instant(value: str) -> str:
    dt = datetime.fromisoformat(value)
    if dt.utcoffset() is None:
        raise ValueError("timestamp requires an explicit timezone")
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Snapshot(Contract):
    state: Literal["ACTIVE"]
    batch_id: Token
    observed_at: Annotated[str, Field(max_length=40)]

    @model_validator(mode="after")
    def check_time(self):
        instant(self.observed_at)
        return self


class Row(Contract):
    relation_id: Digest
    source_table: TableKey
    target_table: TableKey
    sql_present: bool
    schedule_present: bool
    raw_status: RawStatus
    final_status: FinalStatus
    category: Category
    suppression_reason: Literal["NO_INTERNAL_PROGRAM"] | None
    sql_fact_count: Count
    schedule_fact_count: Count
    sql_program_count: Count
    schedule_process_count: Count

    @model_validator(mode="after")
    def check_evidence(self):
        presence = {"MATCH": (True, True), "SQL_ONLY": (True, False), "SCHEDULE_ONLY": (False, True)}
        suppressed = self.final_status == "SUPPRESSED"
        expected_category = (
            "SELF_REFERENCE"
            if self.source_table == self.target_table
            else "SUPPRESSED" if suppressed else "NORMAL"
        )
        if (
            presence[self.raw_status] != (self.sql_present, self.schedule_present)
            or self.sql_present != bool(self.sql_fact_count)
            or self.schedule_present != bool(self.schedule_fact_count)
            or self.sql_program_count > self.sql_fact_count
            or self.schedule_process_count > self.schedule_fact_count
            or self.category != expected_category
            or suppressed != bool(self.suppression_reason)
            or (self.raw_status != ("SQL_ONLY" if suppressed else self.final_status))
        ):
            raise ValueError("inconsistent row evidence")
        return self


class TargetSummary(Contract):
    target_table: TableKey
    status: Literal["DIFFERENT", "CONSISTENT"]
    sql_actual_count: Count
    schedule_configured_count: Count
    match_count: Count
    sql_only_count: Count
    schedule_only_count: Count


class Package(Contract):
    contract_version: Literal["1"]
    collector: Literal["lakehouse-toolkit"]
    producer_version: Token
    publication_id: Token
    generated_at: Annotated[str, Field(max_length=40)]
    environment: Token
    sql_source_profile: Token
    schedule_source_profile: Token
    coverage: Literal["FULL", "TARGETS"]
    targets: list[TableKey] = Field(max_length=50_000)
    sql_snapshot: Snapshot | None
    schedule_snapshot: Snapshot | None
    classifier_version: Literal["reconciliation-suppression-v2"] | None
    error: ErrorCode | None
    row_count: Count
    rows_sha256: Digest
    rows: list[Row] = Field(max_length=50_000)
    target_summaries: list[TargetSummary] = Field(max_length=50_000)

    @model_validator(mode="after")
    def verify(self):
        instant(self.generated_at)
        targets = set(self.targets)
        if len(targets) != len(self.targets) or bool(targets) != (self.coverage == "TARGETS"):
            raise ValueError("invalid comparison scope")
        ordered = sorted((row.model_dump() for row in self.rows), key=lambda item: item["relation_id"])
        if self.row_count != len(self.rows) or self.rows_sha256 != digest(ordered):
            raise ValueError("row manifest mismatch")
        if self.error:
            if (
                self.rows
                or self.target_summaries
                or self.sql_snapshot
                or self.schedule_snapshot
                or self.classifier_version
            ):
                raise ValueError("unavailable publication must have no results")
            return self
        if self.sql_snapshot is None or self.schedule_snapshot is None:
            raise ValueError("both active snapshots required")
        seen = set()
        counts = defaultdict(Counter)
        for row in self.rows:
            if (
                row.relation_id in seen
                or digest([self.environment, row.source_table, row.target_table]) != row.relation_id
            ):
                raise ValueError("duplicate or invalid relation identity")
            if row.suppression_reason and not self.classifier_version:
                raise ValueError("missing suppression classifier")
            seen.add(row.relation_id)
            count = counts[row.target_table]
            if row.category == "NORMAL":
                count[row.raw_status] += 1
        names = {s.target_table for s in self.target_summaries}
        if (
            names != (targets or set(counts))
            or len(names) != len(self.target_summaries)
            or not counts.keys() <= names
        ):
            raise ValueError("target coverage mismatch")
        for item in self.target_summaries:
            count = counts[item.target_table]
            m, s, c = (count[key] for key in ("MATCH", "SQL_ONLY", "SCHEDULE_ONLY"))
            if (
                item.match_count,
                item.sql_only_count,
                item.schedule_only_count,
                item.sql_actual_count,
                item.schedule_configured_count,
                item.status,
            ) != (m, s, c, m + s, m + c, "DIFFERENT" if s + c else "CONSISTENT"):
                raise ValueError("target summary mismatch")
        return self


class Publication(Contract):
    package: Package
    # Explicit release decisions owned by the DAP catalog administrator.
    catalog_visible: bool = False
    public_relations: list[Digest] = Field(default_factory=list, max_length=50_000)
    catalog_bindings: dict[TableKey, Annotated[int, Field(gt=0)]] = Field(
        default_factory=dict, max_length=100_000
    )

    @model_validator(mode="after")
    def check_release_scope(self):
        rows = self.package.rows
        allowed = set(self.public_relations)
        if (
            (allowed and not self.catalog_visible)
            or len(allowed) != len(self.public_relations)
            or not allowed.issubset(row.relation_id for row in rows)
        ):
            raise ValueError("invalid catalog release set")
        if not self.catalog_bindings.keys() <= {
            key for row in rows for key in (row.source_table, row.target_table)
        }:
            raise ValueError("unknown catalog binding")
        return self
