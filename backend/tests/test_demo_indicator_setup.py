"""Synthetic release and real disposable SQLite registry. No remote service required."""

import hashlib
import json
import os
import secrets
import sqlite3
import ssl
from contextlib import closing, contextmanager
from unittest import TestCase
from unittest.mock import patch

from backend.app.db import reviewed_admission as seed
from backend.app.db.facade import clear_engine_cache
from backend.app.security.machine_policy import MachineError
from backend.app.services import indicator_admission as control
from backend.tests import test_demo_reset_sqlite as harness
from backend.tests import test_snapshot_listener as listener
from deploy.demo.indicator_setup import Setup, run


class DemoSetupTests(TestCase):
    setUpClass = classmethod(listener.SnapshotListenerTests.setUpClass.__func__)
    request = listener.SnapshotListenerTests.request
    start_listener = listener.SnapshotListenerTests.start_listener

    def setUp(self):
        self.demo = harness.DemoResetTests()
        self.addCleanup(self.demo.doCleanups)
        self.addCleanup(clear_engine_cache)
        self.demo.setUp()
        self.demo.override["retrievalMode"] = "external"
        self.demo.overrides.write_text(json.dumps({"rag": self.demo.override}))
        self.demo.reset(0)
        self.database = self.demo.database
        self.search = self.demo.root / "search"
        self.identity = self.demo.root / "identity"
        for path in (self.identity, self.search):
            path.mkdir(mode=0o700)
        self.token = self.search / "service.token"
        self.token.write_text(secrets.token_urlsafe(32))
        self.token.chmod(0o600)
        os.environ["DAP_INDICATOR_SEARCH_DIR"] = str(self.search)
        profile = json.loads(self.demo.config.read_text())
        profile["profiles"]["public_demo"]["metric_identity_dir"] = str(self.identity)
        self.demo.config.write_text(json.dumps(profile))
        with self.connect() as db:
            for n, user in enumerate(("snapshot-owner", "reader", "unlisted"), start=101):
                db.execute("INSERT INTO p_admin_user(id,username,password_hash,role) VALUES(?,?,?,?)",
                           (n, user, "disabled", "maintainer"))
        build = ssl.PEM_cert_to_DER_cert((self.pki / "other.pem").read_text())
        self.options = Setup.model_validate(dict(
            deployment=dict(mode="public-demo/1", decisionRef="fixture", profile="public_demo",
                            catalogId="synthetic", workloadId="snapshot-owner",
                            buildCertificate=hashlib.sha256(build).hexdigest(),
                            queryCertificate="e" * 64, modelRevision="b" * 64, protocol=control.PROTOCOL,
                            serviceUrl=self.demo.override["serviceUrl"]),
            users=["reader"], purposes=["ask", "development"],
        ))

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            yield db

    def publish_fixture(self):
        """The actual publisher contract with a disposable service and test-only receipt."""
        from backend.app.authorization.core import AuthorizationService
        from backend.app.authorization.repository import DatabaseAuthorizationRepository
        from backend.app.services.assets_service import AssetsService
        from backend.app.services.typed_indicator_snapshot_service import TypedIndicatorSnapshotService
        from backend.tests.test_catalog_snapshot import CatalogSnapshotFixture
        from backend.tests.test_typed_indicator_search import receipt_for

        part, _, revision, *_ = control.current(published=False)
        issuer = control.Identity(role="", user=self.options.deployment.workloadId)
        service = TypedIndicatorSnapshotService(
            AssetsService(), AuthorizationService(DatabaseAuthorizationRepository()),
            projection=part.projection, workload_id=issuer.user, config=part.config,
        )
        service.managed = True
        lease = service.issue(issuer=issuer, identity=issuer, workload_id=issuer.user)
        control.bind_export(lease, revision)
        page = service.read_page(**CatalogSnapshotFixture._credentials(lease))
        self.assertIsNone(page["nextCursor"])
        receipt = control.Publication.model_validate(receipt_for(
            binding=lease.binding, entityCount=len(page["items"]),
            modelRevision=self.options.deployment.modelRevision,
            chunkCount=sum(len(control.chunk_parts(item.entity)) for item in part.observations),
            coverageByType={"indicator": "complete"},
        ))
        return control.accept(service, receipt, lease.proof)

    def test_published_generation_survives_reset_update_and_compatible_rollback(self):
        from backend.tests.test_demo_registered_sqlite import RegisteredDemoTests

        run("setup", self.database, self.options)
        published = self.publish_fixture()
        before = self.database.stat().st_ino
        first = control._read_state(self.search)
        self.assertIn("IN_PLACE:", self.demo.reset(0))
        self.db = self.database
        for i, steps in enumerate((("clear",), ("restore", "verify-old", "clear"))):
            self.state = self.demo.root / f"maintenance-{i}"
            self.state.mkdir(mode=0o700)
            for action in ("target", "capture", "freeze", "candidate-state", *steps):
                RegisteredDemoTests.update(self, action)
            self.assertEqual(self.database.stat().st_ino, before)
            self.assertEqual(control._read_state(self.search), first)
            self.assertEqual(control.publication_status(), published)
            status = run("refresh", self.database, self.options)
            self.assertTrue(status["published"])
            self.assertEqual(status["status"], "NO_CHANGE")
            with self.connect() as db:
                self.assertCountEqual(db.execute("SELECT kind,ciphertext FROM p_ai_credential").fetchall(),
                                      self.demo.envelopes)

    def test_maintenance_refuses_lost_history_and_preserves_revocation(self):
        run("setup", self.database, self.options)
        live = control.maintenance_binding(self.search)
        control.decide(dict(preview=control.preview()["preview"], users=[], purposes=[]), actor="operator")
        withdrawn = control.maintenance_binding(self.search)
        self.assertNotEqual(live, withdrawn)
        self.assertIn("IN_PLACE:", self.demo.reset(0))
        self.assertEqual(withdrawn, control.maintenance_binding(self.search))
        with self.assertRaises(control.Denied):
            run("setup", self.database, self.options)
        (self.search / "admission.sqlite3").rename(self.search / "missing")
        self.demo.commands.clear()
        self.demo.assert_refused_without_writes("inode-bound metric catalogs")
        self.assertFalse((self.search / "admission.sqlite3").exists())

    def test_new_release_same_scope_withdraws_receipt_but_not_grant(self):
        from backend.app.db.facade import connect_with_profile

        before = run("setup", self.database, self.options)
        published = self.publish_fixture()
        items, *others = seed._demo_seed()
        pk, code, name, meaning, *values = items[0]
        revised = meaning + "（合成版本二）"
        with closing(connect_with_profile("public_demo")) as db:
            db.execute("UPDATE p_indicator_item SET meaning_desc=? WHERE indicator_pk=?", (revised, pk))
            db.commit()
        with self.assertRaisesRegex(MachineError, "DEMO_DATA_CHANGED"):
            run("refresh", self.database, self.options)
        updated = ((pk, code, name, revised, *values), *items[1:])
        with patch.object(seed, "_demo_seed", return_value=(updated, *others)):
            with self.assertRaises(control.Stale):
                control.publication_status()
            _, revision, grant, receipt = control._read_state(self.search)
            self.assertEqual(revision, before["authorizationRevision"])
            self.assertEqual(set(grant["users"]), {"reader"})
            self.assertIsNone(receipt)
            after = run("refresh", self.database, self.options)
            self.assertEqual(after, {**before, "status": "UPDATED"})
            with self.assertRaises(FileNotFoundError):
                control.publication_status()
            self.assertFalse(run("refresh", self.database, self.options)["published"])
            second = self.publish_fixture()
            self.assertEqual(second["authorizationRevision"], published["authorizationRevision"])
            self.assertNotEqual(second["indexGeneration"], published["indexGeneration"])
            self.assertEqual(run("refresh", self.database, self.options),
                             {**after, "status": "NO_CHANGE", "published": True})

    def test_partial_install_cannot_select_unregistered_reset(self):
        self.demo.write_profile(self.database)
        for name in ("setup.pending", "setup.completed"):
            marker = self.search / name
            marker.write_bytes(b"incomplete")
            self.demo.commands.clear()
            self.demo.assert_refused_without_writes("inode-bound metric catalogs")
            marker.unlink()

    def test_setup_refresh_in_place_and_revocation(self):
        before = self.database.stat().st_ino
        self.assertFalse(run("plan", self.database, self.options)["registered"])
        status = run("setup", self.database, self.options)
        self.assertEqual(status["status"], "INITIALIZED")
        self.assertFalse(status["published"])
        self.assertFalse((self.search / "reviewed-admission.json").exists())
        saved = (self.search / "projection.json").read_bytes()
        first = control._read_state(self.search)
        self.assertEqual(set(first[2]["users"]), {"reader"})
        self.assertIn("IN_PLACE:", self.demo.reset(0))
        for action in ("setup", "refresh"):
            self.assertEqual(run(action, self.database, self.options), {**status, "status": "NO_CHANGE"})
        self.assertEqual(first, control._read_state(self.search))
        self.assertEqual(saved, (self.search / "projection.json").read_bytes())
        self.assertEqual(self.database.stat().st_ino, before)
        control.decide(dict(preview=control.preview()["preview"], users=[], purposes=[]), actor="operator")
        for action in ("setup", "refresh"):
            with self.assertRaises(control.Denied):
                run(action, self.database, self.options)
        self.assertFalse(control._read_state(self.search)[2])

    def test_resumes_only_exact_unfinished_setup_and_never_recreates_missing_grants(self):
        with patch.object(control, "decide", side_effect=InterruptedError), self.assertRaises(InterruptedError):
            run("setup", self.database, self.options)
        raw = (self.search / "projection.json").read_bytes()
        with self.assertRaisesRegex(MachineError, "DEMO_BINDING_CHANGED"):
            run("setup", self.database, self.options.model_copy(update={"users": ["unlisted"]}))
        result = run("setup", self.database, self.options)
        self.assertEqual(result["status"], "INITIALIZED")
        self.assertEqual(raw, (self.search / "projection.json").read_bytes())
        (self.search / "admission.sqlite3").rename(self.search / "saved")
        with self.assertRaises(FileNotFoundError):
            run("setup", self.database, self.options)
        self.assertFalse((self.search / "admission.sqlite3").exists())

    def test_finish_only_our_own_pending_identity_publication(self):
        from backend.app.db import metric_identity

        with patch.object(metric_identity, "publish", side_effect=InterruptedError), self.assertRaises(InterruptedError):
            run("setup", self.database, self.options)
        with self.connect() as db:
            generation = db.execute(metric_identity.GENERATION).fetchone()[0]
        self.assertEqual(run("setup", self.database, self.options)["status"], "INITIALIZED")
        marker = self.identity / "catalog-synthetic"
        self.assertEqual(marker.read_text(), generation)
        marker.rename(self.identity / "lost")
        with self.assertRaises(FileNotFoundError):
            run("setup", self.database, self.options)
        self.assertFalse(marker.exists())

    def test_setup_honors_narrowing_and_observed_revocation(self):
        request = self.options.model_copy(update={"users": ["reader", "unlisted"]})
        run("setup", self.database, request)
        control.decide(dict(preview=control.preview()["preview"], users=["reader"], purposes=["ask"]),
                       actor="operator")
        with self.connect() as db:
            db.execute("UPDATE p_admin_user SET status='DISABLED' WHERE username='unlisted'")
        for action in ("setup", "refresh"):
            status = run(action, self.database, request)
            self.assertEqual((status["accounts"], status["purposes"]), (1, ["ask"]))
        with self.connect() as db:
            db.execute("UPDATE p_admin_user SET status='DISABLED' WHERE username='reader'")
        with self.assertRaises(control.Denied):
            run("refresh", self.database, request)
        with self.connect() as db:
            db.execute("UPDATE p_admin_user SET status='ACTIVE' WHERE username='reader'")
        with self.assertRaises(control.Denied):
            run("setup", self.database, request)
        self.assertFalse(control._read_state(self.search)[2])

    def test_no_registration_on_unrecognized_source_or_wrong_account(self):
        invalid = self.options.model_copy(update={"users": ["missing"]})
        with self.assertRaises(MachineError):
            run("setup", self.database, invalid)
        with self.connect() as db:
            db.execute("UPDATE p_indicator_source SET source_field_id=NULL WHERE source_pk=1")
        with self.assertRaisesRegex(MachineError, "DEMO_SOURCE_CHANGED"):
            run("setup", self.database, self.options)
        self.assertFalse(control.managed(self.search))
        with self.connect() as db:
            self.assertFalse(db.execute("SELECT name FROM sqlite_schema WHERE name LIKE 'p_machine_metric%'").fetchone())

    def test_distinct_credentials_and_exact_release_dependencies(self):
        self.token.write_text(self.demo.secret)
        with self.assertRaisesRegex(MachineError, "DISTINCT_TOKEN_REQUIRED"):
            run("setup", self.database, self.options)
        self.token.write_text(secrets.token_urlsafe(32))
        run("setup", self.database, self.options)
        path = self.search / "projection.json"
        policy = json.loads(path.read_bytes())
        policy["metrics"][0]["attributes"]["formula"]["dependencies"].pop()
        path.write_text(json.dumps(policy))
        with self.assertRaises(MachineError):
            control.Partition.read(self.search)
        with self.assertRaisesRegex(MachineError, "DEMO_SCOPE_CHANGED"):
            run("refresh", self.database, self.options)
        (self.search / "reviewed-admission.json").write_text("{}")
        with self.assertRaises(MachineError):
            seed.read_review(self.search)

    def test_mutually_exclusive_export_certificates(self):
        from backend.app.contracts.typed_indicator_snapshot import MEDIA_TYPE

        run("setup", self.database, self.options)
        port, _ = self.start_listener(catalog="synthetic", extra=(
            "--typed-indicator-policy", self.search / "projection.json",
        ))
        url = "/api/assets/snapshots/grants"
        headers = {"Accept": MEDIA_TYPE, "X-DAP-Indicator-Protocol": control.PROTOCOL}
        self.assertEqual(self.request(port, "POST", url, headers=headers)[0], 401)
        self.assertEqual(self.request(port, "POST", url, cert="other")[0], 401)
        self.assertEqual(self.request(port, "POST", url, cert="other", headers=headers)[0], 201)
        self.assertEqual(self.request(port, "POST", url)[0], 201)
        registration = self.search / seed.DEMO_FILE
        data = json.loads(registration.read_bytes())
        data["buildCertificate"] = "1" * 64
        registration.write_text(json.dumps(data))
        self.assertEqual(self.request(port, "POST", url, cert="other", headers=headers)[0], 403)
        self.assertEqual(self.request(port, "POST", url)[0], 201)

    def test_complete_multi_page_release_and_aggregate_source_limit(self):
        from backend.app.authorization.core import AuthorizationService
        from backend.app.authorization.repository import DatabaseAuthorizationRepository
        from backend.app.contracts.open_catalog import MAX_METRIC_SOURCES
        from backend.app.contracts.typed_indicator_snapshot import MAX_PAGE_SIZE
        from backend.app.services.assets_service import AssetsService
        from backend.app.services.typed_indicator_snapshot_service import TypedIndicatorSnapshotService
        from backend.tests.test_catalog_snapshot import CatalogSnapshotFixture

        items, sources, tables, fields = seed._demo_seed()
        declarations = seed._dependencies().copy()
        extra = MAX_PAGE_SIZE + 3 - len(items)
        with self.connect() as db:
            # Expand only this synthetic release and its physical catalog.
            columns = [row[1] for row in db.execute("PRAGMA table_info(p_indicator_item)")]
            row = dict(zip(columns, db.execute("SELECT * FROM p_indicator_item WHERE indicator_pk=?",
                                               (items[0][0],)).fetchone(), strict=True))
            for index in range(extra):
                pk = 1000 + index
                code = f"SYN{pk}"
                name = f"合成用例 {pk}"
                row.update(indicator_id=code, indicator_pk=pk, indicator_name=name)
                db.execute("INSERT INTO p_indicator_item VALUES (" + ",".join("?" for _ in row) + ")",
                           list(row.values()))
                db.execute("INSERT INTO p_indicator_source(source_pk,indicator_pk,source_asset_id,"
                           "source_field_id,source_order,created_by,updated_by) VALUES(?,?,?,?,1,'test','test')",
                           (pk, pk, *sources[0][2:]))
                items += ((pk, code, name, *items[0][3:]),)
                sources += ((pk, pk, *sources[0][2:]),)
                declarations[code] = declarations[items[0][1]]
        with patch.object(seed, "_demo_seed", return_value=(items, sources, tables, fields)), \
                patch.object(seed, "_dependencies", return_value=declarations):
            result = run("setup", self.database, self.options)
            self.assertEqual(result["entities"], len(items))
            part, _, revision, *_ = control.current(published=False)
            workload = self.options.deployment.workloadId
            issuer = control.Identity(role="", user=workload)
            service = TypedIndicatorSnapshotService(
                AssetsService(), AuthorizationService(DatabaseAuthorizationRepository()),
                projection=part.projection, workload_id=workload, config=part.config,
            )
            service.managed = True
            lease = service.issue(issuer=issuer, identity=issuer, workload_id=workload, page_size=MAX_PAGE_SIZE)
            control.bind_export(lease, revision)
            auth = CatalogSnapshotFixture._credentials(lease)
            page = service.read_page(**auth)
            self.assertEqual(len(page["items"]), MAX_PAGE_SIZE)
            self.assertTrue(page["nextCursor"])
            last = service.read_page(cursor=page["nextCursor"], **auth)
            self.assertIsNone(last["nextCursor"])
            self.assertEqual(len(last["items"]), 3)
            self.assertEqual({e["code"] for e in page["items"] + last["items"]}, set(declarations))
            self.assertEqual(service.confirm_manifest(**auth)["entityCount"], len(items))
        excessive = sources + (sources[0],) * (MAX_METRIC_SOURCES - len(sources) + 1)
        with patch.object(seed, "_demo_seed", return_value=(items, excessive, tables, fields)), \
                self.assertRaisesRegex(MachineError, "SNAPSHOT_LIMIT"):
            run("refresh", self.database, self.options)
