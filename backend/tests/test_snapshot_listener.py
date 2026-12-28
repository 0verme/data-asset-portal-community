"""The production CLI and real mutually authenticated HTTPS, on a temporary catalog."""

from __future__ import annotations

import contextlib
import http.client
import json
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from backend.app.contracts.catalog_snapshot import SnapshotGrant, SnapshotReceiver
from backend.app.fastapi.snapshot_listener import create_snapshot_app
from backend.app.services.catalog_snapshot_service import SnapshotError
from backend.tests.test_catalog_snapshot import CatalogSnapshotFixture

_ROOT = Path(__file__).resolve().parents[2]
_GRANTS = "/api/assets/snapshots/grants"


class SnapshotListenerTests(CatalogSnapshotFixture):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.pki = Path(directory.name)

        def openssl(*args):
            subprocess.run(["openssl", *args], cwd=cls.pki, check=True, capture_output=True)

        config = cls.pki / "extensions.cnf"
        config.write_text(
            "[req]\ndistinguished_name=dn\n[dn]\n"
            "[ca]\nbasicConstraints=critical,CA:true\nkeyUsage=critical,keyCertSign,cRLSign\n"
            "subjectKeyIdentifier=hash\n"
            "[server]\nbasicConstraints=critical,CA:false\nextendedKeyUsage=serverAuth\n"
            "subjectAltName=IP:127.0.0.1\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
            "authorityKeyIdentifier=keyid\nsubjectKeyIdentifier=hash\n"
            "[client]\nbasicConstraints=critical,CA:false\nextendedKeyUsage=clientAuth\n"
            "keyUsage=critical,digitalSignature\nauthorityKeyIdentifier=keyid\nsubjectKeyIdentifier=hash\n"
        )
        openssl("req", "-new", "-x509", "-nodes", "-newkey", "rsa:2048", "-subj", "/CN=Test CA",
                "-days", "1", "-config", config.name, "-extensions", "ca", "-keyout", "ca.key", "-out", "ca.pem")
        for serial, name in enumerate(("server", "builder", "other"), start=1):
            openssl("req", "-new", "-nodes", "-newkey", "rsa:2048", "-subj", f"/CN={name}",
                    "-keyout", f"{name}.key", "-out", f"{name}.csr")
            openssl("x509", "-req", "-in", f"{name}.csr", "-CA", "ca.pem", "-CAkey", "ca.key",
                    "-set_serial", str(serial), "-days", "1", "-extfile", config.name,
                    "-extensions", "server" if name == "server" else "client", "-out", f"{name}.pem")

    def start_listener(self, *, ttl=300, projection="workload", environment=None, catalog="synthetic-catalog",
                       extra=(), page_size=2):
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        log = self.database.parent / f"listener-{port}.log"
        with log.open("wb") as output:
            process = subprocess.Popen(
                [sys.executable, "-m", "backend.asgi", "--port", str(port),
                 "--server-cert", self.pki / "server.pem", "--server-key", self.pki / "server.key",
                 "--client-ca", self.pki / "ca.pem", "--workload-cert", self.pki / "builder.pem",
                 "--workload-id", "snapshot-owner", "--catalog-id", catalog,
                 "--projection", projection, "--page-size", str(page_size), "--ttl-seconds", str(ttl), *extra],
                env={**os.environ, **(environment or {})}, cwd=_ROOT, stdout=output, stderr=output,
            )

        def stop():
            process.terminate()
            process.wait(timeout=10)

        self.addCleanup(stop)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and process.poll() is None:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    return port, log
            except OSError:
                time.sleep(0.05)
        self.fail(f"Snapshot listener failed to start: {log.read_text()}")

    def request(self, port, method, path, *, cert="builder", headers=None, body=None, media=None):
        tls = ssl.create_default_context(cafile=str(self.pki / "ca.pem"))
        if cert:
            tls.load_cert_chain(str(self.pki / f"{cert}.pem"), str(self.pki / f"{cert}.key"))
        with contextlib.closing(http.client.HTTPSConnection("127.0.0.1", port, context=tls, timeout=5)) as conn:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            result = json.loads(response.read())
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            if media is not None and response.status in (200, 201):
                self.assertEqual(response.getheader("Content-Type"), media)
            return response.status, result, response.getheader("X-DAP-Snapshot-Instance")

    def issue(self, port):
        status, raw, owner = self.request(port, "POST", _GRANTS)
        self.assertEqual(status, 201, raw.get("error"))
        grant = SnapshotGrant.model_validate(raw)
        binding = grant.binding
        path = f"/api/assets/snapshots/{binding.catalogId}/{binding.scopeId}/{binding.snapshotId}"
        headers = {"Authorization": f"Bearer {grant.proof}", "X-DAP-Workload": binding.workloadId,
                   "X-DAP-Snapshot-Instance": owner}
        return grant, path, headers

    def receive(self, port):
        grant, path, headers = self.issue(port)
        receiver = SnapshotReceiver(grant.binding.wire())
        cursor = None
        while True:
            status, page, _ = self.request(port, "GET", path + (f"?cursor={cursor}" if cursor else ""), headers=headers)
            self.assertEqual(status, 200)
            receiver.accept(page, request_cursor=cursor)
            cursor = page["nextCursor"]
            if page["final"]:
                break

        def confirm():
            status, manifest, _ = self.request(port, "GET", path + "/manifest", headers=headers)
            self.assertEqual(status, 200)
            return manifest

        return grant, receiver.finish(confirm)

    def test_real_https_capture_revision_empty_and_zero_fields(self):
        port, log = self.start_listener()
        first, original = self.receive(port)
        self.assertEqual(len(original), 3)
        sample = json.loads((_ROOT / "examples/catalog_snapshot/wire-v1.json").read_text())
        sample_grant = SnapshotGrant.model_validate(sample["grant"])
        sample_time = datetime(2026, 1, 1, tzinfo=timezone.utc)
        verifier = SnapshotReceiver(sample_grant.binding.wire(), now=lambda: sample_time)
        cursor = None
        for page in sample["pages"]:
            verifier.accept(page, request_cursor=cursor)
            cursor = page["nextCursor"]
        self.assertEqual(original, verifier.finish(lambda: sample["manifest"]))
        self.assertEqual(first.binding.dataRevision, sample_grant.binding.dataRevision)
        self._sql("UPDATE dwp.p_asset_field SET field_desc='New description' WHERE field_name='amount'")
        second, updated = self.receive(port)
        self.assertEqual([doc["ref"] for doc in original], [doc["ref"] for doc in updated])
        self.assertNotEqual(first.binding.dataRevision, second.binding.dataRevision)
        self._sql("UPDATE dwp.p_asset_field SET is_deleted='Y'")
        _, single = self.receive(port)
        self.assertEqual(len(single), 1)
        self.assertEqual(single[0]["fieldSetState"], "catalog-complete")
        self._sql("UPDATE dwp.p_asset_table SET is_deleted='Y'")
        _, empty = self.receive(port)
        self.assertEqual(empty, ())
        for value in (first.proof, second.proof, first.binding.scopeId, "New description"):
            self.assertFalse(value in log.read_text())

    def test_deletion_between_pages_or_before_confirmation_retires_batch(self):
        port, _ = self.start_listener()
        for confirm in (False, True):
            with self.subTest(confirm=confirm):
                _, path, headers = self.issue(port)
                _, first, _ = self.request(port, "GET", path, headers=headers)
                next_page = path + "?cursor=" + first["nextCursor"]
                if confirm:
                    self.assertTrue(self.request(port, "GET", next_page, headers=headers)[1]["final"])
                self._sql("UPDATE dwp.p_asset_field SET is_deleted='Y' WHERE field_name='identifier'")
                status, data, _ = self.request(
                    port, "GET", path + "/manifest" if confirm else next_page, headers=headers,
                )
                self.assertEqual((410, "SNAPSHOT_EXPIRED"), (status, data["error"]["code"]))
                self.assertNotIn("items", data)
                self.assertNotIn("manifestHash", data)
                self._sql("UPDATE dwp.p_asset_field SET is_deleted='N' WHERE field_name='identifier'")
                self.assertEqual(410, self.request(port, "GET", path, headers=headers)[0])
        self.assertEqual(3, len(self.receive(port)[1]))

    def test_channel_identity_issuance_inputs_and_wrong_worker(self):
        port, _ = self.start_listener()
        with self.assertRaises((OSError, http.client.HTTPException)):
            self.request(port, "POST", _GRANTS, cert=None, headers={"Cookie": "session=fixture"})
        self.assertEqual(self.request(port, "POST", _GRANTS, cert="other")[0], 401)
        for path in ("/docs", "/healthz", "/api/search"):
            self.assertEqual(self.request(port, "GET", path)[0], 404)
        for headers in ({"Cookie": "session=fixture"}, {"Origin": "https://example.invalid"},
                        {"X-DAP-Workload": "admin"}):
            self.assertEqual(self.request(port, "POST", _GRANTS, headers=headers)[0], 403)
        for body in ({"profile": "internal"}, {"issuer": "admin"}, {"allowedIds": [1]}, {"identity": "admin"}):
            self.assertEqual(self.request(port, "POST", _GRANTS, body=json.dumps(body))[0], 422)
        self.assertEqual(self.request(port, "POST", _GRANTS + "?profile=internal")[0], 422)
        grant, path, headers = self.issue(port)
        for suffix in ("", "/manifest"):
            self.assertEqual(self.request(port, "GET", path + suffix, cert="other", headers=headers)[0], 401)
            self.assertEqual(self.request(port, "GET", path + suffix, headers={
                **headers, "X-DAP-Workload": "other"})[0], 403)
            self.assertEqual(self.request(port, "GET", path.replace(grant.binding.scopeId, "a"*64) + suffix,
                                          headers=headers)[0], 403)
            self.assertEqual(self.request(port, "GET", path + suffix, headers={
                **headers, "Authorization": "Bearer " + "A"*43})[0], 401)
        other_port, _ = self.start_listener()
        self.assertEqual(self.request(other_port, "GET", path, headers=headers)[1]["error"]["code"],
                         "SNAPSHOT_INSTANCE_MISMATCH")
        del headers["X-DAP-Snapshot-Instance"]
        self.assertEqual(self.request(other_port, "GET", path, headers=headers)[0], 410)
        self.assertEqual(self.request(port, "GET", path, headers=headers)[0], 200)

    def test_online_revocation_expiry_and_public_export_gate(self):
        port, _ = self.start_listener(ttl=2)
        grant, path, headers = self.issue(port)
        self.assertEqual(self.request(port, "GET", path, headers=headers)[0], 200)
        time.sleep(max(0, grant.expiresAt.timestamp() - time.time()) + 0.05)
        for suffix in ("", "/manifest"):
            self.assertEqual(self.request(port, "GET", path + suffix, headers=headers)[0], 410)
        _, path, headers = self.issue(port)
        page = self.request(port, "GET", path, headers=headers)[1]
        self._sql("DELETE FROM dwp.p_role_permission WHERE permission_code='metadata:read'")
        self.assertEqual(self.request(port, "GET", path + "?cursor=" + page["nextCursor"], headers=headers)[0], 403)
        self.assertEqual(self.request(port, "GET", path + "/manifest", headers=headers)[0], 410)
        self.assertEqual(self.request(port, "POST", _GRANTS)[0], 403)
        self._sql("INSERT INTO dwp.p_role_permission VALUES ('maintainer','metadata:read')")
        self.assertEqual(self.request(port, "GET", path, headers=headers)[0], 410)
        public, _ = self.start_listener(projection="public", environment={"PUBLIC_CATALOG_EXPORT_ENABLED": "false"})
        self.assertEqual(self.request(public, "POST", _GRANTS)[0], 403)

    def test_unsupported_database_rejected_at_assembly(self):
        for db_type in ("sqlite", "postgres", "mysql", "gaussdb"):
            with self.subTest(db_type=db_type), patch(
                "backend.app.fastapi.snapshot_listener.get_db_profile",
                return_value={"type": db_type, "database": ":memory:"},
            ):
                with self.assertRaisesRegex(SnapshotError, "CAPTURE_UNSUPPORTED"):
                    create_snapshot_app(catalog_id="synthetic-catalog", workload_id="snapshot-owner",
                                        fingerprint=bytes(32), projection="workload", page_size=2, ttl_seconds=5)
