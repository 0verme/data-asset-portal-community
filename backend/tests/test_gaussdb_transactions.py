import importlib.util
import sys
import types
import unittest
from contextlib import ExitStack
from unittest.mock import MagicMock, call, patch

from sqlalchemy import literal_column, select, text

from backend.app.db import core
from backend.app.db.facade import (
    _connect_gaussdb,
    _prepare_execute_args,
    active_transaction_connection,
    database_transaction,
    execute_statements,
)
from backend.app.db.tables import mapping_table
from backend.app.db.write_target import WriteTargetError


_HAS_JAYDEBEAPI = importlib.util.find_spec("jaydebeapi") is not None


def _jaydebeapi_connect_patch(conn):
    """Patch jaydebeapi.connect even when optional JDBC deps are absent.

    These tests are pure mock tests; the optional GaussDB/JDBC dependencies
    (requirements-gaussdb.txt) must not be required to run the Community unit
    suite. When jaydebeapi is missing we inject a fake module into sys.modules
    so the guarded import inside backend.app.db.gaussdb_adapter succeeds.
    """
    stack = ExitStack()
    if not _HAS_JAYDEBEAPI:
        fake = types.ModuleType("jaydebeapi")
        fake.connect = MagicMock(return_value=conn)
        stack.enter_context(patch.dict(sys.modules, {"jaydebeapi": fake}))
    stack.enter_context(
        patch("backend.app.db.gaussdb_adapter.jaydebeapi.connect", return_value=conn)
    )
    return stack


GAUSS_PROFILE = {"type": "gaussdb", "schema": "dap"}

GAUSS_CONFIG = {
    "driver": "com.huawei.gauss200.jdbc.Driver",
    "jdbc_url": "jdbc:gaussdb://db.example.test:25308/asset_portal",
    "user": "test-user",
    "password": "test-password",
    "jar_path": "gaussdb200.jar",
}


class GaussDbConnectionTests(unittest.TestCase):
    def test_connect_disables_and_verifies_jdbc_autocommit(self):
        conn = MagicMock()
        conn.jconn.getAutoCommit.return_value = False

        with _jaydebeapi_connect_patch(conn):
            result = _connect_gaussdb(GAUSS_CONFIG)

        self.assertIs(result, conn)
        conn.jconn.setAutoCommit.assert_called_once_with(False)
        conn.jconn.getAutoCommit.assert_called_once_with()
        conn.close.assert_not_called()

    def test_timestamp_read_preserves_fraction_and_does_not_modify_other_connections(self):
        other = {93: object(), 4: object()}
        conn = MagicMock()
        conn._converters = other
        conn.jconn.getAutoCommit.return_value = False
        with _jaydebeapi_connect_patch(conn):
            connection = _connect_gaussdb(GAUSS_CONFIG)

        self.assertIsNot(connection._converters, other)
        self.assertIs(connection._converters[4], other[4])
        self.assertIsNot(connection._converters[93], other[93])
        result = MagicMock()
        for fraction, expected in [
            ("000001", ".000001"), ("016483", ".016483"), ("01", ".010000"),
            ("123456789", ".123456"), ("0", ""),
        ]:
            result.getTimestamp.return_value = "2026-05-07 03:04:05." + fraction
            self.assertEqual(connection._converters[93](result, 2), "2026-05-07 03:04:05" + expected)
            result.getTimestamp.assert_called_with(2)
        result.getTimestamp.return_value = None
        self.assertIsNone(connection._converters[93](result, 2))

    def test_connect_applies_server_statement_timeout_and_closes_setup_statement(self):
        conn = MagicMock()
        conn.jconn.getAutoCommit.return_value = False
        config = {**GAUSS_CONFIG, "statement_timeout_ms": 4321}

        with _jaydebeapi_connect_patch(conn):
            result = _connect_gaussdb(config)

        self.assertIs(result, conn)
        statement = conn.jconn.createStatement.return_value
        statement.execute.assert_called_once_with("SET statement_timeout = 4321")
        statement.close.assert_called_once_with()
        conn.close.assert_not_called()

    def test_connect_closes_connection_when_statement_timeout_setup_fails(self):
        conn = MagicMock()
        conn.jconn.getAutoCommit.return_value = False
        conn.jconn.createStatement.return_value.execute.side_effect = RuntimeError("timeout setup failed")
        config = {**GAUSS_CONFIG, "statement_timeout_ms": 4321}

        with _jaydebeapi_connect_patch(conn):
            with self.assertRaisesRegex(RuntimeError, "timeout setup failed"):
                _connect_gaussdb(config)

        conn.jconn.createStatement.return_value.close.assert_called_once_with()
        conn.close.assert_called_once_with()

    def test_connect_closes_connection_when_autocommit_cannot_be_disabled(self):
        conn = MagicMock()
        conn.jconn.setAutoCommit.side_effect = RuntimeError("unsupported")

        with _jaydebeapi_connect_patch(conn):
            with self.assertRaisesRegex(RuntimeError, "unsupported"):
                _connect_gaussdb(GAUSS_CONFIG)

        conn.close.assert_called_once_with()

    def test_connect_closes_connection_when_autocommit_remains_enabled(self):
        conn = MagicMock()
        conn.jconn.getAutoCommit.return_value = True

        with _jaydebeapi_connect_patch(conn):
            with self.assertRaisesRegex(RuntimeError, "remained in auto-commit mode"):
                _connect_gaussdb(GAUSS_CONFIG)

        conn.jconn.setAutoCommit.assert_called_once_with(False)
        conn.close.assert_called_once_with()


