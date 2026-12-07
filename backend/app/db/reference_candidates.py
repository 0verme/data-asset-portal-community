"""DAP-owned admission, binding and review records for the static-source pilot."""

from sqlalchemy import Column, Index, Integer, PrimaryKeyConstraint, String, Table, Text

from .manual_governance import id_type
from .metadata import metadata

scope = Table(
    "p_ref_candidate_scope",
    metadata,
    Column("slot", String(1), primary_key=True),
    Column("scope_key", String(64), nullable=False),
    Column("config_json", Text, nullable=False),
)
release = Table(
    "p_ref_candidate_release",
    metadata,
    Column("batch_key", String(64), primary_key=True),
    Column("scope_key", String(64), nullable=False),
    Index("idx_ref_release_scope", "scope_key", "batch_key"),
)
binding = Table(
    "p_ref_candidate_binding",
    metadata,
    Column("batch_key", String(64), nullable=False),
    Column("table_key", String(250), nullable=False),
    Column("asset_id", id_type, nullable=False),
    PrimaryKeyConstraint("batch_key", "table_key"),
)
decision = Table(
    "p_ref_candidate_decision",
    metadata,
    Column("candidate_key", String(64), nullable=False),
    Column("version", Integer, nullable=False),
    Column("scope_key", String(64), nullable=False),
    Column("source_table", String(250), nullable=False),
    Column("asset_id", id_type, nullable=False),
    Column("classification", String(24)),
    Column("reason", String(512), nullable=False),
    Column("evidence_revision", String(64), nullable=False),
    Column("evidence_version", Integer, nullable=False),
    Column("actor_id", String(64), nullable=False),
    Column("decided_at", String(32), nullable=False),
    Column("request_key", String(64), nullable=False),
    Column("request_hash", String(64), nullable=False),
    PrimaryKeyConstraint("candidate_key", "version"),
    Index("idx_ref_decision_scope", "scope_key", "candidate_key", "version"),
    Index("idx_ref_decision_request", "candidate_key", "request_key"),
)
evidence = Table(
    "p_ref_candidate_evidence",
    metadata,
    Column("candidate_key", String(64), nullable=False),
    Column("version", Integer, nullable=False),
    Column("relation_id", String(64), nullable=False),
    Column("fact_id", String(256), nullable=False),
    Column("batch_key", String(64), nullable=False),
    Column("snapshot_id", String(128), nullable=False),
    Column("program_id", String(256), nullable=False),
    Column("target_table", String(250), nullable=False),
    Column("target_asset_id", id_type, nullable=False),
    Column("source_physical_hash", String(64), nullable=False),
    Column("target_physical_hash", String(64), nullable=False),
    PrimaryKeyConstraint("candidate_key", "version", "relation_id", "fact_id"),
)
TABLES = (scope, release, binding, decision, evidence)
