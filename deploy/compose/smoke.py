"""Exercise a disposable Compose project. Run explicitly on a Docker host."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
from urllib.request import Request, ProxyHandler, build_opener


ROOT = Path(__file__).resolve().parents[2]


def main():
    project = "dapcheck" + secrets.token_hex(8)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "DAP_"))}
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env.update(DAP_HTTP_PORT=str(port), DAP_POSTGRES_PASSWORD=secrets.token_hex(32),
               DAP_DB_PASSWORD=secrets.token_hex(32), DAP_SESSION_KEY=secrets.token_hex(32))
    base = f"http://127.0.0.1:{port}"
    http = build_opener(ProxyHandler({}))
    password = secrets.token_urlsafe(28) + "Aa5!"

    def compose(*args, stdin=None, capture=False, overrides=None, check=True):
        return subprocess.run(
            ["docker", "compose", "--env-file", empty, "-p", project, "-f", "compose.yaml", *args],
            cwd=ROOT, env=env | (overrides or {}), input=stdin, text=True,
            stdout=subprocess.PIPE if capture else None, stderr=None if check else subprocess.PIPE,
            check=check,
        )

    def query(sql):
        return compose("exec", "-T", "db", "psql", "-X", "-v", "ON_ERROR_STOP=1", "-U",
                       "postgres", "-d", "dap", "-qAtc", sql, capture=True).stdout.strip()

    def verify():
        with http.open(base + "/healthz", timeout=10) as response:
            if response.status != 200:
                raise RuntimeError("Unhealthy backend")
        with http.open(base + "/build-info.json", timeout=10) as response:
            version = json.load(response)["productVersion"]
        with http.open(base + "/api/version", timeout=10) as response:
            if not version or json.load(response)["productVersion"] != version:
                raise RuntimeError("Mismatched build")
        headers = {"Content-Type": "application/json", "X-Forwarded-For": "192.0.2.99",
                   "X-Real-IP": "192.0.2.98"}
        before = int(query("SELECT COALESCE(MAX(id), 0) FROM dap.p_operation_log"))
        web_addresses = compose("exec", "-T", "web", "hostname", "-i", capture=True).stdout.split()
        login = json.dumps(dict(username="smokeadmin", password=password)).encode()
        with http.open(Request(base + "/api/auth/login", login, headers), timeout=10) as response:
            if response.status != 200 or not response.headers.get("Set-Cookie"):
                raise RuntimeError("Login did not establish a session")
        peer = query(f"SELECT ip_address FROM dap.p_operation_log WHERE id > {before} "
                     "AND operation_object='smokeadmin' AND result_status='success' "
                     "AND operation_type='登录' ORDER BY id DESC LIMIT 1")
        if not peer or peer in web_addresses or peer in {"192.0.2.99", "192.0.2.98"}:
            raise RuntimeError("Missing or spoofed audit address")

    with tempfile.TemporaryDirectory() as tmp:
        empty = str(Path(tmp) / "empty.env")
        Path(empty).touch(mode=0o600)
        try:
            compose("up", "-d", "--build", "--wait", "--wait-timeout", "150")
            compose("exec", "-T", "backend", "dap-backend", "python", "-m",
                    "backend.scripts.create_admin", stdin=f"smokeadmin\nSmoke\n{password}\n{password}\n")
            verify()
            compose("exec", "-T", "backend", "touch", "/app/uploads/compose-smoke")
            compose("down")
            compose("up", "-d", "--no-build", "--wait", "--wait-timeout", "150")
            verify()
            compose("exec", "-T", "backend", "test", "-f", "/app/uploads/compose-smoke")
            # No migration or app startup when the session secret is malformed.
            bad = compose("run", "--rm", "--no-deps", "backend", "true",
                          overrides={"DAP_SESSION_KEY": "invalid"}, check=False)
            if bad.returncode != 1 or "Invalid secret dap_session_key" not in bad.stderr:
                raise RuntimeError("Expected the entrypoint to reject a malformed secret")
            print("Compose smoke passed")
        finally:
            compose("down", "--volumes")
            for role in ("backend", "web"):
                subprocess.run(["docker", "image", "rm", f"{project}-{role}:local"], check=False)


if __name__ == "__main__":
    main()
