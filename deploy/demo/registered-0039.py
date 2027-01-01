#!/usr/bin/env python3
"""Witness a frozen, separately authorized 0036 -> 0039 Demo migration.

Never runs DDL, replaces a database, repairs a receipt or grants authorization.
The operator owns release selection, service drain, CLI migration and cutover.
This file is not loaded by the scheduled updater.
"""
from __future__ import annotations

import argparse
import fcntl
import io
import json
import os
import re
import runpy
import sqlite3
import stat
import subprocess
import sys
from contextlib import closing, redirect_stdout
from itertools import zip_longest
from pathlib import Path

from sqlite_maintenance import (
    Refused, canonical, database_identity, file_identity, fsync_directory, sidecars,
)

update = runpy.run_path(str(Path(__file__).with_name("update-sqlite.py")))
OLD = "0036_lineage_clock"
NEW = "0039_ref_source_page"
PLAN = ["0037_lineage_pair", "0038_ref_directory", NEW]
ADDED = {"p_ref_directory", "p_ref_pair", "p_ref_source"}
INDEXES = {"idx_p_lineage_edge_pair", "idx_ref_source_page"}


def require(ok):
    if not ok:
        raise Refused("unverified transition")


def private(path):
    info = canonical(path).stat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o077)
    return info.st_dev, info.st_ino


def receipt(path, facts, create):
    if create:
        with path.open("x") as stream:
            json.dump(facts, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        fsync_directory(path.parent)
    database_identity(canonical(path))
    require(json.loads(path.read_bytes()) == facts)


def objects(db):
    return {(kind, name): (table, ddl) for kind, name, table, ddl in db.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_schema WHERE sql IS NOT NULL"
    )}


def compare(snapshot, target, migrated):
    """Preserve every pre-existing row (including rowid and SQLite storage type)."""
    with closing(sqlite3.connect(snapshot.as_uri() + "?mode=ro", uri=True)) as old, \
            closing(sqlite3.connect(target.as_uri() + "?mode=ro", uri=True)) as new:
        for db in (old, new):
            db.execute("BEGIN")
            require(db.execute("PRAGMA journal_mode").fetchone() == ("delete",))
        for name in ("user_version", "application_id", "encoding", "page_size", "auto_vacuum"):
            require(old.execute("PRAGMA " + name).fetchone() == new.execute("PRAGMA " + name).fetchone())
        before, after = objects(old), objects(new)
        expected = {("table", n) for n in ADDED} | {("index", n) for n in INDEXES}
        require(after.keys() - before.keys() == (expected if migrated else set()))
        require(before.items() <= after.items())
        for kind, name in after:
            if kind != "table":
                continue
            require(re.fullmatch(r"[A-Za-z0-9_]+", name))
            if name in ADDED or name.startswith("p_ref_candidate_"):
                require(not new.execute(f'SELECT 1 FROM "{name}" LIMIT 1').fetchone())
            if name in ADDED or (name == "alembic_version" and migrated):
                continue
            require(all(r[1].lower() != "_rowid_" for r in old.execute(f'PRAGMA table_xinfo("{name}")')))
            query = f'SELECT _rowid_, * FROM "{name}" ORDER BY _rowid_'
            for left, right in zip_longest(old.execute(query), new.execute(query)):
                # repr distinguishes 1, 1.0, text and BLOB. No values leave the process.
                require(repr(left) == repr(right))


def cli(config, operation, lines):
    result = subprocess.run([sys.executable, "-B", "backend/scripts/schema_migrate.py", operation,
                             "--profile", "public_demo", "--config", config],
                            capture_output=True, text=True, timeout=60)
    require(result.returncode == 0 and result.stdout.strip().splitlines() == lines)


def runtime_config(target, config, ops_dir):
    """Recompute the entire _demo_config record from trusted runtime paths."""
    record = io.StringIO()
    with redirect_stdout(record):
        registration = update["validate_target"](target, report=True)
    require(registration)
    for path in (Path.cwd() / "backend/.env.local", ops_dir / "personal-overrides.json"):
        database_identity(canonical(path))
        require(not any(c in str(path) for c in "\n\r\\"))
        record.write(f'{update["digest"](path)}  {path}\n')
    require(config.read_bytes() == record.getvalue().encode())
    return registration, record.getvalue().split("\n", 1)[0]


