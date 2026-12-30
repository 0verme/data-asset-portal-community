"""Self-service credentials, session invalidation and atomic audit/notice tests."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.application import SESSION_PAYLOAD_KEY
from backend.app.authorization.persistence import seed_rbac
from backend.app.authorization.repository import DatabaseAuthorizationRepository
from backend.app.db.facade import clear_engine_cache
from backend.app.db.sqlite_adapter import connect
from backend.app.fastapi.auth import get_legacy_session_codec, get_native_session_identity
from backend.app.fastapi_app import create_fastapi_app
from backend.app.migrations.schema import initialize
from backend.app.security.login_protection import LoginAttemptLimiter, LoginProtectionPolicy
from backend.app.services.auth_service import AuthService, build_password_hash
from backend.app.services.operation_log_service import OperationLogService
from backend.app.services.system_management_service import SystemManagementService


PATH = "/api/auth/change-password"
INITIAL = "sample secret with spaces"
REPLACEMENT = " 新的登录密码 🎯 "


class SelfServicePasswordTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="dap-password-")
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        config = self.config = {"type": "sqlite", "database": str(root / "test.sqlite")}
        settings = root / "profiles.json"
        settings.write_text(json.dumps({"profiles": {"auth_test": config, "public_demo": config}}))
        env = patch.dict(os.environ, {
            "ASSET_DB_PROFILE": "auth_test",
            "ASSET_DB_CONFIG_PATH": str(settings),
            "APP_ENV": "development",
            "APP_SECRET_KEY": "isolated-password-test-key",
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(clear_engine_cache)
        db = self.db = connect(config)
        self.addCleanup(db.close)
        initialize(db, config, "sqlite")
        seed_rbac(db, config)
        hashed = build_password_hash(INITIAL)
        db.executemany(
            "INSERT INTO dwp.p_admin_user (id, username, password_hash, role) VALUES (?, ?, ?, ?)",
            [(1, "bob", hashed, "admin"), (2, "alice", hashed, "maintainer")],
        )
        db.commit()
        self.logs = OperationLogService()
        self.auth = AuthService()
        self.app = create_fastapi_app(
            identity_resolver=get_native_session_identity,
            authorization_repository_instance=DatabaseAuthorizationRepository(),
            auth_service_instance=self.auth,
            operation_log_service_instance=self.logs,
            system_management_service_instance=SystemManagementService(),
            login_protection_instance=LoginAttemptLimiter(
                policy=LoginProtectionPolicy(failure_threshold=2, initial_backoff_seconds=20),
            ),
        )
        self.client = TestClient(self.app)

    def login(self, username="alice", password=INITIAL):
        response = self.client.post("/api/auth/login", json={
            "username": username, "password": password, "remember": True,
        })
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual({"name", "user", "permissions", "role"}, set(response.json()["data"]))
        return self.client.cookies["session"]

    def change(self, current=INITIAL, new=REPLACEMENT, **extra):
        return self.client.post(PATH, json={"currentPassword": current, "newPassword": new, **extra})

    def replay(self, cookie):
        return TestClient(self.app).get("/api/auth/me", headers={"Cookie": f"session={cookie}"})

    def test_non_admin_rotates_all_sessions_without_affecting_other_accounts(self):
        other_cookie = self.login("bob")
        old_cookie = self.login()
        legacy = get_legacy_session_codec().encode({
            SESSION_PAYLOAD_KEY: {"user": "alice", "role": "maintainer", "name": "Alice"},
        })
        self.assertEqual(200, self.replay(legacy).status_code)
        self.assertNotIn("system:user:write", self.client.get("/api/auth/me").json()["data"]["permissions"])
        self.assertEqual(403, self.change(current="wrong-current").status_code)
        response = self.change()
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual({"message"}, set(response.json()))
        self.assertNotIn("session", self.client.cookies)
        self.assertEqual(401, self.replay(old_cookie).status_code)
        self.assertEqual(401, self.replay(legacy).status_code)
        self.assertEqual(200, self.replay(other_cookie).status_code)
        self.assertEqual(401, self.client.post("/api/auth/login", json={
            "username": "alice", "password": INITIAL,
        }).status_code)
        replacement_cookie = self.login(password=REPLACEMENT)
        self.assertEqual(200, self.replay(replacement_cookie).status_code)
        notices = self.db.execute(
            "SELECT user_id, resource_id FROM dwp.p_account_activity WHERE category='notice' AND resource='password'"
        ).fetchall()
        self.assertEqual([2], [item[0] for item in notices])
        self.assertEqual(200, self.change(current=REPLACEMENT, new="another example").status_code)
        self.assertEqual(401, self.replay(replacement_cookie).status_code)
        audit = self.db.execute(
            "SELECT result_status, request_params, error_message FROM dwp.p_operation_log "
            "WHERE request_url=? ORDER BY id", (PATH,),
        ).fetchall()
        self.assertEqual(["failure", "success", "success"], [item[0] for item in audit])
        self.assertTrue(all(item[1] is None for item in audit))
        for value in (INITIAL, REPLACEMENT, "wrong-current", "another example", "scrypt:", "pbkdf2:"):
            self.assertNotIn(value, str(audit))

    def test_rejects_guest_stale_tab_targets_and_malformed_credentials(self):
        self.assertEqual(401, self.change().status_code)
        cookie = self.login()
        stale = self.client.post(PATH, headers={"X-DAP-Account": "bob"}, json={
            "currentPassword": INITIAL, "newPassword": REPLACEMENT,
        })
        self.assertEqual(401, stale.status_code)
        for values in ({"username": "bob"}, {"current": None}, {"new": 12345678}, {"new": " " * 8},
                       {"new": "short"}, {"new": "x" * 129}, {"new": INITIAL}):
            with self.subTest(keys=tuple(values)):
                self.assertEqual(400, self.change(**values).status_code)
        wrong = self.change(current="invalid")
        self.assertEqual((403, "CURRENT_PASSWORD_INCORRECT"), (wrong.status_code, wrong.json()["error"]["code"]))
        self.assertEqual(200, self.replay(cookie).status_code)
        self.db.execute("UPDATE dwp.p_admin_user SET status='DISABLED' WHERE username='alice'")
        self.db.commit()
        self.assertEqual(401, self.change().status_code)

    def test_rate_limit_and_public_demo_block_credential_writes(self):
        self.login()
        with patch.dict(os.environ, {"ASSET_DB_PROFILE": "public_demo"}):
            response = self.change()
            self.assertEqual(403, response.status_code)
            self.assertEqual("DEMO_PASSWORD_CHANGE_DISABLED", response.json()["error"]["code"])
        for _ in range(2):
            self.assertEqual(403, self.change(current="not current").status_code)
        blocked = self.change()
        self.assertEqual(429, blocked.status_code)
        self.assertIn("Retry-After", blocked.headers)

    def test_notice_or_required_audit_failure_rolls_back_credential_and_version(self):
        cookie = self.login()
        for failure in (
            patch("backend.app.services.account_activity.record_password_notice", side_effect=RuntimeError()),
            patch.object(self.logs, "record_required_audit", side_effect=RuntimeError()),
        ):
            with failure, self.assertLogs("backend.app.services.auth_service", level="ERROR"):
                self.assertEqual(503, self.change().status_code)
            self.assertEqual(200, self.replay(cookie).status_code)
            self.assertEqual(0, self.db.execute("SELECT COUNT(*) FROM dwp.p_account_activity").fetchone()[0])
        self.login()

    def test_reset_rename_and_recreated_account_invalidate_previous_sessions(self):
        alice = self.login()
        self.login("bob")
        base = "/api/system/users/alice"
        self.assertEqual(200, self.client.post(base + "/reset-password").status_code)
        self.assertEqual(401, self.replay(alice).status_code)
        after_reset = self.login(password="alice")
        self.login("bob")
        data = {"username": "renamed", "displayName": "Renamed", "status": "enabled", "role": "maintainer"}
        self.assertEqual(200, self.client.put(base, json=data).status_code)
        data["username"] = "alice"
        self.assertEqual(200, self.client.put("/api/system/users/renamed", json=data).status_code)
        self.assertEqual(401, self.replay(after_reset).status_code)
        self.login(password="alice")
        self.assertEqual(200, self.change(current="alice").status_code)
        before_delete = self.login(password=REPLACEMENT)
        self.login("bob")
        self.assertIn(self.client.delete(base).status_code, (200, 204))
        self.assertEqual(201, self.client.post("/api/system/users", json=data).status_code)
        self.assertEqual(401, self.replay(before_delete).status_code)
        self.assertEqual(401, self.replay(alice).status_code)
        self.assertEqual(0, self.db.execute("SELECT COUNT(*) FROM dwp.p_account_activity").fetchone()[0])
        self.login(password="alice")

    def test_stale_change_cannot_overwrite_concurrent_credential_update(self):
        self.login()
        original = self.auth._fetch_user

        def changed_before_commit(name):
            row = original(name)
            concurrent = connect(self.config)
            try:
                concurrent.execute("UPDATE dwp.p_admin_user SET session_version=5 WHERE username='alice'")
                concurrent.commit()
            finally:
                concurrent.close()
            return row

        with patch.object(self.auth, "_fetch_user", side_effect=changed_before_commit):
            self.assertEqual(409, self.change().status_code)
        self.login()
        self.assertEqual(0, self.db.execute("SELECT COUNT(*) FROM dwp.p_account_activity").fetchone()[0])
