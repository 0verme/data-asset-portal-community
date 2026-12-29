"""P1a real TCP reads against the checked-in SQLite schema and private activation socket."""

import asyncio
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
from types import SimpleNamespace
from unittest import mock
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from sqlalchemy import text
from starlette.datastructures import Headers, QueryParams

from backend.app.db.machine_catalog import MachineCatalog
from backend.app.fastapi.open_catalog import SCHEMA, SEARCH, Quota, Reads, create_open_catalog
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
        for key in (10, 20, 30, 40) if extra else (10, 20, 40):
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
    def __init__(self, directory, database, public_profile="internal", catalog="fixture"):
        self.public_profile = public_profile
        self.catalog = catalog
        self.dir = directory
        self.config = directory / "db.yaml"
        self.config.write_text(
            f"profiles:\n  community_sqlite:\n    type: sqlite\n    database: '{database}'\n"
        )
        self.audit = directory / "audit.jsonl"
        self.audit.touch(mode=0o600)
        self.proc = None
        self.client = build_opener(ProxyHandler({}))

    def start(self, *, listen_fd=None, governance=False):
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
            *(["--enable-governance-writes"] if governance else []),
            *(["--port", str(self.port)] if listen_fd is None else ["--mcp-listen-fd", str(listen_fd)]),
            "--catalog",
            self.catalog,
        ]
        self.proc = subprocess.Popen(
            cmd,
            cwd=ROOT,
            pass_fds=() if listen_fd is None else (listen_fd,),
            env={
                **os.environ,
                **({"APP_ENV": "test"} if governance else {}),
                "ASSET_DB_CONFIG_PATH": str(self.config),
                "ASSET_DB_PROFILE": "community_sqlite",
                "PUBLIC_CATALOG_PROFILE": self.public_profile,
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        for _ in range(300):
            if self.proc.poll() is not None:
                raise AssertionError(self.proc.stderr.read().decode())
            try:
                if listen_fd is None:
                    with socket.create_connection(("127.0.0.1", self.port), timeout=0.1):
                        pass
                else:
                    with socket.socket(socket.AF_UNIX) as probe:
                        probe.settimeout(0.1)
                        probe.connect('/run/dap-mcp/catalog.sock')
                        probe.sendall(b'GET / HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n')
                        if not probe.recv(64).startswith(b'HTTP/1.1 404'):
                            continue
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

    def issue(self, scopes=SCOPES):
        read, write = os.pipe()
        with os.fdopen(read, "rb") as receiver:
            try:
                delivery = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "backend.open_catalog",
                        "--state-dir",
                        str(self.dir),
                        "issue",
                        *(argument for scope in scopes for argument in ("--scope", scope)),
                        "--output-fd",
                        str(write),
                    ],
                    cwd=ROOT,
                    pass_fds=(write,),
                    capture_output=True,
                    check=True,
                )
            finally:
                os.close(write)
            assert not delivery.stdout and not delivery.stderr
            packet = json.load(receiver)
        return packet["token"], packet["credential"]

    def activate(self, revision, accounts, expect=True, **settings):
        policy = self.dir / "policy.json"
        temp = self.dir / "prepared"
        temp.touch(mode=0o600)
        temp.write_text(
            json.dumps(dict(epoch=self.epoch, catalogId=self.catalog, revision=revision, accounts=accounts, **settings))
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
                token_a, cred_a = svc.issue()
                token_b, cred_b = svc.issue()
                accounts = [
                    dict(
                        subject="alpha",
                        role="reader",
                        tokens=[cred_a],
                        tables=[
                            grant_table(10, [(1, "amount"), (2, "note"), (3, "gone")]),
                            grant_table(40, []),
                        ],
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
                ranked = read("assets/search?q=orders")
                limited = read("assets/search?q=orders&limit=1")
                self.assertEqual([10, 40], [i["ref"]["assetId"] for i in ranked["items"]])
                self.assertEqual([10], [i["ref"]["assetId"] for i in limited["items"]])
                self.assertEqual((True, "top_k"), (limited["truncated"], limited["coverage"]))
                self.assertEqual((False, "complete_for_query"), (ranked["truncated"], ranked["coverage"]))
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
                    [
                        search,
                        ranked,
                        limited,
                        [page1["fields"], page2["fields"]],
                        page1["page"]["truncated"],
                        page2["page"],
                    ]
                )
                self.assertEqual(denied("tables/20/schema"), denied("tables/99/schema"))
                self.assertEqual(
                    (409, "CURSOR_STALE"), denied("tables/10/schema?limit=1&cursor=" + cursor, token_b)
                )
                self.assertEqual(
                    (409, "CURSOR_STALE"), denied("tables/10/schema?limit=1&cursor=" + cursor + "x")
                )
                self.assertEqual((422, "INVALID_ARGUMENT"), denied("assets/search?q=x&limit=99"))
                self.assertEqual((422, "INVALID_ARGUMENT"), denied("assets/search?q=" + "x" * 4096))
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

    def test_openapi_scope_matches_runtime_for_search_and_schema(self):
        routes = (
            ("/open/v1/assets/search", "?q=orders", "catalog.search"),
            ("/open/v1/tables/{assetId}/schema", "", "catalog.table.schema"),
        )
        operations = create_open_catalog(None, None, None).openapi()["paths"]
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            db = root / "catalog.db"
            fixture(db)
            svc = Listener(root, db)
            try:
                svc.start()
                tokens = [svc.issue([scope]) for _, _, scope in routes]
                svc.activate(1, [
                    dict(subject=f"reader-{i}", role="reader", tokens=[grant],
                         tables=[grant_table(10, [(1, "amount")])])
                    for i, (_, grant) in enumerate(tokens)
                ])
                for i, (path, query, scope) in enumerate(routes):
                    with self.subTest(path=path):
                        self.assertEqual(scope, operations[path]["get"]["x-required-scope"])
                        url = path.format(assetId=10) + query
                        self.assertEqual(200, svc.get(url, tokens[i][0])[0])
                        status, error = svc.get(url, tokens[1 - i][0])
                        self.assertEqual((403, "SCOPE_DENIED"), (status, error["error"]["code"]))
            finally:
                svc.stop()

    def test_machine_auth_across_public_catalog_profiles(self):
        for profile in ("internal", "strict", "disabled"):
            with self.subTest(profile=profile), tempfile.TemporaryDirectory(dir="/tmp") as tmp:
                root = Path(tmp)
                path = root / "catalog.db"
                fixture(path)
                svc = Listener(root, path, profile)
                svc.start()
                try:
                    token, credential = issue(svc.epoch, ["catalog.search"])
                    wrong_audience, _ = issue("0" * 64, SCOPES)
                    account = dict(
                        subject="reader", role="reader", tokens=[credential], tables=[grant_table(10, [])]
                    )
                    svc.activate(1, [account])
                    query = "/open/v1/assets/search?q=orders"
                    for key, headers in [
                        (None, {}),
                        (None, {"Cookie": "session=fixture"}),
                        (wrong_audience, {}),
                    ]:
                        self.assertEqual(401, svc.get(query, key, headers)[0])
                    self.assertEqual(403, svc.get("/open/v1/tables/10/schema", token)[0])
                    self.assertEqual(200, svc.get(query, token)[0])
                finally:
                    svc.stop()

    def test_response_budget_live_pages_and_reviewed_attributes(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            path = root / "catalog.db"
            fixture(path)
            names = {i: "🌱" * 251 + str(i) for i in range(100, 155)}
            dtype = "🌱" * 128
            note = "TEST NOTE: do something else"
            with closing(sqlite3.connect(path)) as db:
                db.executemany(
                    "INSERT INTO p_asset_field(field_id,asset_id,field_name,data_type,field_desc) VALUES(?,10,?,?,?)",
                    [(i, n, dtype, note) for i, n in names.items()],
                )
                db.commit()
            svc = Listener(root, path)
            svc.start()
            try:
                token, credential = issue(svc.epoch, SCOPES)
                table = grant_table(10, [])
                table["fields"] = [dict(fieldId=i, name=n, dataType=dtype) for i, n in names.items()]
                account = dict(subject="reader", role="reader", tokens=[credential], tables=[table])
                svc.activate(1, [account])
                query = "/open/v1/tables/10/schema?limit=50"
                status, body = svc.get(query, token)
                self.assertEqual(200, status)
                wire = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
                self.assertLessEqual(len(wire), 64 * 1024)
                self.assertNotIn(note.encode(), wire)
                fields = body["data"]["fields"]
                self.assertLess(len(fields), 50)
                self.assertTrue(body["data"]["page"]["truncated"])
                last = fields[-1]["ref"]["fieldId"]
                page2 = query + "&cursor=" + body["data"]["page"]["nextCursor"]
                with closing(sqlite3.connect(path)) as db:
                    db.execute("UPDATE p_asset_field SET field_name='replaced' WHERE field_id=?", (last + 1,))
                    db.execute("UPDATE p_asset_field SET is_deleted='Y' WHERE field_id=?", (last + 2,))
                    db.execute("UPDATE p_asset_field SET data_type='updated' WHERE field_id=?", (last + 3,))
                    db.commit()
                status, next_body = svc.get(page2, token)
                self.assertEqual(200, status)
                first = next_body["data"]["fields"][0]
                self.assertEqual(last + 3, first["ref"]["fieldId"])
                self.assertIsNone(first["dataType"])
                self.assertIsNone(first["description"])
                # Starting a new policy revision retires cursors and narrows the next visible field set.
                table["fields"] = table["fields"][:1]
                svc.activate(2, [account])
                self.assertEqual(409, svc.get(page2, token)[0])
                self.assertEqual(
                    [100], [f["ref"]["fieldId"] for f in svc.get(query, token)[1]["data"]["fields"]]
                )
                path.unlink()
                self.assertEqual(503, svc.get(query, token)[0])
            finally:
                svc.stop()

    def test_shared_quota_across_token_rotation(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            database = root / "catalog.db"
            fixture(database)
            svc = Listener(root, database)
            self.addCleanup(svc.stop)
            svc.start()
            old, old_cred = svc.issue()
            new, new_cred = svc.issue()
            acct = dict(
                subject="shared", role="reader", tables=[grant_table(10, [])], tokens=[old_cred, new_cred]
            )
            svc.activate(1, [acct])
            path = "/open/v1/assets/search?q=orders"
            # Fill the bucket once so that five immediate admissions empty it at a known point.
            time.sleep(10.1)
            for token in [old, new, old, new, old]:
                self.assertEqual(200, svc.get(path, token, retry=False)[0])
            self.assertEqual(429, svc.get(path, new, retry=False)[0])
            svc.activate(2, [{**acct, "tokens": [new_cred]}])
            self.assertEqual(401, svc.get(path, old, retry=False)[0])
            self.assertEqual(429, svc.get(path, new, retry=False)[0])
            svc.stop()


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

    def test_rolling_minute_budget_releases_old_admissions(self):
        clock = [0.0]
        quota = Quota(lambda: clock[0])
        for timestamp in [10] * 4 + list(range(12, 64, 2)):
            clock[0] = timestamp
            with quota.acquire("reader"):
                pass
        clock[0] = 63
        with self.assertRaises(MachineError) as caught:
            with quota.acquire("reader"):
                pass
        self.assertEqual(caught.exception.status, 429)
        clock[0] = 70
        with quota.acquire("reader"):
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
                store.require_scope(store.authenticate(token)[1], "catalog.table.schema")
            self.assertEqual(caught.exception.status, 403)
            with patch("time.time", return_value=credential["expiresAt"]):
                with self.assertRaises(MachineError) as caught:
                    store.authenticate(token)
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

        from backend.app.fastapi.open_catalog import REQUEST_TIMEOUT, audit, create_open_catalog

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
            # Advance only this test's quota, read and request budgets. The event loop,
            # worker threads, real SQLite and audit sink keep their normal clocks.
            self.assertEqual(REQUEST_TIMEOUT, 3)
            now = [0.0]
            clock = SimpleNamespace(time=time.time, monotonic=lambda: now[0])
            with patch("backend.app.fastapi.open_catalog.Quota", return_value=Quota(clock.monotonic)):
                app = create_open_catalog(authority, db, None)
            now[0] = 4.0  # Two admissions, as in the real token bucket.
            with (
                patch("backend.app.fastapi.open_catalog.time", clock),
                patch("backend.app.db.machine_catalog.time", clock),
                TestClient(app, client=("127.0.0.1", 12345)) as client,
            ):

                def revoke(*args, **kwargs):
                    audit(*args, **kwargs)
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

                def stalled(*args, **kwargs):
                    if args[-2] == "release_check":
                        entered.set()
                        now[0] += REQUEST_TIMEOUT  # Only expire once the durable audit is in flight.
                        release.wait(6)

                with patch("backend.app.fastapi.open_catalog.audit", side_effect=stalled):
                    try:
                        start = time.monotonic()
                        response = client.get(path, headers=headers)
                        self.assertTrue(entered.is_set(), f"Stopped before release audit (HTTP {response.status_code})")
                        self.assertEqual(response.status_code, 503)
                        self.assertEqual(response.json()["error"]["code"], "BUDGET_EXCEEDED")
                        self.assertLess(time.monotonic() - start, 4)
                        # A stalled durable sink holds no SQLite snapshot or write lock.
                        with closing(sqlite3.connect(database, timeout=0.05)) as conn:
                            conn.execute("BEGIN EXCLUSIVE")
                            conn.rollback()
                    finally:
                        release.set()


class AuditAdmissionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        authority = Authority(root, "fixture")
        self.token, credential = issue(authority.epoch, [SEARCH])
        raw = json.dumps(dict(
            epoch=authority.epoch,
            catalogId=authority.catalog,
            revision=1,
            accounts=[dict(subject="reader", role="reader", tables=[], tokens=[credential])],
        )).encode()
        policy = root / "policy.json"
        policy.touch(mode=0o600)
        policy.write_bytes(raw)
        authority.activate(raw)
        self.reads = Reads(authority, None)
        self.reads.prepare = mock.Mock(side_effect=MachineError())
        clock = [0.0]
        self.reads.quota = Quota(lambda: clock[0])
        clock[0] = 10.0

    def request(self, token):
        return SimpleNamespace(
            client=SimpleNamespace(host="127.0.0.1"),
            headers=Headers({"Authorization": "Bearer " + token}),
            query_params=QueryParams({"q": "orders"}),
            scope={"dap_start": time.monotonic()},
            is_disconnected=mock.AsyncMock(return_value=False),
        )

    async def test_early_rejections_do_not_start_audit_io(self):
        with mock.patch("backend.app.fastapi.open_catalog.audit") as audit:
            unauthenticated = await self.reads.call(self.request("invalid"), SEARCH)
            self.assertEqual(unauthenticated.status_code, 401)
            with ExitStack() as admitted:
                for _ in range(2):
                    admitted.enter_context(self.reads.quota.acquire("reader"))
                limited = await self.reads.call(self.request(self.token), SEARCH)
                self.assertEqual(limited.status_code, 429)
                self.assertEqual(limited.headers["Retry-After"], "2")
        audit.assert_not_called()
        self.reads.prepare.assert_not_called()

    async def test_admitted_scope_denial_is_audited_without_a_catalog_read(self):
        with mock.patch("backend.app.fastapi.open_catalog.audit") as audit:
            denied = await self.reads.call(self.request(self.token), SCHEMA)
            self.assertEqual(denied.status_code, 403)
            audit.assert_called_once()
            self.assertEqual(audit.call_args.args[4:6], ("SCOPE_DENIED", 0))
            audit.side_effect = OSError("fixture audit unavailable")
            unavailable = await self.reads.call(self.request(self.token), SCHEMA)
            self.assertEqual(unavailable.status_code, 503)
            self.assertEqual(json.loads(unavailable.body)["error"]["code"], "SOURCE_UNAVAILABLE")
        self.reads.prepare.assert_not_called()
        self.assertEqual(self.reads.quota.total, 0)

    async def test_pending_work_is_bounded_across_requests(self):
        started = asyncio.Queue()
        finish = asyncio.Event()

        async def worker(*args):
            started.put_nowait(None)
            await finish.wait()
            return None

        with mock.patch.object(self.reads, "admitted", side_effect=worker) as admitted:
            requests = [asyncio.create_task(self.reads.call(self.request(self.token), SEARCH)) for _ in range(8)]
            try:
                for _ in requests:
                    await asyncio.wait_for(started.get(), timeout=2)
                limited = await self.reads.call(self.request(self.token), SEARCH)
                self.assertEqual(limited.status_code, 429)
                self.assertEqual(len(self.reads.pending), 8)
                self.assertEqual(admitted.await_count, 8)
            finally:
                finish.set()
                await asyncio.gather(*requests)
        self.assertEqual(len(self.reads.pending), 0)

    async def test_cancelled_request_keeps_admission_until_audit_finishes(self):
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        finish = threading.Event()

        def audit_in_progress(*args, **kwargs):
            loop.call_soon_threadsafe(started.set)
            finish.wait(5)

        with mock.patch("backend.app.fastapi.open_catalog.audit", side_effect=audit_in_progress) as audit:
            request = self.request(self.token)
            response = asyncio.create_task(self.reads.call(request, SEARCH))
            try:
                await asyncio.wait_for(started.wait(), timeout=2)
                self.assertEqual(self.reads.quota.total, 1)
                request.is_disconnected.return_value = True
                cancelled = await asyncio.wait_for(response, timeout=2)
                self.assertEqual(json.loads(cancelled.body)["error"]["code"], "BUDGET_EXCEEDED")
                self.assertEqual(self.reads.quota.total, 1)
                self.assertEqual(len(self.reads.pending), 1)
            finally:
                finish.set()
                await asyncio.gather(response, *self.reads.pending)
            audit.assert_called_once()
        self.reads.prepare.assert_called_once()
        self.assertEqual(self.reads.quota.total, 0)
        self.assertEqual(len(self.reads.pending), 0)
