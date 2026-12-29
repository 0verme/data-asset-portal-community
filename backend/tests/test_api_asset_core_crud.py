from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from sqlalchemy.dialects import mysql, postgresql, sqlite

from backend.app.services.api_asset_service import ApiAssetError, ApiAssetService, ApiAssetValidationError


class ApiAssetCoreCrudTests(unittest.TestCase):
    def setUp(self):
        self.service = ApiAssetService()
        self.row = {
            "api_pk": 7,
            "api_code": "CUSTOMER_API",
            "api_name": "Customer API",
            "method_code": "GET",
            "path_text": "/customers",
            "version_text": "v1",
            "system_id": 3,
            "downstream_system_id": None,
            "api_type": "query",
            "status_code": "enabled",
            "owner_dept_name": "platform",
            "owner_name": "tester",
            "maintainer_name": "tester",
            "description_text": "customer endpoint",
            "remark_desc": "remark",
            "updated_by": "tester",
            "updated_at": "2026-08-20 00:00:00",
            "system_code": "CRM",
            "system_name": "CRM",
            "system_abbr": "crm",
            "system_type": "business",
        }
        self.item = {
            "code": "CUSTOMER_API",
            "name": "Customer API",
            "method": "GET",
            "path": "/customers",
            "version": "v1",
            "systemId": 3,
            "type": "query",
            "status": "enabled",
            "ownerDept": "platform",
            "ownerName": "tester",
            "maintainerName": "tester",
            "description": "customer endpoint",
            "remark": "remark",
        }

    def _assert_portable(self, statement):
        for dialect in (sqlite.dialect(), postgresql.dialect(), mysql.dialect()):
            with self.subTest(dialect=dialect.name):
                compiled = statement.compile(dialect=dialect)
                self.assertIn("p_api_", str(compiled))
                self.assertIn("__app__", str(compiled))
                self.assertNotIn("dwp.", str(compiled))

    def test_paginated_list_counts_filters_limits_only_current_page_and_keeps_global_facets(self):
        self.service._db.provider = MagicMock(return_value="postgres")
        self.service._db.fetch_rows = MagicMock(side_effect=[
            [{"status_code": "enabled", "method_code": "GET", "count": 7},
             {"status_code": "enabled", "method_code": "POST", "count": 1}],
            [{"system_id": 3, "count": 6}],
            [dict(self.row, matched_total=5)],
            [], [], [],
        ])

        result = self.service.get_assets_page(
            keyword="customer", status="enabled", method="GET",
            downstream_system_id="3", page="2", page_size="1",
        )

        self.assertEqual((5, 2, 1), (result["total"], result["page"], result["pageSize"]))
        self.assertEqual(["CUSTOMER_API"], [item["code"] for item in result["items"]])
        self.assertEqual(8, result["facets"]["status"]["enabled"])
        self.assertEqual(7, result["facets"]["method"]["GET"])
        self.assertEqual(6, result["facets"]["downstreamSystemId"]["3"])
        self.assertEqual({"total": 8}, result["stats"])
        self.assertEqual(6, self.service._db.fetch_rows.call_count)
        page_statement = self.service._db.fetch_rows.call_args_list[2].args[0]
        self._assert_portable(page_statement)
        compiled = str(page_statement.compile(dialect=sqlite.dialect()))
        self.assertIn("count(*) OVER", compiled)
        for column in ("api_name", "status_code", "method_code", "system_id"):
            self.assertIn(column, compiled)
        page_sql = str(page_statement.compile(dialect=sqlite.dialect())).upper()
        self.assertIn("LIMIT", page_sql)
        self.assertIn("ROW_NUMBER() OVER", page_sql)
        self.assertIn("api_code", page_sql.lower())
        self.service._db.fetch_rows = MagicMock(side_effect=[
            [{"status_code": "enabled", "method_code": "GET", "count": 7}], [],
        ])
        self.service.get_assets_page(page=2, page_size=1, include_system_facets=False)
        plain_sql = self.service._db.fetch_rows.call_args_list[-1].args[0].compile(dialect=sqlite.dialect())
        self.assertIn("OFFSET", str(plain_sql).upper())

    def test_catalog_provider_lookup_uses_the_service_error_contract(self):
        for cause in (FileNotFoundError("private/path"), KeyError("private/config")):
            with self.subTest(reason=type(cause)), patch.object(self.service._db, "profile", side_effect=cause):
                with self.assertRaises(ApiAssetError) as caught:
                    self.service.get_assets_page(view="summary")
                self.assertEqual("API_ASSET_DATA_SOURCE_ERROR", caught.exception.code)
                self.assertNotIn("private", caught.exception.message)

    def test_opt_in_views_keep_bigint_system_ids_exact_without_changing_legacy_types(self):
        for key in (2**53 - 1, 2**53 + 1, -(2**63), 2**63 - 1):
            with self.subTest(key=key):
                expected = key if abs(key) < 2**53 else str(key)
                row = dict(self.row, system_id=key)
                for view in (None, "reader", "editor"):
                    self.service._rows = MagicMock(side_effect=[[row], [], [], []])
                    item = self.service.get_asset(row["api_code"], view=view)
                    for value in (item["systemId"], item["downstreamSystemId"], item["system"]["id"]):
                        self.assertEqual(expected if view else key, value)
                self.service._rows = MagicMock(return_value=[
                    {"id": key, "matched_total": 1, "is_selected": 0},
                    {"id": key, "matched_total": None, "is_selected": 1},
                ])
                page = self.service.get_downstream_systems_page(selected_id=str(key))
                self.assertEqual(expected, page["selected"]["id"])
                self.assertEqual(expected, page["items"][0]["id"])

    def test_compact_api_pages_bind_through_the_gaussdb_jdbc_path(self):
        from backend.app.db.core import _compile_for_jdbc

        self.service._db.provider = MagicMock(return_value="gaussdb")
        self.service._db.fetch_rows = MagicMock(return_value=[])
        self.service.get_assets_page(view="summary", include_system_facets=False, keyword="literal%~_")
        self.service.get_assets_page(view="summary", include_system_facets=False, downstream_system_id="9")
        for profile in ("internal", "strict"):
            for used in (False, True):
                for page in (1, 3):
                    self.service.get_downstream_systems_page(
                        keyword="Café_~%", page=page, page_size=12, selected_id="8", used_only=used, profile=profile,
                    )
        self.service._db.fetch_rows.side_effect = [
            [{"status_code": "enabled", "method_code": "GET", "count": 80}], [],
        ]
        self.service.get_assets_page(
            view="summary", include_system_facets=False, keyword="literal%~_", readiness="incomplete", page=3,
        )
        self.assertEqual(14, self.service._db.fetch_rows.call_count)
        for call in self.service._db.fetch_rows.call_args_list:
            sql, params, _ = _compile_for_jdbc("offline", call.args[0], config={"type": "gaussdb", "schema": "dap"})
            self.assertEqual(sql.count("?"), len(params))
            self.assertNotIn("POSTCOMPILE", sql)
            self.assertNotIn("Café", sql)
            self.assertNotIn("__app__", sql)

    def test_create_validation_returns_structured_field_details(self):
        payload = {
            **self.item,
            "code": "",
            "name": "",
            "method": "INVALID",
            "path": "orders",
            "status": "unknown",
            "ownerDept": "",
            "ownerName": "",
            "systemId": None,
        }

        with self.assertRaises(ApiAssetValidationError) as raised:
            self.service._validate_asset(payload)

        error = raised.exception
        self.assertEqual(422, error.status)
        self.assertEqual("API_ASSET_VALIDATION_FAILED", error.code)
        self.assertEqual(
            ["code", "name", "method", "path", "status", "ownerDept", "ownerName", "systemId"],
            [detail["field"] for detail in error.details],
        )
        self.assertEqual(error.details, error.to_dict()["details"])

    def test_child_validation_preserves_array_row_index(self):
        with self.assertRaises(ApiAssetValidationError) as raised:
            self.service._validate_rows(
                [{"name": "", "in": "unknown", "dataType": ""}], "params"
            )

        self.assertEqual(
            [{"field": "params[0]", "message": "required fields are invalid"}],
            raised.exception.details,
        )

    def test_duplicate_children_fail_instead_of_silently_disappearing(self):
        for kind, row in (
            ("params", {"name": "id", "in": "path", "dataType": "string"}),
            ("responseFields", {"name": "id", "dataType": "custom-type"}),
            ("relations", {"type": "system", "targetCode": "SYS"}),
        ):
            with self.subTest(kind=kind), self.assertRaises(ApiAssetValidationError) as raised:
                self.service._validate_rows([row, row], kind)
            self.assertEqual(f"{kind}[1]", raised.exception.details[0]["field"])

    def test_child_options_round_trip_without_changing_unknown_types(self):
        row = {"name": "id", "in": "path", "dataType": "custom-type", "required": True, "example": "A-1", "description": "标识"}
        self.assertEqual([row], self.service._validate_rows([row], "params"))

    def test_scalar_lengths_follow_existing_storage_contract(self):
        self.service._rows = MagicMock(return_value=[{"system_id": 3}])
        self.assertEqual("x" * 256, self.service._validate_asset({**self.item, "name": "x" * 256})["name"])
        for field, length in (("name", 256), ("path", 512), ("version", 64), ("type", 64), ("ownerDept", 128), ("ownerName", 64), ("maintainerName", 64), ("description", 2000), ("remark", 2000)):
            value = ("/" if field == "path" else "x") + "x" * length
            with self.subTest(field=field), self.assertRaises(ApiAssetValidationError) as raised:
                self.service._validate_asset({**self.item, field: value})
            self.assertIn({"field": field, "code": "max_length", "maxLength": length, "message": "field exceeds maximum length"}, raised.exception.details)

    def test_list_and_child_relations_use_core_selects(self):
        self.service._db.fetch_rows = MagicMock(side_effect=[[self.row], [], [], []])

        items = self.service.get_assets(keyword="customer' OR 1=1", status="enabled")

        for call in self.service._db.fetch_rows.call_args_list:
            self._assert_portable(call.args[0])
        self.assertNotIn("customer' OR 1=1", str(self.service._db.fetch_rows.call_args_list[0].args[0].compile(dialect=sqlite.dialect())))
        self.assertEqual(items[0]["code"], "CUSTOMER_API")

    @patch("backend.app.services.api_asset_service.operation_log_service.audit")
    @patch("backend.app.services.api_asset_service.ApiAssetService.get_asset")
    def test_create_update_and_replace_use_core_mutations(self, get_asset, audit):
        audit.return_value.__enter__.return_value = MagicMock()
        get_asset.return_value = {"code": "CUSTOMER_API"}
        self.service._db.next_pk = MagicMock(side_effect=[7, 8, 9])
        self.service._db.execute_statements = MagicMock()
        self.service._exists = MagicMock(return_value=False)
        self.service._validate_asset = MagicMock(return_value=self.item)

        self.service.create(self.item)
        self._assert_portable(self.service._db.execute_statements.call_args.args[0][0])

        self.service.update("CUSTOMER_API", self.item)
        self._assert_portable(self.service._db.execute_statements.call_args.args[0][0])

        self.service.replace_rows(
            "CUSTOMER_API",
            [{"name": "limit", "in": "query", "dataType": "integer"}],
            "params",
        )
        for statement in self.service._db.execute_statements.call_args.args[0]:
            self._assert_portable(statement)


if __name__ == "__main__":
    unittest.main()
