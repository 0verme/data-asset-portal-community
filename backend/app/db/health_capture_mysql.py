"""Dedicated, bounded InnoDB read view for the internal health projection."""
from __future__ import annotations

import hashlib
import json
import re
from contextlib import contextmanager
from math import ceil

from sqlalchemy import create_engine, event
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import QueuePool

from .health_capture_budget import CaptureBudget, CaptureUnavailable
from .metadata import LOGICAL_SCHEMA
from .mysql_adapter import connect


_TABLES = ("p_asset_table", "p_permission", "p_role", "p_role_permission")
# MySQL protocol status flags SERVER_STATUS_IN_TRANS and SERVER_STATUS_IN_TRANS_READONLY.
_READ_ONLY_TRANSACTION = 0x0001 | 0x2000


def _identity(conn, config, raw):
    version, server, writable, database, user, charset, collation, isolation, ro, session = conn.exec_driver_sql("""
        SELECT VERSION(), @@server_uuid, NOT (@@global.read_only OR @@global.super_read_only),
               DATABASE(), CURRENT_USER(), @@character_set_connection, @@collation_connection,
               @@session.transaction_isolation, @@session.transaction_read_only, CONNECTION_ID()
    """).one()
    if (not version.startswith("8.") or not writable or not server or session != raw.thread_id()
            or database != config["database"] or user.rsplit("@", 1)[0] != config["user"]
            or charset != "utf8mb4" or isolation != "REPEATABLE-READ" or not ro):
        raise CaptureUnavailable("HEALTH_CAPTURE_UNSAFE_CONNECTION")

    # Acquire transaction-scoped metadata locks for all four names in one
    # ordinary, zero-row read. DML remains concurrent. No LOCK TABLES or row locks.
    conn.exec_driver_sql(
        "SELECT 1 FROM p_asset_table, p_permission, p_role, p_role_permission LIMIT 0"
    ).close()
    relations = conn.exec_driver_sql("""
        SELECT TABLE_NAME, TABLE_TYPE, ENGINE, TABLE_COLLATION, CAST(CREATE_TIME AS CHAR)
        FROM information_schema.TABLES
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN (%s, %s, %s, %s)
        ORDER BY TABLE_NAME LIMIT 5
    """, _TABLES).all()
    if (tuple(row[0] for row in relations) != _TABLES or any(
            kind != "BASE TABLE" or engine != "InnoDB" or not created
            for _, kind, engine, _, created in relations)):
        raise CaptureUnavailable("HEALTH_CAPTURE_UNSAFE_RELATIONS")

    columns = conn.exec_driver_sql("""
        SELECT TABLE_NAME, COLUMN_NAME, LEFT(COLUMN_TYPE, 128), LENGTH(COLUMN_TYPE),
               IS_NULLABLE, COLUMN_KEY, COLLATION_NAME
        FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN (%s, %s, %s, %s)
        ORDER BY TABLE_NAME, ORDINAL_POSITION LIMIT 129
    """, _TABLES).all()
    if (len(columns) > 128 or any(c[3] > 128 for c in columns)
            or {c[0] for c in columns} != set(_TABLES)):
        raise CaptureUnavailable("HEALTH_CAPTURE_UNSAFE_RELATIONS")
    # Logical source/shape approval only. A CREATE_TIME match cannot establish
    # object continuity across restores or same-second replacements. No PROCESS
    # permission or physical table IDs are required for this internal reader.
    evidence = (config["host"], config["port"], server, database, user, charset, collation,
                list(map(tuple, relations)), list(map(tuple, columns)))
    return hashlib.sha256(json.dumps(evidence, separators=(",", ":")).encode()).hexdigest()


