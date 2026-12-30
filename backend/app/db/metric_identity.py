"""SQLite identity enrollment and recovery for the independent machine catalog."""

import json
import os
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from itertools import zip_longest
from pathlib import Path
from uuid import uuid4

from ..metric_ids import UUID_PATTERN
from ..security.machine_policy import MachineError, private_dir, private_fd, private_read
from .business_identity_schema import business_history


CATALOG_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"

# The live PK is only a join key. Retired UUIDs keep their slot with a NULL PK.
DDL = (
    """CREATE TABLE p_machine_metric_id (
        metric_id TEXT PRIMARY KEY NOT NULL, indicator_pk INTEGER UNIQUE
    )""",
    """CREATE TABLE p_machine_metric_generation (
        generation TEXT PRIMARY KEY NOT NULL
    )""",
    """CREATE INDEX ix_machine_metric_source ON p_indicator_source
        (indicator_pk, source_asset_id, source_field_id, is_deleted)""",
    """CREATE TRIGGER machine_metric_create BEFORE INSERT ON p_indicator_item
    BEGIN
        SELECT dap_check_metric_generation((SELECT generation FROM p_machine_metric_generation));
        SELECT RAISE(ABORT, 'metric import conflicts with an existing record')
          WHERE EXISTS (SELECT 1 FROM p_indicator_item
                        WHERE indicator_pk = NEW.indicator_pk OR indicator_id = NEW.indicator_id);
        SELECT RAISE(ABORT, 'metric import requires an explicit unused primary key')
          WHERE NEW.indicator_pk < 1;
    END""",
    """CREATE TRIGGER machine_metric_created AFTER INSERT ON p_indicator_item
        WHEN NEW.is_deleted = 'N'
    BEGIN
        UPDATE p_indicator_source SET is_deleted = 'Y' WHERE indicator_pk = NEW.indicator_pk;
        INSERT INTO p_machine_metric_id VALUES (dap_new_metric_id(), NEW.indicator_pk);
    END""",
    """CREATE TRIGGER machine_metric_update BEFORE UPDATE ON p_indicator_item
    BEGIN
        SELECT dap_check_metric_generation((SELECT generation FROM p_machine_metric_generation));
        SELECT RAISE(ABORT, 'metric identity cannot be reassigned')
          WHERE NEW.indicator_pk <> OLD.indicator_pk
            OR (OLD.is_deleted <> 'N' AND NEW.is_deleted = 'N')
            OR EXISTS (SELECT 1 FROM p_indicator_item
                       WHERE indicator_id = NEW.indicator_id AND indicator_pk <> OLD.indicator_pk);
    END""",
    """CREATE TRIGGER machine_metric_retired BEFORE UPDATE OF is_deleted ON p_indicator_item
        WHEN OLD.is_deleted = 'N' AND NEW.is_deleted <> 'N'
    BEGIN
        SELECT dap_retire_metric(generation, metric_id)
          FROM p_machine_metric_generation, p_machine_metric_id
          WHERE indicator_pk = OLD.indicator_pk;
        UPDATE p_machine_metric_id SET indicator_pk = NULL WHERE indicator_pk = OLD.indicator_pk;
    END""",
    """CREATE TRIGGER machine_metric_removed BEFORE DELETE ON p_indicator_item
    BEGIN
        SELECT dap_check_metric_generation((SELECT generation FROM p_machine_metric_generation));
        SELECT dap_retire_metric(generation, metric_id)
          FROM p_machine_metric_generation, p_machine_metric_id
          WHERE indicator_pk = OLD.indicator_pk;
        UPDATE p_machine_metric_id SET indicator_pk = NULL WHERE indicator_pk = OLD.indicator_pk;
        UPDATE p_indicator_source SET is_deleted = 'Y' WHERE indicator_pk = OLD.indicator_pk;
    END""",
)
OBJECTS = {sql.split()[2]: sql for sql in DDL}
GENERATION = "SELECT generation FROM p_machine_metric_generation"


def write_exclusive(path, payload):
    with os.fdopen(private_fd(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY), "wb") as output:
        output.write(payload)
        output.flush()
        os.fsync(output.fileno())
    with closing_fd(os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)) as fd:
        os.fsync(fd)


@contextmanager
def closing_fd(fd):
    try:
        yield fd
    finally:
        os.close(fd)


def registered_generation(directory, path, generation, catalog=None, *, pending=False):
    if not re.fullmatch(UUID_PATTERN, generation):
        raise MachineError()
    anchor = json.loads(private_read(directory / f"generation-{generation}", 1024))
    info = path.stat()
    if (anchor["device"], anchor["inode"]) != (info.st_dev, info.st_ino):
        raise MachineError()
    enrolled = anchor["catalog"]
    if not re.fullmatch(CATALOG_PATTERN, enrolled) or (catalog is not None and enrolled != catalog):
        raise MachineError()
    if (directory / f"closed-{generation}").exists():
        raise MachineError()
    marker = directory / f"catalog-{enrolled}"
    try:
        published = private_read(marker, 36)
    except FileNotFoundError:
        if not pending:
            raise
    else:
        if published != generation.encode("ascii"):
            raise MachineError()


