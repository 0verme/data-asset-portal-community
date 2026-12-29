"""Public Catalog + Authenticated Management regression tests."""

from __future__ import annotations

import os
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend.app.application import Identity
from backend.app.authorization.core import AuthorizationService, AuthorizationSubject
from backend.app.authorization.permissions import BUILTIN_ROLE_PERMISSION_CODES
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.api_asset_service import ApiAssetValidationError


PUBLIC_READS = (
    "/api/assets/tables",
    "/api/indicators",
    "/api/portal/stats",
    "/api/search?q=customer",
    "/api/lineage/bootstrap",
    "/api/field-mappings/fields",
    "/api/system/menus",
    "/api/roots",
    "/api/roots/_page?page=1&pageSize=20",
    "/api/roots/_abbreviations",
    "/api/roots/_lookup?abbr=page&abbr=lookup",
    "/api/reports",
    "/api/api-assets",
    "/api/api-assets/page?page=1&pageSize=20",
    "/api/manual-code-tables",
    "/api/manual-code-tables/page?page=1&pageSize=20",
    "/api/manual-code-tables/1/items/page?page=1&pageSize=20",
    "/api/manual-code-tables/1/items/1",
    "/api/upstreams/systems",
    "/api/push/systems",
)


class PublicCatalogApiTests(unittest.TestCase):
    def setUp(self):
        self.current_identity: Identity | None = None
        self.subjects = {
            "normal": AuthorizationSubject("normal", "catalog-reader"),
            "no-permission": AuthorizationSubject("no-permission", "catalog-reader"),
            "admin": AuthorizationSubject("admin", "admin"),
        }
        self.permission_sets = {
            "catalog-reader": {"push:read"},
            "admin": BUILTIN_ROLE_PERMISSION_CODES["admin"],
        }
        repository = MagicMock()
        repository.get_subject.side_effect = lambda identity: self.subjects.get(identity.user)
        repository.get_permissions.side_effect = lambda role: self.permission_sets.get(role, set())
        self.repository = repository
        self.authorization = AuthorizationService(repository)

        self.assets = MagicMock()
        self.assets.get_asset_tables.return_value = []
        self.indicators = MagicMock()
        self.indicators.get_indicators.return_value = []
        self.portal = MagicMock()
        self.portal.get_stats.return_value = []
        self.search = MagicMock()
        self.search.search.return_value = {"query": "customer", "scope": "all", "groups": [], "total": 0}
        self.lineage = MagicMock()
        self.lineage.get_bootstrap.return_value = {}
        self.mapping = MagicMock()
        self.mapping.get_field_mappings.return_value = {"items": []}
        self.root = MagicMock()
        self.root.get_roots.return_value = []
        self.root.get_roots_page.return_value = {"items": [], "total": 0, "page": 1, "pageSize": 20, "stats": {"total": 0}}
        self.root.get_root_abbreviations.return_value = []
        self.root.lookup_roots.return_value = []
        self.report = MagicMock()
        self.report.get_reports.return_value = []
        self.api_asset = MagicMock()
        self.api_asset.get_assets.return_value = []
        self.api_asset.get_assets_page.return_value = {
            "items": [], "total": 0, "page": 1, "pageSize": 20,
            "facets": {"status": {}, "method": {}, "downstreamSystemId": {}},
            "stats": {"total": 0},
        }
        self.manual_code_table = MagicMock()
        self.manual_code_table.get_tables.return_value = []
        self.manual_code_table.get_tables_page.return_value = {
            "items": [], "total": 0, "page": 1, "pageSize": 20,
            "stats": {"total": 0, "enabled": 0, "disabled": 0, "styleCount": 0},
            "facets": {"styleTotal": 0, "styles": {}, "statusTotal": 0, "statuses": {"enabled": 0, "disabled": 0}},
        }
        self.manual_code_table.get_code_values_page.return_value = {
            "items": [], "total": 0, "page": 1, "pageSize": 20, "stats": {"total": 0},
        }
        self.manual_code_table.get_code_value.return_value = {
            "id": "1", "code": "PAID", "label": "已支付", "description": "支付完成",
            "status": "enabled", "updatedAt": "",
        }
        self.upstream = MagicMock()
        self.upstream.get_systems.return_value = []
        self.push = MagicMock()
        self.push.get_push_systems.return_value = []
        self.system = MagicMock()
        self.system.get_menus.return_value = [
            {"code": "dwm", "status": "enabled", "adminOnly": False},
            {"code": "system", "status": "enabled", "adminOnly": True},
            {"code": "disabled", "status": "disabled", "adminOnly": False},
        ]
        self.system.get_roles.return_value = []
        self.indicators.create_indicator.return_value = {"id": "I1", "name": "Indicator"}

        self.app = create_fastapi_app(
            identity_resolver=lambda _request: self.current_identity,
            authorization_service_instance=self.authorization,
            assets_service_instance=self.assets,
            indicator_service_instance=self.indicators,
            portal_service_instance=self.portal,
            search_provider_instance=self.search,
            lineage_service_instance=self.lineage,
            field_mapping_service_instance=self.mapping,
            root_service_instance=self.root,
            report_service_instance=self.report,
            api_asset_service_instance=self.api_asset,
            manual_code_table_service_instance=self.manual_code_table,
            upstream_service_instance=self.upstream,
            push_service_instance=self.push,
            system_management_service_instance=self.system,
        )
        self.client = TestClient(self.app)

    def test_anonymous_public_business_reads_return_200(self):
        self.current_identity = None
        for path in PUBLIC_READS:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(200, response.status_code, response.text)
                self.assertNotIn("password", response.text.lower())
                self.assertNotIn("authorization", response.text.lower())

        self.assets.get_asset_tables.assert_called_once()
        self.indicators.get_indicators.assert_called_once()
        self.portal.get_stats.assert_called_once()
        self.search.search.assert_called_once()
        self.lineage.get_bootstrap.assert_called_once()
        self.mapping.get_field_mappings.assert_called_once()
        self.root.get_roots.assert_called_once()
        self.root.get_roots_page.assert_called_once()
        self.root.get_root_abbreviations.assert_called_once()
        self.root.lookup_roots.assert_called_once_with(["page", "lookup"])
        self.api_asset.get_assets_page.assert_called_once()
        self.manual_code_table.get_tables_page.assert_called_once()
        self.manual_code_table.get_code_values_page.assert_called_once()
        self.manual_code_table.get_code_value.assert_called_once()
        self.report.get_reports.assert_called_once()
        self.api_asset.get_assets.assert_called_once()
        self.manual_code_table.get_tables.assert_called_once()
        self.upstream.get_systems.assert_called_once()
        self.push.get_push_systems.assert_called_once()

    def test_api_editor_view_preserves_an_exact_large_system_reference(self):
        exact = "9007199254740993"
        self.api_asset.get_asset.return_value = {
            "code": "ORDER_API", "name": "Orders", "systemId": exact, "downstreamSystemId": exact,
            "system": {"id": exact}, "params": [{"name": "order"}],
        }
        response = self.client.get("/api/api-assets/ORDER_API?view=editor")
        self.assertEqual(200, response.status_code)
        self.assertEqual(exact, response.json()["data"]["systemId"])
        self.assertEqual([{"name": "order"}], response.json()["data"]["params"])
        self.api_asset.get_asset.assert_called_once_with("ORDER_API", view="editor")

    def test_api_system_pages_keep_full_aliases_and_apply_catalog_access_to_selection(self):
        legacy = [{"id": n, "name": f"S{n}"} for n in range(24)]
        self.api_asset.get_downstream_systems.return_value = legacy
        self.api_asset.get_downstream_systems_page.return_value = {
            "items": legacy[:2], "total": 24, "page": 1, "pageSize": 2,
            "selected": {"id": 23, "name": "host=fixtureOnly"},
        }
        self.current_identity = None
        for alias in ("systems", "downstream-systems"):
            route = f"/api/api-assets/{alias}"
            with self.subTest(alias=alias), patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}):
                self.assertEqual({"items": legacy}, self.client.get(route + "?keyword=SYS").json())
                response = self.client.get(route + "?page=1&pageSize=2&usedOnly=true&selectedId=23")
                self.assertEqual(200, response.status_code)
                self.assertEqual(2, len(response.json()["items"]))
                self.assertEqual(23, response.json()["selected"]["id"])
                self.assertNotIn("fixtureOnly", response.text)
                self.api_asset.get_downstream_systems_page.assert_called_with(
                    keyword=None, page="1", page_size="2", used_only=True, selected_id="23", profile="strict",
                )
        for path in ("systems?page=1", "downstream-systems?pageSize=3", "page?view=navigation",
                     "page?view=summary&includeSystemFacets=false", "EXAMPLE?view=reader"):
            with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "disabled"}):
                self.assertEqual(401, self.client.get(f"/api/api-assets/{path}").status_code)
        self.assertEqual(2, self.api_asset.get_downstream_systems_page.call_count)
        self.api_asset.get_assets_page.assert_not_called()
        self.api_asset.get_asset.assert_not_called()

    def test_anonymous_code_value_page_and_detail_redact_connection_credentials(self):
        connection_text = (
            "jdbc:postgresql://db_user:top-secret@127.0.0.1:5432/catalog"
            "?user=db_user&password=top-secret&sslmode=require"
        )
        code_value = {
            "id": "1",
            "code": "CONNECTION",
            "label": "Catalog connection",
            "description": f"Read from {connection_text}",
            "status": "enabled",
            "updatedAt": "",
        }
        self.manual_code_table.get_code_values_page.return_value = {
            "items": [code_value],
            "total": 1,
            "page": 1,
            "pageSize": 20,
            "stats": {"total": 1},
        }
        self.manual_code_table.get_code_value.return_value = code_value

        for profile in ("internal", "strict"):
            with self.subTest(profile=profile), patch.dict(
                os.environ, {"PUBLIC_CATALOG_PROFILE": profile}
            ):
                page = self.client.get(
                    "/api/manual-code-tables/1/items/page?page=1&pageSize=20"
                )
                detail = self.client.get("/api/manual-code-tables/1/items/1")

            for response in (page, detail):
                self.assertEqual(200, response.status_code, response.text)
                self.assertNotIn("top-secret", response.text)
                self.assertNotIn("db_user", response.text)
                self.assertNotIn("password", response.text.lower())

    def test_root_page_routes_do_not_shadow_valid_abbreviations(self):
        self.root.get_root_detail.side_effect = lambda abbr: {
            "abbr": abbr, "en": abbr, "cn": abbr, "cat": "业务", "desc": "",
        }
        self.root.get_roots_page.return_value = {
            "items": [
                {"abbr": "page", "en": "Page", "cn": "分页", "cat": "业务", "desc": ""},
                {"abbr": "abbreviations", "en": "Abbreviations", "cn": "缩写", "cat": "业务", "desc": ""},
            ],
            "total": 2, "page": 1, "pageSize": 20, "stats": {"total": 2},
        }
        self.root.get_root_abbreviations.return_value = ["abbreviations", "page"]

        for abbr in ("page", "abbreviations", "lookup"):
            with self.subTest(abbr=abbr):
                detail = self.client.get(f"/api/roots/{abbr}")
                self.assertEqual(200, detail.status_code, detail.text)
                self.assertEqual(abbr, detail.json()["data"]["abbr"])

        page = self.client.get("/api/roots/_page?page=1&pageSize=20")
        self.assertEqual(200, page.status_code, page.text)
        self.assertEqual(["page", "abbreviations"], [item["abbr"] for item in page.json()["items"]])
        abbreviations = self.client.get("/api/roots/_abbreviations")
        self.assertEqual(200, abbreviations.status_code, abbreviations.text)
        self.assertEqual(["abbreviations", "page"], abbreviations.json()["items"])

    def test_root_lookup_and_import_summary_keep_access_and_default_response(self):
        self.current_identity = None
        self.assertEqual(422, self.client.get("/api/roots/_lookup").status_code)
        self.root.lookup_roots.assert_not_called()
        self.root.lookup_roots.return_value = [{
            "abbr": "page", "en": "", "cn": "分页", "cat": "业务", "desc": "",
            "password": "private-fixture",
        }]
        response = self.client.get("/api/roots/_lookup?abbr=page")
        self.assertEqual(200, response.status_code, response.text)
        self.assertNotIn("private-fixture", response.text)
        self.assertEqual("page", response.json()["items"][0]["abbr"])

        payload = {"items": [{"abbr": "page", "cn": "分页", "cat": "业务"}]}
        path = "/api/roots/import"
        self.assertEqual(401, self.client.post(path + "?summary=true", json=payload).status_code)
        self.current_identity = Identity("catalog-reader", "no-permission", "No permission")
        self.assertEqual(403, self.client.post(path + "?summary=true", json=payload).status_code)
        self.root.import_roots.assert_not_called()
        self.current_identity = Identity("admin", "admin", "Admin")
        for suffix, summary in (("", False), ("?summary=true", True)):
            expected = {"inserted": 1, "updated": 0}
            if not summary:
                expected.update(payload)
            self.root.import_roots.return_value = expected
            response = self.client.post(path + suffix, json=payload)
            self.assertEqual(200, response.status_code, response.text)
            self.assertEqual(expected, response.json()["data"])
            self.root.import_roots.assert_called_with(payload, summary=summary)

    def test_anonymous_navigation_is_public_but_management_menu_is_filtered(self):
        response = self.client.get("/api/system/menus")
        self.assertEqual(200, response.status_code)
        self.assertEqual(["dwm"], [item["code"] for item in response.json()["items"]])
        self.system.get_menus.assert_called_once_with()

    def test_anonymous_detail_reads_complete_the_public_browse_chain(self):
        self.current_identity = None
        self.assets.get_asset_detail.return_value = {"name": "TABLE_1", "fields": []}
        self.assets.get_asset_fields.return_value = []
        self.assets.get_asset_ddl.return_value = {"ddl": "CREATE TABLE TABLE_1"}
        self.indicators.get_indicator_detail.return_value = {"id": "I1", "name": "Indicator"}
        self.root.get_root_detail.return_value = {"abbr": "ord", "cn": "订单", "cat": "业务", "en": "order"}
        self.report.get_report_detail.return_value = {"code": "R1", "name": "Report"}
        self.api_asset.get_asset.return_value = {"code": "API_1", "name": "API", "params": [], "responseFields": [], "relations": []}
        self.manual_code_table.get_table.return_value = {
            "id": "1", "tableCode": "DIM_ORDER", "tableName": "Orders", "style": "dim", "status": "enabled",
        }
        self.upstream.get_system_detail.return_value = {"id": "UP_1", "name": "Upstream", "unloadTimes": []}
        self.push.get_push_system_detail.return_value = {"id": "PUSH_1", "name": "Push", "jobs": []}
        self.lineage.get_subgraph.return_value = {"nodes": [], "edges": []}

        paths = (
            "/api/assets/tables/TABLE_1",
            "/api/assets/tables/TABLE_1/fields",
            "/api/assets/tables/TABLE_1/ddl",
            "/api/indicators/I1",
            "/api/roots/ord",
            "/api/reports/R1",
            "/api/api-assets/API_1",
            "/api/manual-code-tables/1",
            "/api/upstreams/systems/UP_1",
            "/api/push/systems/PUSH_1",
            "/api/lineage/subgraph",
        )
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(200, self.client.get(path).status_code)

    def test_anonymous_detail_responses_apply_required_redaction(self):
        self.current_identity = None
        self.api_asset.get_assets.return_value = [{
            "code": "ORDER_API",
            "name": "Orders",
            "method": "GET",
            "path": "/orders",
            "status": "enabled",
            "updatedBy": "admin",
            "params": [
                {"name": "Authorization", "in": "header", "example": "Bearer secret"},
                {"name": "orderId", "in": "query", "example": "100"},
            ],
            "responseFields": [{"name": "orderId", "example": "real-order"}],
            "relations": [],
        }]
        self.api_asset.get_asset.return_value = self.api_asset.get_assets.return_value[0]
        listed_api = self.client.get("/api/api-assets")
        detailed_api = self.client.get("/api/api-assets/ORDER_API")
        for response in (listed_api, detailed_api):
            self.assertEqual(200, response.status_code, response.text)
            text = response.text
            self.assertNotIn("updatedBy", text)
            self.assertNotIn("Authorization", text)
            self.assertNotIn("Bearer secret", text)
            self.assertNotIn('"example"', text)

        self.push.get_push_systems.return_value = [{
            "id": "PUSH_1",
            "name": "Public push",
            "host": "198.51.100.8",
            "port": 22,
            "account": "service-account",
            "auth": "secret",
            "downstreamContact": "Alice",
            "dataDeveloperContact": "Bob",
            "jobs": [{"id": "JOB_1", "cn": "Orders", "sourcePath": "/private", "fields": []}],
        }]
        self.push.get_push_system_detail.return_value = self.push.get_push_systems.return_value[0]
        for response in (
            self.client.get("/api/push/systems"),
            self.client.get("/api/push/systems/PUSH_1"),
        ):
            self.assertEqual(200, response.status_code, response.text)
            for value in ("service-account", "/private", "secret"):
                self.assertNotIn(value, response.text)
            # internal is the enterprise intranet profile: connection locators
            # and ordinary contacts are public, credentials are not.
            self.assertIn("198.51.100.8", response.text)
            self.assertIn("Alice", response.text)
            self.assertIn("Bob", response.text)

        self.manual_code_table.get_tables.return_value = [{
            "id": "1", "tableCode": "DIM_ORDER", "tableName": "Orders", "style": "dim",
            "status": "enabled", "createdBy": "admin", "updatedBy": "admin",
        }]
        manual = self.client.get("/api/manual-code-tables")
        self.assertEqual(200, manual.status_code)
        self.assertNotIn("createdBy", manual.text)
        self.assertNotIn("updatedBy", manual.text)

        self.report.get_reports.return_value = [{"code": "RPT_ORDER", "name": "Orders", "updatedBy": "admin"}]
        report = self.client.get("/api/reports")
        self.assertEqual(200, report.status_code)
        self.assertNotIn("updatedBy", report.text)

        self.lineage.get_subgraph.return_value = {
            "nodes": [{"name": "orders", "attributes": {"jdbcUrl": "opaque-connection-value"}}],
            "edges": [{"evidence": {"sourceRecordId": "private-record", "description": "https://internal.example/evidence"}, "diagnostics": [{"host": "198.51.100.2"}]}],
        }
        lineage = self.client.get("/api/lineage/subgraph")
        self.assertEqual(200, lineage.status_code)
        for value in ("private-record", "198.51.100.2"):
            self.assertNotIn(value, lineage.text)
        # internal keeps safe connection locators; internal paths and
        # diagnostics stay hidden.
        self.assertIn("jdbcUrl", lineage.text)

    def test_authenticated_user_keeps_existing_catalog_access(self):
        self.current_identity = Identity("catalog-reader", "normal", "Normal")
        for path in PUBLIC_READS:
            with self.subTest(path=path):
                self.assertEqual(200, self.client.get(path).status_code)
        self.assertEqual(
            {"dwm", "system", "disabled"},
            {item["code"] for item in self.client.get("/api/system/menus").json()["items"]},
        )

    def test_ordinary_push_reads_hide_connection_details_even_when_authenticated(self):
        self.current_identity = Identity("catalog-reader", "normal", "Normal")
        self.push.get_push_systems.return_value = [{
            "id": "PUSH_1",
            "name": "Push",
            "jobs": [{
                "id": "JOB_1",
                "cn": "Orders",
                "sourcePath": "/lakehouse/orders",
                "targetPath": "/oss/orders",
                "freqType": "T+1",
                "enabled": True,
            }],
        }]

        response = self.client.get("/api/push/systems")

        self.assertEqual(200, response.status_code, response.text)
        job = response.json()["items"][0]["jobs"][0]
        self.assertNotIn("sourcePath", job)
        self.assertNotIn("targetPath", job)

        self.push.get_push_system_admin_detail.return_value = {
            "id": "PUSH_1",
            "host": "198.51.100.10",
            "jobs": [{"id": "JOB_1", "sourcePath": "/lakehouse/orders", "targetPath": "/oss/orders"}],
        }
        admin_detail = self.client.get("/api/push/systems/PUSH_1/admin-detail")
        self.assertEqual(200, admin_detail.status_code, admin_detail.text)
        self.assertIn("/lakehouse/orders", admin_detail.text)
        self.assertIn("198.51.100.10", admin_detail.text)

    def test_anonymous_admin_reads_and_all_write_methods_remain_protected(self):
        self.current_identity = None
        for path in (
            "/api/system/users",
            "/api/system/users/page",
            "/api/system/roles",
            "/api/system/roles/page",
            "/api/system/menus/page",
            "/api/system/permissions",
            "/api/system/param-dicts",
            "/api/system/param-dicts/page",
            "/api/system/ai-llm-daily-quota",
            "/api/operation-logs",
            "/api/metadata/ingestions/ing-1",
            "/api/upstreams/systems/UPSTREAM/admin-detail",
            "/api/push/systems/PUSH/admin-detail",
        ):
            with self.subTest(method="GET", path=path):
                response = self.client.get(path)
                self.assertEqual(401, response.status_code, response.text)
                self.assertEqual("UNAUTHORIZED", response.json()["error"]["code"])

        for method, path in (
            ("POST", "/api/indicators"),
            ("PUT", "/api/indicators/I1"),
            ("PATCH", "/api/indicators/I1/status"),
            ("DELETE", "/api/indicators/I1"),
            ("POST", "/api/system/menus"),
            ("PUT", "/api/system/ai-llm-daily-quota"),
        ):
            with self.subTest(method=method, path=path):
                response = self.client.request(method, path, json={})
                self.assertEqual(401, response.status_code, response.text)
                self.assertEqual("UNAUTHORIZED", response.json()["error"]["code"])

        self.system.get_roles.assert_not_called()
        self.indicators.create_indicator.assert_not_called()

    def test_authenticated_missing_permission_is_denied_without_mutation(self):
        self.current_identity = Identity("catalog-reader", "no-permission", "No permission")
        self.assertEqual(200, self.client.get("/api/indicators").status_code)
        sensitive = self.client.get("/api/system/roles")
        self.assertEqual(403, sensitive.status_code)
        self.assertEqual("FORBIDDEN", sensitive.json()["error"]["code"])
        paged_sensitive = self.client.get("/api/system/roles/page?page=1&pageSize=20")
        self.assertEqual(403, paged_sensitive.status_code)
        self.assertEqual("FORBIDDEN", paged_sensitive.json()["error"]["code"])
        self.system.get_roles.assert_not_called()
        self.system.get_roles_page.assert_not_called()

        mutation = self.client.post("/api/indicators", json={"name": "blocked"})
        self.assertEqual(403, mutation.status_code)
        self.assertEqual("FORBIDDEN", mutation.json()["error"]["code"])
        self.indicators.create_indicator.assert_not_called()

    def test_api_asset_validation_details_keep_error_envelope_and_write_permission(self):
        payload = {
            "code": "ORDER_QUERY",
            "name": "订单查询",
            "method": "GET",
            "path": "/orders",
            "version": "v1",
            "systemId": 3,
            "type": "query",
            "status": "enabled",
            "ownerDept": "数据平台",
            "ownerName": "维护人",
            "maintainerName": "维护人",
            "description": "",
            "remark": "",
            "params": [],
            "responseFields": [],
            "relations": [],
        }
        self.current_identity = Identity("catalog-reader", "no-permission", "No permission")
        denied = self.client.post("/api/api-assets", json=payload)
        self.assertEqual(403, denied.status_code, denied.text)
        self.assertEqual("FORBIDDEN", denied.json()["error"]["code"])
        self.api_asset.create.assert_not_called()

        details = [{"field": "name", "message": "name is required"}]
        self.api_asset.create.side_effect = ApiAssetValidationError(
            "API asset validation failed", details
        )
        self.current_identity = Identity("admin", "admin", "Admin")
        response = self.client.post("/api/api-assets", json=payload)

        self.assertEqual(422, response.status_code, response.text)
        self.assertEqual(
            {
                "code": "API_ASSET_VALIDATION_FAILED",
                "message": "API asset validation failed",
                "details": details,
            },
            response.json()["error"],
        )
        self.api_asset.create.assert_called_once()

    def test_admin_can_read_sensitive_data_and_mutate_where_permitted(self):
        self.current_identity = Identity("admin", "admin", "Admin")
        self.assertEqual(200, self.client.get("/api/system/roles").status_code)
        self.assertEqual(201, self.client.post("/api/indicators", json={"name": "Indicator"}).status_code)
        self.indicators.create_indicator.assert_called_once()


if __name__ == "__main__":
    unittest.main()
