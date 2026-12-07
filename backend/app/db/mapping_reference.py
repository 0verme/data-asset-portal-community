"""Manually documented inputs of existing field mapping rows."""

from sqlalchemy import Column, Index, String, Table, Text

from .manual_governance import id_type
from .metadata import metadata

reference = Table(
    "p_mapping_reference", metadata,
    Column("reference_id", String(36), primary_key=True),
    Column("field_pk", id_type, nullable=False),
    Column("table_id", id_type, nullable=False),
    Column("asset_id", id_type, nullable=False),
    Column("field_id", id_type),
    Column("standard_version_id", id_type),
    Column("source_role", String(24), nullable=False),
    Column("join_condition", Text, nullable=False),
    Column("processing_note", Text, nullable=False),
    Column("mapping_snapshot", Text, nullable=False),
    Column("status", String(16), nullable=False),
    Index("idx_mapping_ref_field", "field_pk", "reference_id"),
    Index("idx_mapping_ref_reg", "table_id", "field_id", "standard_version_id"),
)
