"""Change-assessment contract tests using the persistent reader and real ingestion."""

from contextlib import closing
import concurrent.futures
import json
import os
import sqlite3
import unittest
from threading import Event
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.contracts.metadata_ingestion import LineageMetadataIngestionRequest
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.lineage_impact_catalog import ImpactReader
from backend.tests import test_metadata_ingestion
from demo.seed_sqlite import seed

GOLDEN = (
    Path(__file__).resolve().parents[2]
    / "examples/metadata_ingestion/toolkit-business-facts.golden.json"
)


def retail_fixture():
    """Independent synthetic facts bound to the publicly shipped catalog IDs."""
    payload = json.loads(GOLDEN.read_text())
    payload["collector"] = {"name": "impact-acceptance", "version": "1"}
    payload["snapshot"]["externalSnapshotId"] = "impact-retail-v1"
    attrs = {"environment": "DEMO", "sourceProfile": "fixture"}
    tables = [
        (3, "dwd", "DWD_TRADE_ORDER", "统一订单明细"),
        (12, "dwm", "DWM_TRADE_ORDER_DETAIL_DI", "订单明细加工"),
        (13, "dwm", "DWM_STORE_DAILY_STAT_1D", "门店日统计"),
        (22, "dws", "DWS_TRADE_SALES_STAT_1D", "全渠道销售日汇总"),
    ]
    nodes = [
        {
            "externalId": str(pk),
            "name": name,
            "displayName": title,
            "type": "table",
            "schema": schema,
            "attributes": {**attrs, "layer": schema.upper(), "displayName": title, "assetId": pk},
        }
        for pk, schema, name, title in tables
    ]
    nodes += [
        {"externalId": code, "type": "task", "name": code, "attributes": attrs}
        for code in ("BUILD_ORDERS", "ROLLUP_SALES")
    ]
    nodes.append(
        {
            "externalId": "push-bi",
            "type": "push_job",
            "name": "BI output",
            "attributes": {**attrs, "jobCode": "JOB_BI_01", "systemCode": "DEMO_BI"},
        }
    )
    edges = []
    for src, dst, job in [
        ("3", "12", "BUILD_ORDERS"),
        ("3", "13", "BUILD_ORDERS"),
        ("12", "22", "ROLLUP_SALES"),
        ("13", "22", "ROLLUP_SALES"),
        ("3", "12", "ROLLUP_SALES"),
        ("22", "3", "ROLLUP_SALES"),
        ("3", "3", "BUILD_ORDERS"),
    ]:
        edges.append(
            {
                "externalId": f"fact/{src}/{job}/{dst}",
                "sourceId": src,
                "targetId": dst,
                "type": "business_fact_v1",
                "confidence": "unknown",
                "evidence": {"type": "business_fact_program", "sourceRecordId": job},
            }
        )
    edges.append(
        {
            "externalId": "reg/push/bi",
            "sourceId": "22",
            "targetId": "push-bi",
            "type": "push",
            "confidence": "unknown",
            "evidence": {"type": "push_registration"},
        }
    )
    payload.update(nodes=nodes, edges=edges)
    return payload


