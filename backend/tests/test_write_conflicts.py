"""Conflicts are local to a failed business DML operation, after the transaction exits."""

import sqlite3
import unittest
from contextlib import contextmanager
from unittest.mock import Mock

from sqlalchemy.exc import IntegrityError

from backend.app.db.write_conflicts import is_unique_violation
from backend.app.services.write_conflicts import ConcurrentWriteError, key_write, resolve_write_conflicts


class _SQLException(Exception):
    def __init__(self, state, nested=None):
        self.state = state
        self.nested = nested

    def getSQLState(self):
        return self.state

    def getNextException(self):
        return self.nested


class WriteConflictTests(unittest.TestCase):
    def test_driver_specific_unique_diagnostics_survive_wrapping(self):
        postgres = Exception()
        postgres.sqlstate = "23505"
        mysql = type("IntegrityError", (Exception,), {})
        for cause in (postgres, mysql(1062, "synthetic"), Exception(_SQLException("23000", _SQLException("23505")))):
            error = RuntimeError()
            error.__cause__ = IntegrityError("write", {}, cause)
            self.assertTrue(is_unique_violation(error))
        cycle = _SQLException("23503")
        cycle.nested = cycle
        for error in (
            cycle, Exception(_SQLException("40001")), mysql(1452, "foreign key"), mysql(1048, "not null"),
            RuntimeError("SQLSTATE 23505"), sqlite3.OperationalError("database is locked"),
            sqlite3.IntegrityError("UNIQUE constraint failed"), Exception(1062),
        ):
            self.assertFalse(is_unique_violation(error))
            with self.assertRaises(type(error)) as raised, resolve_write_conflicts(), key_write():
                raise error
            self.assertIs(error, raised.exception)

    def test_sqlite_extended_codes_ignore_unrelated_constraints_and_triggers(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE)")
        db.execute("INSERT INTO sample VALUES (1, 'first')")
        db.execute("CREATE TRIGGER only_sample BEFORE INSERT ON sample WHEN NEW.id = 4 "
                   "BEGIN SELECT RAISE(ABORT, 'UNIQUE constraint failed'); END")
        for args, unique in (((1, "second"), True), ((2, "first"), True), ((3, None), False), ((4, "test"), False)):
            with self.assertRaises(sqlite3.IntegrityError) as raised:
                db.execute("INSERT INTO sample VALUES (?, ?)", args)
            self.assertEqual(unique, is_unique_violation(raised.exception))

    def test_recheck_runs_outside_failed_transaction_and_never_on_audit_or_commit(self):
        events = []

        @contextmanager
        def transaction():
            try:
                yield
            finally:
                events.append("exit")

        with self.assertRaises(ConcurrentWriteError) as raised, resolve_write_conflicts(), transaction():
            with key_write(lambda: events.append("recheck")):
                raise _SQLException("23505")
        self.assertEqual(["exit", "recheck"], events)
        self.assertEqual(409, raised.exception.status_code)
        callback = Mock()
        with self.assertRaises(_SQLException), resolve_write_conflicts():
            with key_write(callback):
                pass
            raise _SQLException("23505")
        callback.assert_not_called()
