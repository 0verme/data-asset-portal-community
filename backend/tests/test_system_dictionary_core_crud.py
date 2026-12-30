from __future__ import annotations

import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from sqlalchemy import MetaData, String, create_engine
from sqlalchemy.dialects import mysql, postgresql, sqlite

from backend.app.db.core import _compile_for_jdbc
from backend.app.db.metadata import LOGICAL_SCHEMA
from backend.app.db.tables import code_category, code_item, manual_code_table
from backend.app.services.common_code_service import CommonCodeService
from backend.app.services.system_management_service import SystemManagementService


class SystemDictionaryCoreCrudTests(unittest.TestCase):
    def setUp(self):
        self.service = SystemManagementService()
        self.row = {
            "item_id": 7,
            "category_code": "SYSTEM_STATUS",
            "category_name": "System status",
            "item_code": "ACTIVE",
            "item_name": "Active",
            "item_value": "enabled",
            "item_desc": "Enabled status",
            "is_active": "Y",
            "updated_at": "2026-08-20 00:00:00",
        }
        self.item = {
            "categoryCode": "SYSTEM_STATUS",
            "code": "ACTIVE",
            "name": "Active",
            "value": "enabled",
            "status": "enabled",
            "desc": "Enabled status",
        }

    def _assert_portable(self, statement, table="p_code_"):
        for dialect in (sqlite.dialect(), postgresql.dialect(), mysql.dialect()):
            with self.subTest(dialect=dialect.name):
                compiled = statement.compile(dialect=dialect)
                self.assertIn(table, str(compiled))
                self.assertIn("__app__", str(compiled))
                self.assertNotIn("dwp.", str(compiled))

    def test_category_and_option_statements_bind_portal_codes_on_jdbc(self):
        queries = []

        def collect(statement):
            queries.append(statement)
            return []

        self.service._core.fetch_rows = collect
        self.service.get_param_dict_categories(portal_only=True)
        options = CommonCodeService()
        options._db_profile = "offline"
        options._db.fetch_rows = collect
        options.get_items_batch(["SYSTEM_STATUS", "UPSTREAM_DEPT"])
        tables = ("p_code_category", "p_code_item", "p_code_category", "p_manual_code_table", "p_code_item")
        for statement, table in zip(queries, tables, strict=True):
            self._assert_portable(statement, table)
            self._assert_jdbc_params(statement)

    def _assert_jdbc_params(self, statement):
        sql, params, provider = _compile_for_jdbc("offline", statement, config={"type": "gaussdb", "schema": "dap"})
        self.assertEqual("gaussdb", provider.name)
        self.assertIn("dap.p_", sql)
        self.assertNotIn("SYSTEM_STATUS", sql)
        self.assertIn("SYSTEM_STATUS", params)
        self.assertEqual(sql.count("?"), len(params))

    @contextmanager
    def _historical_dictionary(self, header_collation, item_collation):
        schema = MetaData()
        groups = code_category.to_metadata(schema, schema=None)
        groups.c.category_code.type = String(64, collation=header_collation)
        items = code_item.to_metadata(schema, schema=None)
        items.c.category_code.type = String(64, collation=item_collation)
        manual_code_table.to_metadata(schema, schema=None)
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            schema.create_all(connection)
            connection.execution_options(schema_translate_map={LOGICAL_SCHEMA: None})
            yield connection, groups, items

    def test_option_keys_follow_the_header_when_items_have_a_stricter_collation(self):
        # A historical header may accept both request spellings while the
        # indexed item column accepts only the physical spelling.
        options = CommonCodeService()
        options._db_profile = "mixed"
        shared = dict(category_code="Mixed_Code", is_active="Y", display_order=1, created_by="test", updated_by="test")
        with self._historical_dictionary("NOCASE", "BINARY") as (connection, groups, items):
            connection.execute(groups.insert().values(category_id=1, category_name="Group", **shared))
            connection.execute(items.insert().values(item_id=1, item_code="ONLY", item_name="One", **shared))
            options._db.fetch_rows = lambda query: connection.execute(query).mappings().all()
            codes = ["MIXED_CODE", "mixed_code"]
            result = options.get_items_batch(codes)
            self.assertEqual(codes, result["categoryCodes"])
            self.assertEqual([(code, "ONLY") for code in codes], [
                (item["categoryCode"], item["code"]) for item in result["items"]
            ])

    def test_portal_totals_follow_the_original_header_join_and_keep_aliases_read_only(self):
        code = "SYSTEM_STATUS"
        shared = dict(display_order=1, created_by="test", updated_by="test")
        for header, item, expected in (("NOCASE", "BINARY", 3), ("BINARY", "NOCASE", 1), ("RTRIM", "BINARY", 2)):
            with self.subTest(header=header, item=item), self._historical_dictionary(header, item) as fixture:
                connection, groups, items = fixture
                connection.execute(groups.insert().values(
                    category_id=1, category_code=code, category_name="Status", is_active="Y", **shared
                ))
                self.service._core.fetch_rows = lambda query: connection.execute(query).mappings().all()
                for pk, spelling in enumerate((code, code.lower(), "System_Status", code + " ", " " + code), 1):
                    connection.execute(items.insert().values(
                        item_id=pk, category_code=spelling, item_code=str(pk), item_name="Value",
                        is_active="Y" if pk % 2 else "N", **shared
                    ))
                original = self.service.get_param_dict_categories()
                self.assertEqual(expected, original[0]["count"])
                portal = self.service.get_param_dict_categories(portal_only=True)
                group = next(row for row in portal if row["code"] == code)
                self.assertEqual(original[0]["count"], group["count"])
                self.assertTrue(group["readOnlyReason"])

    def test_dictionary_list_uses_core_join_and_bound_filter(self):
        self.service._core.fetch_rows = MagicMock(return_value=[self.row])

        items = self.service.get_param_dicts("SYSTEM_STATUS")

        statement = self.service._core.fetch_rows.call_args.args[0]
        self._assert_portable(statement)
        self.assertEqual("ACTIVE", items[0]["code"])

    @patch("backend.app.services.system_management_service.operation_log_service.audit")
    def test_create_and_status_update_use_core_mutations(self, audit):
        audit.return_value.__enter__.return_value = MagicMock()
        self.service._core.fetch_rows = MagicMock(side_effect=[
            [{"category_id": 1, "category_code": "SYSTEM_STATUS"}],
            [{"conflict": None}], [], [self.row],
        ])
        self.service._core.next_pk = MagicMock(return_value=7)
        self.service._core.execute_statements = MagicMock()

        created = self.service.create_param_dict(self.item)

        self.assertEqual("ACTIVE", created["code"])
        for call in self.service._core.fetch_rows.call_args_list:
            self._assert_jdbc_params(call.args[0])
        insert_statement = self.service._core.execute_statements.call_args.args[0][0]
        self._assert_portable(insert_statement)
        self.assertIn("INSERT", str(insert_statement.compile(dialect=sqlite.dialect())))

        self.service._core.for_update = MagicMock(side_effect=lambda s: s.with_for_update())
        self.service._core.fetch_rows = MagicMock(side_effect=[
            [{"category_code": "SYSTEM_STATUS"}],
            [{"category_id": 1, "category_code": "SYSTEM_STATUS"}],
            [{"conflict": None}], [self.row], [{**self.row, "is_active": "N"}],
        ])
        updated = self.service.update_param_dict_status("7", "disabled")
        self.assertEqual("disabled", updated["status"])
        self.service._core.for_update.assert_called_once()
        for call in self.service._core.fetch_rows.call_args_list:
            self._assert_portable(call.args[0])
        update_statement = self.service._core.execute_statements.call_args.args[0][0]
        self._assert_portable(update_statement)
        self.assertIn("UPDATE", str(update_statement.compile(dialect=sqlite.dialect())))


if __name__ == "__main__":
    unittest.main()
