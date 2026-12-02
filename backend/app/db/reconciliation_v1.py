"""Immutable reconciliation V1 read model used by migration 0019 and Core queries."""

from sqlalchemy import Column, Index, Integer, PrimaryKeyConstraint, String, Table, Text

from .metadata import metadata

batch = Table(
    "p_recon_batch",
    metadata,
    Column("batch_key", String(64), nullable=False),
    Column("generated_at", String(32), nullable=False),
    Column("content_hash", String(64), nullable=False),
    Column("catalog_visible", String(1), nullable=False),
    Column("header_json", Text, nullable=False),
    PrimaryKeyConstraint("batch_key"),
    Index("idx_p_recon_generated", "generated_at", "batch_key"),
)

target = Table(
    "p_recon_target",
    metadata,
    Column("batch_key", String(64), nullable=False),
    Column("target_table", String(250), nullable=False),
    Column("summary_status", String(16), nullable=False),
    Column("asset_id", Integer, nullable=True),
    PrimaryKeyConstraint("batch_key", "target_table"),
)

row = Table(
    "p_recon_row",
    metadata,
    Column("batch_key", String(64), nullable=False),
    Column("relation_id", String(64), nullable=False),
    Column("source_table", String(250), nullable=False),
    Column("target_table", String(250), nullable=False),
    Column("target_schema", String(250), nullable=False),
    Column("category", String(16), nullable=False),
    Column("raw_status", String(16), nullable=False),
    Column("final_status", String(16), nullable=False),
    Column("is_public", String(1), nullable=False),
    Column("evidence_json", Text, nullable=False),
    PrimaryKeyConstraint("batch_key", "relation_id"),
    Index("idx_p_recon_target", "batch_key", "target_table", "source_table"),
    Index("idx_p_recon_status", "batch_key", "category", "raw_status", "is_public"),
)
