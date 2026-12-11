#!/usr/bin/env python3
"""Idempotently seed the safe Community datasets into an explicit SQLite file.

Community-owned tables only; the canonical column set comes from
``demo/seed_loader.py`` (aligned with ``backend/schema``).
"""

# pyright: reportMissingImports=false

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parent
if str(ROOT.parent) not in sys.path:
    sys.path.insert(0, str(ROOT.parent))

from demo.retail_lineage import snapshot_transition_sql

try:
    from backend.app.authorization.persistence import seed_rbac  # noqa: E402
    from demo.seed_loader import (  # noqa: E402
        ADMIN_USER,
        DEMO_PUSH_AUTH_TYPE,
        LEGACY_DEMO_PUSH_AUTH_TYPE,
        community_seed_plan,
        demo_push_system_codes,
        normalized_seed_key,
        reference_seed_condition,
        reference_seed_guards,
        reference_seed_history,
        reference_seed_inputs,
    )
except ImportError:  # invoked directly from demo/
    from backend.app.authorization.persistence import seed_rbac  # noqa: E402
    from seed_loader import (  # noqa: E402
        ADMIN_USER,
        DEMO_PUSH_AUTH_TYPE,
        LEGACY_DEMO_PUSH_AUTH_TYPE,
        community_seed_plan,
        demo_push_system_codes,
        normalized_seed_key,
        reference_seed_condition,
        reference_seed_guards,
        reference_seed_history,
        reference_seed_inputs,
    )


def repair_legacy_demo_push_auth(connection):
    """Normalize only the historical Community demo push-system rows."""
    system_codes = demo_push_system_codes()
    if not system_codes:
        return
    placeholders = ", ".join("?" for _ in system_codes)
    connection.execute(
        "UPDATE p_push_system SET auth_type = ? "
        f"WHERE system_code IN ({placeholders}) "
        "AND auth_type = ? AND created_by = ?",
        (
            DEMO_PUSH_AUTH_TYPE,
            *system_codes,
            LEGACY_DEMO_PUSH_AUTH_TYPE,
            "demo",
        ),
    )


def _assert_existing_indicator_seed_rows_compatible(connection, seed_plan):
    """Refuse legacy/conflicting seed IDs rather than mixing or overwriting rows."""
    for table in ("p_indicator_path_config", "p_indicator_item"):
        spec = seed_plan[table]
        columns = spec["columns"]
        selected = ", ".join(f'"{column}"' for column in columns)
        expected_by_id = {row[0]: tuple(row) for row in spec["rows"]}
        natural_index = 2 if table == "p_indicator_path_config" else 1
        expected_by_natural_key = {
            row[natural_index]: tuple(row) for row in spec["rows"]
        }
        existing_rows = connection.execute(
            f"SELECT {selected} FROM \"{table}\""
        ).fetchall()
        for existing in existing_rows:
            existing = tuple(existing)
            expected = expected_by_id.get(existing[0])
            conflict_key = f"{columns[0]}={existing[0]}"
            if expected is None:
                expected = expected_by_natural_key.get(existing[natural_index])
                conflict_key = f"{columns[natural_index]}={existing[natural_index]!r}"
            if expected is not None and existing != expected:
                raise ValueError(
                    f"Demo seed aborted: existing {table} row ({conflict_key}) "
                    "conflicts with the canonical indicator path seed. Existing rows "
                    "were not changed; review or use a fresh disposable Demo database."
                )


