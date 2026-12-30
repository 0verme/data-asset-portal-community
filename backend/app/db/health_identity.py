"""Explicit offline binding of reviewed records for the opt-in SQLite writer."""

import argparse
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from pydantic import TypeAdapter
from sqlalchemy import and_, bindparam, column, create_engine, insert, select, text, values
from sqlalchemy.pool import NullPool

from ..contracts.open_health import HealthGrant
from ..security.machine_policy import MachineError, private_read, private_dir
from .health_assets import TARGETS
from .health_reports_v1 import binding
from .machine_catalog import MachineCatalog
from .metric_identity import CATALOG_PATTERN, is_retired
from .metadata import LOGICAL_SCHEMA


def _fences():
    # Names are exclusively from the closed application schema. A replacement
    # INSERT can bypass SQLite DELETE triggers, so fence the new PK as well.
    extras = {
        "dwm": ("schema_name", "qualified_name", "source_key", "asset_type", "external_id",
                "catalog_name", "database_name"),
        "apiAsset": ("system_id", "downstream_system_id"),
        "mapping": ("upstream_system_id", "data_source_id"),
        "push": ("system_id",),
        "upstream": ("data_source_id",),
    }
    for module, target in TARGETS.items():
        if module == "lineage":
            continue
        table, pk = target.table.name, target.pk.name
        names = [pk, *extras.get(module, ())]
        if module != "indicator":
            names.append(target.key.name)
        if module != "codeTable":
            names.append("is_deleted")
        kind = "module IN ('dwm','lineage')" if module == "dwm" else f"module='{module}'"
        yield from _triggers(table, pk, names, f"{kind} AND asset_pk")
    for table, pk, code, source, module in (
        ("p_push_system", "system_id", "system_code", "master_system_id", "push"),
        ("p_upstream_system", "system_pk", "system_id", "data_source_id", "mapping"),
    ):
        yield from _triggers(table, pk, [pk, code, source, "is_deleted"], f"module='{module}' AND parent_pk", "_child")


def _triggers(table, pk, names, predicate, suffix=""):
    changed = " OR ".join(f"NEW.{col} IS NOT OLD.{col}" for col in names)
    # UPDATE OR REPLACE may silently remove the previous occupant of NEW.pk
    # without firing a DELETE trigger. Invalidate both sides of every move.
    for event, keys, when in (("DELETE", f"=OLD.{pk}", ""), ("INSERT", f"=NEW.{pk}", ""),
                              ("UPDATE", f" IN (OLD.{pk}, NEW.{pk})", " WHEN " + changed)):
        name = f"health_{table}_{event.lower()}{suffix}"
        yield name, (
            f"CREATE TRIGGER {name} AFTER {event} ON {table}{when} BEGIN "
            f"UPDATE p_health_binding SET active='N' WHERE {predicate}{keys} AND active='Y'; END"
        )


FENCES = dict(_fences())


def verify_fences(read, *, allow_empty=False):
    rows = read(text(
        "SELECT name, substr(sql, 1, :width) AS sql FROM main.sqlite_master WHERE type='trigger' "
        "AND (name GLOB 'health_*' OR tbl_name='p_health_binding') LIMIT :cap"
    ).bindparams(width=1 + max(map(len, FENCES.values())), cap=1 + len(FENCES)))
    if allow_empty and not rows:
        return False
    if {r["name"]: r["sql"] for r in rows} != FENCES:
        raise MachineError()
    return True


def identity(grant):
    return grant.module, grant.recordId, grant.key, grant.parentId, grant.parentKey


def stored(row):
    return row["module"], row["asset_pk"], row["asset_key"], row["parent_pk"], row["parent_key"]


def verify_metrics(database, read, directory, catalog, grants):
    database.verify_metric_catalog(read, directory, catalog)
    expected = {g.recordId: g.key for g in grants}
    rows = read(text(
        "SELECT indicator_pk, metric_id FROM p_machine_metric_id WHERE indicator_pk IN :ids LIMIT :cap"
    ).bindparams(bindparam("ids", list(expected), expanding=True), cap=len(expected) + 1))
    if {r["indicator_pk"]: r["metric_id"] for r in rows} != expected or any(
        is_retired(directory, key) for key in expected.values()
    ):
        raise MachineError()


