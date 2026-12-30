from __future__ import annotations

import unittest
from unittest.mock import MagicMock

# pi-lens-ignore: reportMissingImports
from sqlalchemy.dialects import mysql, postgresql, sqlite

from backend.app.services.report_service import ReportAlreadyExistsError, ReportService

# pyright: reportMissingImports=false


class ReportCoreCrudTests(unittest.TestCase):
    def setUp(self):
        self.service = ReportService()
        self.item = {
            "code": "RPT_PAY_DAILY",
            "name": "Payment daily report",
            "alias": "",
            "type": "经营分析",
            "domain": "支付",
            "freq": "日",
            "statPeriod": "日",
            "statCaliber": "当日",
            "dataDelay": "T+0",
            "status": "enabled",
            "effectiveDate": "2026-07-12",
            "expireDate": "",
            "purpose": "purpose",
            "statObject": "object",
            "businessScopeTags": "scope",
            "filterCondition": "",
            "specialRule": "",
            "ownerDept": "运营管理部",
            "ownerName": "tester",
            "maintainerName": "tester",
            "relatedTables": [],
            "relatedIndicators": [],
            "remark": "remark",
        }
        self.row = {
            "report_pk": 7,
            "report_code": "RPT_PAY_DAILY",
            "report_name": "Payment daily report",
            "report_alias": "",
            "report_type": "经营分析",
            "domain_name": "支付",
            "freq_code": "日",
            "stat_period_code": "日",
            "date_caliber_code": "当日",
            "data_timeliness_code": "T+0",
            "status_code": "enabled",
            "owner_dept_name": "运营管理部",
            "owner_name": "tester",
            "related_tables_json": [],
            "related_indicators_json": [],
        }
        self.service._allowed_status_values = MagicMock(return_value={"enabled", "disabled"})
        self.service._allowed_code_values = MagicMock(
            side_effect=lambda category, fallback: {
                "REPORT_TYPE": {"经营分析"},
                "REPORT_STAT_PERIOD": {"日"},
                "UPSTREAM_DEPT": {"运营管理部"},
            }.get(category, set(fallback))
        )
        self.service._domain_exists = MagicMock(return_value=True)
        self.service._db.for_update = MagicMock(side_effect=lambda statement: statement.with_for_update())

    def _assert_portable(self, statement):
        for dialect in (sqlite.dialect(), postgresql.dialect(), mysql.dialect()):
            with self.subTest(dialect=dialect.name):
                compiled = statement.compile(dialect=dialect)
                self.assertIn("p_report_asset", str(compiled))
                self.assertIn("__app__", str(compiled))
                self.assertNotIn("dwp.", str(compiled))

    def test_list_filters_use_bound_core_expression(self):
        self.service._db.fetch_rows = MagicMock(return_value=[self.row])

        items = self.service.get_reports(
            keyword="Payment' OR 1=1",
            report_type="经营分析",
            domain="支付",
            status="enabled",
            owner_dept="运营管理部",
        )

        statement = self.service._db.fetch_rows.call_args.args[0]
        self._assert_portable(statement)
        self.assertNotIn("Payment' OR 1=1", str(statement.compile(dialect=sqlite.dialect())))
        self.assertEqual(items[0]["code"], "RPT_PAY_DAILY")

    def test_create_builds_core_insert(self):
        self.service._db.fetch_rows = MagicMock(side_effect=[[], [self.row]])
        self.service._db.next_pk = MagicMock(return_value=7)
        self.service._db.execute_statements = MagicMock()

        created = self.service._create_report(self.item)

        self.assertEqual(created["code"], "RPT_PAY_DAILY")
        statement = self.service._db.execute_statements.call_args.args[0][0]
        self._assert_portable(statement)
        self.assertIn("INSERT", str(statement.compile(dialect=sqlite.dialect())))

    def test_update_excludes_current_code_but_rejects_another_report_code(self):
        current = {"code": "RPT_PAY_DAILY"}
        self.service.get_report_detail = MagicMock(return_value=current)
        self.service.get_reports = MagicMock(side_effect=AssertionError("Unexpected directory read"))
        self.service._fetch_rows = MagicMock(side_effect=[[self.row], [self.row], [{"report_pk": 8}]])
        self.service._execute = MagicMock()

        self.service._update_report("RPT_PAY_DAILY", self.item)
        self.service.get_reports.assert_not_called()
        self.service._execute.assert_called_once()

        with self.assertRaises(ReportAlreadyExistsError):
            self.service._update_report("RPT_PAY_DAILY", {**self.item, "code": "RPT_OTHER"})
        self.assertEqual(self.service._execute.call_count, 1)
        lookup = self.service._fetch_rows.call_args.args[0]
        self._assert_portable(lookup)
        self.assertEqual({7, "RPT_OTHER"}, set(lookup.compile().params.values()))

    def test_dws_reference_queries_bind_batches_and_keep_all_matching_sources(self):
        from backend.app.db.core import _compile_for_jdbc

        statements = []
        self.service._db.fetch_rows = MagicMock(side_effect=lambda query: statements.append(query) or [])
        names = ["legacy_" + str(i) for i in range(401)]
        self.service._legacy_asset_lookup(names)
        self.service._asset_lookup([2**40])
        self.service._indicator_source_rows(names)
        self.service._field_lookup([2**40])
        self.assertEqual(6, len(statements))
        for statement in statements:
            sql, params, provider = _compile_for_jdbc(
                "fixture", statement, config={"type": "dws", "schema": "report_fixture"},
            )
            self.assertEqual("gaussdb", provider.name)
            self.assertIn("report_fixture.p_", sql)
            self.assertNotIn("legacy_0", sql)
            self.assertNotIn("utf8mb4", sql)
            self.assertEqual(sql.count("?"), len(params))
            self.assertLessEqual(len(params), 402)

    def test_update_and_delete_use_core_mutations(self):
        self.service._db.fetch_rows = MagicMock(side_effect=[[self.row], [self.row]])
        self.service._db.execute_statements = MagicMock()

        current, updated = self.service._update_report(
            "RPT_PAY_DAILY", {**self.item, "name": "Updated report"}
        )

        self.assertEqual(current["code"], "RPT_PAY_DAILY")
        self.assertEqual(updated["code"], "RPT_PAY_DAILY")
        update_statement = self.service._db.execute_statements.call_args.args[0][0]
        self._assert_portable(update_statement)
        self.assertIn("updated_at", str(update_statement.compile(dialect=sqlite.dialect())))

        self.service._db.fetch_rows = MagicMock(side_effect=[[self.row]])
        self.service._db.execute_statements.reset_mock()
        self.service._delete_report("RPT_PAY_DAILY")
        delete_statement = self.service._db.execute_statements.call_args.args[0][0]
        self._assert_portable(delete_statement)
        self.assertIn("is_deleted", str(delete_statement.compile(dialect=sqlite.dialect())))


if __name__ == "__main__":
    unittest.main()
