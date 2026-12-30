"""Frozen 0031 declarations for governed health reports and their work items."""

from sqlalchemy import (
    BigInteger, Column, DateTime, ForeignKey, Index, Integer, String, Table, Text, UniqueConstraint,
)
from sqlalchemy.dialects.mysql import MEDIUMTEXT

from .governance_todos_v1 import todo
from .metadata import metadata

# Match the canonical 0027 todo identifier on upgraded MySQL databases.
_MYSQL = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}
_INTEGER = BigInteger().with_variant(Integer, "sqlite")

binding = Table(
    "p_health_binding", metadata,
    Column("binding_id", String(36), primary_key=True),
    Column("catalog_id", String(64), nullable=False),
    Column("module", String(16), nullable=False),
    Column("asset_pk", _INTEGER, nullable=False),
    Column("asset_key", String(256), nullable=False),
    Column("parent_pk", _INTEGER),
    Column("parent_key", String(256)),
    Column("active", String(1), nullable=False),
    Index("idx_health_asset", "module", "asset_pk", "active"),
    Index("idx_health_parent", "module", "parent_pk", "active"),
    Index("idx_health_catalog_asset", "catalog_id", "module", "asset_pk", "active"),
    **_MYSQL,
)

report = Table(
    "p_health_report", metadata,
    Column("report_id", String(36), primary_key=True),
    Column("catalog_id", String(64), nullable=False),
    Column("subject", String(64), nullable=False),
    Column("source", String(16), nullable=False),
    Column("policy_revision", _INTEGER, nullable=False),
    Column("title", String(160), nullable=False),
    Column("summary", Text, nullable=False),
    Column("coverage_json", Text, nullable=False),
    Column("checked_at", DateTime, nullable=False),
    Index("idx_health_checked", "checked_at", "report_id"),
    Index("idx_health_subject", "catalog_id", "subject", "checked_at", "report_id"),
    **_MYSQL,
)

finding = Table(
    "p_health_finding", metadata,
    Column("report_id", String(36), ForeignKey(report.c.report_id, ondelete="RESTRICT"), primary_key=True),
    Column("position", Integer, primary_key=True),
    Column("binding_id", String(36), ForeignKey(binding.c.binding_id, ondelete="RESTRICT"), nullable=False),
    Column("rule_code", String(64)),
    Column("finding_key", String(64)),
    Column("evidence_json", Text, nullable=False),
    Column("recommendation", Text, nullable=False),
    Column("checked_at", DateTime, nullable=False),
    Index("idx_health_finding", "finding_key", "checked_at", "report_id"),
    Index("idx_health_binding", "binding_id", "report_id"),
    **_MYSQL,
)

tracking = Table(
    "p_health_tracking", metadata,
    Column("finding_key", String(64), primary_key=True),
    Column("todo_id", String(36), ForeignKey(todo.c.todo_id, ondelete="RESTRICT"), nullable=False),
    Column("binding_id", String(36), ForeignKey(binding.c.binding_id, ondelete="RESTRICT"), nullable=False),
    Column("latest_report_id", String(36), ForeignKey(report.c.report_id, ondelete="RESTRICT"), nullable=False),
    Column("last_seen_at", DateTime, nullable=False),
    UniqueConstraint("todo_id", name="uq_health_todo"),
    Index("idx_health_tracking", "binding_id"),
    **_MYSQL,
)

receipt = Table(
    "p_health_receipt", metadata,
    Column("receipt_key", String(64), primary_key=True),
    Column("payload_hash", String(64), nullable=False),
    Column("report_id", String(36), ForeignKey(report.c.report_id, ondelete="RESTRICT"), nullable=False),
    Column("result_json", Text().with_variant(MEDIUMTEXT(), "mysql"), nullable=False),
    Column("created_at", DateTime, nullable=False),
    **_MYSQL,
)