class ImpactTests(unittest.TestCase):
    def setUp(self):
        self.db = test_metadata_ingestion.MetadataSqlitePersistenceTests()
        self.addCleanup(self.db.doCleanups)
        self.db.setUp()
        seed(self.db.database)
        self.client = TestClient(create_fastapi_app())
        self.addCleanup(self.client.close)
        self.env = patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "internal"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def sql(self, stmt, params=()):
        with closing(sqlite3.connect(self.db.database)) as db, db:
            db.execute(stmt, params)

    def publish(self, data):
        self.db.service.ingest_lineage(LineageMetadataIngestionRequest.model_validate(data))

    def query(self, root, **opts):
        response = self.client.get("/api/lineage/impact", params={"rootId": root, **opts})
        self.assertEqual(200, response.status_code, response.text)
        return response.json()["data"]

    def test_pairing_terminal_and_snapshot_precondition(self):
        self.publish(json.loads(GOLDEN.read_text()))
        a = self.query("table:DEMO:DEMO.A", depth=1, maxNodes=2)
        self.assertEqual(["X"], [n["name"] for n in a["assets"][1:]])
        self.assertEqual(["Y"], [n["name"] for n in self.query("table:DEMO:DEMO.B")["assets"][1:]])
        self.assertTrue(a["tableCountsComplete"])
        self.assertFalse(a["truncated"])
        self.assertEqual("unknown", a["paths"][0]["evidence"][0]["confidence"])
        self.assertEqual(0, self.query("table:DEMO:DEMO.X")["summary"]["direct"])
        self.assertEqual(["maxNodes"], self.query("table:DEMO:DEMO.A", maxNodes=1)["reasons"])
        self.assertEqual(["depth"], self.query("table:DEMO:DEMO.A", depth=0)["reasons"])
        old = a["snapshot"]["id"]
        self.publish(retail_fixture())
        params = {"rootId": "3", "snapshotId": old}
        self.assertEqual(409, self.client.get("/api/lineage/impact", params=params).status_code)
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda r: self.query(r)["root"]["id"], ["3", "12", "3", "13"]))
        self.assertEqual(["table/3", "table/12", "table/3", "table/13"], results)

    def test_consumers_diamond_cycle_and_multiple_evidence(self):
        self.publish(retail_fixture())
        data = self.query("3", maxNodes=300)
        s = data["summary"]
        self.assertEqual((2, 1, 2), (s["direct"], s["indirect"], s["maxDepth"]))
        self.assertFalse(data["truncated"])
        self.assertFalse(data["tableCountsComplete"])
        self.assertEqual("local", data["coverage"])
        self.assertEqual({"DWM": 2, "DWS": 1}, s["layers"])
        self.assertTrue(all(c["count"] for c in s["consumers"].values()), s)
        push = next(asset for asset in data["assets"] if asset["kind"] == "push")
        self.assertEqual((push["id"], push["name"], push["detail"]),
                         ("push/10", "JOB_BI_01", "/push/DEMO_BI/JOB_BI_01"))
        self.assertEqual(len(set(data["items"])), len(data["items"]))
        paths = {p["target"]: p for p in data["paths"]}
        self.assertEqual(2, len(paths["table/12"]["evidence"]))
        self.assertEqual("report_table", paths["report/RPT_RETAIL_DAILY"]["evidence"][0]["kind"])
        self.sql(
            "UPDATE p_report_asset SET related_tables_json='[]' WHERE report_code='RPT_RETAIL_DAILY'"
        )
        filtered = self.query("3", assetType="report")
        self.assertTrue(all(k.startswith("report/") for k in filtered["items"]))
        via = next(p for p in filtered["paths"] if p["target"] == "report/RPT_RETAIL_DAILY")
        self.assertEqual("report_indicator", via["evidence"][0]["kind"])
        self.assertNotIn(data["root"]["id"], data["items"])

    def test_catalog_codes_named_new_link_to_stored_details(self):
        self.publish(retail_fixture())
        self.sql("UPDATE p_report_asset SET report_code='new' WHERE report_code='RPT_RETAIL_DAILY'")
        self.sql("UPDATE p_indicator_item SET indicator_id='new' WHERE indicator_id='ORD00001'")
        data = self.query("3", maxNodes=300)
        links = {row["id"]: row["detail"] for row in data["assets"]}
        self.assertEqual(links["indicator/new"], "/indicator-maintenance/%6Eew")
        self.assertEqual(links["report/new"], "/report-assets/%6Eew")
        self.assertEqual(links["indicator/ORD00003"], "/indicator-maintenance/ORD00003")

    def test_indicator_catalog_budget_propagates_to_report_witnesses(self):
        payload = retail_fixture()
        payload["edges"] = [e for e in payload["edges"] if (e["sourceId"], e["targetId"]) == ("3", "12")]
        self.publish(payload)
        with closing(sqlite3.connect(self.db.database)) as db, db:
            db.execute("UPDATE p_indicator_item SET is_deleted='Y'")
            db.execute(
                "UPDATE p_report_asset SET related_tables_json='[]', related_indicators_json='[]'"
            )
            db.executemany(
                """INSERT INTO p_indicator_item (indicator_pk,indicator_id,indicator_name,dimension_code,
                       status_code,registrar_name,registered_date) VALUES (?,?,?,'test','enabled','test','2026-01-01')""",
                [(9000 + i, f"B{i:02}", f"Budget {i}") for i in range(65)],
            )
            db.executemany(
                "INSERT INTO p_indicator_source (indicator_pk,source_asset_id) VALUES (?,12)",
                [(9000 + i,) for i in range(65)],
            )
            db.execute(
                "UPDATE p_report_asset SET related_indicators_json=? WHERE report_code='RPT_STORE_WEEKLY'",
                (json.dumps([{"indicatorId": "B64"}]),),
            )

        # maxNodes=16 gives a 64-row catalog budget. Only B64 links to the report.
        result = self.query("3", maxNodes=16)
        summary = result["summary"]["consumers"]
        self.assertIn("catalogBudget", result["reasons"])
        self.assertEqual("partial", summary["indicator"]["status"])
        self.assertEqual({"status": "partial", "count": None}, summary["report"])
        self.assertNotIn("report/RPT_STORE_WEEKLY", result["items"])

        self.sql(
            "UPDATE p_report_asset SET related_tables_json=? WHERE report_code='RPT_RETAIL_DAILY'",
            (json.dumps([{"assetId": 3}]),),
        )
        result = self.query("3", maxNodes=16)
        self.assertEqual({"status": "partial", "count": 1}, result["summary"]["consumers"]["report"])
        direct = next(p for p in result["paths"] if p["target"] == "report/RPT_RETAIL_DAILY")
        self.assertEqual(("table/3", "report_table"), (direct["source"], direct["evidence"][0]["kind"]))

        # 20 nodes can read all 65 indicators, but cannot display all their witnesses.
        limited = self.query("3", maxNodes=20)
        self.assertEqual(["maxNodes"], limited["reasons"])
        self.assertEqual({"status": "partial", "count": 1}, limited["summary"]["consumers"]["report"])
        self.assertEqual("partial", limited["summary"]["consumers"]["indicator"]["status"])

        complete = self.query("3", maxNodes=100)
        self.assertFalse(complete["truncated"])
        counts = complete["summary"]["consumers"]
        self.assertEqual({"status": "registered", "count": 65}, counts["indicator"])
        self.assertEqual({"status": "registered", "count": 2}, counts["report"])
        steps = {p["target"]: p for p in complete["paths"]}
        self.assertEqual("table/3", steps["report/RPT_RETAIL_DAILY"]["source"])
        self.assertEqual("indicator/B64", steps["report/RPT_STORE_WEEKLY"]["source"])
        self.assertEqual("table/12", steps["indicator/B64"]["source"])

        self.sql("UPDATE p_menu SET is_active='N' WHERE menu_code='indicator'")
        hidden = self.query("3", maxNodes=16)
        counts = hidden["summary"]["consumers"]
        self.assertEqual({"status": "restricted", "count": None}, counts["indicator"])
        self.assertEqual({"status": "partial", "count": 1}, counts["report"])
        self.assertNotIn("B64", json.dumps(hidden))
        self.sql("UPDATE p_menu SET is_active='N' WHERE menu_code='report'")
        self.assertEqual(
            {"status": "restricted", "count": None}, self.query("3")["summary"]["consumers"]["report"]
        )

    def test_omitted_tables_and_consumers_cannot_certify_empty_registries(self):
        self.publish(retail_fixture())
        # All four types have known candidates in the full traversal.
        full = self.query("3")["summary"]["consumers"]
        self.assertTrue(all(summary["count"] for summary in full.values()))
        limited = self.query("3", maxNodes=4)
        self.assertEqual(["maxNodes"], limited["reasons"])
        for summary in limited["summary"]["consumers"].values():
            self.assertEqual({"status": "partial", "count": None}, summary)
        shallow = self.query("3", depth=0)
        self.assertIn("depth", shallow["reasons"])
        self.assertEqual({"status": "partial", "count": 1}, shallow["summary"]["consumers"]["api"])
        self.assertEqual({"status": "unbound", "count": None}, shallow["summary"]["consumers"]["push"])

    def test_no_name_matching_or_cross_scope_registration(self):
        payload = retail_fixture()
        payload["nodes"][0]["attributes"].pop("assetId")
        payload["nodes"][-1]["attributes"]["sourceProfile"] = "other"
        # Keep 22 a terminal table so uniqueness can be checked without a depth cutoff.
        payload["edges"] = [e for e in payload["edges"] if (e["sourceId"], e["targetId"]) != ("22", "3")]
        self.publish(payload)
        data = self.query("3", depth=0)
        self.assertTrue(
            all(c == {"status": "unbound", "count": None} for c in data["summary"]["consumers"].values())
        )
        self.assertIsNone(self.query("3")["summary"]["consumers"]["push"]["count"])
        # Exact table code registrations become ambiguous across schemas.
        self.sql(
            """INSERT INTO p_asset_table(asset_id,table_name,schema_name,is_deleted,field_count,created_by,updated_by)
                    VALUES(901,'DWS_TRADE_SALES_STAT_1D','elsewhere','N',0,'test','test')"""
        )
        data = self.query("22", depth=0)
        self.assertEqual(0, data["summary"]["consumers"]["api"]["count"])
        self.sql("UPDATE p_asset_table SET source_key='other-environment' WHERE asset_id=22")
        self.assertIsNone(self.query("22", depth=0)["summary"]["consumers"]["indicator"]["count"])

    def test_hidden_intermediates_do_not_leak_paths_or_counts(self):
        self.publish(retail_fixture())
        self.sql("UPDATE p_report_asset SET related_tables_json='[]'")
        self.sql("UPDATE p_menu SET admin_only='Y' WHERE menu_code='indicator'")
        self.sql("UPDATE p_menu SET is_active='N' WHERE menu_code='push'")
        data = self.query("3")
        self.assertTrue(data["visibility"]["restricted"])
        self.assertIsNone(data["summary"]["consumers"]["indicator"]["count"])
        self.assertNotIn("ORD00001", json.dumps(data))
        self.assertNotIn("reg/push/bi", json.dumps(data))
        self.assertNotIn("RPT_RETAIL_DAILY", json.dumps(data))
        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}):
            strict = self.query("3")
            self.assertNotIn("BUILD_ORDERS", json.dumps(strict))
            self.assertFalse(strict["snapshot"]["scope"])
        self.sql("UPDATE p_menu SET is_active='N' WHERE menu_code='dwm'")
        for root in ("3", "absent"):
            self.assertEqual(
                403, self.client.get("/api/lineage/impact", params={"rootId": root}).status_code
            )

    def test_same_name_distinct_schema_and_foreign_program_scope(self):
        payload = retail_fixture()
        for n in payload["nodes"]:
            if n["externalId"] in ("12", "13"):
                n["name"] = "SALES"
                n["schema"] = "east" if n["externalId"] == "12" else "west"
                n["attributes"].pop("assetId")
        self.publish(payload)
        data = self.query("3", depth=1)
        self.assertEqual({"east", "west"}, {a["schema"] for a in data["assets"] if a["name"] == "SALES"})
        self.sql(
            "UPDATE p_lineage_node SET attributes_json=? WHERE node_id='BUILD_ORDERS'",
            (json.dumps({"environment": "PROD", "sourceProfile": "fixture"}),),
        )
        paths = self.query("3", depth=1)["paths"]
        self.assertNotIn("BUILD_ORDERS", json.dumps(paths))
        self.assertNotIn("table/13", {step["target"] for step in paths})

    def test_registration_corroborates_missing_catalog_id(self):
        payload = retail_fixture()
        source = next(n for n in payload["nodes"] if n["externalId"] == "22")
        source["attributes"].pop("assetId")
        source["externalId"] = source["name"]
        for edge in payload["edges"]:
            for key in ("sourceId", "targetId"):
                if edge[key] == "22":
                    edge[key] = source["name"]
        payload["nodes"].append(
            {
                "externalId": "metric",
                "name": "Sales",
                "type": "indicator",
                "attributes": {
                    "environment": "DEMO",
                    "sourceProfile": "fixture",
                    "indicatorId": "ORD00001",
                },
            }
        )
        payload["edges"].append(
            {
                "externalId": "registered-metric",
                "type": "indicator",
                "sourceId": source["name"],
                "targetId": "metric",
                "confidence": "unknown",
                "evidence": {"type": "registered_source"},
            }
        )
        self.publish(payload)
        data = self.query(source["name"], depth=0)
        self.assertTrue(data["root"]["detail"].endswith("assetId=22"))
        self.assertIn("indicator/ORD00001", data["items"])
        self.sql("UPDATE p_menu SET is_active='N' WHERE menu_code='indicator'")
        hidden = self.query(source["name"], depth=0)
        self.assertIsNone(hidden["root"]["detail"])
        self.assertNotIn("ORD00001", json.dumps(hidden))

    def test_snapshot_publication_during_read(self):
        self.publish(json.loads(GOLDEN.read_text()))
        root = "table:DEMO:DEMO.A"
        old = self.query(root)
        reached, resume = Event(), Event()
        node = ImpactReader.node

        def paused(reader, snapshot, root_id):
            row = node(reader, snapshot, root_id)
            reached.set()
            if not resume.wait(8):
                raise TimeoutError("publisher did not complete")
            return row

        with patch.object(ImpactReader, "node", paused), concurrent.futures.ThreadPoolExecutor(
            1
        ) as pool:
            pending = pool.submit(
                self.client.get,
                "/api/lineage/impact",
                params={"rootId": root, "snapshotId": old["snapshot"]["id"]},
            )
            try:
                self.assertTrue(reached.wait(8))
                self.publish(retail_fixture())
            finally:
                resume.set()
            response = pending.result(timeout=10)
        if response.status_code == 200:  # repeatable-read providers may retain the old view
            self.assertEqual(old["paths"], response.json()["data"]["paths"])
            self.assertEqual(old["snapshot"], response.json()["data"]["snapshot"])
        else:
            self.assertEqual(409, response.status_code, response.text)
        self.assertNotEqual(old["snapshot"]["id"], self.query("3")["snapshot"]["id"])

    def test_old_absent_missing_and_error(self):
        legacy = json.loads(GOLDEN.read_text())
        legacy["collector"]["version"] = "dap-lineage-adapter-v1"
        legacy["snapshot"]["externalSnapshotId"] = "legacy-shared-job"
        legacy["edges"] = [edge for edge in legacy["edges"] if edge["type"] != "business_fact_v1"]
        self.publish(legacy)
        data = self.query("table:DEMO:DEMO.A")
        self.assertEqual("unverified", data["coverage"])
        self.assertIsNone(data["summary"]["direct"])

        def code():
            return self.client.get("/api/lineage/impact", params={"rootId": "absent"}).json()["error"][
                "code"
            ]

        self.assertEqual("LINEAGE_NOT_FOUND", code())
        self.sql("UPDATE p_lineage_snapshot SET status_code='INACTIVE'")
        self.assertEqual("NO_ACTIVE_SNAPSHOT", code())
        self.sql("ALTER TABLE p_lineage_snapshot RENAME TO missing_snapshot")
        self.assertEqual("LINEAGE_DATA_SOURCE_ERROR", code())