def _assert_reference_seed_compatible(connection, seed_plan):
    for table, spec, keys, until_attached in reference_seed_guards(seed_plan):
        if until_attached:
            history, params = reference_seed_history(seed_plan, "", until_attached)
            if connection.execute(f"SELECT 1 WHERE {history}", params).fetchone():
                continue
        columns = spec["columns"]
        def match(column):
            return f"{normalized_seed_key(column, column)} = {normalized_seed_key(column, '?')}"

        condition = " OR ".join("(" + " AND ".join(match(c) for c in key) + ")" for key in keys)
        for row in spec["rows"]:
            params = [row[columns.index(column)] for key in keys for column in key]
            matches = connection.execute(
                f"SELECT {', '.join(columns)} FROM {table} WHERE {condition}", params
            )
            if any(tuple(current) != tuple(row) for current in matches):
                raise ValueError(f"Demo seed aborted: conflicting reference identity in {table}")
    header_codes = {row[0]: row[1] for row in seed_plan["p_manual_code_table"]["rows"]}
    for table_id, asset_id, *_ in seed_plan["p_manual_code_registration"]["rows"]:
        if connection.execute("SELECT 1 FROM p_manual_code_registration WHERE table_id=?", (table_id,)).fetchone():
            continue  # Respect prior edits, including explicit unbinds.
        if connection.execute("SELECT 1 FROM p_manual_code_registration WHERE asset_id=?", (asset_id,)).fetchone():
            raise ValueError("Demo seed aborted: reference asset is already registered to another header")
        # ORDER_STATUS is the seeded, already read-only shared parameter group.
        code = header_codes[table_id]
        if code != "ORDER_STATUS" and connection.execute(
            "SELECT 1 FROM p_code_item WHERE category_code=? LIMIT 1", (code,)
        ).fetchone():
            raise ValueError("Demo seed aborted: existing legacy reference values require explicit claim")


def prepare_snapshot(connection, seed_plan):
    snapshot = seed_plan["p_lineage_snapshot"]
    content_hash = snapshot["rows"][0][snapshot["columns"].index("content_hash")]
    try:
        for statement in snapshot_transition_sql("p_lineage_snapshot", content_hash):
            connection.execute(statement)
    except sqlite3.IntegrityError as error:
        raise ValueError("Conflicting retail snapshot content or unrelated ACTIVE lineage snapshot") from error


def insert_rows(connection, seed_plan):
    inputs = reference_seed_inputs(seed_plan)
    for table, spec in seed_plan.items():
        columns = ", ".join(spec["columns"])
        placeholders = ", ".join("?" for _ in spec["columns"])
        statement = (
            f"INSERT OR IGNORE INTO {table} ({columns}) VALUES ({placeholders})"
        )
        for row in spec["rows"]:
            condition, params = reference_seed_condition(table, row, seed_plan, "", inputs)
            if not condition or connection.execute(f"SELECT 1 WHERE {condition}", params).fetchone():
                connection.execute(statement, row)


def seed_rows(connection, database, *, include_demo_admin=True):
    seed_plan = community_seed_plan()
    _assert_existing_indicator_seed_rows_compatible(connection, seed_plan)
    _assert_reference_seed_compatible(connection, seed_plan)
    seed_rbac(
        connection,
        {"type": "sqlite", "database": str(database)},
        schema="",
        commit=False,
    )
    prepare_snapshot(connection, seed_plan)
    if include_demo_admin:
        connection.execute(
            "INSERT OR IGNORE INTO p_admin_user "
            "(id,username,password_hash,display_name,role,status) VALUES (?,?,?,?,?,?)",
            (
                ADMIN_USER["id"],
                ADMIN_USER["username"],
                generate_password_hash(ADMIN_USER["password"]),
                ADMIN_USER["display_name"],
                ADMIN_USER["role"],
                ADMIN_USER["status"],
            ),
        )
    insert_rows(connection, seed_plan)
    repair_legacy_demo_push_auth(connection)


def seed(database: Path, *, include_demo_admin=True):
    if not database.is_absolute():
        raise ValueError("--database must be an absolute path")
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        seed_rows(connection, database, include_demo_admin=include_demo_admin)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--without-demo-admin", action="store_true", help="Omit the local Community Demo login")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--with-governance", action="store_true")
    mode.add_argument("--upgrade-lineage", action="store_true")
    args = parser.parse_args()
    if args.with_governance or args.upgrade_lineage:
        from demo.seed_governance import seed_demo
        seed_demo(
            args.database.resolve(), lineage_only=args.upgrade_lineage,
            include_demo_admin=not args.without_demo_admin,
        )
    else:
        seed(args.database.resolve(), include_demo_admin=not args.without_demo_admin)
    print("community demo seed=ok")


if __name__ == "__main__":
    main()
