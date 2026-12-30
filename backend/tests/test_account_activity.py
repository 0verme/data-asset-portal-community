"""Account scoping, authorization and version semantics against the HTTP stack."""

import unittest
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy import delete, update

from backend.app.application import Identity
from backend.app.authorization.repository import DatabaseAuthorizationRepository
from backend.app.db.core import execute_core
from backend.app.db.facade import database_transaction
from backend.app.db.tables import (
    account_activity, asset_table, governance_todo, menu_table, rbac_role_permission, report_asset,
)
from backend.app.fastapi.app import create_fastapi_app
from backend.app.services.account_activity import AccountActivity, record_password_notice
from backend.tests import test_parameter_dictionary_boundary as fixtures
from backend.tests import test_governance_todos as todos

LIB = "/api/account/library"
INBOX = "/api/account/notifications"
OTHER = {"x-fixture-role": "maintainer"}
REPORT = dict(kind="report", key="daily")


class AccountActivityTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.ParameterDictionaryBoundaryTests()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.f.client = self.enterContext(TestClient(create_fastapi_app(
            identity_resolver=lambda r: (
                Identity(role=role, user="p2-" + role, name=role, session_version=0)
                if (role := r.headers.get("x-fixture-role")) else None
            ), authorization_repository_instance=DatabaseAuthorizationRepository(),
        )))
        self.f.client.headers["x-fixture-role"] = "admin"
        self.request = self.f.request
        todos.GovernanceTodoTests.assets(self)

    def execute(self, stmt):
        execute_core(self.f.profile, stmt)

    def test_private_routes_reject_guests_stale_tabs_and_forged_accounts(self):
        for path in (LIB, INBOX):
            self.request("GET", path, 401, headers={"x-fixture-role": ""})
            self.request("GET", path, 401, headers={"x-dap-account": "p2-maintainer"})
            self.assertEqual("no-store", self.f.client.get(path).headers["cache-control"])
        self.request("POST", LIB + "/visit", 422, json=dict(REPORT, user_id=910002))
        self.request("POST", LIB + "/visit", 404, json=dict(kind="dwm", key="9999999999999999999"))
        self.request("POST", LIB + "/favorite", 422, json=dict(REPORT, saved="false"))
        self.request("POST", INBOX + "/read", 422, json={"all": False})
        self.request("POST", INBOX + "/read", 422, json={"all": 1})
        self.request("POST", INBOX + "/read", 422, json={"all": True, "id": "test"})
        self.assertEqual([], self.f.rows(account_activity))

    def test_live_titles_visibility_and_isolation(self):
        for kind, key in (("dwm", "631"), ("indicator", "sales"), ("apiAsset", "query"), ("report", "daily")):
            self.request("POST", LIB + "/visit", 200, json=dict(kind=kind, key=key))
            self.request("POST", LIB + "/favorite", 200, json=dict(kind=kind, key=key, saved=True))
        self.assertEqual({"recent": [], "saved": []}, self.request("GET", LIB, 200, headers=OTHER))
        self.request("DELETE", LIB + "/recent", 200, headers=OTHER)
        self.execute(update(report_asset).values(report_name="Revised", report_code="renamed"))
        library = self.request("GET", LIB, 200)
        self.assertEqual(4, len(library["recent"]))
        self.assertEqual(library["saved"], library["recent"])
        self.assertEqual({"title": "Revised", "code": "renamed", "kind": "report"}, library["saved"][0])
        self.request("POST", LIB + "/favorite", 200, json=dict(REPORT, key="renamed", saved=False))
        self.execute(update(menu_table).where(menu_table.c.menu_code == "apiAsset").values(is_active="N"))
        self.execute(update(asset_table).values(is_deleted="Y"))
        self.execute(update(menu_table).where(menu_table.c.menu_code == "indicator").values(is_active="N"))
        self.assertEqual([], self.request("GET", LIB, 200)["saved"])
        self.request("POST", LIB + "/visit", 404, json=dict(kind="indicator", key="sales"))
        self.assertEqual([], self.request("DELETE", LIB + "/recent", 200)["recent"])

    def test_concurrent_writes_deduplicate_and_keep_exact_last_thirty(self):
        ids = [str(9007199254740993 + i) for i in range(32)]
        for key in ids:
            self.f.insert(asset_table, asset_id=int(key), table_name="a" + key, schema_name="s", field_count=0)
            result = self.request("POST", LIB + "/visit", 200, json=dict(kind="dwm", key=key))
            self.assertEqual(result["recent"][0]["assetId"], key)
        self.assertEqual([e["assetId"] for e in result["recent"]], ids[:-31:-1])
        def visit(key):
            return self.request("POST", LIB + "/visit", 200, json=dict(kind="dwm", key=key))
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(visit, [ids[0], ids[1], ids[0]]))
        recent = self.request("GET", LIB, 200)["recent"]
        self.assertEqual(30, len(recent))
        self.assertEqual(set(ids[:2]), {e["assetId"] for e in recent[:2]})
        self.assertEqual(30, len(self.f.rows(account_activity)))

    def test_notifications_filter_assignments_recheck_versions_and_permissions(self):
        task = self.request("POST", "/api/governance-todos", 201, json=dict(
            assignee="p2-admin", title="Check report", assets=[dict(assetType="report", assetId="daily")],
        ))["data"]
        self.assertEqual(0, self.request("GET", INBOX, 200, headers=OTHER)["unread"])
        key = dict(id=task["id"], version=task["version"])
        self.request("POST", INBOX + "/read", 404, json=key, headers=OTHER)
        self.assertEqual(1, self.request("GET", INBOX, 200)["unread"])
        self.assertEqual(0, self.request("POST", INBOX + "/read", 200, json=key)["unread"])
        self.assertEqual([], self.request("GET", INBOX + "?unreadOnly=true", 200)["items"])
        self.execute(update(governance_todo).values(row_version=2))
        self.request("POST", INBOX + "/read", 409, json=key)
        self.assertEqual(1, self.request("GET", INBOX, 200)["unread"])
        service = AccountActivity("p2-admin", 0, [])
        with database_transaction():
            record_password_notice(service.db, 910001)
        self.assertEqual(2, self.request("GET", INBOX, 200)["unread"])
        self.assertEqual("password", self.request("GET", INBOX + "?pageSize=1", 200)["items"][0]["kind"])
        self.assertEqual("todo", self.request("GET", INBOX + "?pageSize=1&page=2", 200)["items"][0]["kind"])
        self.assertEqual(0, self.request("POST", INBOX + "/read", 200, json=dict(all=True))["unread"])
        self.assertTrue(all(i["read"] for i in self.request("GET", INBOX, 200)["items"]))
        self.execute(delete(rbac_role_permission).where(
            rbac_role_permission.c.permission_code == "governance_todo:read",
        ))
        self.assertEqual(1, self.request("GET", INBOX, 200)["total"])
        self.request("POST", INBOX + "/read", 404, json=dict(key, version=2))
        self.f.insert(rbac_role_permission, role_code="admin", permission_code="governance_todo:read")
        self.assertEqual(2, self.request("GET", INBOX, 200)["total"])
        self.execute(update(report_asset).values(is_deleted="Y"))
        self.assertEqual(1, self.request("GET", INBOX, 200)["total"])
        self.request("POST", INBOX + "/read", 404, json=dict(key, version=2))
        with database_transaction():
            record_password_notice(service.db, 910001)
        self.assertEqual(1, self.request("GET", INBOX, 200)["unread"])
        self.request("POST", INBOX + "/read", 409, json=dict(id="password", version=1))
        self.assertEqual(0, self.request("POST", INBOX + "/read", 200, json=dict(id="password", version=2))["unread"])
