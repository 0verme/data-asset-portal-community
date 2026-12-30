"""Conflicts are local to a failed business DML operation, after the transaction exits."""

import sqlite3
import unittest
from contextlib import contextmanager
from unittest.mock import Mock

from sqlalchemy.exc import IntegrityError, OperationalError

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

    def test_deadlock_aborts_are_concurrent_writes_not_duplicate_keys(self):
        mysql = type("OperationalError", (Exception,), {"__module__": "pymysql.err"})
        pg = Exception()
        pg.sqlstate = "40P01"
        check = Mock()
        for cause in (pg, mysql(1213, "abort"), _SQLException("HY000", _SQLException("40P01"))):
            error = OperationalError("business write", {}, cause)
            self.assertFalse(is_unique_violation(error))
            with self.assertRaises(ConcurrentWriteError), resolve_write_conflicts(), key_write(check):
                raise error
            with self.assertRaises(OperationalError), resolve_write_conflicts():
                raise error
        check.assert_not_called()
        for cause in (mysql(1205, "wait"), Exception(1213), sqlite3.OperationalError(1213), RuntimeError("40P01")):
            with self.assertRaises(type(cause)), resolve_write_conflicts(), key_write():
                raise cause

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

    def test_sqlite_enrolled_metric_conflict_is_distinct_from_identity_failures(self):
        from backend.tests.test_open_metric import INSERT, enroll, fixture, writer
        from pathlib import Path
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "main.db"
            fixture(path)
            enroll(path, root, "fixture")
            with writer(path) as db:
                db.execute(INSERT, (1, "FIRST"))
                for args in ((1, "OTHER"), (2, "FIRST")):
                    with self.assertRaises(sqlite3.IntegrityError) as collision:
                        db.execute(INSERT, args)
                    self.assertTrue(is_unique_violation(collision.exception))
                with self.assertRaises(sqlite3.IntegrityError) as invalid:
                    db.execute(INSERT, (0, "INVALID"))
                self.assertFalse(is_unique_violation(invalid.exception))
                with self.assertRaises(sqlite3.IntegrityError) as reassigned:
                    db.execute("UPDATE dwp.p_indicator_item SET indicator_pk=3")
                self.assertFalse(is_unique_violation(reassigned.exception))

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
