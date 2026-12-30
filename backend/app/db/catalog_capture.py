"""Opt-in consistent catalog capture; never changes normal DB defaults."""

from __future__ import annotations

import hashlib
import json
import re
from contextlib import contextmanager
from math import ceil
from time import monotonic

from sqlalchemy import LargeBinary, Text, cast, func, literal

from .facade import database_transaction, get_db_profile


class CatalogCaptureUnsupported(RuntimeError):
    pass


class CatalogCaptureTimeout(RuntimeError):
    pass


class CatalogCaptureLimit(RuntimeError):
    pass


class CatalogCaptureInvalidText(RuntimeError):
    pass


_TABLES = (
    "p_admin_user", "p_asset_domain", "p_asset_field", "p_asset_layer", "p_asset_table",
    "p_permission", "p_role", "p_role_permission",
)


def missing_catalog_identities(read, identities):
    """Check only held primary keys and field ownership within the caller's read view."""
    from sqlalchemy import select

    from .tables import asset_field, asset_table

    missing = set(identities)
    tables = [asset for asset, field in identities if field is None]
    fields = [field for _, field in identities if field is not None]
    # Bound parameters below SQLite's limit. Each field in a validated
    # projection has a corresponding parent in the table set.
    for offset in range(0, len(tables), 500):
        rows = read(select(asset_table.c.asset_id).where(
            asset_table.c.is_deleted == "N",
            asset_table.c.asset_id.in_(tables[offset:offset + 500]),
        ))
        missing.difference_update((row["asset_id"], None) for row in rows)
    for offset in range(0, len(fields), 500):
        rows = read(select(asset_field.c.asset_id, asset_field.c.field_id).where(
            asset_field.c.is_deleted == "N",
            asset_field.c.field_id.in_(fields[offset:offset + 500]),
        ))
        missing.difference_update((row["asset_id"], row["field_id"]) for row in rows)
    return missing


def catalog_nul_marker(config, column):
    """SQLite substr() stops at NUL. PostgreSQL UTF-8 text rejects it at input."""
    if config["type"] == "postgres":
        return literal(0)
    return func.coalesce(func.instr(column, func.char(0)), 0)


def catalog_byte_length(config, column):
    """Bound the bytes of each projected value, including textual numeric IDs."""
    if config["type"] == "postgres":
        return func.octet_length(cast(column, Text))
    return func.length(cast(column, LargeBinary))


def postgres_pin(config: dict) -> str:
    """Require explicit operator approval. Never infer it from a live connection."""
    value = config.get("catalog_snapshot_pin")
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise CatalogCaptureUnsupported("CATALOG_CAPTURE_UNSUPPORTED")
    return value


def postgres_capture_identity(raw, config: dict, tables: tuple[str, ...]) -> str:
    # The server start time intentionally requires re-approval after restart.
    # Include physical table identity, even when a restore preserves every row.
    pid, recovery, database, schema, user, encoding, isolation, read_only, *instance = raw.execute("""
        SELECT pg_backend_pid(), pg_is_in_recovery(), current_database(), current_schema(),
               current_user, current_setting('server_encoding'),
               current_setting('transaction_isolation'), current_setting('transaction_read_only'),
               (pg_catalog.pg_control_system()).system_identifier,
               extract(epoch FROM pg_postmaster_start_time())::text,
               inet_server_addr()::text, inet_server_port(), d.oid, n.oid
        FROM pg_catalog.pg_database d CROSS JOIN pg_catalog.pg_namespace n
        WHERE d.datname = current_database() AND n.nspname = current_schema()
    """).fetchone()
    if (pid != raw.info.backend_pid or recovery is not False or encoding != "UTF8"
            or isolation != "repeatable read" or read_only != "on"
            or (raw.info.host, raw.info.port) != (config["host"], config["port"])
            or (database, schema, user) != (config["database"], config["schema"], config["user"])
            or not all(instance)):
        raise CatalogCaptureUnsupported("CATALOG_CAPTURE_UNSAFE_CONNECTION")
    relations = raw.execute("""
        SELECT relname, oid, pg_catalog.pg_relation_filenode(oid)
        FROM pg_catalog.pg_class
        WHERE relnamespace = %s AND relname = ANY(%s) AND relkind = 'r'
          AND relpersistence = 'p' AND NOT relhassubclass AND NOT relrowsecurity
    """, (instance[-1], list(tables))).fetchall()
    if len(relations) != len(tables) or not all(node for _, _, node in relations):
        raise CatalogCaptureUnsupported("CATALOG_CAPTURE_UNSAFE_RELATIONS")
    evidence = (config["host"], config["port"], database, schema, user, instance, sorted(relations))
    return hashlib.sha256(json.dumps(evidence, separators=(",", ":")).encode()).hexdigest()