@contextmanager
def _mysql_source(config, budget):
    budget.check()
    host = config.get("host")
    if (config.get("type") != "mysql" or config.get("dsn") or not isinstance(host, str)
            or not re.fullmatch(r"[a-zA-Z0-9._:-]+", host) or config.get("charset", "utf8mb4") != "utf8mb4"):
        raise CaptureUnavailable("HEALTH_CAPTURE_UNSUPPORTED")
    import pymysql

    seconds = ceil(budget.remaining_ms() / 1000)
    profile = config | {k: min(int(config.get(k, seconds)), seconds)
                        for k in ("connect_timeout", "read_timeout", "write_timeout")}
    # Two private sockets per capture, one for facts and one for current
    # authority. The portal pool and its ambient transaction are never used.
    available, opened = True, 0

    def create():
        nonlocal opened
        budget.check()
        if not available or opened >= 2:
            raise CaptureUnavailable("HEALTH_CAPTURE_VIEW_LOST")
        opened += 1
        return connect(profile)

    engine = create_engine(
        "mysql+pymysql://", creator=create, poolclass=QueuePool, pool_size=2, max_overflow=0,
        pool_timeout=0, pool_reset_on_return="rollback", hide_parameters=True,
    )

    @event.listens_for(engine.pool, "invalidate")
    def invalidate(_connection, _record, _error):
        nonlocal available
        available = False

    @contextmanager
    def view():
        budget.check()
        if not available:
            raise CaptureUnavailable("HEALTH_CAPTURE_VIEW_LOST")
        # Each checkout gets its own SQLAlchemy Connection, listeners and
        # transaction. Closing it rolls back before the socket is reused.
        with engine.connect().execution_options(schema_translate_map={LOGICAL_SCHEMA: None}) as conn:
            raw = conn.connection.driver_connection
            if raw.get_autocommit() or raw.server_status & 1:
                raise CaptureUnavailable("HEALTH_CAPTURE_UNSAFE_CONNECTION")
            budget.check()

            @event.listens_for(conn, "after_cursor_execute")
            def no_warnings(_conn, cursor, _stmt, _params, _context, _many):
                # In particular, never accept a silently ignored consistent snapshot.
                if cursor.warning_count:
                    raise CaptureUnavailable("HEALTH_CAPTURE_MYSQL_WARNING")
                budget.check()

            conn.exec_driver_sql("SET SESSION lock_wait_timeout=1, innodb_lock_wait_timeout=1")
            conn.exec_driver_sql("SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            conn.exec_driver_sql("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
            transaction = conn.get_transaction()

            def check():
                budget.check()
                if (not available or conn.get_transaction() is not transaction or conn.invalidated
                        or raw.server_status & _READ_ONLY_TRANSACTION != _READ_ONLY_TRANSACTION):
                    raise CaptureUnavailable("HEALTH_CAPTURE_VIEW_LOST")

            # Tighten only when the remaining budget falls, avoiding a SET per data query.
            limit_ms = None

            @event.listens_for(conn, "before_cursor_execute")
            def limit_statement(_conn, cursor, _stmt, _params, _context, _many):
                nonlocal limit_ms
                check()
                remaining = budget.remaining_ms()
                if limit_ms is None or remaining < limit_ms:
                    cursor.execute(f"SET SESSION max_execution_time={remaining:d}")
                    if cursor.warning_count:
                        raise CaptureUnavailable("HEALTH_CAPTURE_MYSQL_WARNING")
                    limit_ms = remaining
                    check()

            identity = _identity(conn, config, raw)
            check()
            yield conn, identity
            check()
    try:
        yield view
    except (pymysql.Error, SQLAlchemyError):
        budget.check()
        raise CaptureUnavailable("HEALTH_CAPTURE_UNAVAILABLE") from None
    finally:
        available = False
        engine.dispose()


def mysql_health_pin(config: dict) -> str:
    """Inspect the logical source for independent operator approval."""
    with _mysql_source(config, CaptureBudget()) as view, view() as (_, identity):
        return identity


@contextmanager
def mysql_source(config, budget):
    expected = config.get("health_snapshot_pin")
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise CaptureUnavailable("HEALTH_CAPTURE_UNSUPPORTED")

    @contextmanager
    def approved():
        with view() as (conn, identity):
            if expected != identity:
                raise CaptureUnavailable("HEALTH_CAPTURE_IDENTITY_CHANGED")
            yield conn

    with _mysql_source(dict(config), budget) as view:
        yield approved
