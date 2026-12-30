"""Machine and portal share a real SQLite catalog with independent identities."""
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app.application import Identity
from backend.app.authorization.persistence import seed_rbac
from backend.app.authorization.repository import DatabaseAuthorizationRepository
from backend.app.contracts.open_governance import RESULTS, SUBMIT, TODOS
from backend.app.contracts.open_health import HEALTH, HealthGrant
from backend.app.db.health_identity import enroll_bindings
from backend.app.db.machine_catalog import MachineCatalog
from backend.app.fastapi.open_catalog import Quota, create_open_catalog
from backend.app.fastapi_app import create_fastapi_app
from backend.app.security.machine_policy import Authority, issue
from backend.tests.test_open_catalog import Listener, fixture, grant_table
from backend.tests.test_open_health import DWM

SCOPES = [HEALTH, SUBMIT, TODOS, RESULTS]
BASE = "/api/governance-todos"
MACHINE = "/open/v1/health/"
RULES = ("MISSING_OWNER", "MISSING_DESCRIPTION")
PERMISSIONS = ("governance_todo:read", "governance_todo:write", "governance_todo:batch:write")


def prepare(directory):
    path = directory / "catalog.db"
    fixture(path, extra=True)
    config = {"type": "sqlite", "database": path}
    with closing(sqlite3.connect(path)) as db, db:
        seed_rbac(db, config, schema="main")
        db.executemany("INSERT INTO p_role_permission VALUES('reader',?)", [(p,) for p in PERMISSIONS])
        db.execute("INSERT INTO p_admin_user(username,password_hash,role) VALUES('reviewer','unused','admin')")
    listener = Listener(directory, path)
    machine = MachineCatalog(config)
    approved, = enroll_bindings(machine, directory, listener.catalog, [HealthGrant(**DWM)])
    account = dict(subject="review", role="reader", governanceSource="ai",
                   tables=[grant_table(10, [(1, "amount")])], health=[{**DWM, **approved}])
    return listener, machine, account


def portal(case, svc):
    case.enterContext(patch.dict(os.environ, {
        "ASSET_DB_PROFILE": "community_sqlite", "ASSET_DB_CONFIG_PATH": str(svc.config),
        "PUBLIC_CATALOG_PROFILE": "internal", "APP_ENV": "test",
    }))
    app = create_fastapi_app(
        identity_resolver=lambda request: Identity(role="admin", user="reviewer", name="Reviewer", session_version=0),
        authorization_repository_instance=DatabaseAuthorizationRepository(),
    )
    return case.enterContext(TestClient(app))


def command(**kwargs):
    return {"requestId": str(uuid4()), "policyRevision": 1, "dryRun": False, **kwargs}


