"""Exercise the actual HTTP, database authorization and audit boundaries."""

import csv
import io
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from sqlalchemy import delete, update

from backend.app.db.core import execute_core
from backend.app.db.facade import active_transaction_connection, get_db_profile
from backend.app.db.tables import (
    api_asset, asset_table, governance_todo, governance_todo_event, indicator_item,
    operation_log, rbac_role_permission, report_asset,
)
from backend.app.services.governance_todo_catalog import TodoError
from backend.app.services.system_management_service import SystemManagementService
from backend.app.services.governance_todos import GovernanceTodos, operation_log_service
from backend.app.contracts.governance_todos import TodoQuery
from backend.tests import test_parameter_dictionary_boundary as fixtures


ROOT = "/api/governance-todos"
EDITOR = {"x-fixture-role": "maintainer"}
GUEST = {"x-fixture-role": ""}
REFS = [
    {"assetType": kind, "assetId": key} for kind, key in
    (("table", "631"), ("indicator", "sales"), ("report", "daily"), ("api", "query"))
]


class GovernanceTodoTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.ParameterDictionaryBoundaryTests()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.request = self.f.request
        self.client = self.f.client

    def create(self, **kwargs):
        return self.request("POST", ROOT, 201, json={"title": "Check scope", **kwargs})["data"]

    def act(self, item, action, expected=200, **kwargs):
        result = self.request("POST", f"{ROOT}/{item['id']}/actions", expected, json={
            "version": item["version"], "action": action, **kwargs,
        })
        return result.get("data")

    def assets(self):
        self.f.insert(asset_table, asset_id=631, schema_name="fixture", table_name="orders", field_count=0)
        self.f.insert(indicator_item, indicator_pk=31, indicator_id="sales", indicator_name="Sales",
                      dimension_code="demo", status_code="enabled", registrar_name="test",
                      registered_date="2026-01-01")
        fields = dict(owner_name="Demo", owner_dept_name="Demo", status_code="enabled")
        self.f.insert(report_asset, report_pk=61, report_code="daily", report_name="Daily",
                      report_type="demo", related_tables_json="[]", related_indicators_json="[]", **fields)
        self.f.insert(api_asset, api_pk=71, api_code="query", api_name="Order API", method_code="GET",
                      path_text="/orders", **fields)

    def test_lifecycle_concurrency_history_revoke_and_export(self):
        self.assets()
        for ref in REFS:
            rows = self.request("GET", ROOT + "/assets", 200, params={"assetType": ref["assetType"]})
            self.assertEqual(ref["assetId"], rows["items"][0]["assetId"])
        picker = self.request("GET", ROOT + "/assignees?q=maint", 200, headers=EDITOR)
        self.assertEqual([{"user": "p2-maintainer", "name": "maintainer"}], picker["items"])
        plain = self.create(title="=demo", dueDate="2000-01-01")
        secret = "Review two scopes"
        linked = self.create(title=secret, assets=REFS, dueDate="2000-01-01", priority="urgent")
        path = f"{ROOT}/{linked['id']}"
        self.assertEqual(4, len(linked["assets"]))
        self.assertEqual(2, self.request("GET", ROOT + "?view=overdue", 200)["total"])
        self.assertEqual(1, self.request("GET", ROOT + "?assetType=indicator", 200)["total"])
        self.assertEqual(0, self.request("GET", ROOT + "?q=%25", 200)["total"])
        first = self.request("GET", ROOT + "?sort=priority&pageSize=1", 200)
        self.assertEqual([linked], first["items"])
        self.assertEqual(2, first["total"])
        targets = [{"id": r["id"], "version": 1} for r in (plain, linked)]
        patch_body = dict(items=targets, priority="high", assignee="p2-maintainer", reason="Review")
        self.request("POST", ROOT + "/batch", 403, json=patch_body, headers=EDITOR)
        self.request("POST", ROOT + "/batch", 200, json=patch_body)
        targets[0]["version"] = 2
        self.request("POST", ROOT + "/batch", 409, json={**patch_body, "priority": "low"})
        self.assertEqual(2, self.request("GET", ROOT + "?view=mine", 200, headers=EDITOR)["total"])
        self.assertEqual(0, self.request("GET", ROOT + "?unassigned=true", 200)["total"])
        self.assertEqual("high", self.request("GET", ROOT + "/" + plain["id"], 200)["data"]["priority"])
        self.act(linked, "start", 409)
        edit = dict(title=secret, description="Check", priority="high", assignee="p2-maintainer",
                    dueDate="2000-01-01", note="Review notes", resolution="Reconciled", assets=REFS[:1],
                    version=2, reason="manual check")
        item = self.request("PUT", path, 200, json=edit, headers=EDITOR)["data"]
        self.assertEqual(1, len(item["assets"]))
        self.request("PUT", path, 409, json=edit)
        self.act(item, "complete", 409)
        item = self.act(self.act(item, "start"), "submit")
        self.assertEqual(1, self.request("GET", ROOT + "?view=review", 200)["total"])
        self.act(item, "return", 422)
        item = self.act(item, "return", reason="More evidence")
        item = self.act(self.act(item, "submit"), "complete", resolution="Confirmed")
        self.assertFalse(item["overdue"])
        self.assertEqual(1, self.request("GET", ROOT + "?view=completed", 200)["total"])
        item = self.act(item, "reopen", reason="New scope")
        item = self.act(item, "ignore", reason="Reviewed")
        self.assertFalse(item["overdue"])
        self.request("POST", path + "/actions", 403, headers=EDITOR,
                     json=dict(action="delete", version=item["version"], reason="denied"))
        item = self.act(item, "delete", reason="Duplicate")
        self.assertTrue(item["deleted"])
        self.assertEqual(1, self.request("GET", ROOT + "?view=deleted", 200)["total"])
        self.assertEqual(0, self.request("GET", ROOT, 200, headers=EDITOR)["counts"]["deleted"])
        self.request("GET", ROOT + "?view=deleted", 403, headers=EDITOR)
        self.request("GET", path + "/history", 404, headers=EDITOR)
        item = self.act(item, "restore")
        self.assertEqual("ignored", item["status"])
        events = self.request("GET", path + "/history", 200, headers=EDITOR)
        self.assertEqual(item["version"], events["total"])
        history = list(reversed(events["items"]))
        self.assertEqual(["create", "batch", "update", "start", "submit", "return", "submit",
                          "complete", "reopen", "ignore", "delete", "restore"], [h["action"] for h in history])
        self.assertEqual("p2-maintainer", history[2]["actor"])
        self.assertEqual("manual check", history[2]["reason"])
        self.assertEqual("Review notes", history[2]["changes"]["note"]["after"])
        self.assertNotIn(secret, str(self.f.rows(operation_log)))
        self.request("GET", ROOT + "/export", 403, headers=EDITOR)
        content = self.client.get(ROOT + "/export").text
        self.assertIn(secret, content)
        self.assertIn("'=demo", [r[1] for r in csv.reader(io.StringIO(content))])
        # Simulate a narrower per-family policy, including a detached reference.
        restricted = GovernanceTodos("p2-admin", {"asset:read", "indicator:read", "report:read"})
        self.assertEqual(1, restricted.page(TodoQuery())["total"])
        execute_core(self.f.profile, update(api_asset).where(api_asset.c.api_pk == 71).values(is_deleted="Y"))
        for suffix in ("", "/history"):
            self.request("GET", path + suffix, 404)
        self.assertEqual(0, self.request("GET", ROOT + "?q=scope", 200)["counts"]["all"])
        self.assertNotIn(secret, self.client.get(ROOT + "/export").text)
        self.request("PUT", path, 404, json={**edit, "version": item["version"], "assets": []})
        self.request("POST", ROOT, 422, json=dict(title="x", assets=REFS))
        # Revoke a real subject's access without signing them out.
        execute_core(self.f.profile, delete(rbac_role_permission).where(
            rbac_role_permission.c.role_code == "maintainer",
            rbac_role_permission.c.permission_code == "governance_todo:read",
        ))
        for suffix in ("", "/assignees", "/" + plain["id"]):
            self.request("GET", ROOT + suffix, 403, headers=EDITOR)
        self.request("POST", ROOT, 403, headers=EDITOR, json={"title": "denied"})
        self.assertNotIn("governanceTodos", self.client.get("/api/system/menus", headers=EDITOR).text)

    def test_validation_unauthenticated_and_audit_rollback(self):
        for suffix in ("", "/export", "/assignees", "/assets?assetType=table"):
            self.request("GET", ROOT + suffix, 401, headers=GUEST)
        for body in ({"title": " "}, {"source": "ai"}, {"status": "completed"}, {"dueDate": "2025-02-29"},
                     {"assignee": "nobody"}, {"assets": [REFS[0]] * 31}):
            self.request("POST", ROOT, 422, json={"title": "fixture", **body})
        self.f.insert(asset_table, asset_id=9007199254740992, table_name="oversize", schema_name="demo", field_count=0)
        self.assertEqual(0, self.request("GET", ROOT + "/assets?assetType=table", 200)["total"])
        with patch.object(operation_log_service, "record_required_audit", side_effect=RuntimeError("fixture")):
            with self.assertRaises(RuntimeError):
                self.create()
        self.assertFalse(self.f.rows(governance_todo))
        self.assertFalse(self.f.rows(governance_todo_event))

    def test_renamed_and_reused_account(self):
        target = self.create(assignee="p2-maintainer")
        path = ROOT + "/" + target["id"]
        users = "/api/system/users"
        user = dict(username="new-owner", displayName="New", status="enabled", role="maintainer")
        self.request("PUT", users + "/p2-maintainer", 200, json=user)
        renamed = self.request("GET", path, 200)["data"]
        self.assertEqual(("new-owner", 2), (renamed["assignee"], renamed["version"]))
        self.request("DELETE", users + "/new-owner", 200)
        self.request("POST", users, 201, json=user)
        after = self.request("GET", path, 200)["data"]
        self.assertEqual((None, 3), (after["assignee"], after["version"]))
        changes = self.request("GET", path + "/history", 200)["items"]
        self.assertEqual({"before": "new-owner", "after": None}, changes[0]["changes"]["assignee"])

    def test_sqlite_holds_writer_lock_while_validating_assignee(self):
        if get_db_profile(self.f.profile)["type"] != "sqlite":
            self.skipTest("SQLite ignores FOR UPDATE")
        original = GovernanceTodos._check_assignee
        checks = []

        def verify_lock(service, name):
            original(service, name)
            checks.append(active_transaction_connection(self.f.profile).in_transaction)

        with patch.object(GovernanceTodos, "_check_assignee", verify_lock):
            item = self.create(assignee="p2-maintainer")
            self.request("POST", ROOT + "/batch", 200, json={
                "items": [{"id": item["id"], "version": 1}], "assignee": "p2-admin",
            })
        self.assertEqual([True, True], checks)

    def test_stale_account_mutation_cannot_orphan_assignments(self):
        target = self.create(assignee="p2-maintainer")
        users = "/api/system/users/"
        old = "p2-maintainer"
        execute = SystemManagementService._core_execute
        for method, winner in (("PUT", "first-owner"), ("DELETE", "next-owner")):
            body = dict(username=winner, displayName="New", status="enabled", role="maintainer")
            pending = True

            def interleave(service, statements):
                nonlocal pending
                if pending:
                    pending = False
                    # Commit on an independent connection after the first read.
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        pool.submit(self.request, "PUT", users + old, 200, json=body).result()
                return execute(service, statements)

            with patch.object(SystemManagementService, "_core_execute", interleave):
                kwargs = {"json": {**body, "username": "stale-owner"}} if method == "PUT" else {}
                self.request(method, users + old, 404, **kwargs)
            self.assertFalse(pending)
            self.assertEqual(winner, self.request("GET", ROOT + "/" + target["id"], 200)["data"]["assignee"])
            old = winner

    def test_catalog_change_while_projecting_links_fails_closed(self):
        self.assets()
        item = self.create(assets=REFS)
        service = GovernanceTodos("p2-admin", {"asset:read", "indicator:read", "report:read", "api_asset:read"})
        original = service.catalog.active

        def remove_while_reading(ids):
            execute_core(self.f.profile, update(report_asset).where(
                report_asset.c.report_pk == 61
            ).values(is_deleted="Y"))
            return original(ids)

        with patch.object(service.catalog, "active", side_effect=remove_while_reading):
            with self.assertRaises(TodoError) as exc:
                service.detail(item["id"])
        self.assertEqual(404, exc.exception.status_code)

    def test_two_writers_same_version(self):
        item = self.create()
        def writer(n):
            return self.client.post(f"{ROOT}/{item['id']}/actions",
                                    json=dict(action="start", note=str(n), version=1)).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual([200, 409], sorted(pool.map(writer, range(2))))
        self.assertEqual(2, len(self.f.rows(governance_todo_event)))
