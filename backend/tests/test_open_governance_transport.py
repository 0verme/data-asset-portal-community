"""Opt-in machine governance transport. Service/SQLite integration has separate tests."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import open_catalog as launcher
from backend.app.contracts.open_governance import RESULTS, SUBMIT, TODOS
from backend.app.contracts.open_health import HEALTH
from backend.app.fastapi.open_catalog import Quota, create_open_catalog
from backend.app.security.machine_policy import Authority, CommitInProgress, MachineError, issue


BASE = "/open/v1/health/"
KEY = "a8603ce1-4741-478a-9521-ac02f68a222b"
REPORT = dict(requestId=KEY, policyRevision=1, title="Example", summary="confidential",
              checks=[dict(module="report", ref="approved")])
TASKS = dict(requestId=KEY, policyRevision=1, reportId=KEY, positions=[1])
RESULT = dict(reportId=KEY, policyRevision=1)
AUDIT = "backend.app.fastapi.open_catalog.audit"


class GovernanceTransport(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.authority = Authority(root, "fixture")
        self.policy = root / "policy.json"
        self.log = root / "audit.jsonl"
        for path in (self.policy, self.log):
            path.touch(mode=0o600)
        self.tokens, grants = zip(*(issue(self.authority.epoch, [HEALTH, *scopes])
                                   for scopes in ([], [SUBMIT], [TODOS], [RESULTS])))
        self.account = dict(subject="scanner", role="reader", governanceSource="ai", tokens=list(grants), tables=[])
        self.policy.write_bytes(self.raw(1, self.account))
        self.authority.activate(self.policy.read_bytes())
        self.now = 0
        quota = Quota(lambda: self.now)
        with patch("backend.app.fastapi.open_catalog.Quota", return_value=quota):
            self.app = create_open_catalog(self.authority, None, None, inherited_unix=True,
                                           enable_governance_writes=True)
        self.client = self.enterContext(TestClient(self.app, client=None))
        self.calls = []
        self.service = self.enterContext(patch("backend.app.services.machine_governance.govern",
                                               side_effect=self.govern))

    def raw(self, revision, *accounts):
        return json.dumps(dict(epoch=self.authority.epoch, catalogId="fixture",
                               revision=revision, accounts=accounts)).encode()

    def headers(self, index):
        self.now += 3
        return {"Authorization": "Bearer " + self.tokens[index]}

    def govern(self, database, authority, account, credential, query, check):
        with check():
            with self.assertRaises(CommitInProgress):
                authority.activate(self.raw(2))
            self.calls.append(query)
        return dict(catalogId="fixture", policyRevision=1, reportId=None, dryRun=getattr(query, "dryRun", False),
                    source=account.governanceSource, items=[])

    def submit(self, **changes):
        return self.client.post(BASE + "reports", headers=self.headers(1), json={**REPORT, **changes})

    def test_server_default_and_deployment_gates(self):
        default = create_open_catalog(None, None, None)
        self.assertEqual(len(default.openapi()["paths"]), 7)
        self.assertEqual(len(self.app.openapi()["paths"]), 10)
        with self.assertRaises(ValueError):
            create_open_catalog(None, None, None, enable_governance_writes=True)
        with TestClient(self.app, client=("127.0.0.1", 1234)) as tcp:
            self.assertEqual(tcp.post(BASE + "reports", headers=self.headers(1), json=REPORT).status_code, 403)
        for env, profile, public, fd in (
            ("production", "test", "internal", 4), ("test", "public_demo", "internal", 4),
            ("test", "test", "strict", 4), ("test", "test", "internal", None),
        ):
            args = SimpleNamespace(enable_governance_writes=True, mcp_listen_fd=fd, catalog="fixture")
            with (patch.object(launcher, "resolve_db_profile_name", return_value=profile),
                  patch.object(launcher.sys, "platform", "linux"),
                  patch.dict(os.environ, APP_ENV=env, PUBLIC_CATALOG_PROFILE=public),
                  self.assertRaises(ValueError)):
                launcher.serve(args, self.authority.directory)
        self.service.assert_not_called()

    def test_issuance_forbids_scope_upgrades_even_before_first_activation(self):
        epoch = self.authority.epoch
        with self.assertRaises(ValueError):
            issue(epoch, [SUBMIT])
        with self.assertRaises(ValueError):
            self.authority.activate(self.raw(2, {**self.account, "governanceSource": None}))
        with self.assertRaises(MachineError):
            self.authority.activate(self.raw(2, {**self.account, "governanceSource": "system"}))
        for scopes in ([HEALTH], [HEALTH, RESULTS]):
            authority = Authority(self.authority.directory, "fixture")
            token, credential = issue(authority.epoch, scopes)
            credential["scopes"].append(SUBMIT)
            authority.activate(json.dumps(dict(epoch=authority.epoch, catalogId="fixture", revision=1,
                                                accounts=[{**self.account, "tokens": [credential]}])).encode())
            with self.assertRaisesRegex(MachineError, "UNAUTHENTICATED"):
                authority.authenticate(token)

    def test_scopes_are_independent_and_preview_is_default(self):
        for index in range(4):
            for granted, path, data in ((1, "reports", REPORT), (2, "todos", TASKS), (3, "results", RESULT)):
                if granted == 3:
                    response = self.client.get(BASE + path, headers=self.headers(index), params=data)
                else:
                    response = self.client.post(BASE + path, headers=self.headers(index), json=data)
                self.assertEqual(response.status_code, 200 if index == granted else 403, response.text)
        self.assertEqual(len(self.calls), 3)
        self.assertTrue(all(q.dryRun for q in self.calls[:2]))
        self.assertFalse(self.submit(dryRun=False).json()["data"]["dryRun"])
        events = self.log.read_text()
        self.assertNotIn(REPORT["summary"], events)
        self.assertNotIn(self.tokens[1], events)
        self.assertIn("commit_check", events)
        self.assertIn("SCOPE_DENIED", events)

    def test_strict_query_and_body(self):
        for changes in (dict(dryRun=0), dict(source="system"), dict(checks=REPORT["checks"] * 2),
                        dict(requestId=KEY.upper()), dict(checks=[dict(**REPORT["checks"][0], sql="query")]),
                        dict(policyRevision=True), dict(title="\u3000\t")):
            self.assertEqual(self.submit(**changes).status_code, 422)
        for positions in ([True], [1, 1], [0], [21], []):
            response = self.client.post(BASE + "todos", json={**TASKS, "positions": positions}, headers=self.headers(2))
            self.assertEqual(response.status_code, 422)
        resp = self.client.get(BASE + "results?policyRevision=1&policyRevision=2&reportId=" + KEY,
                               headers=self.headers(3))
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(self.submit(policyRevision=2).json()["error"]["code"], "CURSOR_STALE")
        self.service.assert_not_called()

    def test_body_framing_and_duplicate_json_members(self):
        body = json.dumps(REPORT)
        for path, data, overrides in (
            ("reports", body, {"Content-Type": "text/plain"}), ("reports?dryRun=false", body, {}),
            ("%72eports", body, {}), ("summary", body, {}), ("reports", body, {"Content-Encoding": "gzip"}),
            ("reports", body, {"Transfer-Encoding": "chunked"}), ("reports", body, {"Content-Length": "1"}),
            ("reports", body + " " * 12288, {}), ("reports", '{"dryRun":true,"dryRun":false,' + body[1:], {}),
        ):
            headers = {**self.headers(1), "Content-Type": "application/json", **overrides}
            self.assertEqual(self.client.post(BASE + path, headers=headers, content=data).status_code, 422)
        headers = list(self.headers(1).items()) + [("Content-Type", "application/json"),
                                                      ("Content-Length", str(len(body))),
                                                      ("Content-Length", str(len(body)))]
        self.assertEqual(self.client.post(BASE + "reports", content=body, headers=headers).status_code, 422)
        self.service.assert_not_called()

    def test_cancelled_or_expired_worker_cannot_commit(self):
        for expire in (False, True):
            def interrupted(*args):
                check = args[-1]
                if expire:
                    check.deadline = 0
                else:
                    check.stop.set()
                return self.govern(*args)

            self.service.side_effect = interrupted
            response = self.submit(dryRun=False)
            self.assertEqual(response.json()["error"]["code"], "BUDGET_EXCEEDED")
        self.assertFalse(self.calls)

    def test_revocation_audit_failure_and_policy_file_change_prevent_commit(self):
        with patch(AUDIT, side_effect=OSError()):
            self.assertEqual(self.submit(dryRun=False).status_code, 503)
        original = self.policy.read_bytes()
        with patch(AUDIT, side_effect=lambda *a, **kw: self.policy.write_bytes(self.raw(2))):
            self.assertEqual(self.submit(dryRun=False).status_code, 503)
        self.policy.write_bytes(original)
        with patch(AUDIT, side_effect=lambda *a, **kw: self.authority.activate(self.raw(2))):
            self.assertEqual(self.submit(dryRun=False).status_code, 401)
        self.assertFalse(self.calls)

    def test_conflict_is_not_retryable(self):
        self.service.side_effect = MachineError("IDEMPOTENCY_CONFLICT", 409)
        response = self.submit(dryRun=False)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], dict(code="IDEMPOTENCY_CONFLICT", retryable=False))
