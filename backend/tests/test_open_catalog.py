"""P1a real TCP reads against the checked-in SQLite schema and private activation socket."""

import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack, closing
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from sqlalchemy import text

from backend.app.db.machine_catalog import MachineCatalog
from backend.app.fastapi.open_catalog import Quota
from backend.app.security.machine_policy import Authority, MachineError, issue

ROOT = Path(__file__).resolve().parents[2]
SCOPES = ["catalog.search", "catalog.table.schema"]


def fixture(path, extra=False):
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("ATTACH DATABASE ? AS dwp", (str(path),))
        db.executescript((ROOT / "backend/schema/sqlite.sql").read_text())
        db.execute("INSERT INTO dwp.p_role(role_code,name) VALUES('reader','Reader')")
        db.execute("INSERT INTO dwp.p_permission VALUES('metadata:read','metadata','read','read',NULL)")
        db.execute("INSERT INTO dwp.p_role_permission VALUES('reader','metadata:read')")
        for key in (10, 20, 30) if extra else (10, 20):
            db.execute(
                "INSERT INTO dwp.p_asset_table(asset_id,table_name,domain_code) VALUES(?,?,?)",
                (key, "orders", "sales"),
            )
        for key, parent, name, deleted in [
            (1, 10, "amount", "N"),
            (2, 10, "note", "N"),
            (3, 10, "gone", "Y"),
            (4, 20, "amount", "N"),
        ] + ([(5, 10, "secret_match", "N")] if extra else []):
            db.execute(
                "INSERT INTO dwp.p_asset_field(field_id,asset_id,field_name,data_type,is_deleted) VALUES(?,?,?,?,?)",
                (key, parent, name, "INTEGER", deleted),
            )
        db.commit()


def grant_table(asset_id, fields):
    return dict(
        assetId=asset_id,
        name="orders",
        searchable=True,
        domain="sales",
        fields=[dict(fieldId=i, name=n, dataType="INTEGER", searchable=True) for i, n in fields],
    )


