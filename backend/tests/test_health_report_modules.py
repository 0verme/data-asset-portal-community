"""Check the ten real health projections together, including their different access scopes."""

import csv
import io
import json
import sqlite3
import unittest
from contextlib import closing
from itertools import count
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.authorization.persistence import seed_rbac
from backend.app.db.health_identity import enroll_bindings
from backend.app.fastapi.open_catalog import Quota, create_open_catalog
from backend.app.security.machine_policy import Authority, issue
from backend.tests import test_health_checks as samples
from backend.tests.test_machine_governance import BASE, MACHINE, PERMISSIONS, SCOPES, command, portal, submission
from backend.tests.test_open_catalog import Listener
from backend.tests.test_open_health import BATCH
from backend.tests.test_open_metric import writer

RULES = {
    "dwm": "MISSING_OWNER", "indicator": "METRIC_DEFINITION_GAPS", "report": "REPORT_LINK_MISSING",
    "apiAsset": "API_LINK_MISSING", "root": "ROOT_DEFINITION_GAPS", "codeTable": "CODE_TABLE_GAPS",
    "upstream": "MISSING_OWNER", "mapping": "FIELD_MAPPING_GAPS", "push": "PUSH_JOB_GAPS",
    "lineage": "AUDIT_OPEN_CYCLE_DETECTED",
}
REPORTS = BASE + "/reports"


