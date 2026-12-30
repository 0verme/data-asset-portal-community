"""Verify the physical storage needed by multi-source writes and their audit snapshots."""

from importlib import import_module
import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect

from backend.app.db.facade import clear_engine_cache, get_db_profile, get_engine
from backend.app.db.registry import get_provider
from backend.app.migrations.schema import baseline_schema
from backend.tests.db_test_support import TEST_CONFIG_ENV, TEST_PROFILE_ENV, skip_without_postgres_integration

REPORT_COLUMNS = ("related_tables_json", "related_indicators_json")


class CatalogCapacityBaselineTests(unittest.TestCase):
    def test_wide_relationships_and_audit_keep_nullability_and_defaults(self):
        for dialect in ("sqlite", "postgresql", "dws", "mysql"):
            tables = baseline_schema(dialect).tables
            for table, names, nullable in (
                ("p_report_asset", REPORT_COLUMNS, False),
                ("p_indicator_change_log", ("before_json", "after_json"), True),
                ("p_indicator_item", ("caliber_sql",), True),
            ):
                for name in names:
                    with self.subTest(dialect=dialect, table=table, column=name):
                        spec = tables[table].columns[name]
                        self.assertEqual("LONGTEXT" if dialect == "mysql" else "TEXT", spec.type_name)
                        self.assertIs(nullable, spec.nullable)
                        self.assertEqual(None if nullable or dialect == "mysql" else "[]", spec.default)
            self.assertEqual("TEXT", tables["p_indicator_item"].columns["caliber_formula"].type_name)


@skip_without_postgres_integration()
class PostgresReportCapacityTests(unittest.TestCase):
    def test_old_report_json_widens_in_the_target_schema_only_and_preserves_rows(self):
        profile = os.environ[TEST_PROFILE_ENV]
        self.enterContext(patch.dict(os.environ, {
            "ASSET_DB_CONFIG_PATH": os.environ[TEST_CONFIG_ENV], "ASSET_DB_PROFILE": profile,
        }))
        clear_engine_cache()
        self.addCleanup(clear_engine_cache)
        revision = import_module("backend.alembic.versions.0030_catalog_write_capacity")
        schema = get_provider("postgres").physical_schema(get_db_profile(profile))
        table = "contract_report_" + uuid4().hex
        with get_engine(profile).connect() as db, patch.object(revision, "REPORT_TABLE", table):
            self.assertEqual("postgresql", db.dialect.name)
            qualified = f"{db.dialect.identifier_preparer.quote(schema)}.{table}"
            execute = db.exec_driver_sql
            # PostgreSQL transaction rollback discards this private fixture, even on failure.
            execute(f"CREATE TABLE {qualified} (report_pk BIGSERIAL PRIMARY KEY, "
                    "related_tables_json VARCHAR(4000) NOT NULL DEFAULT '[]', "
                    "related_indicators_json VARCHAR(32) NOT NULL DEFAULT '[]')")
            execute(f"""INSERT INTO {qualified} (related_tables_json) VALUES ('["跨域"]')""")
            # An unqualified ALTER could target the session-local table instead.
            execute(f"CREATE TEMPORARY TABLE {table} (shadow INTEGER)")
            execute(f"INSERT INTO pg_temp.{table} VALUES (7)")
            sequence = inspect(db).get_columns(table, schema=schema)[0]["default"]
            with Operations.context(MigrationContext.configure(db, opts={"version_table_schema": schema})):
                with self.assertRaisesRegex(RuntimeError, "related_indicators_json"):
                    revision.upgrade()
                first = inspect(db).get_columns(table, schema=schema)[1]
                self.assertEqual(4000, first["type"].length)
                execute(f"ALTER TABLE {qualified} ALTER COLUMN related_indicators_json TYPE VARCHAR(4000)")
                revision.upgrade()
                self.assertEqual(["TEXT", "TEXT"], [
                    str(c["type"]) for c in inspect(db).get_columns(table, schema=schema)[1:]
                ])
                execute(f"ALTER TABLE {qualified} ALTER COLUMN related_tables_json TYPE VARCHAR(4000)")
                revision.upgrade()
                revision.upgrade()
            self.assertEqual(7, execute(f"SELECT shadow FROM pg_temp.{table}").scalar_one())
            columns = inspect(db).get_columns(table, schema=schema)
            self.assertEqual(sequence, columns[0]["default"])
            self.assertEqual(["TEXT", "TEXT"], [str(c["type"]) for c in columns[1:]])
            self.assertEqual(('["跨域"]', "[]"), tuple(execute(
                f"SELECT related_tables_json, related_indicators_json FROM {qualified}").one()))
            execute(f"INSERT INTO {qualified} DEFAULT VALUES")
            execute(f"UPDATE {qualified} SET related_tables_json = repeat('x', 80000) WHERE report_pk = 1")
            self.assertEqual([(80000, "[]"), (2, "[]")], [
                tuple(row) for row in execute(
                    f"SELECT length(related_tables_json), related_indicators_json FROM {qualified} ORDER BY report_pk")
            ])
