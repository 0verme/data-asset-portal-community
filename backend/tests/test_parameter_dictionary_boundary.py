"""Exercise P2 through the real routers, RBAC, audit, and database adapter."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import insert, select

from backend.app.application import Identity
from backend.app.authorization.repository import DatabaseAuthorizationRepository
from backend.app.db.core import execute_core, fetch_all_core
from backend.app.db.tables import admin_user, code_category, code_item, manual_code_table
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.assets_service import AssetsService
from backend.app.services.branding_service import BrandingService
from backend.app.services.common_code_service import common_code_service
from backend.app.services.field_mapping_service import FieldMappingService
from backend.app.services.indicator_service import IndicatorService
from backend.app.services.manual_code_table_service import ManualCodeTableService
from backend.app.services.operation_log_service import operation_log_service
from backend.app.services.report_service import ReportService
from backend.app.services.search_hot_keyword_service import SearchHotKeywordService
from backend.app.services.system_management_service import SystemManagementService

SYSTEM = "/api/system/param-dicts"
MANUAL = "/api/manual-code-tables"
FIXTURE = "p2-fixture"


class ParameterDictionaryBoundaryTests(unittest.TestCase):
    def setUp(self):
        # An optional profile must be a fresh, dedicated disposable database.
        self.profile = os.environ.get("DAP_P2_TEST_PROFILE", "p2_sqlite")
        config = os.environ.get("DAP_P2_TEST_CONFIG")
        if not config:
            root = Path(self.enterContext(tempfile.TemporaryDirectory()))
            config = str(root / "database.json")
            Path(config).write_text(json.dumps({
                "profiles": {self.profile: {"type": "sqlite", "database": str(root / "dap.sqlite")}}
            }))
            migrate = Path(__file__).resolve().parents[1] / "scripts/schema_migrate.py"
            subprocess.run(
                [sys.executable, str(migrate), "apply", "--profile", self.profile, "--config", config],
                check=True, capture_output=True, text=True,
            )
        self.enterContext(patch.dict(os.environ, {
            "ASSET_DB_PROFILE": self.profile, "ASSET_DB_CONFIG_PATH": config,
        }))
        # Ingestion and routers reuse audit and dictionary instances created at import time.
        for service in (operation_log_service, common_code_service):
            self.enterContext(patch.object(service, "_db_profile", self.profile))
        common_code_service.invalidate()
        self.addCleanup(common_code_service.invalidate)
        for number, role in enumerate(("admin", "maintainer"), start=910001):
            self.insert(admin_user, id=number, username=f"p2-{role}", password_hash=FIXTURE,
                        display_name=role, status="ACTIVE", role=role)
        for number, code in enumerate(("ORDER_STATUS", "UPSTREAM_DEPT", "REPORT_TYPE", "P2_CUSTOM"), start=910001):
            self.insert(code_category, category_id=number, category_code=code, category_name=code,
                        display_order=7, is_active="Y", created_by=FIXTURE, updated_by=FIXTURE)
        for number, code in enumerate(("ORDER_STATUS", "REPORT_TYPE", "P2_MANUAL", "P2_CUSTOM"), start=910001):
            self.insert(manual_code_table, table_id=number, table_code=code, table_name=code,
                        table_style="enum", status_code="enabled", created_by=FIXTURE, updated_by=FIXTURE)
        for number, code in enumerate(
            ("ORDER_STATUS", "REPORT_TYPE", "P2_CUSTOM", "REPORT_DATA_TIMELINESS", "UPSTREAM_DEPT", "P2_ORPHAN"),
            start=910001,
        ):
            self.insert(code_item, item_id=number, category_code=code, item_code="004",
                        item_name="原始标签", item_value="初始合成部门" if code == "UPSTREAM_DEPT" else "00a",
                        item_desc="fixture", ext_json='{"fixture": true}',
                        display_order=19, is_active="Y", remark="保留", created_by=FIXTURE, updated_by=FIXTURE)
        app = create_fastapi_app(
            identity_resolver=lambda request: (
                Identity(role=role, user=f"p2-{role}", name=role)
                if (role := request.headers.get("x-fixture-role")) else None
            ),
            authorization_repository_instance=DatabaseAuthorizationRepository(),
            # Create these services after selecting the fixture database.
            assets_service_instance=AssetsService(),
            branding_service_instance=BrandingService(),
            field_mapping_service_instance=FieldMappingService(),
            indicator_service_instance=IndicatorService(),
            manual_code_table_service_instance=ManualCodeTableService(),
            report_service_instance=ReportService(),
            search_hot_keyword_service_instance=SearchHotKeywordService(),
            system_management_service_instance=SystemManagementService(),
        )
        self.client = self.enterContext(TestClient(app))
        self.client.headers["x-fixture-role"] = "admin"

    def insert(self, table, **values):
        execute_core(self.profile, insert(table).values(**values))

    def rows(self, table):
        return fetch_all_core(self.profile, select(table).order_by(*table.primary_key.columns))[1]

    def request(self, method, endpoint, expected, **kwargs):
        response = self.client.request(method, endpoint, **kwargs)
        self.assertEqual(expected, response.status_code, response.text)
        return response.json() if response.content else None

    def test_boundary_legacy_projection_permissions_and_cache(self):
        before = {table.name: self.rows(table) for table in (code_category, code_item, manual_code_table)}
        categories = self.request("GET", f"{SYSTEM}/categories?portalOnly=true", 200)["items"]
        categories = {category["code"]: category for category in categories}
        self.assertNotIn("ORDER_STATUS", categories)
        self.assertNotIn("P2_CUSTOM", categories)
        self.assertNotIn("AI_LLM_QUOTA_CONFIG", categories)
        self.assertFalse(categories["PUSH_PROTOCOL"]["configured"])
        self.assertTrue(categories["REPORT_TYPE"]["readOnlyReason"])
        self.assertTrue(categories["REPORT_DATA_TIMELINESS"]["readOnlyReason"])
        self.assertIn("报表管理", categories["UPSTREAM_DEPT"]["usage"])
        page = self.request("GET", f"{SYSTEM}/page?portalOnly=true&categoryCode=ORDER_STATUS", 200)
        self.assertEqual(0, page["total"])
        legacy = self.request("GET", f"{SYSTEM}?categoryCode=ORDER_STATUS", 200)["items"]
        self.assertEqual(("910001", "004", "00a"), (legacy[0]["id"], legacy[0]["code"], legacy[0]["value"]))
        order_path = f"{MANUAL}/910001/items"
        order = self.request("GET", f"{order_path}/page", 200)["items"]
        self.assertEqual(("910001", "004"), (order[0]["id"], order[0]["code"]))

        portal = {"categoryCode": "UPSTREAM_DEPT", "code": "FIXTURE", "name": "演示部门",
                  "value": "演示部门", "status": "enabled"}
        business = {"code": "FIXTURE", "label": "业务参考", "status": "enabled"}
        maintainer = {"x-fixture-role": "maintainer"}
        self.request("POST", SYSTEM, 403, headers=maintainer, json=portal)
        self.request("GET", f"{SYSTEM}/categories?portalOnly=true", 403, headers=maintainer)
        self.request("POST", SYSTEM, 401, headers={"x-fixture-role": ""}, json=portal)
        self.request("POST", order_path, 422, headers=maintainer, json=business)
        for category in ("ORDER_STATUS", "REPORT_TYPE", "P2_CUSTOM", "REPORT_DATA_TIMELINESS", "RAG_SEARCH_CONFIG"):
            self.request("POST", SYSTEM, 422, json={**portal, "categoryCode": category})
            self.request("PATCH", f"{SYSTEM}/categories/{category}/status", 422, json={"status": "disabled"})
        for item_id in (910001, 910002, 910003, 910004, 910006):
            self.request("PUT", f"{SYSTEM}/{item_id}", 422, json=portal)
            self.request("PATCH", f"{SYSTEM}/{item_id}/status", 422, json={"status": "disabled"})
            self.request("DELETE", f"{SYSTEM}/{item_id}", 422)
        for table_id, item_id in ((910001, 910001), (910002, 910002), (910004, 910003)):
            path = f"{MANUAL}/{table_id}/items"
            self.request("POST", path, 422, json=business)
            self.request("PUT", f"{path}/{item_id}", 422, json=business)
            self.request("PATCH", f"{path}/{item_id}/status", 422, json={"status": "disabled"})
            self.request("DELETE", f"{path}/{item_id}", 422)

        for code in ("UPSTREAM_DEPT", "PUSH_PROTOCOL", "P2_ORPHAN", "SITE_BRANDING_CONFIG"):
            header = {"tableCode": code, "tableName": code, "style": "enum"}
            self.request("POST", MANUAL, 422, json=header)
            self.request("PUT", f"{MANUAL}/910003", 422, json=header)
        for table in (code_category, code_item, manual_code_table):
            self.assertEqual(before[table.name], self.rows(table), table.name)

        option_endpoints = ("/api/upstreams/options", "/api/push/options", "/api/reports/options")
        def option_values():
            return [self.request("GET", path, 200) for path in option_endpoints]

        config_endpoints = (
            "/api/system/rag-search-config", "/api/system/ai-llm-daily-quota",
            "/api/system/branding-config", "/api/system/search-hot-keywords/groups",
        )
        configs = [self.request("GET", path, 200) for path in config_endpoints]
        original_options = option_values()
        self.assertTrue(all("初始合成部门" in str(options) for options in original_options))
        manual_path = f"{MANUAL}/910003/items"
        created = self.request("POST", manual_path, 201, headers=maintainer, json=business)["data"]
        self.request("PUT", f"{manual_path}/{created['id']}", 200, json={**business, "label": "业务更新"})
        self.request("PATCH", f"{manual_path}/{created['id']}/status", 200, json={"status": "disabled"})
        self.assertEqual(original_options, option_values())
        self.assertEqual(order, self.request("GET", f"{order_path}/page", 200)["items"])

        portal_id = self.request("POST", SYSTEM, 201, json=portal)["data"]["id"]
        self.assertTrue(all("演示部门" in str(options) for options in option_values()))
        self.request("PUT", f"{SYSTEM}/{portal_id}", 422, json={**portal, "categoryCode": "ORDER_STATUS"})
        self.request("PATCH", f"{SYSTEM}/{portal_id}/status", 200, json={"status": "disabled"})
        self.assertEqual(original_options, option_values())
        self.request("PATCH", f"{SYSTEM}/categories/UPSTREAM_DEPT/status", 200, json={"status": "disabled"})
        self.assertTrue(all("初始合成部门" not in str(options) for options in option_values()))
        self.request("PATCH", f"{SYSTEM}/categories/UPSTREAM_DEPT/status", 200, json={"status": "enabled"})
        self.assertEqual(original_options, option_values())
        self.request("DELETE", f"{SYSTEM}/{portal_id}", 200)
        self.assertEqual(order, self.request("GET", f"{order_path}/page", 200)["items"])
        self.request("DELETE", f"{manual_path}/{created['id']}", 204)

        protocol = {**portal, "categoryCode": "PUSH_PROTOCOL", "name": "演示协议", "value": "P2_FIXTURE_HTTPS"}
        self.request("POST", SYSTEM, 201, json=protocol)
        self.assertIn("P2_FIXTURE_HTTPS", str(self.request("GET", "/api/push/options", 200)))
        self.request("POST", SYSTEM, 409, json=protocol)
        self.assertEqual(1, sum(row[1] == "PUSH_PROTOCOL" for row in self.rows(code_category)))
        for path, config in zip(config_endpoints, configs, strict=True):
            self.assertEqual(config, self.request("GET", path, 200))
        self.request("GET", "/api/indicators/dimensions", 200)
