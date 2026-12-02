"""Immutable storage for audit publications (revision 0020)."""

from sqlalchemy import Column, Index, PrimaryKeyConstraint, String, Table, Text

from .metadata import metadata

batch = Table(
    "p_audit_batch",
    metadata,
    Column("batch_key", String(64), nullable=False),
    Column("scope_key", String(64), nullable=False),
    Column("generated_at", String(32), nullable=False),
    Column("content_hash", String(64), nullable=False),
    Column("catalog_visible", String(1), nullable=False),
    Column("header_json", Text, nullable=False),
    PrimaryKeyConstraint("batch_key"),
    Index("idx_p_audit_scope", "scope_key", "generated_at", "batch_key"),
    Index("idx_p_audit_latest", "generated_at", "batch_key"),
)

fact = Table(
    "p_audit_fact",
    metadata,
    Column("batch_key", String(64), nullable=False),
    Column("stable_key", String(64), nullable=False),
    Column("issue_type", String(40), nullable=False),
    Column("program", String(512), nullable=False),
    Column("program_search", String(512), nullable=False),
    Column("severity", String(128), nullable=False),
    Column("confidence", String(8), nullable=False),
    Column("disposition", String(16), nullable=False),
    Column("target_schema", String(250), nullable=True),
    Column("target_table", String(250), nullable=True),
    Column("is_public", String(1), nullable=False),
    Column("detail_json", Text, nullable=False),
    PrimaryKeyConstraint("batch_key", "stable_key"),
    Index("idx_p_audit_release", "batch_key", "is_public", "issue_type"),
    Index("idx_p_audit_target", "batch_key", "target_table"),
    Index("idx_p_audit_program", "batch_key", "program"),
    mysql_engine="InnoDB",
    mysql_charset="utf8mb4",
    mysql_collate="utf8mb4_bin",
)
