"""Explicit SQLite enrollment for business assets on the existing private identity ledger."""

from __future__ import annotations

import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from sqlalchemy import bindparam, text

from ..contracts.typed_business import KINDS
from ..security.machine_policy import MachineError, private_fd
from .business_identity_schema import _TABLES, objects
from .machine_catalog import MetricCatalogInvalid
from .metric_identity import verify_catalog


def verify_business(read, kind):
    expected = objects(kind)
    query = text("SELECT name, sql FROM sqlite_master WHERE name IN :names").bindparams(
        bindparam("names", tuple(expected), expanding=True)
    )
    if {item["name"]: item["sql"] for item in read(query)} != expected:
        raise MetricCatalogInvalid()


def enroll_business(config, catalog, kind):
    """Install only the selected type. This operation never authorizes an export."""
    import fcntl

    if config.get("type") != "sqlite" or not config.get("metric_identity_dir"):
        raise MachineError()
    if kind not in KINDS:
        raise MachineError()
    directory = Path(config["metric_identity_dir"]).expanduser().resolve(strict=True)
    path = Path(config["database"]).expanduser().resolve(strict=True)
    with os.fdopen(private_fd(directory / "metric-writers.lock", os.O_CREAT | os.O_RDWR), "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            verify_catalog(directory, path, catalog, db)
            if kind == "api":
                _install(db, "system")
            _install(db, kind)


def _install(db, kind):
    table, pk, _ = _TABLES[kind]
    expected = objects(kind)
    found = dict(db.execute(
        "SELECT name, sql FROM sqlite_master WHERE name IN (%s)" % ",".join("?" for _ in expected),
        tuple(expected),
    ))
    if found:
        if found != expected:
            raise MachineError()
        return
    for statement in expected.values():
        db.execute(statement)
    where = "" if kind == "code_table" else " WHERE is_deleted = 'N'"
    db.executemany(
        f"INSERT INTO p_machine_{kind}_id VALUES (?, ?)",
        ((str(uuid4()), row[0]) for row in db.execute(
            f"SELECT {pk} FROM {table}{where} ORDER BY {pk}"
        )),
    )


def main():
    from .facade import get_db_profile, resolve_db_profile_name

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog-id", required=True)
    parser.add_argument("--type", required=True, choices=KINDS)
    args = parser.parse_args()
    enroll_business(get_db_profile(resolve_db_profile_name()), args.catalog_id, args.type)


if __name__ == "__main__":
    main()
