from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from sqlalchemy.dialects import mysql, postgresql, sqlite
from sqlalchemy.sql import visitors
from sqlalchemy.sql.selectable import CTE

from backend.app.db.core import _compile_for_jdbc
from backend.app.services.operation_log_service import OperationLogService, OperationLogValidationError


class OperationLogCoreQueryTests(unittest.TestCase):
    def test_log_page_and_detail_are_bound_core_queries(self):
        service = OperationLogService()
        row = {
            "id": 2,
            "module_name": "root",
            "operation_type": "UPDATE",
            "result_status": "success",
            "created_at": "2026-08-20 00:00:00",
            "cost_time_ms": 0,
        }
        service._db.provider = MagicMock(return_value="sqlite")
        service._db.fetch_rows = MagicMock(side_effect=[[dict(row, total=1)], [row]])
        result = service.get_logs({"keyword": "root' OR 1=1", "page": 1, "pageSize": 10})
        service._db.fetch_rows.assert_called_once()
        self.assertEqual(result["items"], [service.get_log_detail("2")])
        statements = [call.args[0] for call in service._db.fetch_rows.call_args_list]
        for statement in statements:
            for dialect in (sqlite.dialect(), postgresql.dialect(), mysql.dialect()):
                compiled = statement.compile(dialect=dialect)
                self.assertIn("p_operation_log", str(compiled))
                self.assertIn("__app__", str(compiled))
                self.assertNotIn("dwp.", str(compiled))
        self.assertNotIn("root' OR 1=1", str(statements[0].compile(dialect=sqlite.dialect())))
        self.assertEqual(result["total"], 1)

    def test_driver_labels_are_case_insensitive_for_the_count_and_log(self):
        service = OperationLogService()
        service._db.provider = MagicMock(return_value="gaussdb")
        service._db.fetch_rows = MagicMock(side_effect=[
            [{"Id": 12, "MODULE_NAME": "test", "TOTAL": 1}],
            [{"ID": None, "TOTAL": 1}],
            [{"TOTAL": 1}],
        ])
        first = service.get_logs({"summary": True})
        self.assertEqual(1, first["total"])
        self.assertEqual([(12, "test")], [(r["id"], r["moduleName"]) for r in first["items"]])
        for page in (2, 2**65):
            self.assertEqual({"items": [], "total": 1}, service.get_logs({"page": page}))

    def test_keyword_matches_share_only_narrow_keys_on_sqlite_and_postgres(self):
        for provider, dialect in (("sqlite", sqlite.dialect()), ("postgres", postgresql.dialect()),
                                  ("mysql", mysql.dialect()), ("gaussdb", None)):
            with self.subTest(provider=provider):
                service = OperationLogService()
                service._db.provider = MagicMock(return_value=provider)
                service._db.fetch_rows = MagicMock(return_value=[dict(total=0, id=None)])
                filters = dict(keyword="100%_", startTime="2026-01-01T10:10", summary=True)
                self.assertEqual({"items": [], "total": 0}, service.get_logs(filters))
                service._db.fetch_rows.assert_called_once()
                query = service._db.fetch_rows.call_args.args[0]
                matches = {c.element for c in visitors.iterate(query)
                           if isinstance(c, CTE) and "created_at" in c.c}
                if provider in ("sqlite", "postgres"):
                    self.assertEqual(1, len(matches))
                    self.assertEqual(["id", "created_at"], list(matches.pop().selected_columns.keys()))
                    self.assertEqual(4, str(query.compile(dialect=dialect)).upper().count(" LIKE "))
                else:
                    self.assertFalse(matches)
                if provider == "gaussdb":
                    sql, params, _ = _compile_for_jdbc("offline", query, config={"type": provider, "schema": "dap"})
                    self.assertEqual(sql.count("?"), len(params))
                    self.assertNotIn("100%", sql)
                    self.assertIn("dap.p_operation_log", sql)

    def test_invalid_dates_are_rejected_before_reading_logs(self):
        service = OperationLogService()
        service._db.provider = MagicMock(return_value="postgres")
        service._db.fetch_rows = MagicMock()
        for name in ("startTime", "endTime"):
            for value in ("2026-02-29", "2026-01-01T24:00", "2026-01-01 00:00:60",
                          "2026-01-01 10:10:00.0000001", "2026-01-01T00:00Z", "yesterday"):
                with self.subTest(name=name, value=value), self.assertRaises(OperationLogValidationError):
                    service.get_logs({name: value})
        service._db.fetch_rows.assert_not_called()


if __name__ == "__main__":
    unittest.main()
