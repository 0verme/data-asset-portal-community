"""Compare serialized Toolkit reports with authorized durable API reads."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.app.fastapi.request_body import RequestSizeLimitMiddleware
from pydantic import ValidationError

from backend.app.contracts.lineage_coverage import CoveragePublication, STAGES
from backend.app.contracts.reconciliation import digest
from backend.app.fastapi_app import create_fastapi_app
from backend.app.services import lineage_coverage as service
from backend.app.services.reconciliation import Access
from backend.tests import test_metadata_ingestion
from demo.seed_sqlite import seed

FIXTURES = Path(__file__).resolve().parents[2] / "examples/metadata_ingestion/coverage"
ADMIN = Access(frozenset({"lineage:read", "asset:read"}), True, "internal")
PUBLIC = Access(ADMIN.permissions, False, "internal")


def fixture(name="all", suffix="publication"):
    return json.loads((FIXTURES / f"{name}.{suffix}.json").read_text())


def publish(body):
    body["package_sha256"] = digest(body["package"])
    return service.publish(CoveragePublication.model_validate(body))


class CoverageTests(unittest.TestCase):
    def setUp(self):
        database = test_metadata_ingestion.MetadataSqlitePersistenceTests()
        self.addCleanup(database.doCleanups)
        database.setUp()
        self.database = database.database
        seed(self.database)

    def test_all_fields_against_original_report(self):
        for i, name in enumerate(("all", "rebuilt", "empty", "partial", "missing")):
            with self.subTest(name=name):
                raw = fixture(name, "report")
                p = raw["profiles"][0]
                body = fixture(name)
                body["package"]["generated_at"] = f"2026-12-02T0{i}:00:00Z"
                batch = publish(body)["batch"]
                with TestClient(create_fastapi_app()) as client:
                    resp = client.get("/api/lineage/coverage/current", params={"batch": batch})
                    self.assertEqual(resp.status_code, 200, resp.text)
                    info = resp.json()["data"]
                self.assertEqual(info["denominator"], p.get("parsed_programs"))
                self.assertEqual(info["numerator"], p["programs_with_lineage_edges"])
                self.assertEqual(
                    info["ratio"],
                    p["programs_with_lineage_edges"] / p["parsed_programs"]
                    if info["state"] == "ready" and p.get("parsed_programs")
                    else None,
                )
                self.assertEqual(info["source_program_count"], raw["source_program_count"])
                self.assertEqual(
                    info["source"]["coverage_scope"],
                    "UNVERIFIED" if name == "missing" else raw["coverage_scope"],
                )
                self.assertNotEqual(info["business_snapshot_id"], info["source"]["batch_id"])
                for stage, (_, programs, count, unit) in zip(info["stages"], STAGES, strict=True):
                    self.assertEqual(
                        (stage["programs"], stage["count"], stage["unit"]), (p[programs], p[count], unit)
                    )
                for r in info["reasons"]:
                    self.assertEqual((r["count"], r["unit"]), (p[r["group"]][r["code"]], "programs"))
                self.assertEqual(
                    len(info["reasons"]),
                    sum(len(p[group]) for group in ("failure_reasons", "lineage_failure_reasons")),
                )
                for diag in info["diagnostics"]:
                    self.assertEqual(diag["count"], p[diag["metric"]])

    def test_immutable_atomic_and_scope_isolation(self):
        self.assertEqual(service.current(ADMIN), {"state": "not_connected"})
        body = fixture()
        first = publish(body)["batch"]
        self.assertEqual(publish(body)["status"], "already_applied")
        body["catalog_visible"] = False
        with self.assertRaises(service.Conflict):
            publish(body)
        private = fixture("rebuilt")
        private["catalog_visible"] = False
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute(
                "CREATE TRIGGER reject_cov BEFORE INSERT ON p_lineage_coverage BEGIN SELECT RAISE(ABORT,'fixture'); END"
            )
        with self.assertRaises(service.Unavailable):
            publish(private)
        self.assertEqual(service.current(PUBLIC)["batch"], first)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("DROP TRIGGER reject_cov")
        publish(private)
        self.assertEqual(service.current(PUBLIC), {"state": "not_connected"})
        with self.assertRaises(service.Changed):
            service.current(ADMIN, expected=first)
        for env, profile in (("OTHER", "coverage-fixture"), ("DEMO", "other")):
            body = fixture()
            body["package"].update(environment=env, source_profile=profile, publication_id=f"{env}-{profile}")
            publish(body)
            self.assertEqual(
                service.current(PUBLIC, environment=env, source_profile=profile)["source"]["environment"], env
            )
        self.assertEqual(
            service.current(PUBLIC, environment="DEMO", source_profile="coverage-fixture"),
            {"state": "not_connected"},
        )

    def test_snapshot_change_and_permissions(self):
        publish(fixture())
        with patch.object(
            service.ImpactReader,
            "active_snapshot",
            side_effect=[{"snapshot_id": "old"}, {"snapshot_id": "new"}],
        ):
            with self.assertRaises(service.Changed):
                service.current(ADMIN)
        with (
            patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}),
            TestClient(create_fastapi_app()) as client,
        ):
            self.assertEqual(client.get("/api/lineage/coverage/current").status_code, 403)
            self.assertIn(
                client.post("/api/metadata/coverage/ingestions", json=fixture()).status_code, (401, 403)
            )
        with self.assertRaises(service.PermissionDeniedError):
            service.current(Access(frozenset({"lineage:read"}), False, "internal"))

    def test_inconsistent_and_unbounded_reports_are_rejected(self):
        for update in (
            lambda p: p["metrics"].pop("parsed_programs"),
            lambda p: p.update(source_program_count=20),
            lambda p: p["metrics"].update(lineage_edge_count=1),
            lambda p: p["failure_reasons"].update(UNKNOWN=1),
            lambda p: p["failure_reasons"].update(EMPTY_SCRIPT=7),
            lambda p: p["metrics"].update(program_names=1),
            lambda p: p.update(sql="should never persist"),
        ):
            body = fixture()
            update(body["package"])
            with self.assertRaises(ValidationError):
                publish(body)
        body = fixture()
        body["package"]["publication_id"] += "-edited"
        with self.assertRaises(ValidationError):
            CoveragePublication.model_validate(body)
        with TestClient(RequestSizeLimitMiddleware(create_fastapi_app(), 1024 * 1024)) as client:
            self.assertEqual(
                client.post("/api/metadata/coverage/ingestions", content=b" " * 65537).status_code, 413
            )
