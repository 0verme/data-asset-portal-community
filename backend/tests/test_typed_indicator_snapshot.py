"""Frozen typed producer acceptance against a synthetic SQLite catalog and real mTLS."""

import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from backend.app.contracts.typed_indicator_snapshot import MEDIA_TYPE, Entity, data_revision
from backend.app.db.facade import get_db_profile
from backend.app.db.metric_identity import enroll
from backend.app.services.catalog_snapshot_service import SnapshotError
from backend.app.services.typed_indicator_projection import TypedIndicatorProjection
from backend.app.services.typed_indicator_snapshot_service import TypedIndicatorSnapshotService
from backend.tests import test_snapshot_listener as v1
from backend.tests.test_open_metric import INSERT, approval, writer

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "examples" / "typed_indicator_v1"
GOLDEN = json.loads((PUBLIC / "exchange.json").read_text())
ENTITY, = GOLDEN["page"]["items"]
CATALOG = ENTITY["ref"]["catalogId"]
ACCEPT = {"Accept": MEDIA_TYPE}


def metric_id(n):
    return str(UUID(int=n, version=4))


def dump(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(dump(value)).hexdigest()


class TypedSnapshotFixture(v1.CatalogSnapshotFixture):
    setUpClass = classmethod(v1.SnapshotListenerTests.setUpClass.__func__)
    request = v1.SnapshotListenerTests.request
    _start_listener = v1.SnapshotListenerTests.start_listener

    def setUp(self):
        super().setUp()
        root = self.database.parent
        self.policy = root / "typed.json"
        config = Path(os.environ["ASSET_DB_CONFIG_PATH"])
        config.write_text(config.read_text() + f"    metric_identity_dir: {root.as_posix()}\n")
        for permission in ("asset:read", "indicator:read"):
            self._sql("INSERT OR IGNORE INTO dwp.p_role_permission VALUES ('maintainer', ?)", (permission,))
        with writer(self.database) as db:
            for n in range(1, 5):
                db.execute(INSERT, (n, ENTITY["code"] if n == 1 else f"SYN-{n}"))
                db.execute("""UPDATE dwp.p_indicator_item SET indicator_name=?, meaning_desc=?,
                           caliber_formula=?, caliber_desc=? WHERE indicator_pk=?""", (
                    ENTITY["name"], ENTITY["definition"], ENTITY["formula"], ENTITY["businessScope"], n,
                ))
                db.execute("UPDATE dwp.p_indicator_item SET caliber_sql='SELECT synthetic_hidden FROM private_table' "
                           "WHERE indicator_pk=?", (n,))
            asset, field, table_name = db.execute("""SELECT a.asset_id, f.field_id, a.table_name FROM dwp.p_asset_table a
                JOIN dwp.p_asset_field f ON f.asset_id=a.asset_id WHERE f.field_name='amount'""").fetchone()
            db.execute("""INSERT INTO dwp.p_indicator_source
                       (source_pk,indicator_pk,source_asset_id,source_field_id,source_order,created_by,updated_by)
                       VALUES (1,1,?,?,1,'fixture','fixture')""", (asset, field))
        enroll(self.database, root, CATALOG)
        # Fixed UUIDs only in this fresh synthetic test ledger, for the real wire golden.
        with closing(self._connect()) as db, db:
            for n in range(1, 5):
                db.execute("UPDATE p_machine_metric_id SET metric_id=? WHERE indicator_pk=?", (metric_id(n), n))
        dep = {"assetId": asset, "fieldId": field}
        self.registered = {
            "catalogId": CATALOG, "workloadId": "snapshot-owner", "scopeKey": "f" * 64, "revision": 1,
            "tables": [{"assetId": asset, "name": table_name, "fields": [{"fieldId": field, "name": "amount"}]}],
            "metrics": [dict(metricId=metric_id(n), attributes={
                "code": approval(ENTITY["code"] if n == 1 else f"SYN-{n}"),
                "name": approval(ENTITY["name"]), "meaning": approval(ENTITY["definition"]),
                "formula": approval(ENTITY["formula"], *([dep] if n == 1 else [])),
                "caliber": approval(ENTITY["businessScope"]),
            }, sources=[dep] if n == 1 else []) for n in (1, 2, 3)],
        }
        self.install_policy()

    def install_policy(self):
        tmp = self.policy.with_suffix(".new")
        tmp.write_bytes(dump(self.registered))
        tmp.chmod(0o600)
        tmp.replace(self.policy)

    def start(self, *, enabled=True, ttl=300):
        return self._start_listener(catalog=CATALOG, ttl=ttl, extra=(
            "--typed-indicator-policy", self.policy,
        ) if enabled else ())[0]

    def issue_typed(self, port):
        status, grant, instance = self.request(port, "POST", v1._GRANTS, headers=ACCEPT, media=MEDIA_TYPE)
        self.assertEqual(status, 201, grant.get("error"))
        b = grant["binding"]
        return grant, f"/api/assets/snapshots/{b['catalogId']}/{b['scopeId']}/{b['snapshotId']}", {
            **ACCEPT, "Authorization": f"Bearer {grant['proof']}", "X-DAP-Workload": b["workloadId"],
            "X-DAP-Snapshot-Instance": instance,
        }

    def get(self, port, path, headers, status=200, code=None):
        actual, body, _ = self.request(port, "GET", path, headers=headers, media=MEDIA_TYPE if status == 200 else None)
        self.assertEqual(actual, status, body.get("error"))
        if code:
            self.assertEqual(body["error"]["code"], code)
            self.assertEqual(body.keys(), {"error"})
        return body

    def receive(self, port):
        grant, path, headers = self.issue_typed(port)
        pages = [self.get(port, path, headers)]
        while pages[-1]["nextCursor"] is not None:
            pages.append(self.get(port, path + "?cursor=" + pages[-1]["nextCursor"], headers))
        manifest = self.get(port, path + "/manifest", headers)
        items = [item for page in pages for item in page["items"]]
        self.assertEqual(manifest["entityCount"], len(items))
        self.assertEqual(manifest["binding"]["dataRevision"], digest([
            *[grant["binding"][key] for key in ("catalogId", "scopeId", "policyRevision", "projectionVersion")],
            manifest["coverageByType"], [item["sourceVersion"] for item in items],
        ]))
        for number, page in enumerate(pages):
            self.assertEqual(page["pageNumber"], number)
            self.assertEqual(page["observedAt"], manifest["observedAt"])
            self.assertEqual(page["binding"], grant["binding"])
            self.assertEqual(page["expiresAt"], grant["expiresAt"])
        return grant, pages, manifest


class TypedSnapshots(TypedSnapshotFixture):
    def test_real_projection_golden_and_hidden_twins_do_not_affect_binding(self):
        port = self.start()
        first, pages, manifest = self.receive(port)
        self.assertEqual(len(pages), 2)
        self.assertEqual(pages[0]["items"][0], ENTITY)
        self.assertEqual(manifest["coverageByType"], {"indicator": "complete"})
        self.assertEqual([item["ref"]["entityId"] for page in pages for item in page["items"]],
                         [metric_id(n) for n in (1, 2, 3)])
        with writer(self.database) as db:
            db.execute("UPDATE dwp.p_indicator_item SET meaning_desc='HIDDEN CHANGE' WHERE indicator_pk=4")
            db.execute("UPDATE dwp.p_indicator_item SET caliber_sql='HIDDEN SQL' WHERE indicator_pk=1")
        second, after, confirmed = self.receive(port)
        for key in ("scopeId", "policyRevision", "dataRevision"):
            self.assertEqual(first["binding"][key], second["binding"][key])
        self.assertEqual([p["items"] for p in pages], [p["items"] for p in after])
        self.assertEqual(confirmed["entityCount"], 3)

    def test_live_envelopes_validate_against_frozen_schema(self):
        validator = _schema_validator()
        if validator is None:
            self.skipTest("Install the frozen verifier's jsonschema[format]==4.25.1")
        grant, pages, manifest = self.receive(self.start())
        for message in (grant, *pages, manifest):
            validator.validate(message)

    def test_empty_missing_identity_and_lost_endpoint_are_not_conflated(self):
        port = self.start()
        self.registered["metrics"][2]["metricId"] = metric_id(99)
        self.install_policy()
        _, _, manifest = self.receive(port)
        self.assertEqual(manifest["coverageByType"], {"indicator": "unknown"})
        self.assertEqual(manifest["entityCount"], 2)
        self.registered["metrics"].pop()
        self._sql("UPDATE dwp.p_asset_field SET is_deleted='Y' WHERE field_name='amount'")
        self.install_policy()
        _, pages, manifest = self.receive(port)
        self.assertEqual(manifest["coverageByType"], {"indicator": "partial"})
        self.assertEqual([item["ref"]["entityId"] for item in pages[0]["items"]], [metric_id(2)])
        self.registered["metrics"] = [{"metricId": metric_id(99)}]
        self.install_policy()
        status, failure, _ = self.request(port, "POST", v1._GRANTS, headers=ACCEPT)
        self.assertEqual((status, failure["error"]["code"]), (503, "SNAPSHOT_UNAVAILABLE"))
        self.registered["metrics"] = []
        self.install_policy()
        _, pages, manifest = self.receive(port)
        self.assertEqual((len(pages), pages[0]["items"], pages[0]["nextCursor"]), (1, [], None))
        self.assertEqual(manifest["coverageByType"], {"indicator": "empty"})

    def test_break_replay_mixed_representation_or_grant_and_final_online_revocation(self):
        port = self.start()
        _, a, auth_a = self.issue_typed(port)
        _, b, auth_b = self.issue_typed(port)
        self.get(port, a + "/manifest", auth_a, 409, "SNAPSHOT_CURSOR_INVALID")
        self.get(port, a, {k: v for k, v in auth_a.items() if k != "Accept"}, 406)
        self.get(port, a, {**auth_a, "Authorization": auth_b["Authorization"]}, 401)
        first = self.get(port, a, auth_a)
        self.get(port, a, auth_a, 409, "SNAPSHOT_CURSOR_INVALID")
        self.get(port, a + "/manifest", auth_a, 409, "SNAPSHOT_CURSOR_INVALID")
        self.get(port, b + "?cursor=" + first["nextCursor"], auth_b, 409, "SNAPSHOT_CURSOR_INVALID")
        self.get(port, a + "?cursor=" + first["nextCursor"], auth_a)
        self.get(port, a + "/manifest", auth_a)
        self._sql("DELETE FROM dwp.p_role_permission WHERE permission_code='metadata:read'")
        self.get(port, a + "/manifest", auth_a, 403, "SNAPSHOT_FORBIDDEN")
        self._sql("INSERT INTO dwp.p_role_permission VALUES ('maintainer','metadata:read')")
        self.get(port, a + "/manifest", auth_a, 410, "SNAPSHOT_EXPIRED")
        self.get(port, b, auth_b, 410, "SNAPSHOT_EXPIRED")

    def test_observing_revocation_on_new_grant_fences_outstanding_proofs(self):
        port = self.start()
        _, first, first_auth = self.issue_typed(port)
        _, second, second_auth = self.issue_typed(port)
        self._sql("DELETE FROM dwp.p_role_permission WHERE permission_code='metadata:read'")
        self.assertEqual(self.request(port, "POST", v1._GRANTS, headers=ACCEPT)[0], 403)
        self._sql("INSERT INTO dwp.p_role_permission VALUES ('maintainer','metadata:read')")
        self.issue_typed(port)
        self.get(port, first, first_auth, 410, "SNAPSHOT_EXPIRED")
        self.get(port, second, second_auth, 410, "SNAPSHOT_EXPIRED")

    def test_new_grant_observes_and_fences_older_content_generation(self):
        port = self.start()
        _, path, headers = self.issue_typed(port)
        with writer(self.database) as db:
            db.execute("UPDATE dwp.p_indicator_item SET status_code='disabled' WHERE indicator_pk=3")
        self.issue_typed(port)
        with writer(self.database) as db:
            db.execute("UPDATE dwp.p_indicator_item SET status_code='enabled' WHERE indicator_pk=3")
        self.get(port, path, headers, 410, "SNAPSHOT_EXPIRED")

    def test_policy_observation_evicts_stale_leases_before_capacity_admission(self):
        port = self.start()
        drafts = [self.issue_typed(port) for _ in range(4)]
        self.assertEqual(self.request(port, "POST", v1._GRANTS, headers=ACCEPT)[0], 429)
        removed = self.registered["metrics"].pop()
        self.install_policy()
        self.issue_typed(port)
        self.registered["metrics"].append(removed)
        self.install_policy()
        for _, path, headers in drafts:
            self.get(port, path, headers, 410, "SNAPSHOT_EXPIRED")

    def test_late_capture_fences_earlier_leases_before_timeout(self):
        config = get_db_profile("snapshot_test")
        projection = TypedIndicatorProjection(config, catalog_id=CATALOG, policy_file=self.policy)
        service = TypedIndicatorSnapshotService(
            self.assets, self.authorization, projection=projection, workload_id="snapshot-owner", config=config,
            now=lambda: self.now, clock=lambda: self.clock,
        )
        options = dict(issuer=self.issuer, identity=self.issuer, workload_id="snapshot-owner")
        previous = service.issue(**options)
        original_capture = projection.capture

        def late_capture(*args, **kwargs):
            result = original_capture(*args, **kwargs)
            self.clock += service.capture_timeout
            return result

        with patch.object(projection, "capture", side_effect=late_capture):
            with self.assertRaisesRegex(SnapshotError, "CAPTURE_TIMEOUT"):
                service.issue(**options)
        with self.assertRaisesRegex(SnapshotError, "SNAPSHOT_EXPIRED"):
            service.read_page(snapshot_id=previous.binding["snapshotId"], catalog_id=CATALOG,
                              scope_id=previous.binding["scopeId"], workload_id="snapshot-owner", proof=previous.proof)

    def test_catalog_path_retarget_cannot_join_another_rbac_database(self):
        alias = self.database.with_name("current.sqlite")
        other = self.database.with_name("other.sqlite")
        with closing(sqlite3.connect(self.database)) as source, closing(sqlite3.connect(other)) as target:
            source.backup(target)
        alias.symlink_to(self.database)
        config = Path(os.environ["ASSET_DB_CONFIG_PATH"])
        config.write_text(config.read_text().replace(str(self.database), str(alias)))
        port = self.start()
        _, path, headers = self.issue_typed(port)
        alias.unlink()
        alias.symlink_to(other)
        self.get(port, path, headers, 409, "SNAPSHOT_POLICY_CHANGED")
        self.assertEqual(self.request(port, "POST", v1._GRANTS, headers=ACCEPT)[0], 409)
        alias.unlink()
        alias.symlink_to(self.database)
        self.get(port, path, headers, 410, "SNAPSHOT_EXPIRED")

    def test_after_retirement_or_policy_edit_old_data_cannot_be_paged_or_confirmed(self):
        port = self.start()
        _, path, auth = self.issue_typed(port)
        first = self.get(port, path, auth)
        with writer(self.database) as db:
            db.execute("UPDATE dwp.p_indicator_item SET is_deleted='Y' WHERE indicator_pk=1")
        self.get(port, path + "?cursor=" + first["nextCursor"], auth, 409, "SNAPSHOT_POLICY_CHANGED")
        self.get(port, path + "/manifest", auth, 410, "SNAPSHOT_EXPIRED")
        _, path, auth = self.issue_typed(port)
        self.get(port, path, auth)
        self.get(port, path + "/manifest", auth)
        self.registered["metrics"] = self.registered["metrics"][1:]
        self.registered["revision"] += 1
        self.install_policy()
        self.get(port, path + "/manifest", auth, 409, "SNAPSHOT_POLICY_CHANGED")

    def test_expired_complete_delivery_cannot_be_confirmed(self):
        port = self.start(ttl=2)
        grant, path, auth = self.issue_typed(port)
        page = self.get(port, path, auth)
        self.get(port, path + "?cursor=" + page["nextCursor"], auth)
        time.sleep(max(0, datetime.fromisoformat(grant["expiresAt"]).timestamp() - time.time()) + 0.05)
        self.get(port, path + "/manifest", auth, 410, "SNAPSHOT_EXPIRED")

    def test_content_drift_and_unapproved_sql_are_not_returned(self):
        port = self.start()
        _, path, headers = self.issue_typed(port)
        _, peer_path, peer_headers = self.issue_typed(port)
        for delivery_path, delivery_headers in ((path, headers), (peer_path, peer_headers)):
            page = self.get(port, delivery_path, delivery_headers)
            self.get(port, delivery_path + "?cursor=" + page["nextCursor"], delivery_headers)
        # Even a string with an exact review digest must pass the content guard.
        unsafe = "SELECT amount FROM hidden_table"
        with writer(self.database) as db:
            db.execute("UPDATE dwp.p_indicator_item SET caliber_formula=? WHERE indicator_pk=1", (unsafe,))
        self.get(port, path + "/manifest", headers, 409, "SNAPSHOT_POLICY_CHANGED")
        with writer(self.database) as db:
            db.execute("UPDATE dwp.p_indicator_item SET caliber_formula=? WHERE indicator_pk=1", (ENTITY["formula"],))
        self.get(port, peer_path + "/manifest", peer_headers, 410, "SNAPSHOT_EXPIRED")
        with writer(self.database) as db:
            db.execute("UPDATE dwp.p_indicator_item SET caliber_formula=? WHERE indicator_pk=1", (unsafe,))
        self.registered["metrics"][0]["attributes"]["formula"]["digest"] = approval(unsafe)["digest"]
        self.install_policy()
        _, pages, manifest = self.receive(port)
        self.assertEqual(manifest["coverageByType"], {"indicator": "partial"})
        self.assertNotIn(unsafe, json.dumps(pages))
        self.assertEqual(manifest["entityCount"], 2)

    def test_machine_permissions_do_not_enable_typed_and_v1_wire_remains_identical(self):
        legacy, enabled = self.start(enabled=False), self.start()
        for accept in (MEDIA_TYPE, MEDIA_TYPE.replace("-v1", "-v2"), MEDIA_TYPE + ";q=0"):
            for port in (legacy, enabled) if accept != MEDIA_TYPE else (legacy,):
                self.assertEqual(self.request(port, "POST", v1._GRANTS, headers={"Accept": accept})[0], 406)
        for port in (legacy, enabled):
            grant, items = v1.SnapshotListenerTests.receive(self, port)
            self.assertEqual(grant.binding.projectionVersion, "catalog-business-v1")
            if port == legacy:
                old_items, old_digest = items, grant.binding.dataRevision
            else:
                self.assertEqual((items, grant.binding.dataRevision), (old_items, old_digest))
        self.assertEqual(self.request(enabled, "POST", v1._GRANTS, cert="other", headers=ACCEPT)[0], 401)
        self.policy.unlink()
        self.assertEqual(self.request(enabled, "POST", v1._GRANTS, headers=ACCEPT)[0], 403)
        self.assertEqual(self.request(enabled, "POST", v1._GRANTS)[0], 201)

    def test_public_v1_settings_stay_independent_from_typed(self):
        port, _ = self._start_listener(catalog=CATALOG, projection="public", page_size=200,
                                       extra=("--typed-indicator-policy", self.policy))
        grant, path, headers = self.issue(port)
        status, page, _ = self.request(port, "GET", path, headers={**headers, "Accept": (
            f"application/json, {MEDIA_TYPE};q=0"
        )}, media="application/json")
        self.assertEqual(status, 200)
        self.assertEqual(page["pageSize"], 200)
        self.assertEqual(page["binding"]["dataRevision"], grant.binding.dataRevision)
        _, path, headers = self.issue_typed(port)
        self.get(port, path + "?pageSize=200", headers, 409, "SNAPSHOT_CURSOR_INVALID")
        self.get(port, path + "?pageSize=100", headers)
        self.get(port, path + "/manifest", headers)

    def test_frozen_digest_known_answer(self):
        entity = Entity.model_validate(ENTITY)
        binding = GOLDEN["page"]["binding"]
        self.assertEqual(data_revision(binding, "complete", [entity]), binding["dataRevision"])
        self.assertNotEqual(data_revision(binding, "partial", [entity]), binding["dataRevision"])

    issue = v1.SnapshotListenerTests.issue


def _schema_validator():
    # The runtime has no jsonschema dependency. Load the sole Schema directly
    # when running the frozen package's documented verification environment.
    try:
        from jsonschema import Draft202012Validator, FormatChecker
    except ImportError:
        return None
    return Draft202012Validator(json.loads((PUBLIC / "schema.json").read_text()), format_checker=FormatChecker())
