"""Static-source evidence and decisions through the actual FastAPI routes."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from sqlalchemy import select

from backend.app.authorization.core import AuthorizationSubject
from backend.app.contracts.metadata_ingestion import LineageMetadataIngestionRequest
from backend.app.contracts.reconciliation import digest
from backend.app.db.core import fetch_all_core
from backend.app.db.manual_governance import registration
from backend.app.db.reconciliation_v1 import batch, row, target
from backend.app.db.reference_candidates import decision, evidence
from backend.app.db.tables import asset_table, lineage_edge, lineage_node, lineage_snapshot, operation_log
from backend.app.services.metadata_ingestion_service import MetadataIngestionService
from backend.tests import test_parameter_dictionary_boundary as boundary
from backend.tests.test_metadata_ingestion import asset_request

API = "/api/reference-candidates"
INGEST = "/api/metadata/reconciliation/ingestions"
GOLDEN = Path(__file__).resolve().parents[2] / "examples/metadata_ingestion/toolkit-business-facts.golden.json"
SOURCE = "DEMO.A"
TARGETS = ("DEMO.X", "DEMO.Y")
NOW = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(seconds=10)


def lineage_payload(at=NOW):
    contract = json.loads(GOLDEN.read_text())
    contract["snapshot"]["generatedAt"] = at.isoformat()
    fact = next(e for e in contract["edges"] if e["type"] == "business_fact_v1"
                and e["sourceId"] == "table:DEMO:DEMO.A")
    # Golden pins the producer's batch identity and canonical node keys.
    # Give the same program a second explicit fact with a different target.
    contract["edges"].append(dict(fact, externalId="fixture-a-to-y", targetId="table:DEMO:DEMO.Y"))
    return contract


def comparison(name="fixture-release", *, at=NOW, generated=None, sql_batch="pair", schedule_batch="schedule",
               schedule_at=None, targets=None, pairs=None, env="DEMO", error=None):
    pairs = pairs if pairs is not None else [(SOURCE, table) for table in TARGETS]
    rows = [
        dict(
            relation_id=digest([env, source, target_name]), source_table=source, target_table=target_name,
            sql_present=True, schedule_present=False, raw_status="SQL_ONLY", final_status="SUPPRESSED",
            category="SUPPRESSED", suppression_reason="NO_INTERNAL_PROGRAM", sql_fact_count=1,
            schedule_fact_count=0, sql_program_count=1, schedule_process_count=0,
        )
        for source, target_name in pairs
    ] if not error else []
    covered = targets if targets is not None else sorted({dst for _, dst in pairs})
    return dict(package=dict(
        contract_version="1", collector="lakehouse-toolkit", producer_version="1", publication_id=name,
        generated_at=(generated or at).isoformat(), environment=env, sql_source_profile="fixture",
        schedule_source_profile="schedule-fixture", coverage="TARGETS" if targets is not None else "FULL",
        targets=targets or [],
        sql_snapshot=None if error else dict(batch_id=sql_batch, state="ACTIVE", observed_at=at.isoformat()),
        schedule_snapshot=None if error else dict(batch_id=schedule_batch, state="ACTIVE",
                                                   observed_at=(schedule_at or at).isoformat()),
        classifier_version="reconciliation-suppression-v2" if rows else None, error=error,
        row_count=len(rows), rows_sha256=digest(sorted(rows, key=lambda r: r["relation_id"])), rows=rows,
        target_summaries=[
            dict(target_table=table, status="CONSISTENT", sql_actual_count=0, schedule_configured_count=0,
                 match_count=0, sql_only_count=0, schedule_only_count=0)
            for table in covered
        ] if not error else [],
    ))


def ingest_physical(profile, name, *, instance="pilot-a", external_id=None, schema="demo"):
    payload = asset_request(source_name="warehouse-fixture", external_id=external_id or f"{schema}.{name}", name=name)
    payload.source.instance = instance
    table = payload.assets[0]
    table.schema_name = schema
    table.qualified_name = f"{schema}.{name}"
    table.database = "fixture_db"
    MetadataIngestionService().ingest_assets(payload)
    source_key = digest(dict(type=payload.source.type, name=payload.source.name,
                             namespace=payload.source.namespace or "", instance=instance))
    _, rows = fetch_all_core(profile, select(asset_table.c.asset_id).where(
        asset_table.c.source_key == source_key, asset_table.c.external_id == table.external_id,
    ))
    return rows[0][0], source_key


class ReferenceCandidatesTests(unittest.TestCase):
    def setUp(self):
        self.fixture = boundary.ParameterDictionaryBoundaryTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.request = self.fixture.request
        self.profile = self.fixture.profile
        (self.source, self.source_key), (self.x, _), (self.y, _) = [
            ingest_physical(self.profile, name) for name in ("a", "x", "y")
        ]
        self.scope = dict(environment="DEMO", sqlProfile="fixture", scheduleProfile="schedule-fixture",
                          sourceKey=self.source_key, catalog=None, database="fixture_db", schemas=["DEMO"],
                          maxAgeHours=48)
        self.snapshot = MetadataIngestionService().ingest_lineage(
            LineageMetadataIngestionRequest.model_validate(lineage_payload())
        )["snapshotId"]

    def setup_scope(self):
        return self.request("PUT", API + "/scope", 200, json=self.scope)["data"]

    def publish(self, payload, code=200):
        return self.request("POST", INGEST, code, json=payload)["data"] if code == 200 else self.request(
            "POST", INGEST, code, json=payload,
        )

    def candidate(self, name=SOURCE):
        listing = self.request("GET", API, 200)["data"]
        item = next(r for r in listing["items"] if r["sourceTable"] == name)
        return self.request("GET", API + "/" + item["key"], 200)["data"]

    def decide(self, candidate, request_key, *, action="confirm", status=200, **changes):
        body = dict(action=action, reason="已核对公开合成用途", expectedVersion=candidate["version"])
        if action == "confirm":
            body.update(classification="STATIC_REFERENCE", evidenceRevision=candidate["evidenceRevision"])
        body.update(changes)
        return self.request("PUT", API + "/" + candidate["key"] + "/decision", status,
                            headers={"Idempotency-Key": request_key}, json=body)

    def test_verified_session_retries_use_the_original_actor_key(self):
        self.setup_scope()
        self.publish(comparison())
        item = self.candidate()
        original = self.decide(item, "old-request")
        repository = self.fixture.client.app.state.authorization_service.repository
        with patch.object(repository, "get_subject", return_value=AuthorizationSubject("P2-ADMIN", "admin")):
            self.assertEqual(original, self.decide(item, "old-request"))
            self.decide(item, "old-request", status=409, reason="其他内容")
            active = self.candidate()
            self.decide(active, "old-request", status=409, action="revoke")
            new = self.decide(active, "new-request", action="revoke")
            self.assertEqual("P2-ADMIN", new["data"]["actor"])
            self.assertEqual(new, self.decide(active, "new-request", action="revoke"))
        self.assertEqual(2, len(self.fixture.rows(decision)))

    def test_replay_bindings_multi_target_decision_history_and_fact_isolation(self):
        payload = comparison()
        payload["catalog_bindings"] = {SOURCE: self.source, "DEMO.X": self.x}
        release = self.publish(payload)["batch"]
        self.assertEqual("NOT_CONFIGURED", self.request("GET", API, 200)["data"]["state"])
        self.setup_scope()
        self.assertEqual("NOT_CONNECTED", self.request("GET", API, 200)["data"]["state"])
        self.publish({**payload, "catalog_bindings": {"DEMO.X": self.x}}, 409)
        self.assertEqual("already_applied", self.publish(payload)["status"])
        before = {
            t.name: self.fixture.rows(t) for t in
            (batch, row, target, lineage_snapshot, lineage_node, lineage_edge, registration, asset_table)
        }
        item = self.candidate()
        self.assertEqual((self.source, 2, "PENDING"), (item["sourceAssetId"], item["relationCount"], item["reviewState"]))
        self.assertEqual(set(TARGETS), {r["targetTable"] for r in item["evidence"]})
        self.assertEqual({self.x, self.y}, {r["targetAssetId"] for r in item["evidence"]})
        self.assertTrue(all(r["snapshotId"] == self.snapshot and r["programs"] for r in item["evidence"]))
        first = self.decide(item, "confirm")
        self.assertEqual(first, self.decide(item, "confirm"))
        self.decide(item, "confirm", status=409, classification="OTHER")
        self.decide(self.candidate(), "already-confirmed", status=409)
        self.assertEqual(1, len(self.fixture.rows(decision)))
        self.assertEqual(2, len(self.fixture.rows(evidence)))
        self.assertEqual(before, {t.name: self.fixture.rows(t) for t in
                         (batch, row, target, lineage_snapshot, lineage_node, lineage_edge, registration, asset_table)})

        MetadataIngestionService().ingest_lineage(LineageMetadataIngestionRequest.model_validate(
            dict(lineage_payload(), snapshot=dict(importId="replacement", generatedAt=NOW.isoformat(), mode="replace"))
        ))
        # A newer empty TARGETS publication covers X only. Y still has its archived SQL fact.
        self.publish(comparison("empty-x", at=NOW + timedelta(seconds=1), targets=["DEMO.X"], pairs=[]))
        current = self.candidate()
        self.assertEqual(("NEEDS_REVIEW", ["DEMO.Y"]),
                         (current["reviewState"], [r["targetTable"] for r in current["evidence"]]))
        self.decide(item, "stale-version", status=409)
        revoked = self.decide(current, "revoke", action="revoke")
        self.assertEqual(revoked, self.decide(current, "revoke", action="revoke"))
        self.decide(self.candidate(), "revoke-again", action="revoke", status=409)
        path = API + "/" + item["key"] + "/history"
        self.assertEqual(2, self.request("GET", path, 200)["data"]["total"])
        saved = self.request("GET", path + "/1/evidence", 200)["data"]["items"]
        self.assertEqual(set(TARGETS), {e["targetTable"] for e in saved})
        self.assertEqual({release}, {e["batchKey"] for e in saved})
        self.assertEqual({self.snapshot}, {e["snapshotId"] for e in saved})
        self.assertTrue(all(e["programName"] == "JOB" and e["factId"] for e in saved))

    def test_other_instance_schema_missing_ambiguous_and_unauthorized(self):
        foreign, _ = ingest_physical(self.profile, "a", instance="other-instance")
        same_name_other_schema, _ = ingest_physical(self.profile, "a", schema="other")
        self.setup_scope()
        payload = comparison(pairs=[(SOURCE, "DEMO.X"), ("OTHER.A", "DEMO.Y"), ("DEMO.MISSING", "DEMO.Y")])
        payload["catalog_bindings"] = {SOURCE: foreign, "OTHER.A": same_name_other_schema}
        self.publish(payload)
        item = self.candidate()
        self.assertIsNone(item["sourceAssetId"])
        self.assertFalse(item["canConfirm"])
        self.assertEqual("ASSET_UNAVAILABLE", item["evidence"][0]["state"])
        self.assertEqual("ASSET_UNAVAILABLE", self.candidate("DEMO.MISSING")["evidence"][0]["state"])
        self.decide(item, "blocked", status=409)
        self.assertNotIn("OTHER.A", [r["sourceTable"] for r in self.request("GET", API, 200)["data"]["items"]])
        self.request("GET", API, 403, headers={"x-fixture-role": "maintainer"})
        self.request("GET", API + "/" + item["key"], 403, headers={"x-fixture-role": "maintainer"})
        duplicate, _ = ingest_physical(self.profile, "a", external_id="independent-row")
        self.assertNotEqual(self.source, duplicate)
        self.assertEqual("AMBIGUOUS_ASSET", self.candidate()["evidence"][0]["state"])
        self.request("PUT", API + "/scope", 409, json={**self.scope, "schemas": ["OTHER"]})

    def test_coverage_partial_order_expiry_error_and_missing_paired_batch(self):
        self.setup_scope()
        self.publish(comparison("past", at=NOW - timedelta(days=3)))
        self.assertEqual({"EXPIRED"}, {r["state"] for r in self.candidate()["evidence"]})
        self.publish(comparison("good"))
        self.assertTrue(self.candidate()["canConfirm"])
        self.publish(comparison("other-scope", env="OTHER", at=NOW + timedelta(hours=1)))
        self.assertTrue(self.candidate()["canConfirm"])
        self.publish(comparison("late", at=NOW - timedelta(days=1), generated=NOW + timedelta(hours=1)))
        self.assertEqual({"good"}, {r["publicationId"] for r in self.candidate()["evidence"]})
        self.publish(comparison("crossed", at=NOW + timedelta(seconds=1), schedule_at=NOW - timedelta(seconds=1),
                                targets=["DEMO.X"], pairs=[(SOURCE, "DEMO.X")]))
        state = {r["targetTable"]: r["state"] for r in self.candidate()["evidence"]}
        self.assertEqual({"DEMO.X": "CONFLICT", "DEMO.Y": "READY"}, state)
        self.publish(comparison("unpaired", sql_batch="different-batch", at=NOW,
                                targets=["DEMO.X"], pairs=[(SOURCE, "DEMO.X")]))
        self.assertEqual("CONFLICT", self.candidate()["evidence"][0]["state"])
        # A diagnostic generated after the last authorized observation pauses the pilot.
        self.publish(comparison("failed", generated=NOW + timedelta(hours=2), error="RECONCILIATION_SNAPSHOT_CHANGED"))
        self.assertFalse(self.candidate()["canConfirm"])
        self.publish(comparison("next", sql_batch="next", schedule_batch="next", at=NOW - timedelta(seconds=1),
                                generated=NOW + timedelta(hours=3), pairs=[(SOURCE, "DEMO.X")]))
        self.assertEqual("READY", self.request("GET", API, 200)["data"]["state"])
        self.publish(comparison("new-sql", at=NOW + timedelta(seconds=2), sql_batch="new-sql",
                                generated=NOW + timedelta(hours=4)))
        self.assertEqual({"UNPAIRED"}, {r["state"] for r in self.candidate()["evidence"]})
        self.publish(comparison("empty-full", at=NOW + timedelta(seconds=3), pairs=[]))
        self.assertEqual([], self.request("GET", API, 200)["data"]["items"])

    def test_audit_failure_rolls_back_review_and_private_access(self):
        self.setup_scope()
        self.publish(comparison())
        item = self.candidate()
        # The actual audit table participates in the same write transaction.
        from unittest.mock import patch
        from backend.app.services.operation_log_service import operation_log_service
        with patch.object(operation_log_service, "_build_audit_insert_statement", side_effect=RuntimeError("fixture")):
            with self.assertRaises(RuntimeError):
                self.decide(item, "failed")
        self.assertEqual([], list(self.fixture.rows(decision)))
        self.assertEqual([], list(self.fixture.rows(evidence)))
        self.decide(item, "success")
        self.assertTrue(self.fixture.rows(operation_log))
        self.request("GET", API + "/" + item["key"] + "/history", 403,
                     headers={"x-fixture-role": "maintainer"})
