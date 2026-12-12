#!/usr/bin/env python3
"""Render an idempotent PostgreSQL/DWS-compatible repository seed.

The CLI requires an explicit schema from the final effective Profile. This
script only renders SQL; it does not connect to or validate the execution DB.
The canonical column set comes from ``demo/seed_loader.py`` and
``backend/schema``; all rows are fictional demo metadata.
"""

# pyright: reportAttributeAccessIssue=false

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.db.write_target import WriteTargetError, resolve_write_target  # noqa: E402

# The generated SQL contains CJK demo text; force UTF-8 stdout so piping the
# seed into a database works identically on Windows and POSIX terminals.
if sys.stdout.encoding and sys.stdout.encoding.lower() not in {"utf-8", "utf8"}:
    sys.stdout.reconfigure(encoding="utf-8")

from demo.retail_lineage import snapshot_transition_sql

try:
    from seed_loader import (  # noqa: E402
        DEMO_PUSH_AUTH_TYPE,
        LEGACY_DEMO_PUSH_AUTH_TYPE,
        community_seed_plan,
        demo_push_system_codes,
        legacy_code_conflict,
        rbac_seed_plan,
        normalized_seed_key,
        reference_seed_condition,
        reference_seed_guards,
        reference_seed_inputs,
    )
except ImportError:  # imported as demo.seed_postgres from tests
    from demo.seed_loader import (  # noqa: E402
        DEMO_PUSH_AUTH_TYPE,
        LEGACY_DEMO_PUSH_AUTH_TYPE,
        community_seed_plan,
        demo_push_system_codes,
        legacy_code_conflict,
        rbac_seed_plan,
        normalized_seed_key,
        reference_seed_condition,
        reference_seed_guards,
        reference_seed_inputs,
    )


def literal(value):
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def values(items):
    return ",\n".join("(" + ",".join(literal(value) for value in row) + ")" for row in items)


def select_literal(column, value):
    sql = literal(value)
    return f"CAST({sql} AS DATE)" if column == "effective_from" else sql


