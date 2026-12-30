"""Keep both complete push snapshots and their combined operation audit on MySQL."""

import re

from alembic import op
import sqlalchemy as sa

revision = "0029_push_audit_capacity"
down_revision = "0028_indicator_source_field"
branch_labels = None
depends_on = None

AUDIT_COLUMNS = {
    "p_push_change_log": ("before_json", "after_json"),
    "p_operation_log": ("request_params",),
}


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "mysql":
        return

    schema = op.get_context().opts.get("version_table_schema") or bind.dialect.default_schema_name
    catalog = sa.table("columns", *(sa.column(name) for name in (
        "table_schema", "table_name", "column_name", "data_type", "is_nullable", "column_default",
        "extra", "character_set_name", "collation_name", "column_comment",
    )), schema="information_schema")
    rows = bind.execute(sa.select(catalog).where(
        catalog.c.table_schema == schema, catalog.c.table_name.in_(AUDIT_COLUMNS),
    )).mappings()
    actual = {(row["table_name"], row["column_name"]): row for row in rows}

    # MySQL DDL implicitly commits. Check both tables before starting, rebuild
    # each at most once, and skip completed columns on a retry.
    statements = []
    quote = bind.dialect.identifier_preparer.quote
    for table, columns in AUDIT_COLUMNS.items():
        changes = []
        for column in columns:
            row = actual.get((table, column))
            if (
                not row or row["data_type"] not in ("text", "mediumtext", "longtext")
                or row["is_nullable"] != "YES" or row["column_default"] is not None
                or row["extra"] or row["column_comment"]
                or any(not re.fullmatch(r"[a-zA-Z0-9_]+", row[key] or "")
                       for key in ("character_set_name", "collation_name"))
            ):
                raise RuntimeError(f"Incompatible audit column {table}.{column}")
            if row["data_type"] != "longtext":
                changes.append(
                    f"MODIFY COLUMN {quote(column)} LONGTEXT CHARACTER SET {row['character_set_name']} "
                    f"COLLATE {row['collation_name']} NULL"
                )
        if changes:
            statements.append(f"ALTER TABLE {quote(schema)}.{quote(table)} " + ", ".join(changes))
    for statement in statements:
        op.execute(sa.DDL(statement))


def downgrade() -> None:
    raise NotImplementedError("Keep the wider columns when rolling back the application")
