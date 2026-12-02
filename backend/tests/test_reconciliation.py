"""Test the packaged Toolkit oracle against durable, access-filtered reads."""

from contextlib import closing
from pathlib import Path
import json
import os
import sqlite3
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.contracts.reconciliation import Publication, digest
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services import reconciliation as service
from backend.tests import test_metadata_ingestion
from demo.seed_sqlite import seed

FIXTURE = Path(__file__).resolve().parents[2] / "examples/metadata_ingestion/retail-reconciliation.json"
ADMIN = service.Access(frozenset({"lineage:read", "asset:read"}), True, "internal")
CATALOG = service.Access(ADMIN.permissions, False, "internal")


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        database = test_metadata_ingestion.MetadataSqlitePersistenceTests()
        self.addCleanup(database.doCleanups)
        database.setUp()
        self.database = database.database
        seed(self.database)
        self.fixture = json.loads(FIXTURE.read_text())
        self.package = self.fixture["package"]

    def publish(self):
        return service.publish(Publication.model_validate(self.fixture))

    def sql(self, statement):
        with closing(sqlite3.connect(self.database)) as db, db:
            return db.execute(statement).fetchall()

    def test_all_rows_and_target_summaries_match_offline_oracle(self):
        before = self.sql("SELECT COUNT(*) FROM p_lineage_edge WHERE kind_code='business_fact_v1'")
        key = self.publish()["batch"]
        self.assertEqual(before, [(38,)])
        self.assertEqual(
            self.sql("SELECT COUNT(*) FROM p_lineage_edge WHERE kind_code='business_fact_v1'"), before
        )
        found = {}
        for page in range(1, 7):
            listing = service.list_rows(ADMIN, key, status="ALL", page=page, size=7)
            self.assertTrue(listing["truncated"])
            for item in listing["items"]:
                relation = service.evidence(ADMIN, key, item["relation_id"])
                found[item["relation_id"]] = {**item, **relation["provenance"]}
        self.assertEqual(found, {r["relation_id"]: r for r in self.package["rows"]})
        summary = service.overview(ADMIN)["summary"]
        for key, field in (
            ("MATCH", "match_count"),
            ("SQL_ONLY", "sql_only_count"),
            ("SCHEDULE_ONLY", "schedule_only_count"),
        ):
            self.assertEqual(summary[key], sum(t[field] for t in self.package["target_summaries"]))
        self.assertEqual((summary["SUPPRESSED"], summary["SELF_REFERENCE"]), (9, 1))

    def test_independent_scope_filters_and_overlay_use_same_authorized_query(self):
        key = self.publish()["batch"]
        self.assertEqual(service.overview(ADMIN, environment=self.package["environment"])["batch"], key)
        self.assertEqual(service.overview(ADMIN, sql_profile="other"), {"state": "outside_scope"})
        with TestClient(create_fastapi_app()) as client:
            params = dict(
                batch=key,
                target_table="DWD.DWD_TRADE_ORDER",
                source_search="ONLINE",
                status="NORMAL",
                schema="DWD",
            )
            for schema, expected in (("DWD", 1), ("DWM", 0)):
                params["schema"] = schema
                outputs = [
                    client.get("/api/lineage/reconciliation/" + endpoint, params=params).json()["data"]
                    for endpoint in ("overlay", "rows")
                ]
                self.assertEqual(outputs[0]["total"], expected)
                self.assertEqual(outputs[0]["items"], outputs[1]["items"])

    def test_partial_catalog_permissions_and_evidence(self):
        visible = self.package["rows"][0]
        self.fixture["public_relations"] = [visible["relation_id"]]
        key = self.publish()["batch"]
        page = service.list_rows(CATALOG, key, status="ALL")
        self.assertEqual([r["relation_id"] for r in page["items"]], self.fixture["public_relations"])
        self.assertIsNone(service.overview(CATALOG)["snapshots"])
        self.assertIsNone(service.evidence(CATALOG, key, visible["relation_id"])["provenance"])
        with self.assertRaises(service.Missing):
            service.evidence(CATALOG, key, self.package["rows"][1]["relation_id"])
        with TestClient(create_fastapi_app()) as client, patch.dict(
            os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}
        ):
            self.assertEqual(client.get("/api/lineage/reconciliation/current").status_code, 403)
            self.assertIn(
                client.post("/api/metadata/reconciliation/ingestions", json=self.fixture).status_code,
                (401, 403),
            )
        self.sql("UPDATE p_menu SET admin_only='Y' WHERE menu_code='dwm'")
        with self.assertRaises(service.PermissionDeniedError):
            service.overview(CATALOG)

    def test_replay_conflict_transaction_rollback_and_unavailable_switch(self):
        key = self.publish()["batch"]
        self.assertEqual(self.publish()["status"], "already_applied")
        self.package["generated_at"] = "2026-12-03T00:00:00Z"
        with self.assertRaises(service.Conflict):
            self.publish()
        self.package["publication_id"] += "-new"
        self.sql(
            "CREATE TRIGGER reject_fixture BEFORE INSERT ON p_recon_row BEGIN SELECT RAISE(ABORT,'fixture failure'); END"
        )
        with self.assertRaises(service.Unavailable):
            self.publish()
        self.assertEqual(self.sql("SELECT count(*) FROM p_recon_batch"), [(1,)])
        self.assertEqual(service.overview(ADMIN)["batch"], key)
        self.package.update(
            row_count=0,
            rows_sha256=digest([]),
            error="SCHEDULE_ACTIVE_SNAPSHOT_NOT_FOUND",
            rows=[],
            target_summaries=[],
            sql_snapshot=None,
            schedule_snapshot=None,
            classifier_version=None,
        )
        self.fixture.update(public_relations=[], catalog_bindings={})
        self.publish()
        info = service.overview(ADMIN)
        self.assertEqual(info["state"], "unavailable")
        self.assertNotIn("summary", info)
        with self.assertRaises(service.Changed):
            service.list_rows(ADMIN, key)
        self.assertEqual(
            service.publish(Publication.model_validate_json(FIXTURE.read_text()))["status"], "already_applied"
        )
        self.assertEqual(service.overview(ADMIN)["batch"], info["batch"])

    def test_contract_rejects_truncation_unsafe_fields_and_orphaned_rows(self):
        for mutate in (
            lambda p: p["package"]["rows"].append(p["package"]["rows"][0]),
            lambda p: p["package"].update(sql_snapshot=None),
            lambda p: p["package"]["rows"][0].update(sql="select example"),
            lambda p: p["package"]["target_summaries"][0].update(match_count=999),
            lambda p: p["package"].update(environment="OTHER"),
            lambda p: p["package"].update(classifier_version="unknown"),
        ):
            data = json.loads(FIXTURE.read_text())
            mutate(data)
            with self.assertRaises(ValidationError):
                Publication.model_validate(data)