class StreamingReadTests(unittest.TestCase):
    def test_rejects_invalid_batches_and_non_read_statements_before_connecting(self):
        modifying = mapping_table.delete().returning(mapping_table.c.table_pk).cte()
        with patch.object(core, "get_db_profile") as profile:
            for query in (
                text("SELECT 1"), mapping_table.delete(), select(1).add_cte(modifying),
                select(text("1")), select(literal_column("1")), select(mapping_table).with_for_update(),
            ):
                with self.subTest(query=type(query).__name__), self.assertRaises((TypeError, WriteTargetError)):
                    list(core.iter_row_batches_core("primary", query, 1))
            for size in (0, -1, True, 1.5):
                with self.subTest(size=size), self.assertRaises(ValueError):
                    list(core.iter_row_batches_core("primary", select(1), size))
            profile.assert_not_called()

    def test_jdbc_fetch_hint_precedes_execution_and_owned_resources_close_on_error(self):
        conn = MagicMock()
        prepared = MagicMock()
        cur = MagicMock()
        cur.fetchmany.side_effect = [[(42,), (43,)], RuntimeError("driver failure")]

        class DriverCursor:
            description = [("table_pk",)]
            fetchmany = cur.fetchmany
            close = cur.close

            def __init__(self, connection, converters):
                cur.open(connection, converters)

            def execute(self, sql, params):
                cur.query(sql)
                self._set_stmt_parms(prepared, params)
                prepared.execute()

            def _set_stmt_parms(self, stmt, params):
                stmt.bind(params)

        with _jaydebeapi_connect_patch(conn), patch(
            "backend.app.db.gaussdb_adapter.jaydebeapi.Cursor", DriverCursor, create=True
        ), patch.object(core, "get_db_profile", return_value=GAUSS_PROFILE), patch.object(
            core, "get_engine", return_value=None
        ), patch.object(core, "connect_with_profile", return_value=conn):
            pk = mapping_table.c.table_pk
            it = core.iter_row_batches_core("primary", select(pk).where(pk.in_([42, 43, 44])), 2)
            self.assertEqual([{"table_pk": 42}, {"table_pk": 43}], next(it))
            cur.open.assert_called_once_with(conn, conn._converters)
            sql = cur.query.call_args.args[0]
            self.assertIn("dap.p_field_mapping_table", sql)
            self.assertEqual(3, sql.count("?"))
            self.assertEqual(
                [call.setFetchSize(2), call.bind((42, 43, 44)), call.execute()],
                prepared.method_calls,
            )
            conn.close.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, "driver failure"):
                next(it)
            self.assertEqual([call(2), call(2)], cur.fetchmany.call_args_list)
            cur.close.assert_called_once()
            conn.close.assert_called_once()


