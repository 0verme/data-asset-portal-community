from __future__ import annotations

import re
import sys
import unittest
from unittest.mock import MagicMock

from sqlalchemy import select
from sqlalchemy.dialects import mysql, postgresql, sqlite

from backend.app.db.field_labels import _final_sigma_pattern, _lower_pairs
from backend.app.services.field_mapping_service import FieldMappingService


class SearchCaseTests(unittest.TestCase):
    def test_search_case_tables_cover_runtime_unicode(self):
        # Keep the exhaustive check in tests, away from the first live search.
        pairs, contexts = {}, []
        for char in map(chr, range(sys.maxunicode + 1)):
            lower = char.lower()
            if char != lower and len(lower) == 1:
                pairs[char] = lower
            if ("AΣ" + char + "A").lower()[1] == "σ":
                contexts.extend(("AΣ" + char, "AΣ" + char + "A", char + "Σ"))
        self.assertEqual(pairs, _lower_pairs("".join(pairs.values())))
        text = " ".join(contexts)
        converted = re.sub(_final_sigma_pattern(), r"\1ς", text)
        self.assertEqual(text.lower(), converted.replace("Σ", "σ").lower())


class FieldMappingCoreQueryTests(unittest.TestCase):
    def setUp(self):
        self.service = FieldMappingService()
        self.field_row = {
            "table_pk": 301,
            "upstream_system_id": 3,
            "system_code": "CRM",
            "system_name": "CRM",
            "system_abbr": "mysql",
            "source_table_name": "customer",
            "source_table_cn": "客户",
            "target_layer_code": "DWF",
            "target_table_name": "dwf_customer",
            "load_mode": "full",
            "source_field_name": "customer_id",
            "source_field_type": "varchar",
            "source_field_comment": "identifier",
            "target_field_name": "customer_id",
            "mapping_rule": "direct",
            "updated_at": "2026-08-20 00:00:00",
        }
        self.table_row = {
            "table_pk": 301,
            "upstream_system_id": 3,
            "system_code": "CRM",
            "system_name": "CRM",
            "system_abbr": "mysql",
            "source_table_name": "customer",
            "source_table_cn": "客户",
            "target_layer_code": "DWF",
            "target_table_name": "dwf_customer",
            "load_mode": "full",
            "field_count": 2,
            "mapped_count": 1,
            "empty_comment_count": 0,
            "updated_at": "2026-08-20 00:00:00",
        }

    def _assert_portable(self, statement):
        for dialect in (
            sqlite.dialect(),
            postgresql.dialect(),
            mysql.dialect(),
            postgresql.dialect(paramstyle="qmark"),
        ):
            with self.subTest(dialect=dialect.name):
                compiled = statement.compile(dialect=dialect)
                self.assertIn("p_field_mapping", str(compiled))
                self.assertIn("p_data_source", str(compiled))
                self.assertIn("p_upstream_system", str(compiled))
                self.assertIn("__app__", str(compiled))
                self.assertNotIn("dwp.", str(compiled))

    def test_field_page_uses_core_select_and_bound_filters(self):
        for sort in ("", "srcComment"):
            with self.subTest(sort=sort):
                # Zero is a real field key. Only a NULL key represents the empty page.
                row = dict(self.field_row, field_pk=0, total=1)
                self.service._db.fetch_rows = MagicMock(return_value=[row])
                result = self.service.get_field_mappings(
                    {"keyword": "customer' OR 1=1", "page": 1, "pageSize": 10, "sortKey": sort}
                )
                self.service._db.fetch_rows.assert_called_once()
                statement = self.service._db.fetch_rows.call_args.args[0]
                self._assert_portable(statement)
                self.assertNotIn("customer' OR 1=1", str(statement.compile(dialect=sqlite.dialect())))
                self.assertEqual(1, result["total"])
                self.assertEqual(result["items"][0]["srcField"], "customer_id")
                self.assertEqual(result["items"][0]["tablePk"], 301)
                self.assertEqual(result["items"][0]["fieldPk"], 0)

    def test_source_system_filter_uses_upstream_primary_key(self):
        self.service._db.fetch_rows = MagicMock(return_value=[{
            "source_system_count": 1,
            "source_table_count": 1,
            "configured_table_count": 1,
            "field_count": 1,
            "mapped_field_count": 1,
            "empty_comment_count": 0,
        }])

        self.service.get_stats({"sourceSystemId": "103"})
        statement = self.service._db.fetch_rows.call_args.args[0]
        compiled = str(statement.compile(dialect=sqlite.dialect()))
        self.assertIn("p_upstream_system.system_pk", compiled)
        self.assertNotRegex(compiled, r"p_data_source\.source_id\s*=\s*[?:%]")

    def test_stats_and_table_page_use_core_aggregates(self):
        self.service._db.fetch_rows = MagicMock(return_value=[{
            "source_system_count": 1,
            "source_table_count": 1,
            "configured_table_count": 1,
            "field_count": 2,
            "mapped_field_count": 1,
            "empty_comment_count": 1,
        }])
        stats = self.service.get_stats({"srcSystem": "CRM"})
        stats_statement = self.service._db.fetch_rows.call_args.args[0]
        self._assert_portable(stats_statement)
        self.assertEqual(stats["coverage"], 50)
        self.assertEqual(stats["configuredTableCount"], 1)
        self.assertEqual(stats["tableConfigCoverage"], 100)
        stats_sql = str(stats_statement.compile(dialect=sqlite.dialect())).lower()
        self.assertIn("coalesce(length(trim(", stats_sql)
        self.assertIn("count(__app__.p_field_mapping_field.field_pk)", stats_sql)
        self.assertNotIn("count(distinct __app__.p_field_mapping_field", stats_sql)
        self.assertIn("count(distinct __app__.p_field_mapping_table.upstream_system_id)", stats_sql)
        self.assertEqual(1, stats_sql.count("count(distinct"))
        self.assertIn("group by __app__.p_field_mapping_field.table_pk", stats_sql)
        self.assertIn("count(*) as source_table_count", stats_sql)

        self.service._db.fetch_rows = MagicMock(return_value=[dict(self.table_row, total=1)])
        result = self.service._get_table_mappings({"page": 1, "pageSize": 10})
        self.service._db.fetch_rows.assert_called_once()
        statement = self.service._db.fetch_rows.call_args.args[0]
        self._assert_portable(statement)
        self.assertEqual(1, result["total"])
        self.assertEqual(result["items"][0]["fieldCount"], 2)
        self.assertEqual(result["items"][0]["tablePk"], 301)
        page_sql = str(statement.compile(dialect=sqlite.dialect())).lower()
        self.assertIn("coalesce(length(trim(", page_sql)
        self.assertIn("exists (select", page_sql)
        self.assertIn("count(*) over", page_sql)
        self.assertEqual(1, page_sql.count("group by"))

    def test_empty_comment_filters_use_null_safe_numeric_comparisons(self):
        for empty_comment in ("yes", "no"):
            statement = select(1).where(
                *self.service._build_where({"emptyComment": empty_comment})
            )
            for dialect in (
                sqlite.dialect(),
                postgresql.dialect(),
                mysql.dialect(),
                postgresql.dialect(paramstyle="qmark"),
            ):
                compiled = statement.compile(dialect=dialect)
                sql = str(compiled).lower()
                with self.subTest(empty_comment=empty_comment, dialect=dialect.name):
                    self.assertIn("coalesce(length(trim(", sql)
                    self.assertNotIn("= ''", sql)
                    self.assertNotIn("!= ''", sql)
                    self.assertNotIn("<>", sql)
                    self.assertIn(0, compiled.params.values())


if __name__ == "__main__":
    unittest.main()
