"""Real SQLite machine admission, health grants, keysets and publication boundaries."""

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.contracts.open_catalog import Account
from backend.app.contracts.open_health import HEALTH
from backend.app.db.machine_catalog import MachineCatalog
from backend.app.db.machine_health import open_audit_rows
from backend.app.fastapi.open_catalog import Quota, audit, create_open_catalog
from backend.app.security.machine_policy import Authority, issue
from backend.tests.test_open_catalog import fixture, grant_table
from backend.tests.test_open_metric import INSERT, enroll, ref, writer

ROOT = "/open/v1/health/"
DWM = dict(module="dwm", ref="sales", key="orders", recordId=10)
BATCH = "a" * 64


class HealthTransportTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = directory / "catalog.db"
        fixture(self.path, extra=True)
        self.db = MachineCatalog({"type": "sqlite", "database": self.path})
        self.addCleanup(self.db.engine.dispose)
        self.authority = Authority(directory, "test")
        self.log = directory / "audit.jsonl"
        self.log.touch(mode=0o600)
        self.policy = directory / "policy.json"
        self.policy.touch(mode=0o600)
        self.token, credential = issue(self.authority.epoch, [HEALTH])
        self.other, second = issue(self.authority.epoch, [HEALTH])
        self.old, legacy = issue(self.authority.epoch, ["catalog.search", "catalog.table.schema"])
        self.record = dict(subject="inspect", role="reader", tables=[grant_table(10, [(1, "amount")])],
                           tokens=[credential, second, legacy], health=[dict(DWM)])
        self.activate()
        # Advance only the admission clock. Keep real transaction and response deadlines.
        self.now = 0
        quota = Quota(lambda: self.now)
        with patch("backend.app.fastapi.open_catalog.Quota", return_value=quota):
            self.app = create_open_catalog(self.authority, self.db, None)
        self.client = self.enterContext(TestClient(self.app, client=("127.0.0.1", 12345)))

    def activate(self):
        raw = json.dumps(dict(epoch=self.authority.epoch, catalogId="test",
                              revision=self.authority.revision + 1, accounts=[self.record])).encode()
        self.policy.write_bytes(raw)
        self.authority.activate(raw)

    def change(self, stmt, args=()):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(stmt, args)

    def get(self, operation, status=200, token=None, **params):
        self.now += 3
        response = self.client.get(ROOT + operation, params=params,
                                   headers={"Authorization": "Bearer " + (token or self.token)})
        self.assertEqual(status, response.status_code, response.text[:220])
        self.assertEqual("no-store", response.headers["cache-control"])
        body = response.json()
        if status == 200:
            self.assertTrue(body["observedAt"])
            self.assertEqual("reviewed_only", body["data"]["coverage"])
            self.assertEqual(self.authority.revision, body["data"]["policyRevision"])
            return body["data"]
        return body["error"]["code"]

    def summary(self):
        return {m["module"]: m for m in self.get("summary")["modules"]}

    def test_grants_roles_no_writes_and_unknown_is_not_healthy(self):
        spec = self.app.openapi()
        for endpoint in ("summary", "issues", "evidence"):
            path = ROOT + endpoint
            self.assertEqual(["get"], list(spec["paths"][path]))
            self.assertEqual(HEALTH, spec["paths"][path]["get"]["x-required-scope"])
            self.assertEqual("SCOPE_DENIED", self.get(endpoint, 403, token=self.old))
            self.assertEqual(404, self.client.post(path).status_code)
            self.assertEqual(422, self.client.post(path, json={"title": "No"}).status_code)
        self.assertEqual("INVALID_ARGUMENT", self.get("issues", 422, module="system"))
        self.assertEqual("INVALID_ARGUMENT", self.get("summary", 422, sql="unused"))
        self.assertEqual("INVALID_ARGUMENT", self.get("issues", 422, module=["root", "dwm"]))
        for limit in (0, 21, "1.5"):
            self.get("issues", 422, module="dwm", limit=limit)
        self.record["health"].append(dict(module="upstream", recordId=1, key="crm", ref="source"))
        self.activate()
        summary = self.summary()
        self.assertEqual(10, len(summary))
        self.assertIsNone(summary["upstream"]["issues"])
        self.get("issues", 403, module="upstream")
        self.change("INSERT INTO p_permission VALUES('upstream:read','upstream','read','read',NULL)")
        self.change("INSERT INTO p_role_permission VALUES('reader','upstream:read')")
        self.assertEqual("unknown", self.summary()["upstream"]["status"])
        self.change("DELETE FROM p_role_permission WHERE permission_code='metadata:read'")
        self.get("summary", 403)

    def test_whitespace_summary_page_and_evidence_are_consistent(self):
        blank = "\u3000\t\n\r\u00a0"
        self.change("UPDATE p_asset_table SET owner_name=?,table_desc=?,source_key=? WHERE asset_id=10",
                    (blank, blank, blank))
        self.change("UPDATE p_asset_field SET field_cn_name='field',field_desc=? WHERE field_id=1", (blank,))
        self.assertEqual(3, self.summary()["dwm"]["issues"])
        rules = {item["ruleCode"] for item in self.get("issues", module="dwm")["items"]}
        self.assertEqual({"MISSING_OWNER", "MISSING_DESCRIPTION", "FIELD_DESCRIPTION_GAPS"}, rules)
        detail = self.get("evidence", module="dwm", ref="sales", ruleCode="MISSING_OWNER")
        self.assertEqual(["owner_name"], detail["missingFields"])
        self.change("UPDATE p_asset_table SET owner_name=?,table_desc=? WHERE asset_id=10",
                    (blank + "owner", "document" + blank))
        self.change("UPDATE p_asset_field SET field_desc=? WHERE field_id=1", (blank + "field",))
        self.assertEqual(0, self.summary()["dwm"]["issues"])
        self.get("evidence", 404, module="dwm", ref="sales", ruleCode="MISSING_OWNER")

    def test_cursor_projection_scope_and_lost_access(self):
        args = dict(module="dwm", limit=1)
        first = self.get("issues", **args)
        self.assertTrue(first["page"]["truncated"])
        cursor = first["page"]["nextCursor"]
        args.update(cursor=cursor)
        self.get("issues", 409, token=self.other, **args)
        self.get("issues", 409, **{**args, "limit": 2})
        self.get("issues", 409, **{**args, "cursor": cursor + "a"})
        self.change("UPDATE p_asset_table SET owner_name='private' WHERE asset_id=30")
        second = self.get("issues", **args)
        self.assertNotEqual(first["items"], second["items"])
        self.change("UPDATE p_asset_table SET owner_name='private' WHERE asset_id=10")
        self.assertEqual("CURSOR_STALE", self.get("issues", 409, **args))
        args["cursor"] = self.get("issues", module="dwm", limit=1)["page"]["nextCursor"]
        self.activate()
        self.get("issues", 409, **args)
        self.change("UPDATE p_asset_field SET field_name='replaced' WHERE field_id=1")
        self.assertEqual("partial", self.summary()["dwm"]["status"])
        self.change("UPDATE p_asset_table SET is_deleted='Y' WHERE asset_id=10")
        stats = self.summary()["dwm"]
        self.assertEqual(("unknown", 1, 0), (stats["status"], stats["unknown"], stats["checked"]))
        self.get("evidence", 404, module="dwm", ref="sales", ruleCode="MISSING_DESCRIPTION")
        self.assertNotIn("sales", self.log.read_text())

    def test_durable_audit_rechecks_visibility_and_storage_failure(self):
        def revoke(*args, **kwargs):
            audit(*args, **kwargs)
            if args[-2] == "release_check":
                self.change("UPDATE p_role SET enabled='N'")

        with patch("backend.app.fastapi.open_catalog.audit", side_effect=revoke):
            self.get("issues", 403, module="dwm")
        self.change("UPDATE p_role SET enabled='Y'")
        self.change("DROP TABLE p_asset_field")
        self.assertEqual("SOURCE_UNAVAILABLE", self.get("summary", 503))
        self.log.unlink()
        self.get("summary", 503)

    def test_current_public_bound_open_audit_only(self):
        self.change("UPDATE p_asset_table SET schema_name='sales',qualified_name='sales.orders' WHERE asset_id=10")
        self.record["tables"][0]["qualifiedName"] = "sales.orders"
        self.record["health"].append(dict(DWM, module="lineage", auditBatch=BATCH))
        self.activate()
        self.assertEqual("unknown", self.summary()["lineage"]["status"])
        header = json.dumps({"snapshot": {"state": "ACTIVE"}})
        self.change("INSERT INTO p_audit_batch VALUES(?,?,'2026-01-01',?,'Y',?)", (BATCH, BATCH, BATCH, header))
        self.assertEqual("unknown", self.summary()["lineage"]["status"])
        for i, (public, state, asset) in enumerate((
            ("N", "OPEN", 10), ("Y", "RESOLVED", 10), ("Y", "OPEN", 20), ("Y", "OPEN", 10)
        )):
            self.change("""INSERT INTO p_audit_fact VALUES(?,?,'CYCLE_DETECTED','private','hidden',
                        'HIGH','HIGH',?,'SALES','SALES.ORDERS',?,?)""",
                        (BATCH, str(i), state, public, json.dumps({"asset_id": asset, "node_key": "private"})))
        finding = self.get("issues", module="lineage")["items"][0]
        self.assertEqual(("AUDIT_OPEN_CYCLE_DETECTED", 1), (finding["ruleCode"], finding["count"]))
        evidence = self.get("evidence", module="lineage", ref="sales", ruleCode=finding["ruleCode"])
        self.assertEqual("public_audit", evidence["evidenceKind"])
        self.assertNotIn("private", json.dumps(evidence))
        self.assertEqual("error", finding["severity"])
        self.change("UPDATE p_audit_fact SET severity='LOW' WHERE stable_key='3'")
        self.assertEqual("warning", self.get("issues", module="lineage")["items"][0]["severity"])
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany("""INSERT INTO p_audit_fact VALUES(?,?,'CYCLE_DETECTED','private','hidden',
                            'LOW','HIGH','OPEN','SALES','SALES.ORDERS','Y','{"asset_id":10}')""",
                           ((BATCH, f"overflow-{i}") for i in range(256)))
        self.assertEqual("BUDGET_EXCEEDED", self.get("summary", 503))
        self.assertEqual("BUDGET_EXCEEDED", self.get("issues", 503, module="lineage", limit=1))
        self.change("INSERT INTO p_audit_batch VALUES(?,?,'2026-01-02',?,'N',?)", ("b"*64, BATCH, BATCH, header))
        self.assertEqual("unknown", self.summary()["lineage"]["status"])
        self.get("evidence", 404, module="lineage", ref="sales", ruleCode=finding["ruleCode"])

    def test_multi_target_audit_uses_batch_target_index(self):
        with closing(sqlite3.connect(self.path)) as db:
            def explain(stmt):
                sql = stmt.compile(compile_kwargs={"literal_binds": True})
                return " ".join(row[-1] for row in db.execute("EXPLAIN QUERY PLAN " + str(sql)))
            plan = open_audit_rows(explain, BATCH, {i: f"T.T{i}" for i in range(128)}, 257)
        self.assertIn("idx_p_audit_target (batch_key=? AND target_table=?)", plan)

    def test_shared_audit_target_probes_once_and_still_matches_exact_pair_before_limit(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("INSERT INTO p_audit_batch VALUES(?,?,'2026-01-01',?,'Y','{}')", (BATCH, BATCH, BATCH))
            insert = """INSERT INTO p_audit_fact VALUES(?,?,'CYCLE_DETECTED','private','hidden',
                        'HIGH','HIGH','OPEN','T',?,?,?)"""
            db.executemany(insert, ((BATCH, str(i), "T.A", "N", '{}') for i in range(5000)))
            # 128 is approved only for T.B. Do not accept independent IN lists.
            db.executemany(insert, [
                (BATCH, "wrong", "T.A", "Y", '{"asset_id":128}'),
                (BATCH, "one", "T.A", "Y", '{"asset_id":1}'),
                (BATCH, "two", "T.B", "Y", '{"asset_id":128}'),
            ])
            ticks = []
            db.set_progress_handler(lambda: ticks.append(1), 1000)

            def query(stmt):
                sql = str(stmt.compile(compile_kwargs={"literal_binds": True}))
                return [row[0] for row in db.execute(sql)]

            targets = {i: "T.A" for i in range(1, 128)}
            targets[128] = "T.B"
            self.assertCountEqual([1, 128], open_audit_rows(query, BATCH, targets, 2))
            # Allow ample variation between SQLite releases, but not 127
            # rescans of the same 5,000 hidden rows (over 3M virtual opcodes).
            self.assertLess(len(ticks), 500)

    def test_metric_requires_live_uuid_and_does_not_disclose_definition(self):
        with writer(self.path) as db:
            db.execute(INSERT, (10, "PRIVATE_IDENTIFIER"))
            db.execute("UPDATE dwp.p_indicator_item SET caliber_desc='' WHERE indicator_pk=10")
        enroll(self.path, self.path.parent, "test")
        metric = ref(self.path)
        self.record.update(metrics=[dict(metricId=metric)])
        self.record["health"].append(dict(module="indicator", recordId=10, key=metric, ref="amount"))
        self.activate()
        data = self.get("issues", module="indicator")
        self.assertEqual("METRIC_DEFINITION_GAPS", data["items"][0]["ruleCode"])
        self.assertNotIn(metric, json.dumps(data))
        self.assertNotIn("PRIVATE_IDENTIFIER", json.dumps(data))
        detail = self.get("evidence", module="indicator", ref="amount", ruleCode="METRIC_DEFINITION_GAPS")
        self.assertIn("caliber_desc", detail["missingFields"])
        with patch("backend.app.fastapi.open_catalog.is_retired", side_effect=[False, True]):
            self.assertEqual("SOURCE_UNAVAILABLE", self.get("summary", 503))
        with writer(self.path) as db:
            db.execute("UPDATE dwp.p_indicator_item SET is_deleted='Y' WHERE indicator_pk=10")
        stats = self.summary()
        self.assertEqual("checked", stats["dwm"]["status"])
        self.assertEqual(("unknown", 1, 0), tuple(stats["indicator"][k] for k in ("status", "unknown", "checked")))
        self.assertEqual([], self.get("issues", module="indicator")["items"])
        self.get("evidence", 404, module="indicator", ref="amount", ruleCode="METRIC_DEFINITION_GAPS")

    def test_reject_unbound_grants(self):
        for grant in (DWM, dict(DWM, ref="shadow"), dict(DWM, ref="else", recordId=40),
                      dict(DWM, module="mapping"), dict(DWM, module="lineage"),
                      dict(DWM, module="indicator"), dict(DWM, module="governanceTodos")):
            with self.subTest(grant=grant), self.assertRaises(ValidationError):
                Account.model_validate(dict(self.record, health=[DWM, grant]))