def submission(**kwargs):
    checks = [dict(module="dwm", ref="sales", ruleCode=rule, recommendation="Review metadata") for rule in RULES]
    return command(**{"title": "Warehouse review", "summary": "Two sampled gaps", "checks": checks, **kwargs})


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.svc, self.machine, self.account = prepare(directory)
        self.addCleanup(self.machine.engine.dispose)
        self.sql = self.enterContext(closing(sqlite3.connect(self.machine.path)))
        self.portal = portal(self, self.svc)
        self.auth = Authority(directory, self.svc.catalog)
        self.policy = directory / "policy.json"
        self.policy.touch(mode=0o600)
        self.token, credential = issue(self.auth.epoch, SCOPES)
        self.reader, readonly = issue(self.auth.epoch, [HEALTH])
        self.account["tokens"] = [credential, readonly]
        self.activate()
        self.now = 0
        quota = Quota(lambda: self.now)
        with patch("backend.app.fastapi.open_catalog.Quota", return_value=quota):
            app = create_open_catalog(self.auth, self.machine, None, inherited_unix=True,
                                      enable_governance_writes=True)
        self.client = self.enterContext(TestClient(app, client=None))

    def activate(self):
        data = json.dumps(dict(catalogId=self.auth.catalog, revision=self.auth.revision + 1,
                               epoch=self.auth.epoch, accounts=[self.account])).encode()
        self.policy.write_bytes(data)
        self.auth.activate(data)

    def send(self, name, args, status=200, token=None):
        self.now += 3
        method, key = ("GET", "params") if name == "results" else ("POST", "json")
        result = self.client.request(method, MACHINE + name, **{key: args},
                                     headers={"Authorization": "Bearer " + (token or self.token)})
        self.assertEqual(status, result.status_code, result.text)
        return result.json()["data" if status == 200 else "error"]

    def test_submit_and_link(self):
        body = submission()
        self.send("reports", body, 403, self.reader)
        preview = self.send("reports", dict(body, dryRun=True))
        self.assertIsNone(preview["reportId"])
        self.assertEqual(0, self.sql.execute("SELECT count(*) FROM p_health_report").fetchone()[0])
        report = self.send("reports", body)
        self.assertEqual(report, self.send("reports", body))
        self.assertEqual("IDEMPOTENCY_CONFLICT",
                         self.send("reports", dict(body, title="New"), 409)["code"])
        key = report["reportId"]
        batch = command(reportId=key, positions=[1, 2, 3])
        self.assertEqual(["would_create", "would_create", "skipped"],
                         [v["outcome"] for v in self.send("todos", dict(batch, dryRun=True))["items"]])
        created = self.send("todos", batch)
        self.assertEqual(["created", "created", "skipped"], [v["outcome"] for v in created["items"]])
        self.assertEqual(created, self.send("todos", batch))
        self.assertEqual(2, self.portal.get(BASE).json()["total"])
        detail = self.portal.get(BASE + "/reports/" + key).json()["data"]
        self.assertEqual(10, len(detail["coverage"]))
        first = detail["findings"][0]
        self.assertEqual(["owner_name"], first["missingFields"])
        todo = first["todo"]["id"]
        task = self.portal.get(BASE + "/" + todo).json()["data"]
        self.assertEqual(first["asset"], task["health"]["asset"])
        self.assertEqual(1, self.portal.get(BASE + "/reports", params={"todoId": todo}).json()["total"])

    def change(self, statement, params=()):
        with self.sql as db:
            db.execute(statement, params)

    def test_assigned_health_task_disappears_from_notifications_after_binding_loss(self):
        rid = self.send("reports", submission())["reportId"]
        item, = self.send("todos", command(reportId=rid, positions=[1]))["items"]
        task_id = item["todoId"]
        self.change("UPDATE p_governance_todo SET assignee='reviewer' WHERE todo_id=?", (task_id,))
        self.change("INSERT INTO p_menu(menu_code, menu_name) VALUES('governanceTodos','Governance')")
        inbox = "/api/account/notifications"
        page = self.portal.get(inbox).json()
        self.assertEqual(1, page["unread"])
        notice, = page["items"]
        self.assertEqual(task_id, notice["id"])
        receipt = dict(id=task_id, version=notice["version"])
        self.change("INSERT OR REPLACE INTO p_asset_table(asset_id,table_name) VALUES(10,'orders')")
        page = self.portal.get(inbox).json()
        self.assertEqual(([], 0, 0), (page["items"], page["total"], page["unread"]))
        self.assertEqual(404, self.portal.post(inbox + "/read", json=receipt).status_code)

    def test_binding_and_subject_authority(self):
        from pydantic import ValidationError
        from backend.app.contracts.open_catalog import Account

        binding = self.account["health"][0]["bindingId"]
        other = dict(module="push", ref="other", recordId=15, key="job", parentId=1,
                     parentKey="push", bindingId=binding)
        with self.assertRaises(ValidationError):
            Account.model_validate(dict(self.account, health=self.account["health"] + [other]))
        key = self.send("reports", submission())["reportId"]
        self.account["health"] = [other]
        self.activate()
        self.send("reports", submission(policyRevision=2, checks=[dict(module="push", ref="other")]), 403)
        self.send("results", dict(reportId=key, policyRevision=2), 403)
        self.account["health"] = [dict(DWM, recordId=20, bindingId=binding)]
        self.account["tables"] = [grant_table(20, [(4, "amount")])]
        self.activate()
        self.send("reports", submission(policyRevision=3), 403)
        self.send("todos", command(reportId=key, positions=[1], policyRevision=3), 403)
        self.account["health"] = [DWM]
        self.account["tables"] = [grant_table(10, [(1, "amount")])]
        self.activate()
        self.send("reports", submission(policyRevision=4), 403)
        self.assertEqual(0, self.portal.get(BASE).json()["total"])

    def test_report_filters_require_every_live_binding(self):
        approved, = enroll_bindings(self.machine, self.auth.directory, self.auth.catalog,
                                    [HealthGrant(**dict(DWM, recordId=20, ref="another"))])
        self.account["health"].append({**DWM, **approved, "recordId": 20})
        self.account["tables"].append(grant_table(20, [(4, "amount")]))
        self.activate()
        checks = submission()["checks"]
        checks.append(dict(module="dwm", ref="another"))
        key = self.send("reports", submission(checks=checks, policyRevision=2))["reportId"]
        batch = command(policyRevision=2, reportId=key, positions=[1, 3])
        one, summary = self.send("todos", batch)["items"]
        self.assertEqual("skipped", summary["outcome"])
        path = BASE + "/" + one["todoId"]
        self.assertEqual(key, self.portal.get(path).json()["data"]["health"]["reportId"])
        self.change("DELETE FROM p_health_binding WHERE asset_pk=20")
        self.assertEqual(404, self.portal.get(BASE + "/reports/" + key).status_code)
        for params in ({"q": "Warehouse"}, {"todoId": one["todoId"]}, {"bindingId": approved["bindingId"]}):
            self.assertEqual(0, self.portal.get(BASE + "/reports", params=params).json()["total"])
        self.assertIsNone(self.portal.get(path).json()["data"]["health"]["reportId"])
        self.send("todos", batch, 403)
        self.change("INSERT OR REPLACE INTO p_asset_table(asset_id,table_name) VALUES(10,'orders')")
        for endpoint in (path, path + "/history"):
            self.assertEqual(404, self.portal.get(endpoint).status_code)
        page = self.portal.get(BASE).json()
        self.assertEqual(0, page["total"])
        self.assertFalse(any(page["counts"].values()))
        self.assertNotIn(one["todoId"], self.portal.get(BASE + "/export").text)
        self.send("reports", submission(policyRevision=2), 403)

    def test_dedupe_renamed_alias_human_fields_and_status(self):
        first = self.send("reports", submission())["reportId"]
        original = command(reportId=first, positions=[1, 2])
        a, b = self.send("todos", original)["items"]
        path = BASE + "/" + a["todoId"]
        body = dict(title="Keep", description="Written by reviewer", note="Private handling notes",
                    priority="low", dueDate="2031-01-01", version=1, assignee="reviewer",
                    resolution="Do not change", assets=[])
        self.assertEqual(422, self.portal.put(path, json=body).status_code)
        body["assets"] = [dict(assetType="table", assetId="10")]
        self.assertEqual(200, self.portal.put(path, json=body).status_code)
        ignored = self.portal.post(path + "/actions", json=dict(version=2, action="ignore", reason="Accepted"))
        before = ignored.json()["data"]
        deleted = self.portal.post(BASE + "/" + b["todoId"] + "/actions",
                                   json=dict(version=1, action="delete", reason="Duplicate"))
        self.assertTrue(deleted.json()["data"]["deleted"])
        self.account["health"][0]["ref"] = "renamed"
        self.activate()
        self.send("todos", original, 409)
        replay = self.send("todos", dict(original, policyRevision=2))
        self.assertIsNone(replay["items"][1]["todoId"])
        checks = [dict(item, ref="renamed") for item in submission()["checks"]]
        next_id = self.send("reports", submission(policyRevision=2, checks=checks))["reportId"]
        batch = command(policyRevision=2, reportId=next_id, positions=[1, 2])
        newer = self.send("todos", batch)["items"]
        self.assertEqual(["reused", "skipped"], [item["outcome"] for item in newer])
        self.assertEqual(a["todoId"], newer[0]["todoId"])
        self.assertEqual(2, self.sql.execute("SELECT count(*) FROM p_governance_todo").fetchone()[0])
        self.assertEqual(3, self.portal.get(path + "/history").json()["total"])
        after = self.portal.get(path).json()["data"]
        self.assertEqual(next_id, after["health"]["reportId"])
        self.assertEqual(before.pop("status"), after.pop("status"))
        self.assertEqual({k: v for k, v in before.items() if k != "health"},
                         {k: v for k, v in after.items() if k != "health"})
        self.change("UPDATE p_asset_table SET owner_name='Owner' WHERE asset_id=10")
        result = self.send("results", dict(policyRevision=2, reportId=first))
        self.assertNotIn("Private", str(result))
        self.assertEqual("not_observed", result["items"][0]["recheck"])
        self.assertEqual("ignored", result["items"][0]["status"])
        self.assertIsNone(result["items"][1]["todoId"])
        self.assertEqual("not_observed", self.send("todos", batch)["items"][0]["recheck"])
        self.change("UPDATE p_asset_field SET field_name='other' WHERE field_id=1")
        result = self.send("results", dict(policyRevision=2, reportId=first))
        self.assertEqual("unknown", result["items"][0]["recheck"])
        self.assertEqual("ignored", result["items"][0]["status"])

    def test_failure_rolls_back_all_effects_and_retry_is_safe(self):
        args = submission()
        self.send("reports", submission(checks=[dict(module="dwm", ref="sales", ruleCode="INVENTED")]), 404)
        self.send("reports", dict(args, source="system"), 422)
        self.change("""CREATE TRIGGER reject_audit AFTER INSERT ON p_operation_log
                       BEGIN UPDATE p_asset_table SET owner_name='forbidden'; END""")
        self.send("reports", args, 503)
        for table in ("p_health_report", "p_health_finding", "p_health_receipt", "p_operation_log"):
            self.assertEqual(0, self.sql.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
        self.assertIsNone(self.sql.execute("SELECT owner_name FROM p_asset_table WHERE asset_id=10").fetchone()[0])
        self.change("DROP TRIGGER reject_audit")
        report = self.send("reports", args)["reportId"]
        batch = command(reportId=report, positions=[1, 2])
        self.change("DELETE FROM p_role_permission WHERE role_code='reader' AND permission_code=?", (PERMISSIONS[2],))
        self.send("todos", batch, 403)
        self.change("INSERT INTO p_role_permission VALUES('reader',?)", (PERMISSIONS[2],))
        self.change("""CREATE TRIGGER reject_event AFTER INSERT ON p_governance_todo_event
                       BEGIN SELECT RAISE(ABORT, 'unavailable'); END""")
        self.send("todos", batch, 503)
        self.assertEqual(0, self.portal.get(BASE).json()["total"])
        self.change("DROP TRIGGER reject_event")
        self.send("todos", batch)
        self.assertEqual(2, self.portal.get(BASE).json()["total"])
        self.assertEqual(2, self.sql.execute("SELECT count(*) FROM p_health_receipt").fetchone()[0])
        self.assertEqual(2, self.sql.execute("SELECT count(*) FROM p_operation_log").fetchone()[0])
        self.assertNotIn(args["summary"], self.svc.audit.read_text())
        self.change("DELETE FROM p_role_permission WHERE role_code='reader' AND permission_code=?", (PERMISSIONS[0],))
        self.send("todos", batch, 403)
        self.send("results", dict(reportId=report, policyRevision=1), 403)

    def test_wal_revocation_during_audit_and_retry(self):
        from backend.app.fastapi.open_catalog import audit

        self.change("PRAGMA journal_mode=WAL")
        report = self.send("reports", submission())["reportId"]
        self.send("todos", command(reportId=report, positions=[1]))

        def revoke(*args, **kwargs):
            audit(*args, **kwargs)
            if args[4] == "release_check":
                with closing(sqlite3.connect(self.machine.path)) as db, db:
                    db.execute("DELETE FROM p_role_permission WHERE role_code='reader' AND permission_code=?",
                               (PERMISSIONS[0],))

        args = dict(reportId=report, policyRevision=1)
        with patch("backend.app.fastapi.open_catalog.audit", side_effect=revoke):
            self.send("results", args, 403)
        self.change("INSERT INTO p_role_permission VALUES('reader',?)", (PERMISSIONS[0],))
        self.assertEqual("tracked", self.send("results", args)["items"][0]["outcome"])

    def test_lost_field_approval_is_unknown(self):
        field = dict(module="dwm", ref="sales", ruleCode="FIELD_DESCRIPTION_GAPS")
        key = self.send("reports", submission(checks=[field]))["reportId"]
        self.send("todos", command(reportId=key, positions=[1]))
        self.assertNotIn("scopeDigest", self.portal.get(BASE + "/reports/" + key).text)
        self.account["tables"][0]["fields"] = []
        self.activate()
        item, = self.send("results", dict(policyRevision=2, reportId=key))["items"]
        self.assertEqual(("unknown", "pending"), (item["recheck"], item["status"]))

    def test_wrong_qualified_name_denies_summary_and_tasks(self):
        rid = self.send("reports", submission())["reportId"]
        self.account["tables"][0]["qualifiedName"] = "elsewhere.orders"
        self.activate()
        self.send("results", dict(policyRevision=2, reportId=rid), 403)
        self.send("reports", submission(policyRevision=2, checks=[dict(module="dwm", ref="sales")]), 403)
        self.send("todos", command(policyRevision=2, reportId=rid, positions=[1]), 403)

    def test_out_of_order_task_uses_newest_evidence_and_index(self):
        from backend.app.services.machine_governance import _latest

        old, new = (self.send("reports", submission())["reportId"] for _ in range(2))
        items = self.send("todos", command(reportId=old, positions=[2, 1]))["items"]
        for item in items:
            task = self.portal.get(BASE + "/" + item["todoId"]).json()["data"]
            self.assertEqual(new, task["health"]["reportId"])
        from sqlalchemy import event

        def explain(conn, cursor, statement, params, context, many):
            plan = self.sql.execute("EXPLAIN QUERY PLAN " + statement, params)
            details = str(plan.fetchall())
            self.assertIn("idx_health_finding", details)
            self.assertNotIn("TEMP B-TREE", details)

        with self.machine.engine.connect() as connection:
            event.listen(connection, "before_cursor_execute", explain)
            connection.execute(_latest(["a", "b"]))

    def test_concurrent_first_submissions_and_system_source(self):
        from concurrent.futures import ThreadPoolExecutor

        secret, token = issue(self.auth.epoch, SCOPES)
        self.account.update(tokens=[token], governanceSource="system")
        self.activate()
        self.token = secret
        rid = self.send("reports", submission(policyRevision=2))["reportId"]

        def submit(_):
            args = command(policyRevision=2, reportId=rid, positions=[1])
            return self.send("todos", args)["items"][0]

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, range(2)))
        self.assertEqual({"created", "reused"}, {result["outcome"] for result in results})
        first, second = results
        self.assertEqual(first["todoId"], second["todoId"])
        item, = self.portal.get(BASE).json()["items"]
        self.assertEqual("system", item["source"])
        self.assertEqual(1, self.portal.get(BASE + "/" + item["id"] + "/history").json()["total"])

    def test_writer_waits_before_opening_sqlite_and_releases_after_commit(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event, Lock
        from unittest.mock import Mock

        from backend.app.db import health_transaction
        from backend.app.fastapi import open_catalog

        # Pause the first request in its real transaction. Synchronize on the
        # contender arriving, not on SQLite timing out or an arbitrary sleep.
        inside, waiting, resume = Event(), Event(), Event()
        lock = Lock()
        audit = open_catalog.audit

        def pause(*args, **kwargs):
            audit(*args, **kwargs)
            if args[4] == "commit_check" and not inside.is_set():
                inside.set()
                self.assertTrue(resume.wait(2))

        def acquire(*args, **kwargs):
            if lock.locked():
                waiting.set()
            return lock.acquire(*args, **kwargs)

        gate = Mock(acquire=acquire, release=lock.release)
        with (
            patch.object(self.machine, "governance_write_lock", gate, create=True),
            patch.object(health_transaction, "writer_connection", wraps=health_transaction.writer_connection) as writer,
            patch.object(open_catalog, "audit", side_effect=pause),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            first = pool.submit(self.send, "reports", submission())
            try:
                self.assertTrue(inside.wait(2))
                second = pool.submit(self.send, "reports", submission())
                self.assertTrue(waiting.wait(2))
                self.assertEqual(1, writer.call_count)
                self.assertFalse(second.done())
            finally:
                resume.set()
            self.assertNotEqual(first.result()["reportId"], second.result()["reportId"])
            self.assertEqual(2, writer.call_count)
            self.assertFalse(lock.locked())

    def test_writer_budget_and_cancellation_do_not_open_a_connection(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        from backend.app.db import health_transaction
        from backend.app.security.machine_policy import MachineError

        for reason in ("cancel", "expire"):
            for when in ("before", "waiting", "acquired"):
                with self.subTest(reason=reason, when=when):
                    clock = Mock()
                    clock.monotonic.return_value = 0
                    check = SimpleNamespace(stop=Mock(), deadline=0.01)
                    check.stop.is_set.return_value = False

                    gate = Mock()

                    def interrupt(**kwargs):
                        gate.acquire.side_effect = AssertionError("waited again after cancellation or expiry")
                        if reason == "cancel":
                            check.stop.is_set.return_value = True
                        else:
                            clock.monotonic.return_value = check.deadline
                        return when == "acquired"

                    gate.acquire.side_effect = interrupt
                    if when == "before":
                        interrupt()
                    with (
                        patch.object(health_transaction, "time", clock),
                        patch.object(self.machine, "governance_write_lock", gate, create=True),
                        patch.object(health_transaction, "writer_connection") as writer,
                        self.assertRaises(MachineError) as error,
                        health_transaction.transaction(self.machine, check, True),
                    ):
                        self.fail("stopped writer entered a transaction")
                    self.assertEqual("BUDGET_EXCEEDED", error.exception.code)
                    writer.assert_not_called()
                    if when == "before":
                        gate.acquire.assert_not_called()
                    else:
                        gate.acquire.assert_called_once()
                        self.assertLessEqual(gate.acquire.call_args.kwargs["timeout"], check.deadline)
                    self.assertEqual(int(when == "acquired"), gate.release.call_count)

    def test_writer_checks_permissions_after_waiting(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from unittest.mock import Mock

        lock = self.machine.governance_write_lock
        waiting = Event()

        def acquire(**kwargs):
            waiting.set()
            return lock.acquire(**kwargs)

        observed = Mock(acquire=acquire, release=lock.release)
        with patch.object(self.machine, "governance_write_lock", observed), ThreadPoolExecutor(1) as pool:
            with lock:
                pending = pool.submit(self.send, "reports", submission(), 403)
                self.assertTrue(waiting.wait(2))
                self.change("DELETE FROM p_role_permission WHERE role_code='reader' AND permission_code=?",
                            (PERMISSIONS[1],))
            self.assertEqual("SCOPE_DENIED", pending.result()["code"])
        for table in ("p_health_report", "p_health_receipt", "p_operation_log"):
            self.assertEqual(0, self.sql.execute(f"SELECT count(*) FROM {table}").fetchone()[0])

    def test_failed_connection_releases_writer_and_reads_do_not_queue(self):
        from backend.app.db import health_transaction

        with patch.object(health_transaction, "writer_connection", side_effect=OSError):
            self.send("reports", submission(), 503)
        report = self.send("reports", submission())["reportId"]
        with self.machine.governance_write_lock:
            self.send("reports", submission(dryRun=True))
            self.send("results", dict(policyRevision=1, reportId=report))

    def test_wal_changes_inside_each_read_snapshot_block_release(self):
        from backend.app.services import machine_governance

        self.change("PRAGMA journal_mode=WAL")
        rid = self.send("reports", submission())["reportId"]
        task = self.send("todos", command(reportId=rid, positions=[1]))["items"][0]["todoId"]
        original = machine_governance._tasks
        for name, query in (("results", dict(reportId=rid, policyRevision=1)),
                            ("todos", command(reportId=rid, positions=[1], dryRun=True))):
            for revoke, restore, status, during in (
                ("UPDATE p_role SET enabled='N' WHERE role_code='reader'",
                 "UPDATE p_role SET enabled='Y' WHERE role_code='reader'", 403, 1),
                ("UPDATE p_health_binding SET active='N'", "UPDATE p_health_binding SET active='Y'", 403, 1),
                ("UPDATE p_governance_todo SET is_deleted='Y'",
                 "UPDATE p_governance_todo SET is_deleted='N'", 503, 1),
                ("UPDATE p_governance_todo SET is_deleted='Y'",
                 "UPDATE p_governance_todo SET is_deleted='N'", 503, 2),
            ):
                with self.subTest(name=name, change=revoke, view=during):
                    calls = 0

                    def concurrent_change(*args):
                        nonlocal calls
                        result = original(*args)
                        calls += 1
                        if calls == during:
                            with closing(sqlite3.connect(self.machine.path)) as db, db:
                                db.execute(revoke)
                        return result

                    with patch.object(machine_governance, "_tasks", side_effect=concurrent_change):
                        error = self.send(name, query, status)
                        self.assertNotIn(task, str(error))
                    self.assertEqual(during if status == 403 else 2, calls)
                    self.change(restore)
                    self.assertEqual(task, self.send(name, query)["items"][0]["todoId"])
