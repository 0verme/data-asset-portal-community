"""Physical reference registrations. The legacy header keeps its original key."""

from sqlalchemy import (
    BigInteger,
    Column,
    Date,
    DateTime,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from .metadata import metadata

id_type = BigInteger().with_variant(Integer, "sqlite")

registration = Table(
    "p_manual_code_registration",
    metadata,
    Column("table_id", id_type, primary_key=True, autoincrement=False),
    Column("asset_id", id_type),
    Column("governance_kind", String(24), nullable=False),
    Column("purpose", Text, nullable=False),
    Column("maintenance_source_kind", String(24), nullable=False),
    Column("maintenance_ref", Text),
    Column("maintainer_principal", String(128), nullable=False),
    Column("row_version", Integer, nullable=False),
    UniqueConstraint("asset_id", name="uq_manual_reg_asset"),
    Index("idx_manual_reg_kind", "governance_kind", "table_id"),
)

standard = Table(
    "p_manual_code_table_standard",
    metadata,
    Column("standard_version_id", id_type, primary_key=True, autoincrement=False),
    Column("table_id", id_type, nullable=False),
    Column("authority", String(160), nullable=False),
    Column("standard_code", String(160), nullable=False),
    Column("scheme", String(48), nullable=False),
    Column("edition", String(96), nullable=False),
    Column("edition_key", String(64), nullable=False),
    Column("evidence_ref", Text, nullable=False),
    Column("effective_from", Date),
    Column("status", String(16), nullable=False),
    Column("created_at", DateTime, nullable=False),
    UniqueConstraint("table_id", "edition_key", name="uq_manual_standard_edition"),
    Index("idx_manual_std_status", "table_id", "status", "standard_version_id"),
)