def transition(action, target, state, ops_dir):
    marker = target.with_name(target.name + ".deploying")
    snapshot = canonical(state / "database.sqlite")
    metadata = canonical(state / "database.json")
    config = canonical(state / "config.sha256")
    start = state / "0039-frozen.json"
    end = state / "0039-candidate.json"
    first = action == "prepare"
    # Old checkpoint and registration stay immutable. Bind the second, distinct
    # proof to this exact lock, pending directory, write gate and captured copy.
    require(not any(os.path.lexists(state / n) for n in (
        "restored-identity.json", "candidate-files.json", "failed.sqlite",
    )))
    paths = [metadata, config, marker]
    files = [[*database_identity(p), update["digest"](p)] for p in paths]
    require(marker.read_text() == state.name and not sidecars(snapshot) and not sidecars(target))
    pending = private(state.parent / "pending")
    proof = json.loads(metadata.read_bytes())
    info = target.stat()
    require(proof["target"] == str(target) and proof["ledger"] == OLD and proof["journal_mode"] == "delete")
    require(tuple(proof["owner"]) == (info.st_uid, info.st_gid) and proof["mode"] == stat.S_IMODE(info.st_mode))
    require(tuple(proof["target_identity"]) == database_identity(target))
    require(tuple(proof["snapshot_identity"]) == database_identity(snapshot))
    require(proof["sha256"] == update["digest"](snapshot))
    baseline = update["stopped_database_state"](target)
    registration, profile = runtime_config(target, config, ops_dir)
    require(registration.proof == proof["registration"])
    from backend.app.db.reviewed_admission import read_review
    from backend.app.services.indicator_admission import publication_status

    require(read_review(registration.search).get("mode") == "public-demo/1")
    publication_status(read_only=True)
    require(update["verified_ledger"](snapshot, registration) == OLD)
    require(update["verified_ledger"](target, registration) == (OLD if first else NEW))
    if first:
        require(not os.path.lexists(end) and not os.path.lexists(start))
        update["checkpoint"]("verify-old", target, state)
        cli(profile, "status", ["dialect=sqlite revision=" + OLD])
        cli(profile, "plan", PLAN)
    else:
        cli(profile, "verify", ["verify=ok revision=" + NEW])
        cli(profile, "plan", ["up-to-date " + NEW])
    compare(snapshot, target, not first)
    require(not sidecars(target) and update["stopped_database_state"](target) == baseline)
    require(not sidecars(snapshot) and update["digest"](snapshot) == proof["sha256"])
    require(tuple(proof["snapshot_identity"]) == database_identity(snapshot))
    require(tuple(proof["target_identity"]) == database_identity(target))
    require(files == [[*database_identity(p), update["digest"](p)] for p in paths])
    require(pending == private(state.parent / "pending"))
    facts = dict(files=files, pending=list(pending), lock=list(file_identity(os.fstat(9))),
                 state=list(private(state)))
    receipt(start, facts, first)
    if not first:
        receipt(end, dict(frozen=update["digest"](start), physical=baseline), action == "seal")
    require(runtime_config(target, config, ops_dir) == (registration, profile))
    if action == "clear":
        require(database_identity(marker) == tuple(files[-1][:2]) and marker.read_text() == state.name)
        marker.unlink()
        fsync_directory(target.parent)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "seal", "check", "clear"))
    for name in ("lock", "database", "state", "ops-dir"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        os.umask(0o077)
        require(args.lock.is_absolute() and
                database_identity(args.lock.resolve(strict=True)) == file_identity(os.fstat(9)))
        fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
        private(args.state)
        transition(args.action, canonical(args.database), args.state, canonical(args.ops_dir))
    except Exception as exc:
        print(f"0039 {args.action} refused: {type(exc).__name__}", file=sys.stderr)
        return 1
    print(f"0039 {args.action} verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
