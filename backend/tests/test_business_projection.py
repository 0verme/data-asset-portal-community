"""Opt-in report authority, actual SQLite writers and dedicated certificate-bound HTTP."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest import TestCase

from backend.app.contracts.catalog_snapshot import content_hash
from backend.app.contracts.typed_business import Entity, Publication, SearchResult
from backend.app.db.business_identity import enroll_business, objects
from backend.app.db.facade import get_db_profile
from backend.app.db.metric_identity import restore
from backend.app.security.machine_policy import MachineError
from backend.app.services.business_projection import Denied, capture
from backend.tests.test_open_metric import backup, writer
from backend.tests.test_typed_indicator_snapshot import CATALOG, TypedSnapshotFixture

PROFILE = "snapshot_test"
PATH = "/api/v2/knowledge/report"
INSERT = """INSERT INTO p_report_asset (
    report_pk,report_code,report_name,report_type,purpose_desc,owner_dept_name,owner_name,
    filter_condition_desc,remark_desc
) VALUES(?,?,?,'daily',?,'private department','private owner','private filter','private notes')"""


class ProfileTests(TestCase):
    def test_exact_wire_proof_and_null_summary(self):
        root = Path(__file__).resolve().parents[2] / "examples/typed_business_v1"
        for name in ("report", "report-minimal"):
            case = json.loads((root / f"{name}.json").read_bytes())
            item = Entity.model_validate(case["projection"]["items"][0])
            result = SearchResult.model_validate(case["result"])
            self.assertTrue(result.results[0].matches(item))
            self.assertFalse(Publication.model_validate(case["publication"]).binding.live())
            proof = result.results[0].matchedChunks[0]
            self.assertFalse(proof.model_copy(update={"chunkType": "summary"}).matches(item))


class BusinessFixture(TypedSnapshotFixture):
    def setUp(self):
        super().setUp()
        self.root = (self.database.parent / "business").resolve()
        self.directory = self.root / "report"
        self.root.mkdir(mode=0o700)
        self.directory.mkdir(mode=0o700)
        self.cfg = get_db_profile(PROFILE)
        with writer(self.database) as db:
            db.execute(INSERT, (1, "RPT_MOON", "月面观测日报", "记录望远镜每日的观测时长与覆盖区域。"))
            db.execute(INSERT, (2, "RPT_OTHER", "未批准的报表", "private excluded"))
        enroll_business(self.cfg, CATALOG, "report")
        self.policy_data = dict(catalogId=CATALOG, workloadId=self.issuer.user, workloadPk=1,
                                scopeKey="3" * 64, roleCode="maintainer", revision=1, entityType="report",
                                grants=[self.report_grant(1)])
        self.save_policy()

    def report_grant(self, pk):
        row, = self._sql("""SELECT entity_id,report_code,report_name,purpose_desc
            FROM dwp.p_machine_report_id JOIN dwp.p_report_asset ON source_pk=report_pk
            WHERE source_pk=?""", (pk,))
        return dict(entityId=row[0], codeHash=content_hash(row[1]), nameHash=content_hash(row[2]),
                    summaryHash=content_hash(row[3]) if row[3] else None)

    def save_policy(self):
        path = self.directory / "projection.json"
        path.write_text(json.dumps(self.policy_data))
        path.chmod(0o600)

    def current(self):
        return capture(PROFILE, self.directory, self.issuer, "report", catalog=CATALOG)

    def business_port(self, ttl=300):
        return self._start_listener(
            ttl=ttl, catalog=CATALOG, extra=("--business-directory", str(self.root)),
        )[0]


class ReportTests(BusinessFixture):
    def test_durable_binding_after_edit_remove_reuse_and_restore(self):
        before, = self.current().items
        enroll_business(self.cfg, CATALOG, "report")
        self.assertEqual(before, self.current().items[0])
        with writer(self.database) as db:
            db.execute("UPDATE p_report_asset SET report_code='RPT_NEXT' WHERE report_pk=1")
        with self.assertRaises(Denied):
            self.current()
        self.policy_data.update(revision=2, grants=[self.report_grant(1)])
        self.save_policy()
        after, = self.current().items
        self.assertEqual(before.ref, after.ref)
        self.assertNotEqual(before.sourceVersion, after.sourceVersion)
        copy = self.root / "snapshot.sqlite"
        backup(self.database, copy)
        with writer(self.database) as db:
            db.execute("DELETE FROM p_report_asset WHERE report_pk=1")
            db.execute(INSERT, (1, "RPT_NEXT", after.name, after.summary))
        self.assertNotEqual(self.report_grant(1)["entityId"], before.ref.entityId)
        with self.assertRaises(Denied):
            self.current()
        with self.assertRaises(MachineError):
            restore(self.database, copy, self.database.parent, CATALOG)

    def test_incomplete_backup_never_replaces_an_enrolled_database(self):
        copy = self.root / "untrusted.sqlite"
        backup(self.database, copy)
        with closing(sqlite3.connect(copy)) as raw, raw:
            raw.execute("DROP TRIGGER machine_report_remove")
        with self.assertRaises(MachineError):
            restore(self.database, copy, self.database.parent, CATALOG)
        self.assertEqual(len(self.current().items), 1)

    def test_invalid_ledger_or_dates_cannot_restore_the_same_approval(self):
        for n, (before, after) in enumerate((
            ("DROP TRIGGER machine_report_remove", objects("report")["machine_report_remove"]),
            ("UPDATE p_report_asset SET expire_date='2027-02-30'", "UPDATE p_report_asset SET expire_date=NULL"),
        ), 2):
            self.policy_data.update(revision=n)
            self.save_policy()
            self.assertEqual(len(self.current().items), 1)
            with writer(self.database) as db:
                db.execute(before)
            with self.assertRaises(Denied):
                self.current()
            with closing(sqlite3.connect(self.database)) as db, db:
                db.execute(after)
            with self.assertRaises(Denied):
                self.current()

    def test_only_approved_values_and_owner_can_read(self):
        self.policy_data["grants"][0]["summaryHash"] = None
        self.save_policy()
        with self.assertRaises(Denied):
            capture(PROFILE, self.directory, self.viewer, "report")
        item, = self.current().items
        self.assertIsNone(item.summary)
        self.assertNotIn("private", json.dumps(item.wire()))
        self.assertEqual(set(item.wire()), {"ref", "code", "name", "parentRef", "summary", "sourceVersion"})

    def test_hostile_text_denied_even_with_matching_hash(self):
        for n, value in enumerate(("https://example.invalid", "SELECT value FROM test", "token=demo"), 2):
            with writer(self.database) as db:
                db.execute("UPDATE p_report_asset SET purpose_desc=? WHERE report_pk=1", (value,))
            self.policy_data.update(revision=n, grants=[self.report_grant(1)])
            self.save_policy()
            with self.assertRaises(Denied):
                self.current()

    def test_revocation_seen_in_one_read_cannot_restore_previous_approval(self):
        self.current()
        self._sql("DELETE FROM dwp.p_role_permission WHERE permission_code='metadata:read'")
        with self.assertRaises(Denied):
            self.current()
        self._sql("INSERT INTO dwp.p_role_permission VALUES('maintainer','metadata:read')")
        with self.assertRaises(Denied):
            self.current()
        self.policy_data["revision"] += 1
        self.save_policy()
        self.assertTrue(self.current().items)

    def test_two_listeners_share_a_withdrawal_after_invalid_effective_date(self):
        first, peer = self.business_port(), self.business_port()
        def offer(port):
            status, batch, instance = self.request(port, "POST", PATH)
            self.assertEqual(status, 201)
            return {"X-DAP-Grant": batch["binding"]["grantId"], "X-DAP-Snapshot-Instance": instance}

        left, right = offer(first), offer(peer)
        with writer(self.database) as db:
            db.execute("UPDATE p_report_asset SET expire_date='2027-02-30' WHERE report_pk=1")
        self.assertEqual(self.request(first, "POST", PATH + "/confirm", headers=left)[0], 409)
        with writer(self.database) as db:
            db.execute("UPDATE p_report_asset SET expire_date=NULL WHERE report_pk=1")
        self.assertEqual(self.request(peer, "POST", PATH + "/confirm", headers=right)[0], 409)
        self.assertEqual(self.request(first, "POST", PATH)[0], 409)
        self.policy_data["revision"] += 1
        self.save_policy()
        offer(first)

    def test_certificate_bound_delivery_confirmation_and_late_delete(self):
        port = self.business_port()
        def issue():
            status, batch, instance = self.request(port, "POST", PATH)
            self.assertEqual(status, 201, batch)
            self.assertEqual(len(batch["items"]), 1)
            self.assertNotIn("private", json.dumps(batch))
            return {"X-DAP-Grant": batch["binding"]["grantId"], "X-DAP-Snapshot-Instance": instance}

        def confirm(headers):
            return self.request(port, "POST", PATH + "/confirm", headers=headers)[0]

        self.assertEqual(self.request(port, "POST", "/api/assets/snapshots/grants")[0], 404)
        self.assertEqual(self.request(port, "POST", PATH, headers={"Origin": "null"})[0], 403)
        first = issue()
        self.assertEqual(confirm(first), 200)
        self.assertEqual(confirm(first), 409)
        left, right = issue(), issue()
        with writer(self.database) as db:
            db.execute("UPDATE p_report_asset SET is_deleted='Y' WHERE report_pk=1")
        self.assertEqual(confirm(left), 409)
        with writer(self.database) as db:
            db.execute("UPDATE p_report_asset SET is_deleted='N' WHERE report_pk=1")
        self.assertEqual(confirm(right), 409)
        self.assertEqual(self.request(port, "POST", PATH)[0], 409)