class HealthReportModulesTests(unittest.TestCase):
    def setUp(self):
        self.sample = sample = samples.HealthChecksTests()
        self.addCleanup(sample.doCleanups)
        sample.setUp()
        directory = sample.path.parent
        with writer(sample.path) as db:
            db.execute("UPDATE dwp.p_indicator_item SET caliber_desc=' ' WHERE indicator_pk=10")
        self.sql = self.enterContext(closing(sqlite3.connect(sample.path)))
        with self.sql as db:
            seed_rbac(db, {"type": "sqlite", "database": sample.path}, schema="main")
            db.executemany("INSERT INTO p_role_permission VALUES('reader',?)",
                           [(p,) for p in (*PERMISSIONS, "upstream:read", "push:read")])
            db.execute("INSERT INTO p_admin_user(username,password_hash,role) VALUES('reviewer','unused','admin')")
            db.execute("UPDATE p_asset_table SET schema_name='sales' WHERE asset_id=10")
            db.execute("INSERT INTO p_audit_batch VALUES(?,?,'2026-01-01',?,'Y',?)",
                       (BATCH, BATCH, BATCH, '{"snapshot":{"state":"ACTIVE"}}'))
            db.execute("""INSERT INTO p_audit_fact VALUES(?,'one','CYCLE_DETECTED','hidden','hidden',
                       'HIGH','HIGH','OPEN','SALES','SALES.ORDERS','Y','{"asset_id":10,"node_key":"private"}')""",
                       (BATCH,))

        svc = Listener(directory, sample.path, catalog="health")
        self.web = portal(self, svc)
        self.auth = Authority(directory, svc.catalog)
        self.policy = directory / "policy.json"
        self.policy.touch(mode=0o600)
        token, credential = issue(self.auth.epoch, SCOPES)
        self.account = sample.account("indicator").model_dump()
        self.account.update(governanceSource="system", tokens=[credential])
        # Deliberately reuse the same alias and several numeric IDs across modules.
        self.grants = [sample.account(m).health[0] for m in sample.keys]
        tree = sample.account("dwm").health[0]
        self.grants.append(tree.model_copy(update={"module": "lineage", "auditBatch": BATCH}))
        self.enroll("reviewed")
        quota = Quota(count(0, 3).__next__)
        with patch("backend.app.fastapi.open_catalog.Quota", return_value=quota):
            app = create_open_catalog(self.auth, sample.catalog, None, inherited_unix=True,
                                      enable_governance_writes=True)
        self.client = self.enterContext(TestClient(app, client=None))
        self.client.headers["Authorization"] = "Bearer " + token

    def enroll(self, alias):
        grants = [g.model_copy(update={"ref": alias}) for g in self.grants]
        approvals = enroll_bindings(self.sample.catalog, self.sample.path.parent, self.auth.catalog, grants)
        self.account["health"] = [dict(g.model_dump(), **a) for g, a in zip(grants, approvals, strict=True)]
        self.bindings = {a["module"]: a["bindingId"] for a in approvals}
        self.alias = alias
        raw = json.dumps(dict(catalogId=self.auth.catalog, revision=self.auth.revision + 1,
                              epoch=self.auth.epoch, accounts=[self.account])).encode()
        self.policy.write_bytes(raw)
        self.auth.activate(raw)

    def submit(self, modules, reused=()):
        checks = [dict(module=m, ref=self.alias, ruleCode=RULES[m], recommendation="Separate scopes")
                  for m in modules]
        body = submission(checks=checks, policyRevision=self.auth.revision, title="Check " + ", ".join(modules))
        response = self.client.post(MACHINE + "reports", json=body)
        self.assertEqual(200, response.status_code, response.text)
        key = response.json()["data"]["reportId"]
        request = command(policyRevision=self.auth.revision, reportId=key, positions=list(range(1, len(checks) + 1)))
        tasks = self.client.post(MACHINE + "todos", json=request)
        self.assertEqual(200, tasks.status_code, tasks.text)
        items = tasks.json()["data"]["items"]
        expected = ["reused" if m in reused else "created" for m in modules]
        self.assertEqual(expected, [v["outcome"] for v in items])
        return key, {m: v["todoId"] for m, v in zip(modules, items, strict=True)}

    def test_shared_report_and_alias_rotation(self):
        key, tasks = self.submit(RULES)
        self.assertEqual(10, len(set(tasks.values())))
        self.assertEqual(10, len(set(self.bindings.values())))
        detail = self.web.get(REPORTS + "/" + key).json()["data"]
        self.assertEqual(("system", "error", 10), (detail["source"], detail["severity"], detail["checkedCount"]))
        self.assertEqual({m: ("checked", 1) for m in RULES},
                         {v["module"]: (v["status"], v["sampled"]) for v in detail["coverage"]})
        checks = {v["asset"]["module"]: v for v in detail["findings"]}
        self.assertEqual(self.bindings, {m: v["asset"]["bindingId"] for m, v in checks.items()})
        self.assertEqual(tasks, {m: v["todo"]["id"] for m, v in checks.items()})
        self.assertEqual("public_audit", checks["lineage"]["evidenceKind"])
        self.assertEqual("unauthorized", checks["lineage"]["impact"]["coverage"])
        self.assertEqual(["caliber_desc"], checks["indicator"]["missingFields"])
        self.assertNotIn("scopeDigest", str(detail))
        self.assertNotIn("private", str(detail))
        self.assertNotIn(self.sample.metric, str(detail))

        # Renaming the portal code and rotating policy aliases must preserve the approved UUID.
        with writer(self.sample.path) as db:
            db.execute("UPDATE dwp.p_indicator_item SET indicator_id='RENAMED' WHERE indicator_pk=10")
        original = self.bindings
        self.enroll("rechecked")
        self.assertEqual(original, self.bindings)
        latest, retried = self.submit(RULES, reused=RULES)
        self.assertNotEqual(latest, key)
        self.assertEqual(tasks, retried)
        page = self.web.get(BASE).json()
        self.assertEqual(10, page["total"])
        self.assertEqual({"system"}, {v["source"] for v in page["items"]})
        self.assertNotIn("Separate scopes", str(page))
        indexed = {v["id"]: v["health"] for v in page["items"]}
        for m, task in tasks.items():
            self.assertEqual((latest, self.bindings[m]),
                             (indexed[task]["reportId"], indexed[task]["asset"]["bindingId"]))
        self.assertEqual("RENAMED", indexed[tasks["indicator"]]["asset"]["assetId"])
        export = self.web.get(BASE + "/export")
        self.assertEqual(200, export.status_code)
        links = {row[0]: row[-1] for row in csv.reader(io.StringIO(export.text))}
        for module in ("upstream", "mapping", "root", "push", "codeTable"):
            self.assertEqual(f"{module}:1", links[tasks[module]])
        self.assertEqual(2, self.web.get(REPORTS, params={"bindingId": original["lineage"]}).json()["total"])

    def test_mixed_reports_hidden_before_filtering_counts_and_pagination(self):
        visible, first = self.submit(["dwm"])
        mixed, tasks = self.submit(RULES, reused=first)
        self.assertEqual(2, self.web.get(REPORTS).json()["total"])
        for module in ("upstream", "push"):
            with self.subTest(module=module):
                permission = module + ":read"
                with self.sql as db:
                    db.execute("DELETE FROM p_role_permission WHERE permission_code=? "
                               "AND role_code IN ('reader','admin')", (permission,))
                page = self.web.get(REPORTS, params={"pageSize": 1}).json()
                self.assertEqual((1, visible), (page["total"], page["items"][0]["id"]))
                for params in ({"q": module}, {"bindingId": self.bindings[module]}):
                    self.assertEqual(0, self.web.get(REPORTS, params=params).json()["total"])
                self.assertEqual(404, self.web.get(REPORTS + "/" + mixed).status_code)
                self.assertEqual(1, self.web.get(REPORTS, params={"todoId": tasks["dwm"]}).json()["total"])
                allowed = self.web.get(BASE).json()
                self.assertEqual(9, allowed["total"])
                self.assertNotIn(mixed, str(allowed))
                self.assertNotIn(tasks[module], str(allowed))
                self.assertNotIn("Separate scopes", str(allowed))
                for suffix in ("", "/history"):
                    self.assertEqual(404, self.web.get(BASE + "/" + tasks[module] + suffix).status_code)
                export = self.web.get(BASE + "/export")
                self.assertEqual(200, export.status_code)
                self.assertIn(tasks["dwm"], export.text)
                self.assertNotIn(tasks[module], export.text)
                retry = command(reportId=mixed, positions=[1])
                for method, path, args in (
                    ("POST", "todos", {"json": retry}),
                    ("GET", "results", {"params": {"reportId": mixed, "policyRevision": 1}}),
                ):
                    result = self.client.request(method, MACHINE + path, **args)
                    self.assertEqual(403, result.status_code, result.text)
                with self.sql as db:
                    db.executemany("INSERT INTO p_role_permission VALUES(?,?)",
                                   [(r, permission) for r in ("reader", "admin")])
                self.assertEqual(2, self.web.get(REPORTS).json()["total"])

    def test_lineage_recheck_and_metric_retirement(self):
        report, tasks = self.submit(["lineage", "indicator"])
        with self.sql as db:
            db.execute("UPDATE p_audit_batch SET catalog_visible='N'")
        query = {"reportId": report, "policyRevision": 1}
        items = self.client.get(MACHINE + "results", params=query).json()["data"]["items"]
        self.assertEqual(["unknown", "observed"], [i["recheck"] for i in items])
        self.assertEqual("pending", items[0]["status"])
        repeated = self.client.post(MACHINE + "todos", json=command(reportId=report, positions=[1, 2]))
        self.assertEqual(["skipped", "reused"], [i["outcome"] for i in repeated.json()["data"]["items"]])
        with writer(self.sample.path) as db:
            db.execute("UPDATE dwp.p_indicator_item SET is_deleted='Y' WHERE indicator_pk=10")
        self.assertEqual(403, self.client.get(MACHINE + "results", params=query).status_code)
        self.assertEqual(0, self.web.get(REPORTS).json()["total"])
        self.assertEqual(404, self.web.get(BASE + "/" + tasks["indicator"]).status_code)
        remaining = self.web.get(BASE).json()
        self.assertEqual([tasks["lineage"]], [v["id"] for v in remaining["items"]])
        self.assertIsNone(remaining["items"][0]["health"]["reportId"])

    def test_catalog_rotation_retires_old_bindings_even_when_pk_survives(self):
        from backend.app.db.metric_identity import enroll
        from backend.tests.test_open_metric import ref

        old, tasks = self.submit(["indicator", "dwm"])
        sample = self.sample
        next_catalog = enroll(sample.path, sample.path.parent, rotate=True)
        self.assertNotEqual(self.auth.catalog, next_catalog)
        self.assertEqual(404, self.web.get(REPORTS + "/" + old).status_code)
        self.assertEqual(0, self.web.get(BASE).json()["total"])
        for key in tasks.values():
            self.assertEqual(404, self.web.get(BASE + "/" + key + "/history").status_code)
        grants = [sample.account("indicator").health[0].model_copy(update={"key": ref(sample.path)}),
                  sample.account("dwm").health[0]]
        new = enroll_bindings(sample.catalog, sample.path.parent, next_catalog, grants)
        self.assertTrue(all(g["bindingId"] != self.bindings[g["module"]] for g in new))
        self.assertEqual(0, self.web.get(REPORTS).json()["total"])
