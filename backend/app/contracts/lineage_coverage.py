"""Bounded, aggregate-only contract for a single Toolkit observation scope."""

from typing import Annotated, Literal, get_args

from pydantic import Field, model_validator

from .reconciliation import Contract, Count, Digest, Token, digest, instant

STAGES = (
    ("sql_candidates", "programs_with_sql_candidates", "sql_candidate_count", "candidates"),
    ("sql_steps", "programs_with_sql_steps", "sql_step_count", "steps"),
    ("write_targets", "programs_with_write_target", "write_target_count", "target_occurrences"),
    ("physical_nodes", "programs_with_physical_nodes", "physical_node_count", "nodes"),
    ("physical_edges", "programs_with_physical_edges", "physical_edge_count", "physical_edges"),
    ("business_lineage", "programs_with_lineage_edges", "lineage_edge_count", "lineage_edges"),
)
DIAGNOSTICS = {
    "target_resolved": "programs",
    "target_unresolved": "programs",
    "step_resolved": "programs",
    "step_missing": "programs",
    "step_invalid": "programs",
    "custom_suffix": "programs",
    "multi_step_target_count": "logical_targets",
    "max_steps_per_target": "step_sequences",
    "non_contiguous_step_groups": "logical_targets",
    "programs_with_business_boundary_only": "programs",
}
METRICS = {"total_programs", "parsed_programs", *DIAGNOSTICS, *(k for _, p, n, _ in STAGES for k in (p, n))}
PhysicalReason = Literal[
    "EMPTY_SCRIPT",
    "PYTHON_PARSE_FAILED",
    "PYTHON_PARSE_RECOVERED",
    "NO_SQL_CANDIDATE",
    "SQL_CALL_NOT_RECOGNIZED",
    "SQL_ARGUMENT_DYNAMIC",
    "SQL_ARGUMENT_MISSING",
    "SQL_ARGUMENT_NOT_SQL",
    "SQL_RETURN_DYNAMIC",
    "SQL_RETURN_NOT_SQL",
    "NO_SQL_STEP",
    "READ_ONLY_SQL",
    "WRITE_TARGET_NOT_FOUND",
    "TARGET_WITHOUT_SOURCE",
    "UNSUPPORTED_STATEMENT",
    "NO_PHYSICAL_EDGE",
]
Timestamp = Annotated[str, Field(max_length=40)]


class CoveragePackage(Contract):
    contract_version: Literal["1"]
    collector: Literal["lakehouse-toolkit"]
    publication_id: Token
    environment: Token
    source_profile: Token
    generated_at: Timestamp
    coverage_scope: Literal["ALL_PROGRAMS", "REBUILT_PROGRAMS", "UNVERIFIED"]
    complete: bool
    batch_id: Token | None
    observed_at: Timestamp | None
    pipeline_version: Token | None
    source_program_count: Count | None
    metrics: dict[Token, Count] = Field(max_length=len(METRICS))
    failure_reasons: dict[PhysicalReason, Count]
    lineage_failure_reasons: dict[Literal["NO_LINEAGE_EDGE"], Count]
    unavailable_reason: (
        Literal["LEGACY_SCOPE_UNVERIFIED", "MISSING_DENOMINATOR", "INCOMPLETE_OBSERVATION", "MISSING_METRICS"]
        | None
    )

    @model_validator(mode="after")
    def verify(self):
        generated = instant(self.generated_at)
        m = self.metrics
        if set(m) - METRICS or self.complete != (self.unavailable_reason is None):
            raise ValueError("unsupported metric or inconsistent completeness")
        if self.unavailable_reason == "LEGACY_SCOPE_UNVERIFIED":
            if (
                self.coverage_scope != "UNVERIFIED"
                or any(
                    v is not None
                    for v in (
                        self.batch_id,
                        self.pipeline_version,
                        self.observed_at,
                        self.source_program_count,
                    )
                )
                or m
                or self.failure_reasons
                or self.lineage_failure_reasons
            ):
                raise ValueError("legacy observations cannot assert a verified scope")
            return self
        if (
            not self.batch_id
            or not self.pipeline_version
            or not self.observed_at
            or instant(self.observed_at) > generated
        ):
            raise ValueError("invalid observation provenance")
        d = m.get("parsed_programs")
        inventory = self.source_program_count
        if (d is None or inventory is None) != (self.unavailable_reason == "MISSING_DENOMINATOR"):
            raise ValueError("missing observation denominator")
        unverified = self.unavailable_reason in ("INCOMPLETE_OBSERVATION", "MISSING_DENOMINATOR")
        if unverified != (self.coverage_scope == "UNVERIFIED"):
            raise ValueError("observation scope lacks corresponding evidence")
        if (
            d is not None
            and inventory is not None
            and (
                d > inventory
                or (not unverified and (d == inventory) != (self.coverage_scope == "ALL_PROGRAMS"))
            )
        ):
            raise ValueError("inventory and coverage scope disagree")
        if d is not None and "total_programs" in m and m["total_programs"] != d:
            raise ValueError("inconsistent observed population")
        if self.complete and (
            set(m) != METRICS
            or set(self.failure_reasons) != set(get_args(PhysicalReason))
            or "NO_LINEAGE_EDGE" not in self.lineage_failure_reasons
        ):
            raise ValueError("complete observation requires all counters")
        for _, programs, outputs, _ in STAGES:
            if programs in m and (
                (d is not None and m[programs] > d)
                or (outputs in m and (m[programs] > m[outputs] or bool(m[programs]) != bool(m[outputs])))
            ):
                raise ValueError("inconsistent stage counts")
        if self.complete:
            physical = m["programs_with_physical_edges"]
            if (
                m["target_resolved"] + m["target_unresolved"] != d
                or m["step_resolved"] + m["step_missing"] + m["step_invalid"] != d
                or sum(self.failure_reasons.values()) + physical != d
                or m["programs_with_business_boundary_only"]
                + m["programs_with_lineage_edges"]
                + self.lineage_failure_reasons["NO_LINEAGE_EDGE"]
                != physical
                or m["custom_suffix"] > d
                or m["multi_step_target_count"] > m["target_resolved"]
                or m["max_steps_per_target"] > m["step_resolved"]
                or m["non_contiguous_step_groups"] > m["multi_step_target_count"]
            ):
                raise ValueError("program classifications do not reconcile")
        return self


class CoveragePublication(Contract):
    package: CoveragePackage
    package_sha256: Digest
    catalog_visible: bool = False

    @model_validator(mode="after")
    def verify_hash(self):
        if digest(self.package.model_dump()) != self.package_sha256:
            raise ValueError("coverage package hash mismatch")
        return self
