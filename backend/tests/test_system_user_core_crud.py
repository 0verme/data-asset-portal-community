from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from sqlalchemy.dialects import mysql, postgresql, sqlite

from backend.app.services.system_management_service import SystemManagementService


class SystemUserCoreCrudTests(unittest.TestCase):
    def setUp(self):
        self.service = SystemManagementService()
        self.row = {
            "id": 7,
            "username": "admin",
            "display_name": "Administrator",
            "status": "ACTIVE",
            "role": "admin",
            "last_login_at": None,
            "created_at": "2026-08-20 00:00:00",
        }
        self.payload = {
            "username": "admin",
            "displayName": "Administrator",
            "status": "enabled",
            "role": "admin",
        }

    def _assert_portable(self, statement):
        for dialect in (sqlite.dialect(), postgresql.dialect(), mysql.dialect()):
            with self.subTest(dialect=dialect.name):
                compiled = statement.compile(dialect=dialect)
                self.assertIn("p_admin_user", str(compiled))
                self.assertIn("__app__", str(compiled))
                self.assertNotIn("dwp.", str(compiled))

    def test_jdbc_role_page_and_user_lookup_bind_search_and_identity(self):
        from backend.app.db.core import _compile_for_jdbc

        self.service._core.fetch_rows = MagicMock(side_effect=[[], [self.row]])
        self.service.get_role_options(keyword="Équipe_~%", role_code="audit-role", page=3, page_size=12)
        self.service._user_row("admin", expected_id=7)
        for call in self.service._core.fetch_rows.call_args_list:
            sql, params, _ = _compile_for_jdbc("offline", call.args[0], config={"type": "gaussdb", "schema": "dap"})
            self.assertEqual(sql.count("?"), len(params))
            self.assertNotIn("POSTCOMPILE", sql)
            self.assertNotIn("__app__", sql)
            self.assertNotIn("équipe", sql.lower())
            self.assertNotIn("audit-role", sql)
            self.assertNotIn("password_hash", sql)

    @patch("backend.app.services.system_management_service.operation_log_service.audit")
    def test_password_reset_rejects_a_similar_spelling_and_a_disappearing_target(self, audit):
        from backend.app.services.system_management_service import SystemUserNotFoundError

        handle = audit.return_value.__enter__.return_value
        handle.after = None
        self.service._core.fetch_rows = MagicMock(return_value=[self.row])
        self.service._core.execute_statements = MagicMock(return_value=0)
        with self.assertRaises(SystemUserNotFoundError):
            self.service.reset_user_password("Admin")
        self.service._core.execute_statements.assert_not_called()
        with self.assertRaises(SystemUserNotFoundError):
            self.service.reset_user_password("admin")
        self.service._core.execute_statements.assert_called_once()
        self.assertIsNone(handle.after)

    def test_user_list_uses_core_expression_and_bound_filters(self):
        self.service._core.fetch_rows = MagicMock(return_value=[self.row])

        users = self.service.get_users()

        statement = self.service._core.fetch_rows.call_args.args[0]
        self._assert_portable(statement)
        self.assertEqual("admin", users[0]["username"])

    @patch("backend.app.services.system_management_service.operation_log_service.audit")
    def test_create_and_status_update_use_core_mutations(self, audit):
        audit.return_value.__enter__.return_value = MagicMock()
        self.service._core.fetch_rows = MagicMock(side_effect=[[], [self.row]])
        self.service._core.next_pk = MagicMock(return_value=7)
        self.service._core.execute_statements = MagicMock()

        created = self.service.create_user(self.payload)

        self.assertEqual("admin", created["username"])
        insert_statement = self.service._core.execute_statements.call_args.args[0][0]
        self._assert_portable(insert_statement)
        self.assertIn("INSERT", str(insert_statement.compile(dialect=sqlite.dialect())))

        self.service._core.fetch_rows = MagicMock(side_effect=[
            [self.row],
            [{"count": 1}],
            [self.row],
        ])
        self.service.update_user_status("admin", "disabled")
        update_statement = self.service._core.execute_statements.call_args.args[0][0]
        self._assert_portable(update_statement)
        self.assertIn("UPDATE", str(update_statement.compile(dialect=sqlite.dialect())))


if __name__ == "__main__":
    unittest.main()