def register_functions(connection, config, path):
    directory = Path(config["metric_identity_dir"]).expanduser().resolve(strict=True)

    def check_generation(generation):
        registered_generation(directory, path, generation)
        return 1

    def retire(generation, metric_id):
        check_generation(generation)
        if not re.fullmatch(UUID_PATTERN, metric_id):
            raise MachineError()
        marker = directory / f"retired-{metric_id}"
        try:
            write_exclusive(marker, b"retired\n")
        except FileExistsError:
            # Also cover a previous retirement whose database transaction rolled back.
            if private_read(marker, 8) != b"retired\n":
                raise MachineError()
            with closing_fd(os.open(directory, os.O_DIRECTORY | os.O_RDONLY)) as fd:
                os.fsync(fd)
        return 1

    connection.create_function("dap_new_metric_id", 0, lambda: str(uuid4()))
    connection.create_function("dap_check_metric_generation", 1, check_generation)
    connection.create_function("dap_retire_metric", 2, retire)


def check_schema(db):
    found = dict(db.execute(
        "SELECT name, sql FROM sqlite_master WHERE name IN (%s)" % ",".join("?" for _ in OBJECTS),
        tuple(OBJECTS),
    ))
    if found != OBJECTS:
        raise MachineError()


def verify_catalog(directory, path, catalog, db):
    check_schema(db)
    generations = db.execute(GENERATION).fetchmany(2)
    if len(generations) != 1:
        raise MachineError()
    registered_generation(directory, path, generations[0][0], catalog)


def is_retired(directory, metric_id):
    # Once a retirement file exists it fences this UUID, including restored copies.
    try:
        private_dir(directory)
        try:
            (directory / f"retired-{metric_id}").lstat()
        except FileNotFoundError:
            return False
    except OSError as error:
        raise MachineError() from error
    return True


def enroll(path, directory, catalog=None, rotate=False):
    """Explicit one-time backfill or a fresh catalog after unproven continuity."""
    private_dir(directory)
    path = path.resolve(strict=True)
    if not rotate and (not catalog or not re.fullmatch(CATALOG_PATTERN, catalog)):
        raise ValueError("invalid catalog")
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        # Rotation explicitly starts a new catalog after continuity was
        # lost. Do not attach old reports to a subsequent occupant of a PK.
        if rotate and db.execute("SELECT 1 FROM sqlite_master WHERE name='p_health_binding'").fetchone():
            db.execute("UPDATE p_health_binding SET active='N' WHERE active='Y'")
        installed = db.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'p_machine_metric_generation'"
        ).fetchone()
        if installed:
            check_schema(db)
            if not rotate:
                [(generation,)] = db.execute(GENERATION + " LIMIT 2")
                registered_generation(directory, path, generation, catalog, pending=True)
                publish(directory, catalog, generation)
                return catalog
            for (old_generation,) in db.execute(GENERATION):
                if not re.fullmatch(UUID_PATTERN, old_generation):
                    raise MachineError()
                fence = directory / f"closed-{old_generation}"
                if not fence.exists():
                    write_exclusive(fence, b"closed\n")
            db.execute("UPDATE p_machine_metric_id SET indicator_pk = NULL")
            db.execute("DELETE FROM p_machine_metric_generation")
        else:
            for statement in DDL:
                db.execute(statement)
        generation = str(uuid4())
        catalog = "metric-" + generation if rotate else catalog
        if (directory / f"catalog-{catalog}").exists():
            raise MachineError()
        info = path.stat()
        write_exclusive(directory / f"generation-{generation}", json.dumps(
            dict(catalog=catalog, device=info.st_dev, inode=info.st_ino)
        ).encode())
        db.execute("INSERT INTO p_machine_metric_generation VALUES (?)", (generation,))
        db.executemany(
            "INSERT INTO p_machine_metric_id VALUES (?, ?)",
            ((str(uuid4()), row[0] if row[1] == "N" else None) for row in db.execute(
                "SELECT indicator_pk, is_deleted FROM p_indicator_item ORDER BY indicator_pk"
            )),
        )
    publish(directory, catalog, generation)
    return catalog


def publish(directory, catalog, generation):
    marker = directory / f"catalog-{catalog}"
    data = generation.encode("ascii")
    try:
        write_exclusive(marker, data)
    except FileExistsError:
        if private_read(marker, 36) != data:
            raise MachineError()


def restore(path, backup, directory, catalog):
    """Restore in place only when both copies prove the same identity history."""
    path = path.resolve(strict=True)
    backup = backup.resolve(strict=True)
    if path.samefile(backup):
        raise ValueError("backup must be a different file")
    with (
        closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as target,
        closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as source,
    ):
        source.execute("BEGIN")
        verify_catalog(directory, path, catalog, target)
        check_schema(source)
        # This legacy metric recovery command replaces the whole file. It
        # cannot prove continuity of governance receipts or human edits.
        for db in (source, target):
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND name GLOB 'health_*' LIMIT 1").fetchone():
                raise MachineError()
            if (db.execute("SELECT 1 FROM sqlite_master WHERE name='p_health_binding'").fetchone()
                    and db.execute("SELECT 1 FROM p_health_binding LIMIT 1").fetchone()):
                raise MachineError()
        history = (
            GENERATION,
            "SELECT metric_id, indicator_pk FROM p_machine_metric_id ORDER BY metric_id",
            "SELECT asset_id, table_name, schema_name, source_key, asset_type, external_id, is_deleted "
            "FROM p_asset_table ORDER BY asset_id",
            "SELECT field_id, asset_id, field_name, is_deleted "
            "FROM p_asset_field ORDER BY field_id",
        )
        # Opt-in business identity history cannot be rolled back independently.
        history += tuple(business_history(source, target))
        for statement in history:
            if any(a != b for a, b in zip_longest(target.execute(statement), source.execute(statement))):
                raise MachineError()
        deadline = time.monotonic() + 30

        def check_progress(status, remaining, total):
            if time.monotonic() >= deadline:
                raise MachineError()

        source.backup(target, pages=128, progress=check_progress, sleep=0.05)
        verify_catalog(directory, path, catalog, target)
