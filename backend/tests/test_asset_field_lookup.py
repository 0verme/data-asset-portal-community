"""Real lookup costs and compatibility, including the old missing-index case."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import event
from sqlalchemy.sql import visitors
from sqlalchemy.sql.selectable import Subquery

from backend.app.db.facade import clear_engine_cache, get_engine
from backend.app.db.sqlite_adapter import connect
from backend.app.db.tables import asset_field
from backend.app.migrations.dws_revisions import RevisionState
from backend.app.migrations.dws_runner import apply_revisions, inspect_revision
from backend.app.migrations.schema import baseline_schema, initialize, verify_schema
from backend.app.services.assets_service import AssetsService
from backend.tests.dws_fake_database import FakeDwsDatabase
from backend.tests.test_field_mapping_filter_index_migration import _run_apply

PREVIOUS = "0025_mapping_reference"
REVISION = "0026_asset_field_lookup"
INDEX = "idx_p_asset_field_active"
COLUMNS = ("asset_id", "is_deleted")


class AssetLookupTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "synthetic.sqlite"
        self.config = Path(directory.name) / "database.yaml"
        self.config.write_text(
            "profiles:\n  isolated:\n    type: sqlite\n"
            f"    database: '{self.path.as_posix()}'\n", encoding="utf-8",
        )
        environment = patch.dict(os.environ, {
            "ASSET_DB_CONFIG_PATH": str(self.config), "ASSET_DB_PROFILE": "isolated",
        })
        environment.start()
        self.addCleanup(environment.stop)
        clear_engine_cache()
        self.addCleanup(clear_engine_cache)
        self.profile = {"type": "sqlite", "database": str(self.path)}
        self.db = connect(self.profile)
        self.addCleanup(self.db.close)
        initialize(self.db, self.profile, "sqlite")

    def _legacy(self):
        self.db.execute(f"DROP INDEX dwp.{INDEX}")
        self.db.execute("UPDATE dwp.alembic_version SET version_num=?", (PREVIOUS,))
        self.db.commit()

    def test_upgrade_from_legacy_order_index_and_repeat(self):
        self._legacy()
        self.db.execute("CREATE INDEX dwp.old_order ON p_asset_field(asset_id,field_order)")
        self.db.execute("CREATE INDEX dwp.partial ON p_asset_field(asset_id,is_deleted) WHERE is_deleted='Y'")
        self.db.commit()
        for _ in range(2):
            result = _run_apply(self.config)
            self.assertEqual(0, result.returncode, result.stderr)
            verify_schema(self.db, self.profile, "sqlite")
        self.assertEqual(
            {"old_order", "partial", INDEX},
            {r[1] for r in self.db.execute("PRAGMA dwp.index_list(p_asset_field)")},
        )

    def test_adopt_covering_prefix_but_never_mask_a_named_conflict(self):
        self._legacy()
        self.db.execute(
            "CREATE INDEX dwp.existing ON p_asset_field(asset_id,is_deleted COLLATE BiNaRy,field_name COLLATE NOCASE)"
        )
        result = _run_apply(self.config)
        self.assertEqual(0, result.returncode, result.stderr)
        verify_schema(self.db, self.profile, "sqlite")
        self.assertEqual(["existing"], [r[1] for r in self.db.execute("PRAGMA dwp.index_list(p_asset_field)")])
        for definition in (
            "(is_deleted,asset_id)", "(asset_id,is_deleted) WHERE is_deleted='Y'",
            "(asset_id,is_deleted COLLATE NOCASE)", "(asset_id,lower(is_deleted))",
        ):
            with self.subTest(definition=definition):
                self.db.execute("UPDATE dwp.alembic_version SET version_num=?", (PREVIOUS,))
                self.db.execute(f"CREATE INDEX dwp.{INDEX} ON p_asset_field{definition}")
                self.db.commit()
                with self.assertRaisesRegex(RuntimeError, "index definition drift"):
                    verify_schema(self.db, self.profile, "sqlite")
                result = _run_apply(self.config)
                self.assertNotEqual(0, result.returncode)
                self.assertIn("Conflicting definition", result.stderr)
                self.assertEqual((PREVIOUS,), self.db.execute("SELECT version_num FROM dwp.alembic_version").fetchone())
                self.db.execute(f"DROP INDEX dwp.{INDEX}")

    def test_explicit_binary_collation_is_case_insensitive(self):
        self._legacy()
        self.db.execute(f"CREATE INDEX dwp.{INDEX} ON p_asset_field(asset_id,is_deleted COLLATE binary)")
        verify_schema(self.db, self.profile, "sqlite")
        result = _run_apply(self.config)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_schema_wide_name_collision_blocks_adoption(self):
        self._legacy()
        self.db.execute("CREATE INDEX dwp.existing ON p_asset_field(asset_id,is_deleted)")
        self.db.execute("CREATE TABLE dwp.external_table (asset_id, is_deleted)")
        self.db.execute(f"CREATE INDEX dwp.{INDEX} ON external_table(asset_id,is_deleted)")
        with self.assertRaisesRegex(RuntimeError, "external_table"):
            verify_schema(self.db, self.profile, "sqlite")
        result = _run_apply(self.config)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("external_table", result.stderr)
        self.assertEqual((PREVIOUS,), self.db.execute("SELECT version_num FROM dwp.alembic_version").fetchone())

    def test_table_or_view_can_also_occupy_the_index_name(self):
        self._legacy()
        self.db.execute("CREATE INDEX dwp.existing ON p_asset_field(asset_id,is_deleted)")
        for kind, definition in (("TABLE", "(x INT)"), ("VIEW", "AS SELECT 1 AS x")):
            with self.subTest(kind=kind):
                self.db.execute(f"CREATE {kind} dwp.{INDEX} {definition}")
                with self.assertRaisesRegex(RuntimeError, "non-index relation"):
                    verify_schema(self.db, self.profile, "sqlite")
                self.db.execute(f"DROP {kind} dwp.{INDEX}")

    def test_paged_lookups_scale_with_page_size_and_preserve_field_semantics(self):
        self.db.executemany(
            "INSERT INTO dwp.p_asset_table(asset_id,table_name,field_count,is_deleted) VALUES(?,?,999,?)",
            [(i, f"asset_{i:04}", "Y" if i == 202 else "N") for i in range(1, 203)],
        )
        self.db.executemany(
            "INSERT INTO dwp.p_asset_field(asset_id,field_name,field_order,is_deleted) VALUES(?,?,?,?)",
            ((i, f"f{j:02}", j // 2, "Y" if j == 19 else "N")
             for i in range(1, 203) if i != 201 for j in reversed(range(20))),
        )
        self.db.commit()
        steps = []
        statements = []

        def trace(connection, _):
            connection.set_progress_handler(lambda: steps.append(1), 100)
            connection.set_trace_callback(statements.append)

        engine = get_engine("isolated")
        event.listen(engine, "connect", trace)
        self.addCleanup(event.remove, engine, "connect", trace)
        service = AssetsService()

        def page_work(number=10):
            steps.clear()
            statements.clear()
            page = service.get_asset_table_page(page=number, page_size=20)
            self.assertEqual(201, page["total"])
            start = 20 * (number - 1) + 1
            self.assertEqual(list(range(start, start + 20)), [r["assetId"] for r in page["items"]])
            self.assertTrue(all(r["fieldCount"] == 19 and not r["fields"] for r in page["items"]))
            self.assertEqual(2, len([sql for sql in statements if sql.lstrip().upper().startswith("SELECT")]))
            return len(steps)

        with patch.object(service, "_fetch_rows", wraps=service._fetch_rows) as fetch:
            indexed = page_work()
        # The derived set carries only page identities and their exact total.
        # Keeping the field count outside it avoids counting skipped parents.
        executed = fetch.call_args.args[0]
        pages = {node.element for node in visitors.iterate(executed) if isinstance(node, Subquery)}
        self.assertEqual(1, len(pages))
        self.assertEqual(["asset_id", "total_count"], list(pages.pop().selected_columns.keys()))
        self.assertIn("active_field_count", executed.selected_columns)
        # The field work for 20 parents is bounded even after skipping 180.
        self.assertLess(indexed, page_work(1) * 2)
        self.assertEqual(0, service.get_asset_table_page(page=11, page_size=20)["items"][0]["fieldCount"])
        overflow = service.get_asset_table_page(page=12, page_size=20)
        self.assertEqual((201, []), (overflow["total"], overflow["items"]))
        self.assertEqual(0, service.get_asset_table_page(keyword="f19")["total"])
        self.assertEqual(200, service.get_asset_table_page(keyword="f18")["total"])
        statements.clear()
        legacy = service.get_asset_tables(page=10, page_size=20)
        self.assertEqual(20, len(legacy))
        self.assertEqual([f"f{j:02}" for j in range(19)], [f["name"] for f in legacy[0]["fields"]])
        self.assertTrue(all(item["fieldCount"] == len(item["fields"]) for item in legacy))
        self.assertEqual(1, sum("p_asset_field" in sql for sql in statements))

        # Negative control: repeat the identical workload against the old
        # physical layout. Compare VM instruction counts, never wall time.
        self._legacy()
        self.assertGreater(page_work(), indexed * 3)


class AssetLookupSchemaTests(unittest.TestCase):
    def test_baselines_and_runtime_lookup(self):
        for dialect in ("postgresql", "sqlite", "mysql", "dws"):
            index = baseline_schema(dialect).tables["p_asset_field"].indexes[INDEX]
            self.assertEqual(COLUMNS, index.columns)
            self.assertFalse(index.unique)
        runtime = next(item for item in asset_field.indexes if item.name == INDEX)
        self.assertEqual(COLUMNS, tuple(runtime.columns.keys()))
        self.assertFalse(runtime.unique)

    def test_dws_applies_once_adopts_alias_and_rejects_conflict(self):
        config = {"type": "gaussdb", "schema": "dap"}
        database = FakeDwsDatabase().seed_from_baseline()
        apply_revisions(database, config, "0001_baseline", PREVIOUS)
        database.remove_index("p_asset_field", INDEX)
        result = apply_revisions(database, config, PREVIOUS, REVISION)
        self.assertEqual(["apply"], [item.action for item in result])
        self.assertFalse(apply_revisions(database, config, REVISION, REVISION))
        database.remove_index("p_asset_field", INDEX)
        database.add_index("p_asset_field", "local_cover", COLUMNS + ("field_order",))
        self.assertIs(RevisionState.APPLIED, inspect_revision(database, config, REVISION).state)
        verify_schema(database, config, "dws")
        database.table("p_asset_field").indexes["local_cover"].usable = False
        self.assertIs(RevisionState.NOT_APPLIED, inspect_revision(database, config, REVISION).state)
        database.table("p_asset_field").indexes["local_cover"].usable = True
        database.add_index("p_asset_table", INDEX, ("asset_id",))
        self.assertIs(RevisionState.CONFLICT, inspect_revision(database, config, REVISION).state)
        database.remove_index("p_asset_table", INDEX)
        database.add_index("p_asset_field", INDEX, COLUMNS, unique=True)
        self.assertIs(RevisionState.CONFLICT, inspect_revision(database, config, REVISION).state)
