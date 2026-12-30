"""Opt-in, single-process local machine catalog listener. Run python -m backend.open_catalog --help."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import socket
import sqlite3
import stat
import sys
from contextlib import asynccontextmanager, closing
from pathlib import Path

from backend.app.contracts.open_catalog import SCOPES
from backend.app.contracts.open_governance import GOVERNANCE_SCOPES
from backend.app.db.machine_lineage import prepare_lineage_index
from backend.app.db.metric_identity import enroll, is_retired, restore, verify_catalog
from backend.app.db.facade import get_db_profile, resolve_db_profile_name
from backend.app.db.machine_catalog import MachineCatalog
from backend.app.fastapi.open_catalog import create_open_catalog
from backend.app.security.machine_policy import (
    Authority,
    CommitInProgress,
    issue,
    private_dir,
    private_fd,
    private_read,
)
from backend.app.settings import get_public_catalog_profile, get_runtime_environment, load_runtime_env


def serve(args, directory):
    import fcntl

    import uvicorn

    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", args.catalog):
        raise ValueError
    profile = resolve_db_profile_name()
    if profile == "public_demo":
        raise ValueError("Public Demo is ineligible")
    if args.enable_governance_writes and (
        sys.platform != "linux" or args.mcp_listen_fd is None or get_public_catalog_profile() != "internal"
        or get_runtime_environment() not in ("development", "test")
    ):
        raise ValueError("governance requires an isolated test Unix listener")
    config = get_db_profile(profile)
    database = MachineCatalog(config)
    authority = Authority(directory, args.catalog)
    if directory.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError
    with os.fdopen(private_fd(directory / "listener.lock", os.O_CREAT | os.O_RDWR), "rb+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        control = directory / "control.sock"
        control.unlink(missing_ok=True)

        async def activate(reader, writer):
            # Local owner-only socket; one fixed operation, no user-provided paths or data.
            try:
                async with asyncio.timeout(2.5):
                    while True:
                        raw = await asyncio.to_thread(private_read, directory / "policy.json", 1024 * 1024)
                        try:
                            revision = authority.activate(raw)
                            break
                        except CommitInProgress:
                            await asyncio.sleep(0.01)
                writer.write(f"active {revision}\n".encode())
            except Exception:
                writer.write(b"activation rejected\n")
            finally:
                writer.close()
                await writer.wait_closed()

        @asynccontextmanager
        async def lifespan(app):
            with os.fdopen(private_fd(directory / "epoch", os.O_CREAT | os.O_WRONLY), "w") as f:
                f.truncate(0)
                f.write(authority.epoch)
            server = await asyncio.start_unix_server(activate, path=control)
            try:
                async with server:
                    yield
            finally:
                control.unlink(missing_ok=True)
                database.engine.dispose()

        inherited = args.mcp_listen_fd
        if inherited is not None:
            if inherited < 3:
                raise ValueError('expected inherited listener')
            with socket.socket(fileno=os.dup(inherited)) as sock:
                if (sock.family != socket.AF_UNIX or sock.type != socket.SOCK_STREAM
                        or not sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
                        or sock.getsockname() != '/run/dap-mcp/catalog.sock'):
                    raise ValueError('invalid inherited MCP endpoint')
            os.set_inheritable(inherited, False)
        app = create_open_catalog(
            authority, database, lifespan, inherited_unix=inherited is not None,
            enable_governance_writes=args.enable_governance_writes,
        )
        uvicorn.run(
            app,
            fd=inherited,
            host="127.0.0.1",
            port=args.port,
            workers=1,
            proxy_headers=False,
            access_log=False,
            server_header=False,
            log_level="warning",
        )



def catalog_control(args, directory):
    import fcntl

    load_runtime_env()
    profile = resolve_db_profile_name()
    if profile == "public_demo" or directory.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError()
    config = get_db_profile(profile)
    if args.command != "lineage-prepare" and (
        config.get("metric_identity_dir") is None or Path(config["metric_identity_dir"]).expanduser().resolve() != directory
    ):
        raise ValueError()
    path = MachineCatalog(config).path
    if args.command == "metric-ref":
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            verify_catalog(directory, path, args.catalog, db)
            row = db.execute("""
                SELECT identity.metric_id FROM p_machine_metric_id AS identity
                JOIN p_indicator_item AS item ON item.indicator_pk = identity.indicator_pk
                WHERE identity.indicator_pk = ? AND item.is_deleted = 'N'
            """, (args.indicator_pk,)).fetchone()
            if row is None or is_retired(directory, row[0]):
                raise ValueError()
            print(json.dumps(dict(catalogId=args.catalog, kind="metric", metricId=row[0])))
        return
    with (
        os.fdopen(private_fd(directory / "listener.lock", os.O_CREAT | os.O_RDWR), "rb") as listener,
        os.fdopen(private_fd(directory / "metric-writers.lock", os.O_CREAT | os.O_RDWR), "rb") as writers,
    ):
        for lock in (listener, writers):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.command == "lineage-prepare":
            prepare_lineage_index(path)
        elif args.command == "metric-enroll":
            print(enroll(path, directory, args.catalog))
        elif args.command == "metric-rotate":
            print(enroll(path, directory, rotate=True))
        else:
            restore(path, args.backup, directory, args.catalog)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path)
    actions = parser.add_subparsers(dest="command", required=True)
    contract = actions.add_parser("contract")
    launch = actions.add_parser("serve")
    for action in (contract, launch):
        action.add_argument("--enable-governance-writes", action="store_true",
                            help="include controlled report and todo operations (test Unix listener only)")
    launch.add_argument("--catalog", required=True)
    endpoint = launch.add_mutually_exclusive_group()
    endpoint.add_argument("--port", type=int, default=15101)
    endpoint.add_argument("--mcp-listen-fd", type=int, help="adopt the supervisor's reserved local socket instead of TCP")
    mint = actions.add_parser("issue")
    mint.add_argument(
        "--scope", choices=SCOPES + GOVERNANCE_SCOPES, action="append", required=True
    )
    mint.add_argument("--days", type=int, default=30)
    mint.add_argument(
        "--output-fd", type=int, required=True, help="inherited private pipe to the credential consumer"
    )
    actions.add_parser("activate")
    actions.add_parser("metric-enroll").add_argument("--catalog", required=True)
    actions.add_parser("metric-rotate")
    actions.add_parser("lineage-prepare")
    recovery = actions.add_parser("metric-restore")
    recovery.add_argument("--catalog", required=True)
    recovery.add_argument("--backup", type=Path, required=True)
    reference = actions.add_parser("metric-ref")
    reference.add_argument("--catalog", required=True)
    reference.add_argument("--indicator-pk", type=int, required=True)
    args = parser.parse_args()
    if args.command == "contract":
        spec = create_open_catalog(None, None, None, inherited_unix=True,
                                   enable_governance_writes=args.enable_governance_writes)
        print(json.dumps(spec.openapi(), ensure_ascii=False, indent=2))
        return
    if args.state_dir is None:
        parser.error("--state-dir is required for this operation")
    directory = args.state_dir.absolute()
    try:
        private_dir(directory)
        directory = directory.resolve(strict=True)
        if args.command == "serve":
            load_runtime_env()
            serve(args, directory)
        elif args.command.startswith("metric-") or args.command == "lineage-prepare":
            catalog_control(args, directory)
        elif args.command == "issue":
            if args.output_fd < 3 or not stat.S_ISFIFO(os.fstat(args.output_fd).st_mode):
                raise ValueError("credential delivery requires a separate pipe")
            epoch = private_read(directory / "epoch", 64).decode()
            token, grant = issue(epoch, args.scope, args.days)
            with os.fdopen(args.output_fd, "wb") as recipient:
                recipient.write(json.dumps({"token": token, "credential": grant}).encode())
        else:
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(3)
                client.connect(str(directory / "control.sock"))
                reply = client.makefile("rb").readline(80).decode().strip()
                if not re.fullmatch(r"active [1-9][0-9]*", reply):
                    raise ValueError
                print(reply)
    except Exception:
        parser.exit(1, "Machine catalog operation unavailable. Check protected local configuration.\n")


if __name__ == "__main__":
    main()
