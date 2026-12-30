"""Preserve complete report selections and indicator history on large writes."""

import re

from alembic import op
import sqlalchemy as sa

revision = "0030_catalog_write_capacity"
down_revision = "0029_push_audit_capacity"
branch_labels = None
depends_on = None

REPORT_TABLE = "p_report_asset"
REPORT_COLUMNS = ("related_tables_json", "related_indicators_json")
# The flag is the expected nullability. MySQL MODIFY must restate it.
MYSQL_TARGETS = {
    REPORT_TABLE: dict.fromkeys(REPORT_COLUMNS, False),
    "p_indicator_item": {"caliber_sql": True},
    "p_indicator_change_log": {"before_json": True, "after_json": True},
}


def _columns(bind, schema, tables, *attributes):
    names = ("table_schema", "table_name", "column_name", "data_type", "is_nullable", "column_default")
    catalog = sa.table("columns", *(sa.column(name) for name in (*names, *attributes)), schema="information_schema")
    rows = bind.execute(sa.select(catalog).where(
        catalog.c.table_schema == schema, catalog.c.table_name.in_(tables),
    )).mappings()
    return {
        (row["table_name"], row["column_name"]): row
        for row in rows if row["table_schema"] == schema
    }


def _mysql(bind, schema):
    actual = _columns(bind, schema, MYSQL_TARGETS, "extra", "character_set_name", "collation_name", "column_comment")
    quote = bind.dialect.identifier_preparer.quote
    statements = []
    # MySQL DDL implicitly commits. Validate all five columns first, then
    # combine changes per table and skip completed columns on a retry.
    for table, columns in MYSQL_TARGETS.items():
        # 0017 reflects both caliber columns as text. Only SQL may use a
        # wider MySQL type. Fail before implicit commits if the formula drifted.
        if "caliber_sql" in columns:
            formula = actual.get((table, "caliber_formula"))
            if not formula or formula["data_type"] != "text" or formula["is_nullable"] != "YES":
                raise RuntimeError(f"Incompatible catalog column {table}.caliber_formula")
        changes = []
        for name, nullable in columns.items():
            row = actual.get((table, name))
            if (
                not row or row["data_type"] not in ("text", "mediumtext", "longtext")
                or row["is_nullable"] != ("YES" if nullable else "NO")
                or row["column_default"] is not None or row["extra"] or row["column_comment"]
                or any(not re.fullmatch(r"[a-zA-Z0-9_]+", row[key] or "")
                       for key in ("character_set_name", "collation_name"))
            ):
                raise RuntimeError(f"Incompatible catalog column {table}.{name}")
            if row["data_type"] != "longtext":
                changes.append(
                    f"MODIFY COLUMN {quote(name)} LONGTEXT CHARACTER SET {row['character_set_name']} "
                    f"COLLATE {row['collation_name']} {'NULL' if nullable else 'NOT NULL'}"
                )
        if changes:
            statements.append(f"ALTER TABLE {quote(schema)}.{quote(table)} " + ", ".join(changes))
    for statement in statements:
        op.execute(sa.DDL(statement))


def _postgresql(bind, schema):
    # 0003 used VARCHAR(4000) when creating a missing report table. Databases
    # installed from the consolidated baseline already have TEXT.
    actual = _columns(bind, schema, (REPORT_TABLE,), "character_maximum_length", "domain_name", "collation_name")
    quote = bind.dialect.identifier_preparer.quote
    changes = []
    for name in REPORT_COLUMNS:
        row = actual.get((REPORT_TABLE, name))
        if (
            not row or row["is_nullable"] != "NO" or row["domain_name"] is not None
            or row["column_default"] not in ("'[]'::text", "'[]'::character varying")
        ):
            raise RuntimeError(f"Incompatible catalog column {REPORT_TABLE}.{name}")
        if row["data_type"] == "text":
            continue
        if (
            row["data_type"] != "character varying" or row["character_maximum_length"] != 4000
            or row["collation_name"] is not None
        ):
            raise RuntimeError(f"Incompatible catalog column {REPORT_TABLE}.{name}")
        changes.append(f"ALTER COLUMN {quote(name)} TYPE TEXT")
    if changes:
        op.execute(sa.DDL(f"ALTER TABLE {quote(schema)}.{quote(REPORT_TABLE)} " + ", ".join(changes)))


def upgrade() -> None:
    bind = op.get_bind()
    schema = op.get_context().opts.get("version_table_schema") or bind.dialect.default_schema_name
    if bind.dialect.name == "mysql":
        _mysql(bind, schema)
    elif bind.dialect.name == "postgresql":
        _postgresql(bind, schema)


def downgrade() -> None:
    raise NotImplementedError("Keep the wider columns when rolling back the application")