class Listener:
    def __init__(self, directory, database):
        self.dir = directory
        self.config = directory / "db.yaml"
        self.config.write_text(
            f"profiles:\n  community_sqlite:\n    type: sqlite\n    database: '{database}'\n"
        )
        self.audit = directory / "audit.jsonl"
        self.audit.touch(mode=0o600)
        self.proc = None
        self.client = build_opener(ProxyHandler({}))

    def start(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        cmd = [
            sys.executable,
            "-m",
            "backend.open_catalog",
            "--state-dir",
            str(self.dir),
            "serve",
            "--port",
            str(self.port),
            "--catalog",
            "fixture",
        ]
        self.proc = subprocess.Popen(
            cmd,
            cwd=ROOT,
            env={
                **os.environ,
                "ASSET_DB_CONFIG_PATH": str(self.config),
                "ASSET_DB_PROFILE": "community_sqlite",
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        for _ in range(300):
            if self.proc.poll() is not None:
                raise AssertionError(self.proc.stderr.read().decode())
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.1):
                    self.epoch = (self.dir / "epoch").read_text()
                    return
            except (OSError, FileNotFoundError):
                time.sleep(0.02)
        raise AssertionError("listener did not start")

    def stop(self):
        if self.proc is not None:
            self.proc.terminate()
            self.proc.wait(timeout=8)
            self.stderr = self.proc.stderr.read().decode()
            self.proc.stderr.close()
            self.proc = None

    def activate(self, revision, accounts, expect=True):
        policy = self.dir / "policy.json"
        temp = self.dir / "prepared"
        temp.touch(mode=0o600)
        temp.write_text(
            json.dumps(dict(epoch=self.epoch, catalogId="fixture", revision=revision, accounts=accounts))
        )
        temp.replace(policy)
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(3)
            client.connect(str(self.dir / "control.sock"))
            reply = client.recv(80).decode().strip()
        if expect:
            assert reply == f"active {revision}", reply
        return reply

    def get(self, path, token=None, headers=None, retry=True):
        hdr = {"Authorization": "Bearer " + token} if token else {}
        req = Request(f"http://127.0.0.1:{self.port}" + path, headers={**hdr, **(headers or {})})
        for _ in range(4):
            try:
                response = self.client.open(req, timeout=4)
            except HTTPError as error:
                response = error
            with response:
                obj = json.load(response)
                status = response.status
            if status != 429 or not retry:
                return status, obj
            time.sleep(2.02)
        raise AssertionError("quota did not recover")


class CatalogHTTPTests(unittest.TestCase):
    def test_two_subjects_two_catalogs_and_revocation(self):
        evidence = []
        with ExitStack() as stack:
            for extra in (False, True):
                root = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
                database = root / "catalog.db"
                fixture(database, extra)
                svc = Listener(root, database)
                stack.callback(svc.stop)
                svc.start()
                token_a, cred_a = issue(svc.epoch, SCOPES)
                token_b, cred_b = issue(svc.epoch, SCOPES)
                accounts = [
                    dict(
                        subject="alpha",
                        role="reader",
                        tokens=[cred_a],
                        tables=[grant_table(10, [(1, "amount"), (2, "note"), (3, "gone")])],
                    ),
                    dict(
                        subject="beta",
                        role="reader",
                        tokens=[cred_b],
                        tables=[grant_table(20, [(4, "amount")])],
                    ),
                ]
                svc.activate(1, accounts)
                self.assertEqual(401, svc.get("/open/v1/assets/search?q=x")[0])
                self.assertEqual(401, svc.get("/open/v1/assets/search?q=x", token_a, {"Cookie": "x=y"})[0])

                def read(path, token=token_a):
                    status, data = svc.get("/open/v1/" + path, token)
                    self.assertEqual(200, status, data)
                    return data["data"]

                def denied(path, token=token_a):
                    status, value = svc.get("/open/v1/" + path, token)
                    self.assertEqual(set(value), {"ok", "requestId", "error"})
                    return status, value["error"]["code"]

                search = read("assets/search?q=amount&domain=sales")
                asset = search["items"][0]["ref"]["assetId"]
                self.assertEqual(10, asset)
                self.assertEqual(20, read("assets/search?q=orders", token_b)["items"][0]["ref"]["assetId"])
                self.assertEqual([], read("assets/search?q=secret_match")["items"])
                page1 = read(f"tables/{asset}/schema?limit=1")
                cursor = page1["page"]["nextCursor"]
                page2 = read(f"tables/{asset}/schema?limit=1&cursor=" + cursor)
                self.assertEqual([1, 2], [p["fields"][0]["ref"]["fieldId"] for p in (page1, page2)])
                self.assertIsNone(page2["page"]["nextCursor"])
                evidence.append(
                    [search, [page1["fields"], page2["fields"]], page1["page"]["truncated"], page2["page"]]
                )
                self.assertEqual(denied("tables/20/schema"), denied("tables/99/schema"))
                self.assertEqual(
                    (409, "CURSOR_STALE"), denied("tables/10/schema?limit=1&cursor=" + cursor, token_b)
                )
                self.assertEqual(
                    (409, "CURSOR_STALE"), denied("tables/10/schema?limit=1&cursor=" + cursor + "x")
                )
                self.assertEqual((422, "INVALID_ARGUMENT"), denied("assets/search?q=x&limit=99"))
                if not extra:
                    original = (root / "policy.json").read_bytes()
                    new_token, new_cred = issue(svc.epoch, SCOPES)
                    accounts[0]["tokens"] = [new_cred]
                    svc.activate(2, accounts)
                    self.assertEqual((401, "UNAUTHENTICATED"), denied("tables/10/schema"))
                    self.assertEqual(
                        (409, "CURSOR_STALE"), denied("tables/10/schema?limit=1&cursor=" + cursor, new_token)
                    )
                    with closing(sqlite3.connect(database)) as db:
                        db.execute("UPDATE p_role SET enabled='N'")
                        db.commit()
                        self.assertEqual((403, "SCOPE_DENIED"), denied("tables/10/schema", new_token))
                        db.execute("UPDATE p_role SET enabled='Y'")
                        db.execute("DELETE FROM p_role_permission")
                        db.commit()
                        self.assertEqual((403, "SCOPE_DENIED"), denied("tables/10/schema", new_token))
                        db.execute("INSERT INTO p_role_permission VALUES('reader','metadata:read')")
                        db.commit()
                    svc.audit.chmod(0o644)
                    self.assertEqual((503, "SOURCE_UNAVAILABLE"), denied("tables/10/schema", new_token))
                    svc.audit.chmod(0o600)
                    accounts.pop(0)
                    svc.activate(3, accounts)
                    self.assertEqual((401, "UNAUTHENTICATED"), denied("tables/10/schema", new_token))
                    (root / "policy.json").write_bytes(original)
                    self.assertEqual(503, svc.get("/open/v1/tables/10/schema", token_b)[0])
                    svc.stop()
                    svc.start()
                    self.assertEqual(503, svc.get("/open/v1/tables/10/schema", token_a)[0])
                    # Even re-approving an old digest under the fresh boot challenge cannot revive it.
                    accounts[0]["tokens"] = [cred_a]
                    svc.activate(1, accounts)
                    self.assertEqual((401, "UNAUTHENTICATED"), denied("tables/10/schema"))
                else:
                    accounts.pop(1)
                    svc.activate(2, accounts)
                    self.assertEqual((401, "UNAUTHENTICATED"), denied("tables/20/schema", token_b))
                svc.stop()
                logged = svc.audit.read_text() + svc.stderr
                for forbidden in (token_a, token_b, "secret_match", "amount", "Authorization", "?q="):
                    self.assertNotIn(forbidden, logged)
        self.assertEqual(evidence[0], evidence[1])


class MachineLimitsTests(unittest.TestCase):
    def test_subject_buckets_and_parallel_limits(self):
        clock = [0.0]
        quota = Quota(lambda: clock[0])
        with self.assertRaises(MachineError):
            with quota.acquire("a"):
                pass
        clock[0] = 20
        with ExitStack() as stack:
            for name in "aabbccdd":
                stack.enter_context(quota.acquire(name))
            for name in ("a", "e"):
                with self.assertRaises(MachineError):
                    with quota.acquire(name):
                        pass
        for _ in range(3):
            with quota.acquire("a"):
                pass
        with self.assertRaises(MachineError):
            with quota.acquire("a"):
                pass

    def test_sqlite_deadline_cancel_and_release(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "catalog.db"
            fixture(path)
            db = MachineCatalog(dict(type="sqlite", database=str(path)))
            query = text(
                "WITH RECURSIVE seq(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM seq WHERE n<10000000) SELECT sum(n) FROM seq"
            )
            for cancel in (False, True):
                stop = threading.Event()
                tick = time.monotonic()
                timer = threading.Timer(0.04, stop.set) if cancel else None
                if timer:
                    timer.start()
                try:
                    with self.assertRaises(MachineError) as err:
                        with db.view(tick + (1 if cancel else 0.04), stop) as read:
                            read(query)
                    self.assertEqual("BUDGET_EXCEEDED", err.exception.code)
                    self.assertLess(time.monotonic() - tick, 0.8)
                finally:
                    if timer:
                        timer.join()
                with closing(sqlite3.connect(path, timeout=0.05)) as check:
                    check.execute("BEGIN EXCLUSIVE")
                    check.rollback()
            with self.assertRaises(MachineError):
                MachineCatalog(dict(type="postgres"))

    def test_core_web_does_not_mount_machine_routes(self):
        from fastapi.testclient import TestClient

        from backend.app.fastapi.app import create_fastapi_app

        with TestClient(create_fastapi_app()) as client:
            self.assertEqual(404, client.get("/open/v1/assets/search?q=x").status_code)
            for path in ("/api/version", "/api/auth/me", "/api/assets/tables"):
                self.assertEqual(
                    401, client.get(path, headers={"Authorization": "Bearer dapm_fixture"}).status_code
                )

    def test_expiry_scopes_activation_integrity_and_cursor(self):
        from unittest.mock import patch

        from pydantic import ValidationError

        from backend.app.contracts.open_catalog import Credential
        from backend.app.security.machine_policy import token_digest

        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            store = Authority(directory, "fixture")
            token, credential = issue(store.epoch, ["catalog.search"])
            self.assertNotIn(token, json.dumps(credential))
            data = dict(
                epoch=store.epoch,
                catalogId="fixture",
                revision=1,
                accounts=[dict(subject="demo", role="reader", tables=[], tokens=[credential])],
            )
            raw = json.dumps(data).encode()
            store.activate(raw)
            with self.assertRaises(MachineError) as caught:
                store.authenticate(token, "catalog.table.schema")
            self.assertEqual(caught.exception.status, 403)
            with patch("time.time", return_value=credential["expiresAt"]):
                with self.assertRaises(MachineError) as caught:
                    store.authenticate(token, "catalog.search")
                self.assertEqual(caught.exception.status, 401)
            with self.assertRaises(ValidationError):
                Credential.model_validate({**credential, "expiresAt": credential["issuedAt"] + 31 * 86400})
            cur = store.cursor("subject/resource/policy/limit", 8)
            self.assertEqual(store.after(cur, "subject/resource/policy/limit"), 8)
            with patch("time.monotonic", return_value=time.monotonic() + 125):
                with self.assertRaises(MachineError):
                    store.after(cur, "subject/resource/policy/limit")
            store.activate(json.dumps({**data, "revision": 2, "accounts": []}).encode())
            with self.assertRaises(MachineError):
                store.activate(raw)
            with self.assertRaises(MachineError):
                store.activate(json.dumps({**data, "revision": 3}).encode())
            self.assertNotEqual(
                token_digest(Authority(directory, "fixture").epoch, token), credential["digest"]
            )

    def test_inflight_role_revocation_and_required_audit_deadline(self):
        from unittest.mock import patch

        from fastapi.testclient import TestClient

        from backend.app.fastapi.open_catalog import audit, create_open_catalog

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            database = root / "test.db"
            fixture(database)
            authority = Authority(root, "fixture")
            token, credential = issue(authority.epoch, SCOPES)
            account = dict(
                subject="probe", role="reader", tables=[grant_table(10, [(1, "amount")])], tokens=[credential]
            )
            raw = json.dumps(
                dict(epoch=authority.epoch, catalogId="fixture", revision=1, accounts=[account])
            ).encode()
            policy = root / "policy.json"
            policy.touch(mode=0o600)
            policy.write_bytes(raw)
            (root / "audit.jsonl").touch(mode=0o600)
            authority.activate(raw)
            db = MachineCatalog(dict(type="sqlite", database=str(database)))
            app = create_open_catalog(authority, db, None)
            with TestClient(app, client=("127.0.0.1", 12345)) as client:
                time.sleep(4.05)

                def revoke(*args):
                    audit(*args)
                    if args[-2] == "release_check":
                        with closing(sqlite3.connect(database)) as conn:
                            conn.execute("UPDATE p_role SET enabled='N'")
                            conn.commit()

                headers = {"Authorization": "Bearer " + token}
                path = "/open/v1/tables/10/schema"
                with patch("backend.app.fastapi.open_catalog.audit", side_effect=revoke):
                    self.assertEqual(client.get(path, headers=headers).status_code, 403)
                with closing(sqlite3.connect(database)) as conn:
                    conn.execute("UPDATE p_role SET enabled='Y'")
                    conn.commit()
                entered, release = threading.Event(), threading.Event()

                def stalled(*args):
                    if args[-2] == "release_check":
                        entered.set()
                        release.wait(6)

                with patch("backend.app.fastapi.open_catalog.audit", side_effect=stalled):
                    try:
                        start = time.monotonic()
                        response = client.get(path, headers=headers)
                        self.assertTrue(entered.is_set())
                        self.assertEqual(response.json()["error"]["code"], "BUDGET_EXCEEDED")
                        self.assertLess(time.monotonic() - start, 4)
                    finally:
                        release.set()
                # A stalled durable sink holds no SQLite snapshot or write lock.
                with closing(sqlite3.connect(database, timeout=0.05)) as conn:
                    conn.execute("BEGIN EXCLUSIVE")
                    conn.rollback()