@contextmanager
def _postgres_view(profile, config, deadline):
    host = config.get("host")
    if (config["type"] != "postgres" or config.get("dsn") or not isinstance(host, str)
            or not re.fullmatch(r"[a-zA-Z0-9._:-]+", host)):
        raise CatalogCaptureUnsupported("CATALOG_CAPTURE_UNSUPPORTED")
    from psycopg import sql

    with database_transaction() as transaction:
        connection = transaction.connection_for(profile, config=config)
        raw = getattr(connection, "driver_connection", connection)
        if raw.autocommit or raw.info.transaction_status != 0:  # psycopg TransactionStatus.IDLE
            raise CatalogCaptureUnsupported("CATALOG_CAPTURE_UNSAFE_CONNECTION")
        try:
            raw.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            remaining = min(config["statement_timeout_ms"], ceil((deadline - monotonic()) * 1000))
            if remaining <= 0:
                raise CatalogCaptureTimeout("CATALOG_CAPTURE_TIMEOUT")
            raw.execute(f"SET LOCAL statement_timeout = {remaining:d}")
            # Guard against non-MVCC-safe TRUNCATE / table rewrites between
            # identity checks and reads. Ordinary row writers remain concurrent.
            tables = sql.SQL(", ").join(
                sql.SQL("ONLY {}").format(sql.Identifier(config["schema"], name))
                for name in _TABLES
            )
            raw.execute(sql.SQL("LOCK TABLE {} IN ACCESS SHARE MODE").format(tables))
            identity = postgres_capture_identity(raw, config, _TABLES)
            if monotonic() >= deadline:
                raise CatalogCaptureTimeout("CATALOG_CAPTURE_TIMEOUT")
            yield identity
            if monotonic() >= deadline:
                raise CatalogCaptureTimeout("CATALOG_CAPTURE_TIMEOUT")
        except Exception as error:
            if monotonic() >= deadline or getattr(error, "sqlstate", None) == "57014":
                raise CatalogCaptureTimeout("CATALOG_CAPTURE_TIMEOUT") from None
            raise
        finally:
            raw.rollback()  # Release the view and transaction-local settings before returning to pool.


def inspect_postgres_pin(profile: str) -> str:
    """Read operator enrollment evidence only. No metadata export or configuration change."""
    with _postgres_view(profile, get_db_profile(profile), monotonic() + 10) as identity:
        return identity


@contextmanager
def catalog_authorization_view(profile: str, *, timeout_seconds: float):
    """Always resolve current authority separately from the data snapshot."""
    config = get_db_profile(profile)
    if config["type"] == "postgres":
        with catalog_read_transaction(profile, timeout_seconds=timeout_seconds, config=config):
            yield config
    else:
        yield config


@contextmanager
def catalog_read_transaction(profile: str, *, timeout_seconds: float, config=None):
    deadline = monotonic() + timeout_seconds
    config = get_db_profile(profile) if config is None else config
    if not 0 < timeout_seconds <= 30:
        raise ValueError("capture timeout must be in (0, 30]")
    if config["type"] == "postgres":
        expected = postgres_pin(config)
        with _postgres_view(profile, config, deadline) as identity:
            if identity != expected:
                raise CatalogCaptureUnsupported("CATALOG_CAPTURE_IDENTITY_CHANGED")
            yield deadline
        return
    if config["type"] != "sqlite" or config["database"] == ":memory:":
        raise CatalogCaptureUnsupported("CATALOG_CAPTURE_UNSUPPORTED")

    with database_transaction() as transaction:
        connection = transaction.connection_for(profile, config=config)
        raw = getattr(connection, "driver_connection", connection)
        query_only = raw.execute("PRAGMA query_only").fetchone()[0]
        busy_timeout = raw.execute("PRAGMA busy_timeout").fetchone()[0]
        if raw.in_transaction or raw.execute("PRAGMA read_uncommitted").fetchone()[0]:
            raise CatalogCaptureUnsupported("CATALOG_CAPTURE_UNSAFE_CONNECTION")
        try:
            raw.execute("PRAGMA query_only = ON")
            # Per-connection settings only. No WAL/DDL/init/default changes.
            remaining_ms = max(1, ceil((deadline - monotonic()) * 1000))
            raw.execute(f"PRAGMA busy_timeout = {remaining_ms:d}")
            raw.set_progress_handler(lambda: int(monotonic() >= deadline), 1000)
            # sqlite3 legacy SELECT transaction handling is not sufficient.
            # This explicit BEGIN fixes one read view at the first catalog read.
            raw.execute("BEGIN")
            yield deadline
            if monotonic() >= deadline:
                raise CatalogCaptureTimeout("CATALOG_CAPTURE_TIMEOUT")
        except Exception as error:
            if monotonic() >= deadline:
                raise CatalogCaptureTimeout("CATALOG_CAPTURE_TIMEOUT") from None
            raise error
        finally:
            raw.set_progress_handler(None, 0)
            # End the read view BEFORE restoring connection settings or pooling.
            raw.rollback()
            raw.execute(f"PRAGMA query_only = {int(query_only):d}")
            raw.execute(f"PRAGMA busy_timeout = {int(busy_timeout):d}")
