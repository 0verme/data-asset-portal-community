"""Dedicated capture connections and bounded lookups of approved table identities."""
from __future__ import annotations

from sqlalchemy import String, cast, or_, select, tuple_, type_coerce
from sqlalchemy.dialects.mysql import BINARY

from .health_capture_budget import CaptureUnavailable
from .tables import asset_table


BATCH_SIZE = 64


def capture_source(config, budget):
    """Both fact and fresh authority reads must bypass ambient portal transactions."""
    provider = config.get("type")
    if provider == "sqlite":
        from .health_capture_sqlite import sqlite_source

        return sqlite_source(config, budget)
    if provider == "postgres":
        from .health_capture_postgres import postgres_source

        return postgres_source(config, budget)
    if provider == "mysql":
        from .health_capture_mysql import mysql_source

        return mysql_source(config, budget)
    # DWS has a separate driver and distributed snapshot semantics.
    raise CaptureUnavailable("CAPTURE_UNSUPPORTED")


def table_projection(dialect, batch, rules):
    """Use the PK index first. Compare the whole binding before projecting flags."""
    if not 1 <= len(batch) <= BATCH_SIZE:
        raise CaptureUnavailable("CAPTURE_BATCH_LIMIT")

    def exact(column):
        if dialect == "mysql":
            # The default collation can equate case, accents and trailing spaces.
            return type_coerce(cast(column, BINARY), String)
        return column.collate("BINARY" if dialect == "sqlite" else "C")

    t = asset_table.c
    keys = [(m.asset_id, m.name, m.qualified_name) for m in batch]
    return (
        select(t.asset_id, *(condition.label(code) for code, condition in rules.items()))
        .where(
            t.asset_id.in_([m.asset_id for m in batch]),
            tuple_(t.asset_id, exact(t.table_name), exact(t.qualified_name)).in_(keys),
            exact(t.is_deleted) == "N",
            or_(t.asset_type.is_(None), exact(t.asset_type) == "table"),
        )
        .limit(len(batch) + 1)
    )


def project_tables(conn, batch, rules):
    statement = table_projection(conn.dialect.name, batch, rules)
    with conn.execute(statement) as result:
        found = {row.asset_id: tuple(code for code in rules if row[code]) for row in result.mappings()}
    if len(found) != len(batch) or any(m.asset_id not in found for m in batch):
        # Don't return a smaller, apparently healthy population after identity drift.
        raise CaptureUnavailable("CAPTURE_SCOPE_CHANGED")
    return found
