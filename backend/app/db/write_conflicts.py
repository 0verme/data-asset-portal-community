"""Identify unique violations without treating unrelated integrity errors as conflicts."""

import sqlite3


def is_unique_violation(error: Exception) -> bool:
    """Follow CoreAccess, SQLAlchemy and JDBC wrappers, never arbitrary error text."""
    pending = [error]
    seen = set()
    while pending:
        cause = pending.pop()
        if cause is None or id(cause) in seen:
            continue
        seen.add(id(cause))
        if getattr(cause, "sqlstate", None) == "23505" or getattr(cause, "pgcode", None) == "23505":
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
        pending.extend((getattr(cause, "__cause__", None), getattr(cause, "orig", None)))
        # JayDeBeApi may keep the underlying SQLException in DatabaseError.args.
        if args and callable(getattr(args[0], "getSQLState", None)):
            pending.append(args[0])
        state = getattr(cause, "getSQLState", None)
        if callable(state):
            if str(state()) == "23505":
                return True
            next_error = getattr(cause, "getNextException", None)
            if callable(next_error):
                pending.append(next_error())
    return False
