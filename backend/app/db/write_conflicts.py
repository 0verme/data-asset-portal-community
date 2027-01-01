"""Recognize specific driver conflicts without parsing database error messages."""

import sqlite3
from contextlib import contextmanager


def _causes(error: Exception):
    """Follow CoreAccess, SQLAlchemy and JDBC wrappers, never arbitrary error text."""
    pending = [error]
    seen = set()
    while pending:
        cause = pending.pop()
        if cause is None or id(cause) in seen:
            continue
        seen.add(id(cause))
        yield cause
        args = getattr(cause, "args", ())
        pending.extend((getattr(cause, "__cause__", None), getattr(cause, "orig", None)))
        # JayDeBeApi may keep the underlying SQLException in DatabaseError.args.
        if args and callable(getattr(args[0], "getSQLState", None)):
            pending.append(args[0])
        next_error = getattr(cause, "getNextException", None)
        if callable(next_error):
            pending.append(next_error())


def _sqlstate(cause):
    state = getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)
    jdbc = getattr(cause, "getSQLState", None)
    return state or (str(jdbc()) if callable(jdbc) else None)


def is_unique_violation(error: Exception) -> bool:
    for cause in _causes(error):
        if _sqlstate(cause) == "23505":
            return True
        if isinstance(cause, sqlite3.IntegrityError):
            code = getattr(cause, "sqlite_errorcode", None)
            if code in (sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY, sqlite3.SQLITE_CONSTRAINT_UNIQUE):
                return True
            # Enrolled SQLite catalogs check PK/code collisions before UNIQUE.
            # Unrelated triggers (e.g. reassignment or generation) must propagate.
            if code == sqlite3.SQLITE_CONSTRAINT_TRIGGER and str(cause) in {
                "identity replacement prohibited",
                "metric import conflicts with an existing record",
            }:
                return True
        args = getattr(cause, "args", ())
        if type(cause).__name__ == "IntegrityError" and args and args[0] == 1062:
            return True  # PyMySQL ER_DUP_ENTRY
    return False


def is_serialization_failure(error: Exception) -> bool:
    """An explicit serialization abort, not a timeout or an unknown commit result."""
    return any(_sqlstate(cause) == "40001" for cause in _causes(error))


def is_deadlock(error: Exception) -> bool:
    """Only an explicit deadlock abort, never a generic lock wait or timeout."""
    for cause in _causes(error):
        if _sqlstate(cause) == "40P01":
            return True
        # The MySQL driver is optional. Match its specific diagnostic without
        # importing it for deployments which use another provider.
        if (type(cause).__module__ == "pymysql.err" and type(cause).__name__ == "OperationalError"
                and cause.args and cause.args[0] == 1213):
            return True
    return False


class KeyWriteConflict(Exception):
    def __init__(self, recheck):
        super().__init__("Conflicting business write")
        self.recheck = recheck


@contextmanager
def key_write(recheck=None):
    """Scope to business DML. Audit, commit and read failures must propagate."""
    try:
        yield
    except Exception as error:
        if is_deadlock(error):
            # The surviving transaction may still be running. A deadlock
            # alone is no evidence that the requested code is taken.
            raise KeyWriteConflict(None) from error
        if not is_unique_violation(error):
            raise
        raise KeyWriteConflict(recheck) from error