def _bindings(read, catalog, module, grants):
    # Drive the lookup from the bounded approval set. A LEFT JOIN distinguishes
    # a first binding from a mismatched or duplicate active identity.
    target = TARGETS[module]
    approved = values(column("pk"), column("key"), column("parent"), column("parent_key")).data([
        (g.recordId, g.key, g.parentId, g.parentKey) for g in grants
    ]).cte("approved")
    a, b = approved.c, binding.c
    source = approved.join(target.source(), target.match(a.pk, a.key, a.parent, a.parent_key))
    rows = read(select(a.pk, binding).select_from(source.outerjoin(binding, and_(
        b.catalog_id == catalog, b.module == module, b.asset_pk == a.pk, b.active == "Y",
    ))).limit(len(grants) + 1))
    by_pk = {r["pk"]: r for r in rows}
    if len(by_pk) != len(grants) or len(rows) != len(grants):
        raise MachineError()
    for grant in grants:
        previous = by_pk[grant.recordId]
        if previous["binding_id"] is not None and stored(previous) != identity(grant):
            raise MachineError()
        yield grant, previous["binding_id"]


def enroll_bindings(database, directory, catalog, grants):
    """Operator only. No catalog discovery, asset writes, or task creation."""
    private_dir(directory)
    if not re.fullmatch(CATALOG_PATTERN, catalog) or not 1 <= len(grants) <= 128:
        raise ValueError("invalid enrollment")
    if (len({(g.module, g.recordId) for g in grants}) != len(grants)
            or len({(g.module, g.ref) for g in grants}) != len(grants) or any(g.bindingId for g in grants)):
        raise ValueError("supply distinct records and aliases without bindingId")
    grouped = {}
    for grant in grants:
        grouped.setdefault(grant.module, []).append(grant)
    with writer_connection(database) as conn:
        conn.exec_driver_sql("BEGIN IMMEDIATE")

        def read(stmt):
            return conn.execute(stmt).mappings().all()

        if not verify_fences(read, allow_empty=True):
            # Never repair missing continuity evidence over prior bindings.
            if read(select(binding.c.binding_id).limit(1)):
                raise MachineError()
            for ddl in FENCES.values():
                conn.exec_driver_sql(ddl)
            verify_fences(read)
        if "indicator" in grouped:
            verify_metrics(database, read, directory, catalog, grouped["indicator"])
        keys, additions = {}, []
        for module, records in grouped.items():
            for grant, key in _bindings(read, catalog, module, records):
                if key is None:
                    key = str(uuid4())
                    additions.append(dict(binding_id=key, catalog_id=catalog, module=module,
                                          asset_pk=grant.recordId, asset_key=grant.key,
                                          parent_pk=grant.parentId, parent_key=grant.parentKey, active="Y"))
                keys[module, grant.recordId] = key
        if additions:
            conn.execute(insert(binding), additions)
        if database.file_identity() != database.identity:
            raise MachineError()
        conn.commit()
        return [dict(module=g.module, ref=g.ref, bindingId=keys[g.module, g.recordId]) for g in grants]


def main():
    from .facade import get_db_profile, resolve_db_profile_name
    from ..settings import get_public_catalog_profile, load_runtime_env

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--catalog", required=True)
    args = parser.parse_args()
    load_runtime_env()
    profile = resolve_db_profile_name()
    if (profile == "public_demo" or get_public_catalog_profile() != "internal"
            or os.getenv("APP_ENV") not in ("test", "development")):
        raise SystemExit("dedicated test instance required")
    directory = args.state_dir.resolve(strict=True)
    if directory.is_relative_to(Path(__file__).resolve().parents[3]):
        raise SystemExit("private state must be outside the checkout")
    try:
        data = private_read(directory / "health-approvals.json", 1024 * 1024)
        grants = TypeAdapter(list[HealthGrant]).validate_json(data)
        database = MachineCatalog(get_db_profile(profile))
        print(json.dumps(enroll_bindings(database, directory, args.catalog, grants)))
    except Exception:
        raise SystemExit("health binding refused") from None


@contextmanager
def writer_connection(database):
    # Never replace the normal connection factory or relax its query_only flag.
    engine = create_engine(
        "sqlite://", creator=lambda: _writable_connection(database),
        poolclass=NullPool, hide_parameters=True,
    ).execution_options(schema_translate_map={LOGICAL_SCHEMA: None})
    try:
        with engine.connect() as conn:
            yield conn
    finally:
        engine.dispose()


def _writable_connection(database):
    import sqlite3
    if database.identity != database.file_identity():
        raise MachineError()
    db = sqlite3.connect(database.path.as_uri() + "?mode=rw", uri=True, timeout=0.2)
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    return db


if __name__ == "__main__":
    main()
