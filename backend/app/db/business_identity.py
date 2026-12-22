"""Explicit SQLite enrollment for business assets on the existing private identity ledger."""

from __future__ import annotations

import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from sqlalchemy import bindparam, text

from ..security.machine_policy import MachineError, private_fd
from .metric_identity import verify_catalog

# SQL identifiers come exclusively from this closed registry.
_TABLES = {"report": ("p_report_asset", "report_pk", "report_code")}


def objects(kind):
    table, pk, code = _TABLES[kind]
    ledger = f"p_machine_{kind}_id"
    generation = "(SELECT generation FROM p_machine_metric_generation)"
    retire = f"""
        SELECT dap_retire_metric({generation}, entity_id) FROM {ledger} WHERE source_pk = OLD.{pk};
        UPDATE {ledger} SET source_pk = NULL WHERE source_pk = OLD.{pk};"""
    create = f"""
        SELECT dap_check_metric_generation({generation});
        INSERT INTO {ledger} VALUES (dap_new_metric_id(), NEW.{pk});"""
    statements = (
        f"CREATE TABLE {ledger} (entity_id TEXT PRIMARY KEY NOT NULL, source_pk INTEGER UNIQUE)",
        f"""CREATE TRIGGER machine_{kind}_insert BEFORE INSERT ON {table} BEGIN
        SELECT RAISE(ABORT, 'identity replacement prohibited') WHERE EXISTS (
          SELECT 1 FROM {table} WHERE {pk} = NEW.{pk} OR {code} = NEW.{code});
        END""",
        f"""CREATE TRIGGER machine_{kind}_created AFTER INSERT ON {table}
        WHEN NEW.is_deleted = 'N' BEGIN {create} END""",
        f"""CREATE TRIGGER machine_{kind}_update BEFORE UPDATE ON {table} BEGIN
        SELECT RAISE(ABORT, 'identity reassignment prohibited')
          WHERE NEW.{pk} <> OLD.{pk} OR EXISTS (
            SELECT 1 FROM {table} WHERE {code} = NEW.{code} AND {pk} <> OLD.{pk});
        END""",
        f"""CREATE TRIGGER machine_{kind}_retire BEFORE UPDATE OF is_deleted ON {table}
        WHEN OLD.is_deleted = 'N' AND NEW.is_deleted <> 'N' BEGIN {retire} END""",
        f"""CREATE TRIGGER machine_{kind}_restore AFTER UPDATE OF is_deleted ON {table}
        WHEN OLD.is_deleted <> 'N' AND NEW.is_deleted = 'N' BEGIN {create} END""",
        f"""CREATE TRIGGER machine_{kind}_remove BEFORE DELETE ON {table} BEGIN {retire} END""",
    )
    return {sql.split()[2]: sql for sql in statements}


def verify_business(read, kind):
    expected = objects(kind)
    query = text("SELECT name, sql FROM sqlite_master WHERE name IN :names").bindparams(
        bindparam("names", tuple(expected), expanding=True)
    )
    if {item["name"]: item["sql"] for item in read(query)} != expected:
        raise MachineError()


def enroll_business(config, catalog, kind):
    """Install only the selected type. This operation never authorizes an export."""
    import fcntl

    if config.get("type") != "sqlite" or not config.get("metric_identity_dir"):
        raise MachineError()
    table, pk, _ = _TABLES[kind]
    expected = objects(kind)
    directory = Path(config["metric_identity_dir"]).expanduser().resolve(strict=True)
    path = Path(config["database"]).expanduser().resolve(strict=True)
    with os.fdopen(private_fd(directory / "metric-writers.lock", os.O_CREAT | os.O_RDWR), "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            verify_catalog(directory, path, catalog, db)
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
            db.executemany(
                f"INSERT INTO p_machine_{kind}_id VALUES (?, ?)",
                ((str(uuid4()), row[0]) for row in db.execute(
                    f"SELECT {pk} FROM {table} WHERE is_deleted = 'N' ORDER BY {pk}"
                )),
            )


def main():
    from .facade import get_db_profile, resolve_db_profile_name

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog-id", required=True)
    parser.add_argument("--type", required=True, choices=tuple(_TABLES))
    args = parser.parse_args()
    enroll_business(get_db_profile(resolve_db_profile_name()), args.catalog_id, args.type)


if __name__ == "__main__":
    main()
