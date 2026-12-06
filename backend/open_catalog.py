"""Opt-in, single-process loopback listener for P1a. Run python -m backend.open_catalog --help."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import socket
import stat
from contextlib import asynccontextmanager
from pathlib import Path

from backend.app.db.facade import get_db_profile, resolve_db_profile_name
from backend.app.db.machine_catalog import MachineCatalog
from backend.app.fastapi.open_catalog import create_open_catalog
from backend.app.security.machine_policy import (
    Authority,
    issue,
    private_dir,
    private_fd,
    private_read,
)
from backend.app.settings import load_runtime_env


def serve(args, directory):
    import fcntl

    import uvicorn

    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", args.catalog):
        raise ValueError
    profile = resolve_db_profile_name()
    if profile == "public_demo":
        raise ValueError("Public Demo is ineligible")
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
                raw = await asyncio.to_thread(private_read, directory / "policy.json", 1024 * 1024)
                revision = authority.activate(raw)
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

        app = create_open_catalog(authority, database, lifespan)
        uvicorn.run(
            app,
            host="127.0.0.1",
            port=args.port,
            workers=1,
            proxy_headers=False,
            access_log=False,
            server_header=False,
            log_level="warning",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path)
    actions = parser.add_subparsers(dest="command", required=True)
    actions.add_parser("contract")
    launch = actions.add_parser("serve")
    launch.add_argument("--catalog", required=True)
    launch.add_argument("--port", type=int, default=15101)
    mint = actions.add_parser("issue")
    mint.add_argument(
        "--scope", choices=["catalog.search", "catalog.table.schema"], action="append", required=True
    )
    mint.add_argument("--days", type=int, default=30)
    mint.add_argument(
        "--output-fd", type=int, required=True, help="inherited private pipe to the credential consumer"
    )
    actions.add_parser("activate")
    args = parser.parse_args()
    if args.command == "contract":
        print(json.dumps(create_open_catalog(None, None, None).openapi(), ensure_ascii=False, indent=2))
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
