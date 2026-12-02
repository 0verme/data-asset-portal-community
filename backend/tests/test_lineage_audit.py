"""Check the Toolkit retail publication against the isolated audit read model."""

from contextlib import closing
from copy import deepcopy
from pathlib import Path
import json
import os
import sqlite3
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError

from backend.app.contracts.lineage_audit import (
    SUBVERSION_PROGRAM_PREFIX,
    Fact,
    Program,
    Publication,
    digest,
)
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services import lineage_audit as audit
from backend.tests import test_metadata_ingestion
from backend.tests.test_reconciliation import ADMIN, CATALOG
from demo.seed_sqlite import seed


class LineageAuditTests(unittest.TestCase):
    def setUp(self):
        db = test_metadata_ingestion.MetadataSqlitePersistenceTests()
        self.addCleanup(db.doCleanups)
        db.setUp()
        self.db = db.database
        seed(self.db)
        self.fixture = json.loads(
            (
                Path(__file__).resolve().parents[2] / "examples/metadata_ingestion/retail-audit.json"
            ).read_text()
        )
        self.pkg = self.fixture["package"]

    def publish(self):
        return audit.publish(Publication.model_validate(self.fixture))

    def sql(self, statement):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            return conn.execute(statement).fetchall()

    def test_public_counts_evidence_graph_and_pagination_share_visibility(self):
        public = next(r for r in self.pkg["rows"] if r["issue_type"] == "SELF_REFERENCE")
        self.fixture["public_facts"] = [public["stable_key"]]
        key = self.publish()["batch"]
        self.assertEqual(audit.overview(CATALOG)["summary"]["total"], 1)
        self.assertEqual(audit.overview(ADMIN)["summary"]["total"], 8)
        listing = audit.list_rows(
            CATALOG,
            key,
            schema="DWD",
            target_table=public["target_table"],
            program=public["program"],
            confidence=public["confidence"],
            severity=public["severity"],
            disposition=public["disposition"],
            issue_type=public["issue_type"],
            size=1,
        )
        self.assertEqual([r["stable_key"] for r in listing["items"]], [public["stable_key"]])
        self.assertEqual(audit.list_rows(CATALOG, key, schema="other")["total"], 0)
        self.assertEqual(audit.list_rows(CATALOG, key, page=2, size=1)["items"], [])
        visible = audit.evidence(CATALOG, key, public["stable_key"])
        self.assertIsNone(visible["locator"])
        self.assertTrue(visible["asset"] and visible["table_node"] and visible["program_node"])
        self.assertEqual(
            audit.evidence(ADMIN, key, public["stable_key"])["locator"]["node_key"], public["node_key"]
        )
        private = next(r for r in self.pkg["rows"] if r != public)
        with self.assertRaises(audit.Missing):
            audit.evidence(CATALOG, key, private["stable_key"])
        with patch.object(audit, "QUERY_BUDGET", 3):
            bounded = audit.list_rows(ADMIN, key, page=2, size=2)
            self.assertEqual(
                (bounded["total"], bounded["accessible"], len(bounded["items"]), bounded["truncated"]),
                (8, 3, 1, True),
            )
        with (
            TestClient(create_fastapi_app()) as client,
            patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}),
        ):
            self.assertEqual(client.get("/api/lineage/audit/current").status_code, 403)
            self.assertIn(
                client.post("/api/metadata/audit/ingestions", json=self.fixture).status_code, (401, 403)
            )
        self.sql("UPDATE p_lineage_snapshot SET status_code='INACTIVE'")
        self.assertIsNone(audit.evidence(ADMIN, key, public["stable_key"])["table_node"])

    def test_dangling_or_wrong_schema_bindings_do_not_fall_back_by_name(self):
        row = next(r for r in self.pkg["rows"] if r["issue_type"] == "SELF_REFERENCE")
        target = row["target_table"]
        self.fixture["graph_bindings"]["table:" + target] = "DWD_MEMBER_PROFILE"
        pk = self.fixture["catalog_bindings"][target]
        self.sql(f"UPDATE p_asset_table SET schema_name='other' WHERE asset_id={pk}")
        key = self.publish()["batch"]
        item = audit.evidence(ADMIN, key, row["stable_key"])
        self.assertIsNone(item["asset"])
        self.assertIsNone(item["table_node"])
        self.assertIsNotNone(item["program_node"])

    def test_atomic_failure_replay_conflict_and_scope_switch(self):
        self.assertEqual(audit.overview(ADMIN)["state"], "not_connected")
        key = self.publish()["batch"]
        self.assertEqual(self.publish()["status"], "already_applied")
        self.pkg["generated_at"] = "2026-12-03T00:00:00Z"
        with self.assertRaises(audit.Conflict):
            self.publish()
        self.pkg["publication_id"] = "next"
        self.sql(
            "CREATE TRIGGER stop_audit BEFORE INSERT ON p_audit_fact BEGIN SELECT RAISE(ABORT,'fixture failure'); END"
        )
        with self.assertRaises(audit.Unavailable):
            self.publish()
        self.assertEqual(self.sql("SELECT COUNT(*) FROM p_audit_batch"), [(1,)])
        self.assertEqual(audit.overview(ADMIN)["batch"], key)
        self.assertEqual(
            self.sql("SELECT COUNT(*) FROM p_lineage_edge WHERE kind_code='business_fact_v1'"), [(38,)]
        )
        self.pkg.update(
            error="SCOPE_UNVERIFIED", rows=[], row_count=0, rows_sha256=digest([]), snapshot=None
        )
        self.fixture.update(public_facts=[], graph_bindings={}, graph_snapshot=None, catalog_bindings={})
        self.publish()
        with self.assertRaises(audit.Changed):
            audit.list_rows(ADMIN, key)
        info = audit.overview(ADMIN)
        self.assertEqual(info["state"], "unverified")
        self.assertNotIn("summary", info)
        self.pkg.update(environment="OTHER", error="COLLECTION_FAILED")
        self.publish()
        self.assertEqual(audit.overview(ADMIN, "OTHER", self.pkg["source_profile"])["state"], "failed")
        self.assertEqual(
            audit.overview(ADMIN, "RETAIL_DEMO", self.pkg["source_profile"])["batch"], info["batch"]
        )
        self.assertEqual(audit.overview(ADMIN, "OTHER", "Different")["state"], "not_connected")

    def test_partial_verified_empty_and_private_release(self):
        self.pkg.update(rows=[], row_count=0, rows_sha256=digest([]), program_scope="ONE")
        self.fixture.update(
            public_facts=[],
            graph_bindings={},
            graph_snapshot=None,
            catalog_bindings={},
            catalog_visible=False,
        )
        self.publish()
        info = audit.overview(ADMIN)
        self.assertEqual(
            (info["coverage"], info["summary"]["total"], info["lifecycle"]),
            ("PROGRAM", 0, "NOT_PROVIDED"),
        )
        with self.assertRaises(audit.PermissionDeniedError):
            audit.overview(CATALOG)

    def test_program_filter_preserves_canonical_subversion_identity_and_rejects_machine_paths(self):
        program = TypeAdapter(Program)
        name = SUBVERSION_PROGRAM_PREFIX + "demo/零售/" + "a" * 150 + ".py"
        self.assertEqual(program.validate_python(name), name)
        with TestClient(create_fastapi_app()) as client:
            batch = self.publish()["batch"]
            response = client.get("/api/lineage/audit/issues", params={"batch": batch, "program": name})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["data"]["total"], 0)
        for value in (
            SUBVERSION_PROGRAM_PREFIX + "../../private.py",
            SUBVERSION_PROGRAM_PREFIX + "/etc/private.py",
            SUBVERSION_PROGRAM_PREFIX + "C:/tmp/a.py",
            SUBVERSION_PROGRAM_PREFIX + "jobs/https://host/a.py",
            SUBVERSION_PROGRAM_PREFIX + "jobs/a.PY",
            "/private/tmp/job.py",
        ):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                program.validate_python(value)

    def test_unicode_program_search_preserves_the_original_identity(self):
        row = next(r for r in self.pkg["rows"] if r["issue_type"] == "SELF_REFERENCE")
        name = SUBVERSION_PROGRAM_PREFIX + "零售/café_job.py"
        row["program"] = name
        row["stable_key"] = Fact.model_validate(row).identity(
            self.pkg["environment"], self.pkg["source_profile"]
        )
        self.pkg.update(rows=[row], row_count=1, rows_sha256=digest([row]))
        self.fixture.update(
            public_facts=[row["stable_key"]], graph_snapshot=None, graph_bindings={}, catalog_bindings={}
        )
        batch = self.publish()["batch"]
        for search in ("café", "CAFÉ", "零售/CAFÉ_", name.swapcase()):
            with self.subTest(search=search):
                matches = audit.list_rows(CATALOG, batch, search=search)["items"]
                self.assertEqual(
                    [(r["program"], r["stable_key"]) for r in matches], [(name, row["stable_key"])]
                )
        for search in ("caf_", "café%"):
            self.assertEqual(audit.list_rows(CATALOG, batch, search=search)["total"], 0)

    def test_identity_manifest_and_nested_allowlist(self):
        for change in (
            lambda r: r.update(stable_key="f" * 64),
            lambda r: r.update(node_key="/internal/work"),
            lambda r: r["evidence"].update(raw_sql="example"),
            lambda r: r.update(lifecycle="RESOLVED"),
            lambda r: r.update(message="example"),
        ):
            fixture = deepcopy(self.fixture)
            change(fixture["package"]["rows"][0])
            fixture["package"]["rows_sha256"] = digest(fixture["package"]["rows"])
            with self.assertRaises(ValidationError):
                Publication.model_validate(fixture)
        self.pkg["row_count"] += 1
        with self.assertRaises(ValidationError):
            self.publish()
