"""Disposable backend-only deployment for the isolated, networkless MCP acceptance test."""

import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from pathlib import Path

import httpx

from backend.app.services.auth_service import build_password_hash


@contextmanager
def signed_portal(svc, database):
    # Deploy the actual ASGI package. The stdio test image contains neither
    # Git nor a checkout of its own. Keep the portal socket and synthetic
    # account private to the supervisor, outside the stdio workload's reach.
    source = Path(__file__).resolve().parents[1] / "backend"
    root = svc.dir / "portal"
    package = root / "backend"
    package.mkdir(parents=True)
    (root / "demo").mkdir()
    shutil.copyfile(source.parent / "demo/lineage_showcase.py", root / "demo/lineage_showcase.py")
    shutil.copytree(source.parent / "config", root / "config")
    shutil.copyfile(source / "asgi.py", package / "asgi.py")
    shutil.copytree(source / "app", package / "app", ignore=shutil.ignore_patterns("__pycache__"))
    password = secrets.token_urlsafe(32)
    with closing(sqlite3.connect(database.path)) as db, db:
        db.execute("UPDATE p_admin_user SET password_hash=? WHERE username='reviewer'",
                   (build_password_hash(password),))
    env = dict(os.environ, APP_ENV="development", APP_SECRET_KEY=secrets.token_urlsafe(32),
               ASSET_DB_CONFIG_PATH=str(svc.config), ASSET_DB_PROFILE="community_sqlite",
               PUBLIC_CATALOG_PROFILE="internal")
    process = subprocess.Popen(
        [sys.executable, "-I", "-m", "uvicorn", "backend.asgi:app", "--uds", "portal.sock",
         "--no-access-log", "--no-proxy-headers", "--log-level", "warning"], env=env, cwd=root,
    )
    try:
        transport = httpx.HTTPTransport(uds=str(root / "portal.sock"), trust_env=False)
        with httpx.Client(transport=transport, base_url="http://localhost", trust_env=False) as web:
            for _ in range(400):
                if process.poll() is not None:
                    raise RuntimeError("test portal stopped during startup")
                try:
                    web.get("/healthz").raise_for_status()
                    break
                except httpx.ConnectError:
                    time.sleep(0.025)
            else:
                raise RuntimeError("test portal did not start")
            web.post("/api/auth/login", json={"username": "reviewer", "password": password}).raise_for_status()
            yield web
    finally:
        process.terminate()
        process.wait(timeout=8)
