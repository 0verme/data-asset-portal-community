import os
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from werkzeug.security import check_password_hash

from backend.app.db import facade
from backend.scripts import reset_all_user_passwords as script
from backend.scripts.reset_all_user_passwords import (
    preview_password_reset,
    reset_all_user_passwords,
    resolve_profile,
)
from backend.tests import test_self_service_password as fixtures
from backend.tests.db_test_support import TEST_CONFIG_ENV, TEST_PROFILE_ENV, skip_without_postgres_integration


class ResetAllUserPasswordsScriptUnitTests(unittest.TestCase):
    def setUp(self):
        self._tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tempdir.cleanup)
        self.config_path = Path(self._tempdir.name) / "database.yaml"
        self.config_path.write_text(
            "\n".join(
                [
                    "profiles:",
                    "  auth_test:",
                    "    type: postgres",
                    "    host: 127.0.0.1",
                    "    port: 5432",
                    "    database: asset_portal_test",
                    "    user: test",
                    "    password: test",
                    "  other_profile:",
                    "    type: postgres",
                    "    host: 127.0.0.1",
                    "    port: 5432",
                    "    database: other_test",
                    "    user: test",
                    "    password: test",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        self._original_env = {
            key: os.getenv(key)
            for key in ("ASSET_DB_CONFIG_PATH", "ASSET_AUTH_DB_PROFILE", "ASSET_DB_PROFILE")
        }
        self.addCleanup(self._restore_env)
        os.environ["ASSET_DB_CONFIG_PATH"] = str(self.config_path)
        os.environ["ASSET_DB_PROFILE"] = "auth_test"
        os.environ["ASSET_AUTH_DB_PROFILE"] = "other_profile"

    def _restore_env(self):
        for key, value in self._original_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_resolve_profile_uses_asset_db_profile_and_ignores_deprecated_auth_profile(self):
        self.assertEqual(resolve_profile(), "auth_test")

    def test_preview_does_not_mutate_and_uses_auth_profile(self):
        with patch(
            "backend.scripts.reset_all_user_passwords.fetch_all",
            return_value=(["id", "username"], [(1, "admin"), (2, "user")]),
        ) as fetch, patch(
            "backend.scripts.reset_all_user_passwords.execute_many"
        ) as execute_many:
            users = preview_password_reset("auth_test")
        self.assertEqual(users, [(1, "admin"), (2, "user")])
        fetch.assert_called_once()
        execute_many.assert_not_called()

    def test_reset_updates_users_via_execute_many_inside_transaction(self):
        with patch(
            "backend.scripts.reset_all_user_passwords.fetch_all",
            return_value=(["id", "username"], [(1, "admin"), (2, "u2")]),
        ), patch(
            "backend.scripts.reset_all_user_passwords.execute_many"
        ) as execute_many, patch.object(script, "new_session_version", side_effect=[7, 8, 9, 10]), patch(
            "backend.scripts.reset_all_user_passwords.database_transaction"
        ) as tx, patch(
            "backend.scripts.reset_all_user_passwords.build_password_hash",
            side_effect=lambda value: f"hashed:{value}",
        ):
            tx.return_value.__enter__.return_value = None
            tx.return_value.__exit__.return_value = None
            updated = reset_all_user_passwords("auth_test")
        self.assertEqual(updated, 2)
        execute_many.assert_called_once()
        rows = execute_many.call_args.args[2]
        self.assertEqual(rows, [("hashed:admin", 7, 8, 7, 1), ("hashed:u2", 9, 10, 9, 2)])


class ResetAllUserPasswordsSQLiteTests(unittest.TestCase):
    def setUp(self):
        self.portal = fixtures.SelfServicePasswordTests()
        self.addCleanup(self.portal.doCleanups)
        self.portal.setUp()

    def test_reset_revokes_all_sessions_even_on_version_collision(self):
        portal = self.portal
        portal.db.execute("UPDATE dwp.p_admin_user SET session_version=7 WHERE id=1")
        portal.db.commit()
        cookies = {user: portal.login(user) for user in ("bob", "alice")}
        self.assertEqual([(1, "bob"), (2, "alice")], preview_password_reset("auth_test"))
        for cookie in cookies.values():
            self.assertEqual(200, portal.replay(cookie).status_code)

        with patch.object(script, "new_session_version", side_effect=[7, 8, 9, 10]):
            self.assertEqual(2, reset_all_user_passwords("auth_test"))
        for user, cookie in cookies.items():
            self.assertEqual(401, portal.replay(cookie).status_code)
            portal.login(user, password=user)

    def test_failed_reset_rolls_back_hash_and_session_for_earlier_accounts(self):
        portal = self.portal
        cookie = portal.login("bob")
        portal.db.execute("""
            CREATE TRIGGER dwp.reject_reset BEFORE UPDATE OF password_hash ON p_admin_user
            WHEN OLD.id = 2 BEGIN SELECT RAISE(ABORT, 'rejected reset'); END
        """)
        portal.db.commit()
        with self.assertLogs(facade.LOGGER, "ERROR"), self.assertRaisesRegex(sqlite3.IntegrityError, "rejected reset"):
            reset_all_user_passwords("auth_test")
        self.assertEqual(200, portal.replay(cookie).status_code)
        portal.login("bob")


@skip_without_postgres_integration()
class ResetAllUserPasswordsPostgresIntegrationTests(unittest.TestCase):
    def test_end_to_end_reset_requires_isolated_postgres(self):
        profile = os.environ[TEST_PROFILE_ENV]
        table = f"__app__.reset_test_{uuid.uuid4().hex}"
        self.enterContext(patch.dict(os.environ, {
            "ASSET_DB_CONFIG_PATH": os.environ[TEST_CONFIG_ENV],
        }, clear=True))
        self.assertEqual("postgres", facade.get_db_profile(profile)["type"])
        self.addCleanup(facade.clear_engine_cache)
        facade.execute_sql(profile, f"""
            CREATE TABLE {table} (
                id BIGINT PRIMARY KEY, username VARCHAR(128), password_hash TEXT,
                session_version INTEGER NOT NULL DEFAULT 0, updated_at TIMESTAMP
            )
        """)
        self.addCleanup(facade.execute_sql, profile, f"DROP TABLE {table}")
        facade.execute_sql(profile, f"INSERT INTO {table} (id, username) VALUES (1, 'reset_test')")
        with patch.object(script, "TABLE_ADMIN_USER", table):
            self.assertEqual(1, reset_all_user_passwords(profile))
        _, rows = facade.fetch_all(profile, f"SELECT password_hash, session_version FROM {table}")
        self.assertTrue(check_password_hash(rows[0][0], "reset_test"))
        self.assertGreater(rows[0][1], 0)


if __name__ == "__main__":
    unittest.main()
