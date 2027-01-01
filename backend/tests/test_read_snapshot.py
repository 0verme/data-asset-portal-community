"""One repeatable read per catalog response, including nested relation lookups."""

import datetime
import unittest
from unittest.mock import MagicMock, patch

from sqlalchemy import DateTime, create_engine, event, literal, select

from backend.app.db import core, facade
from backend.app.db.base import (
    CrossProfileTransactionError,
    DatabaseConnectionError,
    DatabaseTransactionError,
)


class ReadSnapshotTests(unittest.TestCase):
    def test_lazy_scope_reuses_the_owner_and_typed_sqlite_result(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        statements = []
        event.listen(engine, "before_cursor_execute", lambda _c, _cur, sql, *_: statements.append(sql))
        config = {"type": "sqlite", "schema": "main"}
        with (
            patch.object(facade, "get_engine", return_value=engine),
            patch.object(facade, "get_db_profile", return_value=config),
            patch.object(core, "get_engine", return_value=engine),
            patch.object(core, "get_db_profile", return_value=config),
        ):
            with facade.database_read_snapshot():
                self.assertFalse(statements)
                first = facade.active_transaction_connection("sample")
                self.assertTrue(first.in_transaction)
                with facade.database_read_snapshot():
                    stamp = datetime.datetime(2026, 5, 7, 0, 0, 1, 123)
                    self.assertEqual(
                        core.fetch_all_core("sample", select(literal(stamp, DateTime).label("stamp"))),
                        (["stamp"], [(stamp,)]),
                    )
                self.assertIs(first, facade.active_transaction_connection("sample"))
                with self.assertRaises(CrossProfileTransactionError):
                    facade.active_transaction_connection("changed")
                with self.assertRaises(DatabaseTransactionError):
                    facade.active_transaction_connection("sample", config={**config, "schema": "other"})
            self.assertIsNone(facade.active_transaction_connection("sample"))
            self.assertEqual(statements.count("BEGIN"), 1)
            with engine.connect() as check:
                self.assertFalse(check.connection.in_transaction)

    def test_sqlite_provider_with_a_distinct_registered_name_keeps_the_same_snapshot(self):
        from backend.app.db import registry
        from backend.app.db.providers import SQLiteProvider

        config = {"type": "customsqlite", "database": ":memory:"}
        with (
            patch.dict(registry._PROVIDERS),
            patch.object(facade, "_ENGINE_CACHE", {}),
            patch.object(core, "get_db_profile", return_value=config),
            patch.object(facade, "get_db_profile", return_value=config),
        ):
            registry.register_provider(SQLiteProvider(name=config["type"], aliases=("customlite",)))
            for name in ("customsqlite", "customlite"):
                with self.subTest(name=name):
                    config["type"] = name
                    engine = facade.get_engine("custom")
                    try:
                        with facade.database_read_snapshot():
                            rows = core.fetch_all_core("custom", select(literal(1).label("n")))
                            self.assertEqual((["n"], [(1,)]), rows)
                            self.assertTrue(facade.active_transaction_connection("custom").in_transaction)
                        with engine.connect() as check:
                            self.assertFalse(check.connection.in_transaction)
                    finally:
                        engine.dispose()

    def test_repeatable_writer_sets_isolation_once_and_reuses_the_owner(self):
        for provider in ("sqlite", "postgres", "mysql", "gaussdb"):
            with self.subTest(provider=provider):
                conn = MagicMock()
                conn.jconn.getAutoCommit.return_value = False
                config = {"type": provider}
                with (
                    patch.object(facade, "connect_with_profile", return_value=conn),
                    facade.database_transaction(repeatable_read=True) as owner,
                ):
                    self.assertIsNone(owner.connection)
                    self.assertIs(conn, facade.active_transaction_connection("sample", config=config))
                    with facade.database_transaction(existing=owner):
                        self.assertIs(conn, facade.active_transaction_connection("sample", config=config))
                    conn.commit.assert_not_called()
                expected = (
                    "BEGIN IMMEDIATE" if provider == "sqlite"
                    else "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"
                )
                conn.cursor.return_value.execute.assert_called_once_with(expected)
                conn.cursor.return_value.close.assert_called_once_with()
                conn.commit.assert_called_once_with()
                conn.close.assert_called_once_with()

    def test_repeatable_writer_rejects_an_existing_weaker_scope_and_rolls_back_on_failure(self):
        with facade.database_transaction() as owner:
            with self.assertRaises(DatabaseTransactionError):
                with facade.database_transaction(existing=owner, repeatable_read=True):
                    self.fail("Cannot upgrade isolation after the owner has started")

        conn = MagicMock()
        conn.jconn.getAutoCommit.return_value = False
        conn.cursor.return_value.execute.side_effect = RuntimeError("isolation unavailable")
        with patch.object(facade, "connect_with_profile", return_value=conn):
            with self.assertRaisesRegex(RuntimeError, "isolation unavailable"):
                with facade.database_transaction(repeatable_read=True):
                    facade.active_transaction_connection("sample", config={"type": "postgres"})
        conn.cursor.return_value.close.assert_called_once_with()
        conn.rollback.assert_called_once_with()
        conn.commit.assert_not_called()
        conn.close.assert_called_once_with()

    def test_read_after_write_does_not_change_or_end_the_outer_transaction(self):
        conn = MagicMock()
        conn.jconn.getAutoCommit.return_value = False
        with patch.object(facade, "connect_with_profile", return_value=conn):
            with facade.database_transaction():
                with facade.database_read_snapshot():
                    self.assertIs(facade.active_transaction_connection("sample"), conn)
                conn.cursor.assert_not_called()
                conn.rollback.assert_not_called()
                conn.commit.assert_not_called()
                conn.close.assert_not_called()
        conn.commit.assert_called_once_with()
        conn.close.assert_called_once_with()

    def test_failure_during_setup_discards_the_connection_and_redacts_secrets(self):
        failed, ready = MagicMock(), MagicMock()
        failed.exec_driver_sql.side_effect = RuntimeError("unavailable secret-from-config")
        config = {"type": "mysql", "password": "secret-from-config"}
        engine = MagicMock()
        engine.connect.side_effect = [failed, ready]
        with patch.object(facade, "get_engine", return_value=engine), facade.database_read_snapshot():
            with self.assertRaises(DatabaseConnectionError) as caught:
                facade.active_transaction_connection("sample", config=config)
            self.assertNotIn(config["password"], str(caught.exception))
            failed.close.assert_called_once_with()
            self.assertIs(facade.active_transaction_connection("sample", config=config), ready.connection)
        ready.exec_driver_sql.assert_called_once_with(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
        )
        ready.close.assert_called_once_with()
        ready.commit.assert_not_called()

    def test_cleanup_failures_never_replace_the_original_error_or_expose_credentials(self):
        secret = "synthetic-password"
        config = {"type": "gaussdb", "password": secret}
        conn = MagicMock()
        conn.rollback.side_effect = RuntimeError(secret)
        conn.close.side_effect = RuntimeError(secret)
        with (
            patch.object(facade, "get_engine", return_value=None),
            patch.object(facade, "connect_with_profile", return_value=conn),
            self.assertLogs(facade.LOGGER, "ERROR") as messages,
        ):
            conn.cursor.return_value.execute.side_effect = RuntimeError(secret)
            with self.assertRaises(DatabaseConnectionError) as setup, facade.database_read_snapshot():
                facade.active_transaction_connection("jdbc", config=config)
            self.assertNotIn(secret, str(setup.exception))
            conn.cursor.return_value.execute.side_effect = None
            with self.assertRaisesRegex(ValueError, "business failure"), facade.database_read_snapshot():
                facade.active_transaction_connection("jdbc", config=config)
                raise ValueError("business failure")
            self.assertEqual(2, conn.close.call_count)
        self.assertNotIn(secret, str(messages.output))

    def test_cleanup_failure_discards_the_engine_connection(self):
        engine = MagicMock()
        connection = engine.connect.return_value
        connection.close.side_effect = RuntimeError("synthetic-password")
        with (
            patch.object(facade, "get_engine", return_value=engine),
            self.assertLogs(facade.LOGGER, "ERROR") as messages,
            facade.database_read_snapshot(),
        ):
            facade.active_transaction_connection("sample", config={"type": "postgres"})
        connection.invalidate.assert_called_once_with()
        self.assertNotIn("synthetic-password", str(messages.output))

    def test_jdbc_rolls_back_and_closes_even_when_the_consumer_fails(self):
        conn = MagicMock()
        with (
            patch.object(facade, "get_engine", return_value=None),
            patch.object(facade, "connect_with_profile", return_value=conn),
            self.assertRaisesRegex(ValueError, "failed to decode"),
            facade.database_read_snapshot(),
        ):
            facade.active_transaction_connection("jdbc", config={"type": "dws"})
            raise ValueError("failed to decode")
        conn.cursor.return_value.execute.assert_called_once_with(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
        )
        conn.cursor.return_value.close.assert_called_once_with()
        conn.commit.assert_not_called()
        conn.rollback.assert_called_once_with()
        conn.close.assert_called_once_with()
