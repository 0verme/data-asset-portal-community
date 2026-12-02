"""Immutable aggregate publications, one environment/profile per row."""

from sqlalchemy import Column, Index, String, Table, Text

from .metadata import metadata

publication = Table(
    "p_lineage_coverage",
    metadata,
    Column("batch_key", String(64), primary_key=True, nullable=False),
    Column("scope_key", String(64), nullable=False),
    Column("generated_at", String(32), nullable=False),
    Column("content_hash", String(64), nullable=False),
    Column("catalog_visible", String(1), nullable=False),
    Column("package_json", Text, nullable=False),
    Index("idx_p_cov_scope", "scope_key", "generated_at", "batch_key"),
    Index("idx_p_cov_current", "generated_at", "batch_key"),
)