class DatabaseTransactionTests(unittest.TestCase):
    def test_success_commits_once_after_all_shared_statements(self):
        conn = MagicMock()
        conn.jconn.getAutoCommit.return_value = False
        conn.exec_driver_sql = None

        conn.cursor.return_value.fetchone.return_value = ("dap",)
        with (
            patch("backend.app.db.facade.connect_with_profile", return_value=conn),
            patch("backend.app.db.facade.get_db_profile", return_value=GAUSS_PROFILE),
        ):
            with database_transaction():
                execute_statements("primary", ["UPDATE first", "UPDATE second"])
                conn.commit.assert_not_called()

        conn.commit.assert_called_once_with()
        conn.rollback.assert_not_called()
        conn.close.assert_called_once_with()

    def test_failure_rolls_back_once(self):
        conn = MagicMock()
        conn.jconn.getAutoCommit.return_value = False

        with patch("backend.app.db.facade.connect_with_profile", return_value=conn):
            with self.assertRaisesRegex(ValueError, "business failure"):
                with database_transaction():
                    active_transaction_connection("primary")
                    raise ValueError("business failure")

        conn.commit.assert_not_called()
        conn.rollback.assert_called_once_with()
        conn.close.assert_called_once_with()

    def test_rollback_failure_does_not_replace_business_exception(self):
        conn = MagicMock()
        conn.jconn.getAutoCommit.return_value = False
        conn.rollback.side_effect = RuntimeError("rollback failure")

        with patch("backend.app.db.facade.connect_with_profile", return_value=conn):
            with self.assertLogs("backend.app.db.facade", level="ERROR"):
                with self.assertRaisesRegex(ValueError, "business failure"):
                    with database_transaction():
                        active_transaction_connection("primary")
                        raise ValueError("business failure")

    def test_execute_statements_keeps_question_placeholders_for_gaussdb(self):
        """GaussDB/JDBC path keeps ? placeholders (same as former non-postgres engines)."""
        conn = MagicMock()
        cursor = conn.cursor.return_value
        conn.jconn.getAutoCommit.return_value = False
        conn.exec_driver_sql = None
        cursor.fetchone.return_value = ("dap",)

        with (
            patch("backend.app.db.facade.connect_with_profile", return_value=conn),
            patch(
                "backend.app.db.facade.get_db_profile",
                return_value=GAUSS_PROFILE,
            ),
        ):
            execute_statements(
                "primary",
                [
                    "UPDATE legacy",
                    ("UPDATE parameterized SET value = ? WHERE id = ?", ["值", 7]),
                    "   ",
                ],
            )

        self.assertEqual(
            [
                unittest.mock.call("UPDATE legacy"),
                unittest.mock.call(
                    "UPDATE parameterized SET value = ? WHERE id = ?",
                    ("值", 7),
                ),
            ],
            [
                call
                for call in cursor.execute.call_args_list
                if call.args[0] != "SELECT current_schema()"
            ],
        )
        conn.commit.assert_called_once_with()
        conn.rollback.assert_not_called()

    def test_execute_statements_rolls_back_parameterized_batch_failure(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value
        conn.jconn.getAutoCommit.return_value = False
        conn.exec_driver_sql = None
        cursor.fetchone.return_value = ("dap",)
        cursor.execute.side_effect = [
            None,
            None,
            RuntimeError("write failed"),
        ]

        with (
            patch("backend.app.db.facade.connect_with_profile", return_value=conn),
            patch(
                "backend.app.db.facade.get_db_profile",
                return_value=GAUSS_PROFILE,
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "write failed"):
                execute_statements(
                    "primary",
                    [
                        ("UPDATE first SET value = ?", [1]),
                        ("UPDATE second SET value = ?", [2]),
                    ],
                )

        conn.commit.assert_not_called()
        conn.rollback.assert_called_once_with()

    def test_postgres_placeholder_conversion_keeps_bound_values_separate(self):
        with patch(
            "backend.app.db.facade.get_db_profile",
            return_value={"type": "postgres", "schema": "dap"},
        ):
            sql, params = _prepare_execute_args(
                "primary",
                "UPDATE sample SET name = ? WHERE id = ?",
                params=["O'Reilly", 3],
            )

        self.assertEqual("UPDATE sample SET name = %s WHERE id = %s", sql)
        self.assertEqual(("O'Reilly", 3), params)

    def test_unsupported_profile_type_fails_fast(self):
        from backend.app.db.facade import get_db_profile

        with patch(
            "backend.app.db.facade.load_db_profiles",
            return_value={"bad": {"type": "oracle", "database": "x.db"}},
        ), patch(
            "backend.app.db.facade.get_db_profile_overrides",
            return_value={},
        ):
            with self.assertRaisesRegex(ValueError, "Supported types"):
                get_db_profile("bad")

    def test_execute_statements_rejects_ambiguous_statement_shapes(self):
        conn = MagicMock()
        conn.jconn.getAutoCommit.return_value = False

        with patch("backend.app.db.facade.connect_with_profile", return_value=conn):
            with self.assertRaisesRegex(TypeError, "statement must be SQL text"):
                execute_statements("primary", [("UPDATE sample", [], "extra")])

        conn.cursor.assert_not_called()
        conn.rollback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
