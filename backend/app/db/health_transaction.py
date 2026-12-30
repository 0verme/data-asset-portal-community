"""The only write connection reachable by a machine request. Deny even indirect asset writes."""

import sqlite3
import time
from contextlib import contextmanager

from sqlalchemy import insert

from ..security.machine_policy import MachineError
from .governance_todos_v1 import asset, event, todo
from .health_identity import verify_fences, writer_connection
from .health_reports_v1 import finding, receipt, report, tracking
from .tables import operation_log


_INSERTS = {t.name for t in (asset, event, todo, finding, receipt, report, tracking, operation_log)}
_SAFE = {sqlite3.SQLITE_READ, sqlite3.SQLITE_SELECT, sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_FUNCTION}


def _authorize(op, table, column, schema, trigger):
    # SQLite also supplies the CTE name as context on reads.
    if op in _SAFE:
        return sqlite3.SQLITE_OK
    if trigger:
        return sqlite3.SQLITE_DENY
    if schema == "main":
        if op == sqlite3.SQLITE_INSERT and table in _INSERTS:
            return sqlite3.SQLITE_OK
        if (op == sqlite3.SQLITE_UPDATE and table == tracking.name
                and column in ("last_seen_at", "latest_report_id")):
            return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


class HealthTransaction:
    def __init__(self, connection):
        self.connection = connection

    def read(self, stmt):
        return self.connection.execute(stmt).mappings().all()

    def add(self, table, rows):
        if rows:
            self.connection.execute(insert(table), rows)


@contextmanager
def _queued_writer(database, check):
    # SQLite admits one writer. Wait outside the connection while another
    # request on this listener finishes its transaction and durable audit.
    # Keep the driver's short busy timeout for unrelated external writers.
    lock = database.governance_write_lock
    while True:
        remaining = check.deadline - time.monotonic()
        if check.stop.is_set() or remaining <= 0:
            raise MachineError("BUDGET_EXCEEDED")
        if lock.acquire(timeout=min(0.02, remaining)):
            break
    try:
        # Cancellation or expiry can coincide with the previous release.
        if check.stop.is_set() or time.monotonic() >= check.deadline:
            raise MachineError("BUDGET_EXCEEDED")
        with writer_connection(database) as conn:
            yield conn
    finally:
        lock.release()


@contextmanager
def transaction(database, check, writing, *, final_read=False):
    def stopped():
        return check.stop.is_set() or time.monotonic() >= check.deadline

    # No write-capable connection is opened for results or preview requests.
    with (_queued_writer(database, check) if writing else database.engine.connect()) as conn:
        raw = conn.connection.driver_connection
        raw.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1024 * 1024)
        if not writing:
            raw.execute("PRAGMA query_only=ON")
        if final_read:
            # Only comparable on this connection, outside the read transaction.
            version = raw.execute("PRAGMA main.data_version").fetchone()
        raw.set_authorizer(_authorize)
        raw.set_progress_handler(stopped, 128)
        try:
            conn.exec_driver_sql("BEGIN IMMEDIATE" if writing else "BEGIN")
            tx = HealthTransaction(conn)
            verify_fences(tx.read)
            yield tx
            if stopped():
                raise MachineError("BUDGET_EXCEEDED")
            with check():
                if database.file_identity() != database.identity:
                    raise MachineError()
                if writing:
                    conn.commit()
                else:
                    conn.rollback()
                    if final_read:
                        raw.set_authorizer(None)
                        if raw.execute("PRAGMA main.data_version").fetchone() != version:
                            raise MachineError()
        except Exception:
            if stopped():
                raise MachineError("BUDGET_EXCEEDED") from None
            raise
        finally:
            raw.set_progress_handler(None, 0)
            raw.set_authorizer(None)
            conn.rollback()
