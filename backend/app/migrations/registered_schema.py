"""Read-only checks for opt-in identity objects in a managed SQLite catalog."""

from __future__ import annotations

import os
import sqlite3
import stat
from dataclasses import dataclass
from pathlib import Path

from ..contracts.typed_business import KINDS
from ..db.business_identity_schema import objects
from ..db.health_identity import FENCES
from ..db.metric_identity import OBJECTS, registered_generation
from ..security.machine_policy import MachineError, private_dir


_ERROR = "SQLite identity schema or registration could not be verified"


def _identity_tables(db) -> frozenset[str]:
    optional = {kind: objects(kind) for kind in KINDS}
    # The API and system ledgers are always installed together.
    optional["api"].update(objects("system"))
    groups = [OBJECTS, FENCES, *optional.values()]
    maximum = sum(map(len, groups))
    width = max(len(ddl) for group in groups for ddl in group.values())
    # Include unexpected explicit indexes and triggers attached to any ledger.
    # Implicit indexes have no DDL. Fetch one extra row/character to detect drift.
    rows = db.execute(
        "SELECT name, substr(sql, 1, ?) FROM dwp.sqlite_master WHERE sql IS NOT NULL AND ("
        "lower(name) GLOB 'p_machine_*' OR lower(name) GLOB 'machine_*' OR "
        "lower(name) GLOB 'ix_machine_*' OR lower(tbl_name) GLOB 'p_machine_*' OR "
        "(type='trigger' AND (lower(name) GLOB 'health_*' OR lower(tbl_name)='p_health_binding'))) "
        "LIMIT ?",
        (width + 1, maximum + 1),
    ).fetchall()
    installed = dict(rows)
    # A prepared profile may have governance bindings before metric enrollment.
    # Check those protections independently, even if all triggers were dropped.
    expected = {} if installed.keys() <= FENCES.keys() else dict(OBJECTS)
    for kind, definitions in optional.items():
        if f"p_machine_{kind}_id" in installed:
            expected.update(definitions)
    if installed.keys() & FENCES.keys() or db.execute("SELECT 1 FROM dwp.p_health_binding LIMIT 1").fetchone():
        expected.update(FENCES)
    if len(rows) != len(expected) or installed != expected:
        raise MachineError()
    return frozenset(name for name, sql in expected.items() if sql.startswith("CREATE TABLE "))


@dataclass(frozen=True)
class _Target:
    configured: Path
    resolved: Path
    original: os.stat_result

    @classmethod
    def capture(cls, value: str) -> _Target:
        path = Path(value).expanduser()
        resolved = path.resolve(strict=True)
        return cls(path, resolved, resolved.stat())

    def check(self, *, database=False):
        current = self.resolved.stat()
        if self.configured.resolve(strict=True) != self.resolved or not os.path.samestat(self.original, current):
            raise MachineError()
        # SQLite derives the WAL name from the path. Another hard link can
        # expose an older checkpoint of exactly the same inode.
        if database and (not stat.S_ISREG(current.st_mode) or current.st_nlink != 1):
            raise MachineError()


@dataclass(frozen=True)
class SQLiteRegistration:
    """Bind verification to the configured file and the adapter's shared writer lock."""

    database: _Target
    directory: _Target

    @classmethod
    def capture(cls, config: dict) -> SQLiteRegistration:
        try:
            database = _Target.capture(config["database"])
            database.check(database=True)
            directory = _Target.capture(config["metric_identity_dir"])
            if not directory.configured.is_absolute():
                raise MachineError()
            private_dir(directory.resolved)
            return cls(database, directory)
        except (KeyError, MachineError, OSError, RuntimeError, TypeError, ValueError):
            raise RuntimeError(_ERROR) from None

    def _check_targets(self, connection):
        self.database.check(database=True)
        self.directory.check()
        lock = self.directory.resolved / "metric-writers.lock"
        if not os.path.samestat(os.fstat(connection.identity_lock.fileno()), lock.lstat()):
            raise MachineError()

    def verified_tables(self, connection) -> frozenset[str]:
        try:
            attached = [row[2] for row in connection.execute("PRAGMA database_list") if row[1] == "dwp"]
            if not connection.in_transaction or attached != [str(self.database.resolved)]:
                raise MachineError()
            self._check_targets(connection)
            tables = _identity_tables(connection)
            if tables:
                # A UUID occupies at most 72 bytes even in UTF-16. Validate
                # the original value, without truncating a malformed suffix.
                rows = connection.execute(
                    "SELECT CASE WHEN length(CAST(generation AS BLOB)) <= 72 THEN generation END "
                    "FROM dwp.p_machine_metric_generation LIMIT 2"
                ).fetchall()
                if len(rows) != 1:
                    raise MachineError()
                registered_generation(self.directory.resolved, self.database.resolved, rows[0][0])
            self._check_targets(connection)
            return tables
        except (AttributeError, KeyError, MachineError, OSError, RuntimeError, TypeError, ValueError, sqlite3.Error):
            raise RuntimeError(_ERROR) from None
