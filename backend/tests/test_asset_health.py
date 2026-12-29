"""Remediation scope, authorization, current audit bindings and list reconciliation."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.application import Identity
from backend.app.authorization.core import AuthorizationService
from backend.app.contracts.lineage_audit import Publication
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services import asset_health, lineage_audit
from backend.app.services.assets_service import assets_service
from backend.app.services.reconciliation import Access
from backend.tests import test_portal_readiness_reconciliation as fixtures

PAGES = {
    "data-warehouse": ("/api/assets/tables", {"summary": "1"}),
    "indicator": ("/api/indicators", {}),
    "report": ("/api/reports", {}),
    "apiAsset": ("/api/api-assets/page", {}),
}


class AssetHealthTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.PortalReadinessReconciliationTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.db = fixture.database
        self.identity = Identity("maintainer", "operator", "Operator")
        self.auth = AuthorizationService()
        self.client = TestClient(create_fastapi_app(
            identity_resolver=lambda _: self.identity, authorization_service_instance=self.auth,
        ))
        self.addCleanup(self.client.close)

    def script(self, sql):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript(sql)

    def get(self, path, **params):
        response = self.client.get(path, params=params)
        self.assertEqual(200, response.status_code, response.text[:256])
        return response.json()

    def risks(self):
        return self.get("/api/assets/3")["data"]["assetRisks"]

    def gaps(self):
        self.script("""
            UPDATE p_asset_table SET owner_name = ' ' WHERE asset_id IN (1, 3);
            UPDATE p_asset_table SET table_desc = NULL WHERE asset_id IN (2, 3);
            UPDATE p_indicator_item SET caliber_desc = ' ';
            UPDATE p_report_asset SET related_tables_json = ' [] ', related_indicators_json = '[]';
            DELETE FROM p_api_relation;
        """)

    def test_each_page_reconciles_and_never_returns_disabled_or_deleted_rows(self):
        self.gaps()
        self.script("""
            UPDATE p_asset_table SET is_deleted='Y' WHERE asset_id=1;
            UPDATE p_indicator_item SET is_deleted='Y' WHERE indicator_pk=1;
            UPDATE p_report_asset SET status_code='disabled' WHERE report_pk=1;
        """)
        for profile in ("strict", "disabled"):
            for role in ("maintainer", "admin"):
                self.identity = Identity(role, "operator")
                with patch.dict(os.environ, PUBLIC_CATALOG_PROFILE=profile):
                    for module, (path, extra) in PAGES.items():
                        with self.subTest(profile=profile, role=role, module=module):
                            item = self.get("/api/portal/readiness", module=module)["data"]
                            missing = item["denominator"] - item["numerator"]
                            self.assertGreater(missing, 0)
                            params = dict(extra, pageSize=1, readiness="incomplete")
                            first = self.get(path, page=1, **params)
                            self.assertEqual(missing, first["total"])
                            self.assertEqual(1, len(first["items"]))
                            last = self.get(path, page=9999, **params)
                            if module == "apiAsset":
                                # The existing API list clamps an out-of-range page to the last page.
                                self.assertEqual((missing, missing, 1), (last["total"], last["page"], len(last["items"])))
                            else:
                                self.assertEqual((missing, []), (last["total"], last["items"]))
                            empty = self.get(path, page=1, keyword="no_such_item_99999", **params)
                            self.assertEqual((0, []), (empty["total"], empty["items"]))
                            compatibility = path.removesuffix("/page")
                            items = self.get(compatibility, readiness="incomplete")["items"]
                            self.assertEqual(missing, len(items))
                            self.assertEqual(422, self.client.get(path, params={"readiness":"all"}).status_code)
        self.assertEqual(2, self.get("/api/assets/tables", summary=1, readiness="incomplete")["total"])
        self.script("UPDATE p_asset_table SET owner_name='team', table_desc='documented' WHERE asset_id=3;")
        self.assertEqual(1, self.get("/api/assets/tables", summary=1, readiness="incomplete")["total"])

    def test_whitespace_reconciles_sidebar_drilldown_and_risk_rules(self):
        blank = "\t\u3000\r\n\u00a0"
        self.script(f"""
            UPDATE p_asset_table SET owner_name='team', table_desc='documented';
            UPDATE p_asset_table SET owner_name='{blank}', table_desc='{blank}', source_key='{blank}',
                layer_code='{blank}', domain_code='{blank}' WHERE asset_id=3;
            UPDATE p_asset_field SET field_desc='{blank}' WHERE asset_id=3;
            UPDATE p_indicator_item SET caliber_desc='{blank}';
            UPDATE p_report_asset SET related_tables_json='\t[ \n ]\r', related_indicators_json='[]';
            UPDATE p_root_item SET root_desc='{blank}';
            UPDATE p_push_job SET job_desc='{blank}';
            UPDATE p_field_mapping_field SET target_field_name='{blank}';
        """)
        for module in ("data-warehouse", "indicator", "report", "root", "push", "mapping"):
            with self.subTest(module=module):
                counts = self.get("/api/portal/readiness", module=module)["data"]
                self.assertGreater(counts["denominator"], 0)
                missing = counts["denominator"] - counts["numerator"]
                self.assertEqual(1 if module == "data-warehouse" else counts["denominator"], missing)
                if module in PAGES:
                    path, params = PAGES[module]
                    self.assertEqual(missing, self.get(path, readiness="incomplete", page=1, pageSize=10, **params)["total"])
        codes = {r["rule_code"] for r in self.risks()}
        self.assertTrue({"MISSING_OWNER", "MISSING_DESCRIPTION", "FIELD_DESCRIPTION_GAPS"} <= codes)
        self.assertFalse({"MISSING_LAYER", "MISSING_DOMAIN"} & codes)
        self.script(f"""UPDATE p_asset_table SET owner_name='{blank}team', table_desc='doc{blank}',
                       source_key='live' WHERE asset_id=3;""")
        self.assertEqual(0, self.get("/api/assets/tables", summary=1, readiness="incomplete")["total"])
        codes = {r["rule_code"] for r in self.risks()}
        self.assertFalse({"MISSING_OWNER", "MISSING_DESCRIPTION"} & codes)
        self.assertTrue({"MISSING_LAYER", "MISSING_DOMAIN"} <= codes)

    def test_guest_and_stale_roles_cannot_infer_gaps(self):
        self.gaps()
        self.script("UPDATE p_asset_table SET owner_name='private-owner' WHERE asset_id=3;")
        for identity in (None, Identity("unassigned", "revoked")):
            self.identity = identity
            for profile in ("strict", "disabled"):
                with patch.dict(os.environ, PUBLIC_CATALOG_PROFILE=profile):
                    for path, _ in PAGES.values():
                        response = self.client.get(path, params={"readiness":"incomplete"})
                        self.assertIn(response.status_code, (401, 403))
                    for path in ("/api/assets/3", "/api/assets/tables/DWD_TRADE_ORDER"):
                        response = self.client.get(path)
                        if profile == "disabled":
                            self.assertIn(response.status_code, (401, 403))
                        else:
                            self.assertEqual([], response.json()["data"]["assetRisks"])
                            self.assertNotIn("private-owner", response.text)

    def test_governance_and_active_fields_use_stored_values_and_have_constant_cardinality(self):
        self.assertEqual("unknown", asset_health.metadata_state({}, "owner_name"))
        self.assertEqual("unauthorized", asset_health.metadata_state({}, "owner_name", permitted=False))
        self.assertEqual("not_applicable", asset_health.metadata_state({"source_key":None, "layer_code":None}, "layer_code"))
        self.script("""
            UPDATE p_asset_table SET owner_name=' ', table_desc=NULL, layer_code=NULL, domain_code=NULL WHERE asset_id=3;
            UPDATE p_asset_field SET field_desc=' ', field_cn_name=NULL WHERE asset_id=3;
            UPDATE p_asset_field SET is_deleted='Y' WHERE field_id=(SELECT min(field_id) FROM p_asset_field WHERE asset_id=3);
        """)
        detail = self.get("/api/assets/tables/DWD_TRADE_ORDER")["data"]
        risks = self.risks()
        self.assertEqual(detail["assetRisks"], risks)
        self.assertEqual({"MISSING_OWNER","MISSING_DESCRIPTION","FIELD_DESCRIPTION_GAPS"},
                         {r["rule_code"] for r in risks if r["rule_code"] != "DELETED_FIELD_REFERENCE"})
        self.assertEqual([len(detail["fields"])], [r["count"] for r in risks if r["rule_code"] == "FIELD_DESCRIPTION_GAPS"])
        self.script("UPDATE p_asset_table SET source_key='demo' WHERE asset_id=3;")
        self.assertTrue({"MISSING_LAYER","MISSING_DOMAIN"} <= {r["rule_code"] for r in self.risks()})
        self.script("UPDATE p_menu SET is_active='N' WHERE menu_code='dwm';")
        self.assertEqual([], self.risks())
        self.assertEqual(403, self.client.get("/api/assets/tables?readiness=incomplete").status_code)

    def test_broken_enabled_result_and_source_are_deduplicated_and_scoped(self):
        self.script("""
            UPDATE p_indicator_item SET status_code='disabled';
            UPDATE p_indicator_item SET status_code='enabled', source_asset_id=3,
              result_field_id=(SELECT min(field_id) FROM p_asset_field WHERE asset_id=3) WHERE indicator_pk=1;
            UPDATE p_asset_field SET is_deleted='Y' WHERE field_id=(SELECT result_field_id FROM p_indicator_item WHERE indicator_pk=1);
            INSERT INTO p_indicator_source (source_pk,indicator_pk,source_asset_id,source_field_id,source_order,
              is_deleted,created_by,updated_by)
              SELECT 9999,1,3,result_field_id,99,'N','demo','demo' FROM p_indicator_item WHERE indicator_pk=1;
        """)
        def broken():
            return [r["count"] for r in self.risks() if r["rule_code"] == "DELETED_FIELD_REFERENCE"]
        self.assertEqual([1], broken())
        self.script("UPDATE p_indicator_item SET result_field_id=NULL WHERE indicator_pk=1;")
        self.assertEqual([1], broken())
        self.script("UPDATE p_indicator_source SET is_deleted='Y' WHERE source_pk=9999;")
        self.assertEqual([], broken())
        self.script("UPDATE p_indicator_source SET is_deleted='N' WHERE source_pk=9999; UPDATE p_indicator_item SET status_code='disabled';")
        self.assertEqual([], broken())
        self.script("UPDATE p_indicator_item SET status_code='enabled' WHERE indicator_pk=1; UPDATE p_menu SET is_active='N' WHERE menu_code='indicator';")
        self.assertEqual([], broken())

    def test_current_active_audit_requires_binding_permission_and_public_flags(self):
        fixture = json.loads((Path(__file__).resolve().parents[2] / "examples/metadata_ingestion/retail-audit.json").read_text())
        open_key = next(r["stable_key"] for r in fixture["package"]["rows"]
                        if r["target_table"] == "DWD.DWD_TRADE_ORDER" and r["disposition"] == "OPEN")
        fixture["public_facts"] = [open_key]
        def facts():
            return [r for r in self.risks() if r["risk_source"] == "code_audit"]
        self.assertEqual([], facts())
        lineage_audit.publish(Publication.model_validate(fixture))
        for role in ("admin", "maintainer"):
            self.identity = Identity(role, "operator")
            visible = facts()
            self.assertEqual([open_key], [r["risk_id"] for r in visible])
            self.assertFalse(any(k in visible[0] for k in ("program", "evidence", "detail_json", "locator")))
        with patch.dict(os.environ, PUBLIC_CATALOG_PROFILE="strict"):
            self.identity = None
            self.assertEqual([], self.risks())
        self.identity = Identity("admin", "operator")
        for permissions, profile in ((["asset:read"], "internal"), (["asset:read","lineage:read"], "strict")):
            result = assets_service.get_asset_detail_by_id(3, viewer=Access(frozenset(permissions), True, profile))
            self.assertFalse(any(r["risk_source"] == "code_audit" for r in result["assetRisks"]))
        self.script("UPDATE p_audit_fact SET disposition='RESOLVED' WHERE is_public='Y';")
        self.assertEqual([], facts())
        self.script("UPDATE p_audit_fact SET disposition='OPEN' WHERE is_public='Y'; UPDATE p_audit_batch SET catalog_visible='N';")
        self.assertEqual([], facts())
        self.script("UPDATE p_audit_batch SET catalog_visible='Y'; UPDATE p_asset_table SET schema_name='changed' WHERE asset_id=3;")
        self.assertEqual([], facts())
        self.script("""UPDATE p_asset_table SET schema_name='dwd' WHERE asset_id=3;
            UPDATE p_audit_fact SET detail_json='{"asset_id":2}' WHERE is_public='Y';""")
        self.assertEqual([], facts())
        self.script("""UPDATE p_audit_fact SET detail_json='{"asset_id":3}' WHERE is_public='Y';
            UPDATE p_audit_batch SET header_json='{"snapshot":{"state":"INACTIVE"}}';""")
        self.assertEqual([], facts())

    def test_optional_check_failure_does_not_block_fields_or_ddl(self):
        expected = self.get("/api/assets/3")["data"]["fields"]
        self.assertTrue(expected)
        with patch.object(asset_health, "_field_gaps", side_effect=RuntimeError("synthetic marker")):
            with self.assertLogs(asset_health.LOGGER, level="WARNING") as logs:
                actual = self.get("/api/assets/3")["data"]
                self.assertNotIn("synthetic marker", str(logs.output))
            self.assertEqual(expected, actual["fields"])
            self.assertEqual([], actual["assetRisks"])
            self.assertTrue(self.get("/api/assets/3/ddl")["data"])
        self.gaps()
        with patch.object(asset_health, "_open_facts", side_effect=RuntimeError("offline")):
            self.assertIn("MISSING_OWNER", {r["rule_code"] for r in self.risks()})
