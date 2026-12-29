"""Frozen 0026 table declarations, also used for current Core queries."""

from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Index, Integer, String, Table, Text
from sqlalchemy.dialects.mysql import MEDIUMTEXT

from .metadata import metadata

# Existing MySQL catalogs can have non-Unicode database defaults. Use the
# canonical storage settings for both ends of each FK during an upgrade.
_MYSQL = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}

todo = Table(
    "p_governance_todo", metadata,
    Column("todo_id", String(36), primary_key=True),
    Column("title", String(200), nullable=False),
    Column("description", Text, nullable=False),
    Column("priority", String(16), nullable=False),
    Column("assignee", String(64)),
    Column("due_date", String(10)),
    Column("note", Text, nullable=False),
    Column("resolution", Text, nullable=False),
    Column("source", String(16), nullable=False),
    Column("status", String(16), nullable=False),
    Column("is_deleted", String(1), nullable=False),
    Column("row_version", Integer, nullable=False),
    Column("created_by", String(64), nullable=False),
    Column("updated_by", String(64), nullable=False),
    Column("created_at", DateTime, nullable=False),
    Column("updated_at", DateTime, nullable=False),
    Index("idx_todo_updated", "is_deleted", "updated_at", "todo_id"),
    Index("idx_todo_mine", "assignee", "is_deleted", "updated_at", "todo_id"),
    Index("idx_todo_status", "is_deleted", "status", "updated_at", "todo_id"),
    Index("idx_todo_due", "is_deleted", "due_date", "todo_id"),
    **_MYSQL,
)

asset = Table(
    "p_governance_todo_asset", metadata,
    Column("todo_id", String(36), ForeignKey(todo.c.todo_id, ondelete="RESTRICT"), primary_key=True),
    Column("asset_type", String(16), primary_key=True),
    Column("asset_pk", BigInteger().with_variant(Integer, "sqlite"), primary_key=True),
    Column("active", String(1), nullable=False),
    Index("idx_todo_asset", "asset_type", "asset_pk", "todo_id"),
    **_MYSQL,
)

event = Table(
    "p_governance_todo_event", metadata,
    Column("todo_id", String(36), ForeignKey(todo.c.todo_id, ondelete="RESTRICT"), primary_key=True),
    Column("row_version", Integer, primary_key=True),
    Column("action", String(16), nullable=False),
    Column("actor", String(64), nullable=False),
    Column("reason", Text, nullable=False),
    Column("changes_json", Text().with_variant(MEDIUMTEXT(), "mysql"), nullable=False),
    Column("created_at", DateTime, nullable=False),
    **_MYSQL,
)