def conflict_guard_sql(schema, table, spec, primary_key, natural_keys=(), *, guard_filter=""):
    """Render an insert-only guard that aborts on conflicting seeded rows.

    Each SELECT returns the existing primary key plus valid canonical row
    values. It has no result for matching Demo data; a mismatch deliberately
    violates the primary key before any seed writes.
    """
    qualified_table = f"{schema}.{table}"
    columns = spec["columns"]
    # Supply required columns for the deliberately conflicting INSERT, without
    # treating metadata edits or legitimate retirement/revocation as drift.
    insert_only = {
        "p_manual_code_table_standard": {"status": "'active'", "created_at": "CURRENT_TIMESTAMP"},
        "p_mapping_reference": {"status": "'ACTIVE'"},
        "p_data_source": {k: f"existing.{k}" for k in ("source_name", "source_type")},
        "p_upstream_system": {k: f"existing.{k}" for k in ("system_name", "system_abbr", "db_type", "host_name")},
    }.get(table, {})
    branches = []
    for row in spec["rows"]:
        identity_conditions = []
        for key in (primary_key, *natural_keys):
            parts = (key,) if isinstance(key, str) else key
            key_values = [row[columns.index(part)] for part in parts]
            if None not in key_values:
                identity_conditions.append(" AND ".join(
                    f"{normalized_seed_key(part, f'existing.{part}', exported_sql=True)} = "
                    f"{normalized_seed_key(part, literal(value), exported_sql=True)}"
                    for part, value in zip(parts, key_values)
                ))
        if not identity_conditions:
            continue

        mismatch_conditions = []
        for column, value in zip(columns, row):
            if value is None:
                mismatch_conditions.append(f"existing.{column} IS NOT NULL")
            else:
                mismatch_conditions.append(
                    f"(existing.{column} IS NULL OR existing.{column} <> {literal(value)})"
                )
        selected_values = ", ".join([
            f"existing.{column}" if column == primary_key else select_literal(column, value)
            for column, value in zip(columns, row)
        ] + list(insert_only.values()))
        branches.append(
            f"SELECT {selected_values}\n"
            f"FROM {qualified_table} AS existing\n"
            f"WHERE {guard_filter}("
            + " OR ".join(identity_conditions)
            + ") AND ("
            + " OR ".join(mismatch_conditions)
            + ")"
        )

    if not branches:
        return ""
    return (
        "-- Fail fast before seed writes if an existing row matches a canonical "
        "ID/natural key but differs from the Demo contract.\n"
        "-- Canonical values satisfy row constraints; the deliberate duplicate "
        "primary key aborts the transaction.\n"
        f"INSERT INTO {qualified_table} ({', '.join([*columns, *insert_only])})\n"
        + "\nUNION ALL\n".join(branches)
        + ";\n"
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dialect", choices=("postgres", "dws"), default="postgres")
    parser.add_argument(
        "--schema",
        required=True,
        help="final effective Profile schema after existing overrides (never inferred)",
    )
    args = parser.parse_args()
    provider = "postgres" if args.dialect == "postgres" else "gaussdb"
    try:
        schema = resolve_write_target(
            {"type": provider, "schema": args.schema}
        ).rendered_schema()
    except WriteTargetError as error:
        parser.error(f"invalid --schema: {error}")
    seed_plan = {**rbac_seed_plan(), **community_seed_plan()}
    print(f"-- full-channel retail demo seed: {args.dialect}")
    print(f"-- explicit application schema target: {schema}")
    print("-- Preflight rejects conflicting existing indicator path/indicator rows; matching rows remain insert-only.")
    print("BEGIN;")
    for table, primary_key, natural_keys in (
        ("p_indicator_path_config", "id", ("path_code", "full_path")),
        ("p_indicator_item", "indicator_pk", ("indicator_id",)),
    ):
        print(
            conflict_guard_sql(
                schema,
                table,
                seed_plan[table],
                primary_key,
                natural_keys,
            ),
            end="",
        )
    for table, spec, (primary_key, *natural_keys), history, params in reference_seed_guards(seed_plan, f"{schema}."):
        guard_filter = ""
        if history:
            guard_filter = "NOT " + history.replace("?", "{}").format(*map(literal, params)) + " AND "
        print(conflict_guard_sql(schema, table, spec, primary_key[0], natural_keys, guard_filter=guard_filter), end="")
    header_codes = {row[0]: row[1] for row in seed_plan["p_manual_code_table"]["rows"]}
    for table_id, *_ in seed_plan["p_manual_code_registration"]["rows"]:
        conflict, params = legacy_code_conflict(header_codes[table_id], exported_sql=True)
        where = conflict.replace("?", "{}").format(*map(literal, params))
        # Duplicate an existing PK to reject a claim even without a header.
        for table, columns in (
            ("p_code_category", "category_id, category_code, category_name"),
            ("p_code_item", "item_id, category_code, item_code, item_name"),
        ):
            print(f"""INSERT INTO {schema}.{table} ({columns})
                SELECT {columns}
                FROM {schema}.{table}
                WHERE {where}
                  AND NOT EXISTS (SELECT 1 FROM {schema}.p_manual_code_registration r WHERE r.table_id = {literal(table_id)});""")
    print(
        "-- p_admin_user is not seeded here: create the first admin with"
    )
    print(
        "-- backend/scripts/reset_all_user_passwords.py after first startup."
    )
    snapshot = seed_plan["p_lineage_snapshot"]
    content_hash = snapshot["rows"][0][snapshot["columns"].index("content_hash")]
    table_name = f"{schema}.p_lineage_snapshot"
    print(f"LOCK TABLE {table_name} IN SHARE ROW EXCLUSIVE MODE;")
    for statement in snapshot_transition_sql(table_name, content_hash):
        print(statement + ";")
    inputs = reference_seed_inputs(seed_plan)
    for table, spec in seed_plan.items():
        if not spec["rows"]:
            continue
        columns = ", ".join(spec["columns"])
        # Canonical unique key used for idempotent upsert:
        # p_system/p_data_source and code tables use natural keys; others use PK.
        key_column = {
            "p_system": "system_code",
            "p_data_source": "source_code",
            "p_api_relation": "api_code,relation_type,target_code",
            "p_code_category": "category_code",
            "p_code_item": "category_code,item_code",
            "p_lineage_node": "snapshot_id,node_id",
            "p_lineage_edge": "snapshot_id,edge_id",
            "p_role_permission": "role_code,permission_code",
        }.get(table, spec["columns"][0])
        unconditional = []
        for row in spec["rows"]:
            condition, params = reference_seed_condition(table, row, seed_plan, f"{schema}.", inputs)
            if not condition:
                unconditional.append(row)
                continue
            where = condition.replace("?", "{}").format(*map(literal, params))
            selected = ", ".join(select_literal(column, value) for column, value in zip(spec["columns"], row))
            print(f"INSERT INTO {schema}.{table} ({columns})\n"
                  f"SELECT {selected} WHERE {where}\n"
                  f"ON CONFLICT ({key_column}) DO NOTHING;")
        if unconditional:
            print(
                f"INSERT INTO {schema}.{table} ({columns}) VALUES\n"
                + values(unconditional)
                + f"\nON CONFLICT ({key_column}) DO NOTHING;"
            )
    system_codes = ", ".join(literal(code) for code in demo_push_system_codes())
    # pi-lens-ignore: python-sql-injection
    print(
        f"UPDATE {schema}.p_push_system "
        f"SET auth_type = {literal(DEMO_PUSH_AUTH_TYPE)} "
        f"WHERE system_code IN ({system_codes}) "
        f"AND auth_type = {literal(LEGACY_DEMO_PUSH_AUTH_TYPE)} "
        f"AND created_by = {literal('demo')};"
    )
    print("COMMIT;")


if __name__ == "__main__":
    main()
