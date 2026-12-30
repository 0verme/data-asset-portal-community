"""Online capture requires an existing local WAL. Never change portal journal settings."""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from time import monotonic

from sqlalchemy import event
from sqlalchemy.exc import SQLAlchemyError

from ..security.machine_policy import MachineError
from .health_capture_budget import CaptureBudget, CaptureUnavailable
from .machine_catalog import MachineCatalog


# A long-lived reader can prevent checkpoint progress. Abandon the reader,
# never checkpoint, truncate or reconfigure the writer's database.
_MAX_WAL_BYTES = 64 * 1024 * 1024
_MIN_FREE_BYTES = 256 * 1024 * 1024
_TABLES = ("p_asset_table", "p_permission", "p_role", "p_role_permission")


def _check_storage(path):
    wal = path.with_name(path.name + "-wal")
    try:
        size = wal.stat().st_size
    except FileNotFoundError:
        size = 0
    if size > _MAX_WAL_BYTES or shutil.disk_usage(path.parent).free < _MIN_FREE_BYTES:
        raise CaptureUnavailable("CAPTURE_STORAGE_LIMIT")


def _identity(db, raw):
    if db.file_identity() != db.identity:
        raise CaptureUnavailable("CAPTURE_SOURCE_CHANGED")
    tables = raw.execute(
        "SELECT name, rootpage, sql FROM main.sqlite_master "
        "WHERE type='table' AND name IN (?, ?, ?, ?) ORDER BY name LIMIT 5", _TABLES
    ).fetchall()
    if tuple(row[0] for row in tables) != _TABLES or any(row[1] <= 0 or not row[2] for row in tables):
        raise CaptureUnavailable("CAPTURE_UNSAFE_RELATIONS")
    # A source pin is not proof of an object's continuity across delete/reinsert.
    return hashlib.sha256(json.dumps([str(db.path), db.identity, tables]).encode()).hexdigest()


@contextmanager
def _transaction(db, conn, budget):
    budget.check()
    _check_storage(db.path)
    raw = conn.connection.driver_connection
    if raw.in_transaction or raw.execute("PRAGMA read_uncommitted").fetchone()[0]:
        raise CaptureUnavailable("CAPTURE_UNSAFE_CONNECTION")
    raw.execute("PRAGMA query_only=ON")
    raw.execute("PRAGMA trusted_schema=OFF")
    if raw.execute("PRAGMA main.journal_mode").fetchone() != ("wal",):
        raise CaptureUnavailable("CAPTURE_WAL_REQUIRED")

    def check():
        budget.check()
        if not raw.in_transaction or db.file_identity() != db.identity:
            raise CaptureUnavailable("CAPTURE_VIEW_LOST")
        _check_storage(db.path)

    def limit_statement(*_args):
        nonlocal deadline
        check()
        deadline = monotonic() + budget.remaining_ms() / 1000

    deadline = monotonic() + budget.remaining_ms() / 1000
    event.listen(conn, "before_cursor_execute", limit_statement)
    raw.set_progress_handler(lambda: budget.cancelled.is_set() or monotonic() >= deadline, 512)
    try:
        raw.execute("BEGIN")
        pin = _identity(db, raw)
        if raw.execute("PRAGMA main.journal_mode").fetchone() != ("wal",):
            raise CaptureUnavailable("CAPTURE_WAL_REQUIRED")
        check()
        yield pin
        check()
    finally:
        raw.set_progress_handler(None, 0)
        event.remove(conn, "before_cursor_execute", limit_statement)
        raw.rollback()
        conn.rollback()


@contextmanager
def _database(config):
    try:
        configured = Path(config["database"]).expanduser()
        db = MachineCatalog(config)
        try:
            if configured.resolve(strict=True) != db.path:
                raise CaptureUnavailable("CAPTURE_SOURCE_CHANGED")
            yield db
            if configured.resolve(strict=True) != db.path:
                raise CaptureUnavailable("CAPTURE_SOURCE_CHANGED")
        finally:
            db.engine.dispose()
    except (sqlite3.Error, SQLAlchemyError, MachineError, OSError):
        raise CaptureUnavailable("CAPTURE_UNAVAILABLE") from None


def sqlite_health_pin(config: dict) -> str:
    """For explicit source approval in the trusted management context only."""
    with _database(config) as db, db.engine.connect() as conn:
        with _transaction(db, conn, CaptureBudget()) as pin:
            return pin


@contextmanager
def sqlite_source(config, budget):
    budget.check()
    configured = Path(config["database"]).expanduser()
    with _database(config) as db, db.engine.connect() as first, db.engine.connect() as second:
        # The outer scope is the fact reader. Nested reads use the other
        # connection and end their transaction at each authorization boundary.
        available = [second, first]

        @contextmanager
        def new_view():
            if not available:
                raise CaptureUnavailable("CAPTURE_CONNECTION_LIMIT")
            # Always follow the configured path again. The old target may still
            # exist after an administrator changes a parent symlink.
            if configured.resolve(strict=True) != db.path:
                raise CaptureUnavailable("CAPTURE_SOURCE_CHANGED")
            conn = available.pop()
            try:
                with _transaction(db, conn, budget) as pin:
                    if config.get("health_snapshot_pin") != pin:
                        raise CaptureUnavailable("CAPTURE_SOURCE_CHANGED")
                    yield conn
                    if configured.resolve(strict=True) != db.path:
                        raise CaptureUnavailable("CAPTURE_SOURCE_CHANGED")
            except (sqlite3.Error, SQLAlchemyError):
                budget.check()
                raise CaptureUnavailable("CAPTURE_UNAVAILABLE") from None
            finally:
                available.append(conn)

        yield new_view
