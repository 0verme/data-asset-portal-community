"""Private PostgreSQL transactions for one approved health capture."""
from __future__ import annotations

import re
from contextlib import contextmanager
from math import ceil

from sqlalchemy import create_engine, event
from sqlalchemy.exc import SQLAlchemyError

from .catalog_capture import CatalogCaptureUnsupported, postgres_capture_identity
from .health_capture_budget import CaptureBudget, CaptureUnavailable
from .metadata import LOGICAL_SCHEMA
from .postgres_adapter import connect
from .providers import PostgreSQLProvider


# The health approval is independent of the eight-table catalog snapshot pin.
_TABLES = ("p_asset_table", "p_permission", "p_role", "p_role_permission")


@contextmanager
def _source(config, budget):
    """At most one fact reader and one separate live reader. Never share the portal pool."""
    budget.check()
    host = config.get("host")
    if (config.get("type") != "postgres" or config.get("dsn") or not isinstance(host, str)
            or not re.fullmatch(r"[a-zA-Z0-9._:-]+", host)):
        raise CaptureUnavailable("HEALTH_CAPTURE_UNSUPPORTED")

    timeout = min(config["statement_timeout_ms"], budget.remaining_ms())
    if timeout < 1:
        raise CaptureUnavailable("HEALTH_CAPTURE_UNSUPPORTED")
    profile = dict(config, statement_timeout_ms=timeout,
                   connect_timeout=min(config["connect_timeout"], ceil(timeout / 1000)))
    # If the caller stalls between batches, release relation locks on the server.
    options = (PostgreSQLProvider._options(profile)
               + " -c default_transaction_read_only=on -c lock_timeout=50 -c idle_in_transaction_session_timeout=2000")
    opened = 0
    active = True

    def new_connection():
        nonlocal opened
        budget.check()
        if not active or opened >= 2:
            raise CaptureUnavailable("HEALTH_CAPTURE_VIEW_LOST")
        opened += 1
        return connect(profile, options=options)

    engine = create_engine(
        "postgresql+psycopg://", creator=new_connection, hide_parameters=True,
        pool_size=2, max_overflow=0, pool_timeout=0.05, pool_reset_on_return="rollback",
    )

    @event.listens_for(engine, "invalidate")
    def invalidate(*_args):
        # A lost connection invalidates the capture. Do not silently reconnect.
        nonlocal active
        active = False

    def view():
        if not active:
            raise CaptureUnavailable("HEALTH_CAPTURE_VIEW_LOST")
        return _postgres_capture(engine, profile, budget)

    try:
        yield view
    finally:
        active = False
        engine.dispose()


@contextmanager
def _postgres_capture(engine, config, budget):
    from psycopg import Error, sql
    from psycopg.pq import TransactionStatus

    budget.check()
    try:
        # Closing rolls back the transaction before returning the connection.
        with engine.connect().execution_options(schema_translate_map={LOGICAL_SCHEMA: config["schema"]}) as conn:
            raw = conn.connection.driver_connection
            if raw.autocommit or raw.info.transaction_status != TransactionStatus.IDLE:
                raise CaptureUnavailable("HEALTH_CAPTURE_UNSAFE_CONNECTION")
            budget.check()
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            transaction = conn.get_transaction()

            def check():
                budget.check()
                if (conn.get_transaction() is not transaction or conn.invalidated
                        or raw.info.transaction_status != TransactionStatus.INTRANS):
                    raise CaptureUnavailable("HEALTH_CAPTURE_VIEW_LOST")

            # Acquire all physical relation locks before taking the MVCC snapshot.
            # DDL contention drops this capture instead of waiting on portal traffic.
            tables = sql.SQL(", ").join(
                sql.SQL("ONLY {}").format(sql.Identifier(config["schema"], name)) for name in _TABLES
            )
            timeout = min(config["statement_timeout_ms"], budget.remaining_ms())
            raw.execute(f"SET LOCAL statement_timeout = {timeout:d}")
            raw.execute(sql.SQL("LOCK TABLE {} IN ACCESS SHARE MODE NOWAIT").format(tables))
            check()
            identity = postgres_capture_identity(raw, config, _TABLES)
            check()

            @event.listens_for(conn, "before_cursor_execute")
            def limit_statement(_conn, cursor, _stmt, _params, _context, _many):
                check()
                ms = min(timeout, budget.remaining_ms())
                cursor.execute(f"SET LOCAL statement_timeout = {ms:d}")
                check()

            try:
                yield conn, identity
                check()
            finally:
                event.remove(conn, "before_cursor_execute", limit_statement)
    except (CatalogCaptureUnsupported, Error, SQLAlchemyError):
        budget.check()
        raise CaptureUnavailable("HEALTH_CAPTURE_UNAVAILABLE") from None


def postgres_health_pin(config: dict) -> str:
    """Inspect the proposed source identity for separate operator approval."""
    with _source(config, CaptureBudget()) as view, view() as (_, identity):
        return identity


@contextmanager
def postgres_source(config, budget):
    expected = config.get("health_snapshot_pin")
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise CaptureUnavailable("HEALTH_CAPTURE_UNSUPPORTED")
    with _source(config, budget) as view:
        @contextmanager
        def approved_view():
            with view() as (conn, identity):
                if expected != identity:
                    raise CaptureUnavailable("HEALTH_CAPTURE_IDENTITY_CHANGED")
                yield conn

        yield approved_view
