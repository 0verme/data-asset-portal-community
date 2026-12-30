"""One field read per table and a selective reverse lookup for deleted fields."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import event

from backend.app.db.facade import clear_engine_cache, get_engine
from backend.app.db.tables import indicator_source
from backend.app.migrations.dws_revisions import RevisionState
from backend.app.migrations.dws_runner import apply_revisions, inspect_revision
from backend.app.migrations.schema import baseline_schema, verify_schema
from backend.app.services.assets_service import AssetsService
from backend.app.services.reconciliation import Access
from backend.tests import test_portal_readiness_reconciliation as fixtures
from backend.tests.dws_fake_database import FakeDwsDatabase
from backend.tests.test_field_mapping_filter_index_migration import _prepare_database, _run_apply

TABLE = "p_indicator_source"
INDEX = "idx_p_indicator_source_field"
COLUMNS = ("source_asset_id", "source_field_id")
REVISION = "0028_indicator_source_field"
PREVIOUS = "0027_governance_todos"


class SourceLookupTests(unittest.TestCase):
    def test_baselines_and_runtime(self):
        for dialect in ("sqlite", "postgresql", "mysql", "dws"):
            index = baseline_schema(dialect).tables[TABLE].indexes[INDEX]
            self.assertEqual(COLUMNS, index.columns)
            self.assertFalse(index.unique)
        runtime = next(index for index in indicator_source.indexes if index.name == INDEX)
        self.assertEqual(COLUMNS, tuple(runtime.columns.keys()))
        self.assertFalse(runtime.unique)

    def test_sqlite_adopts_existing_prefix_and_blocks_a_named_conflict_before_stamping(self):
        with tempfile.TemporaryDirectory() as root:
            path, config, _ = _prepare_database(Path(root))
            with closing(sqlite3.connect(path)) as db:
                db.execute(f"DROP INDEX {INDEX}")
                db.execute("CREATE INDEX pair ON p_indicator_source(source_asset_id,source_field_id,is_deleted)")
                db.execute(f"CREATE INDEX {INDEX} ON p_indicator_source(source_asset_id)")
                db.execute("UPDATE alembic_version SET version_num=?", (PREVIOUS,))
                db.commit()
                failure = _run_apply(config)
                self.assertNotEqual(0, failure.returncode)
                self.assertIn("Conflicting definition", failure.stderr)
                self.assertEqual((PREVIOUS,), db.execute("SELECT version_num FROM alembic_version").fetchone())
                db.execute(f"DROP INDEX {INDEX}")
                db.commit()
                for _ in range(2):
                    result = _run_apply(config)
                    self.assertEqual(0, result.returncode, result.stderr)
                names = {r[1] for r in db.execute("PRAGMA index_list(p_indicator_source)")}
                self.assertEqual({"pair", "idx_p_indicator_source_lookup"}, names)

    def test_dws_apply_repeat_prefix_and_conflict(self):
        config = {"type": "gaussdb", "schema": "dap"}
        database = FakeDwsDatabase().seed_from_baseline()
        database.remove_index(TABLE, INDEX)
        apply_revisions(database, config, "0001_baseline", PREVIOUS)
        result = apply_revisions(database, config, PREVIOUS, REVISION)
        self.assertEqual(["apply"], [item.action for item in result])
        self.assertFalse(apply_revisions(database, config, REVISION, REVISION))
        database.remove_index(TABLE, INDEX)
        database.add_index(TABLE, "local_cover", COLUMNS + ("is_deleted",))
        self.assertIs(RevisionState.APPLIED, inspect_revision(database, config, REVISION).state)
        verify_schema(database, config, "dws")
        database.add_index(TABLE, INDEX, tuple(reversed(COLUMNS)))
        self.assertIs(RevisionState.CONFLICT, inspect_revision(database, config, REVISION).state)


class DetailReadTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.PortalReadinessReconciliationTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.database = fixture.database
        self.viewer = Access(frozenset({"asset:read", "indicator:read"}), False, "internal")
        self.service = AssetsService()
        self.statements = []
        self.steps = 0

        def count():
            self.steps += 1

        def trace(connection, _):
            connection.set_trace_callback(self.statements.append)
            connection.set_progress_handler(count, 100)

        clear_engine_cache()
        engine = get_engine("readiness_test")
        event.listen(engine, "connect", trace)
        self.addCleanup(event.remove, engine, "connect", trace)

    def test_detail_uses_one_active_field_read_and_preserves_metadata_counts(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE p_asset_field SET field_cn_name=NULL, field_desc='fallback' WHERE asset_id=3")
        service = self.service
        name = "DWD_TRADE_ORDER"
        for read in (
            lambda: service.get_asset_detail_by_id(3, viewer=self.viewer),
            lambda: service.get_asset_detail(name, viewer=self.viewer),
            lambda: service.get_asset_fields_by_id(3),
            lambda: service.get_asset_ddl(name),
            lambda: service.get_table_detail(3),
        ):
            self.statements.clear()
            result = read()
            fields = [sql for sql in self.statements if "p_asset_field" in sql.lower()]
            if "assetRisks" in result:
                self.assertEqual(2, len(fields))  # active fields and deleted references
                gaps = [r["count"] for r in result["assetRisks"] if r["rule_code"] == "FIELD_DESCRIPTION_GAPS"]
                self.assertEqual([len(result["fields"])], gaps)
                self.assertEqual("fallback", result["fields"][0]["cn"])
            else:
                self.assertEqual(1, len(fields))
            if "fieldCount" in result:
                self.assertEqual(len(result["fields"]), result["fieldCount"])
        count = service.get_table_by_id(3)["active_field_count"]
        self.assertGreater(count, 0)
        self.assertEqual(count, service.get_table_by_name(None, name)["active_field_count"])
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE p_asset_field SET is_deleted='Y' WHERE asset_id=3")
        self.assertEqual(0, service.get_asset_detail_by_id(3)["fieldCount"])

    def test_field_projection_is_materialized_once_and_owned_by_one_read(self):
        service = self.service
        group = service._group_field_rows
        projected = []

        def capture(rows):
            result = group(rows)
            projected.append(result[3])
            return result

        with patch.object(service, "_group_field_rows", side_effect=capture):
            for path, read in (
                ("table", lambda: service.get_table_fields(3)),
                ("id", lambda: service.get_asset_fields_by_id(3)),
                ("name", lambda: service.get_asset_fields("DWD_TRADE_ORDER")),
                ("ddl metadata", lambda: service.get_table_detail(3)["fields"]),
                ("detail", lambda: service.get_asset_detail_by_id(3, viewer=self.viewer)["fields"]),
            ):
                with self.subTest(path=path):
                    first = read()
                    self.assertIs(first, projected[-1])
                    name = first[0]["name"]
                    first[0]["name"] = "changed in caller"
                    first.pop()
                    second = read()
                    self.assertEqual(name, second[0]["name"])
                    self.assertEqual(len(first) + 1, len(second))

    def test_lookup_work_stays_bounded_as_same_table_references_grow(self):
        def work():
            self.steps = 0
            detail = self.service.get_asset_detail_by_id(3, viewer=self.viewer)
            errors = [r for r in detail["assetRisks"] if r["rule_code"] == "DELETED_FIELD_REFERENCE"]
            self.assertEqual([1], [r["count"] for r in errors])
            return self.steps

        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE p_indicator_item SET status_code='enabled' WHERE indicator_pk=1")
            db.executemany(
                "INSERT INTO p_asset_field(field_id,asset_id,field_name,is_deleted) VALUES (?,3,?,'Y')",
                [(i, f"removed_{i}") for i in range(10001, 10021)],
            )
            db.execute("INSERT INTO p_indicator_source(indicator_pk,source_asset_id,source_field_id) VALUES(1,3,10001)")
        small = work()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.executemany(
                "INSERT INTO p_indicator_source(indicator_pk,source_asset_id,source_field_id) VALUES(1,3,?)",
                [(i,) for i in range(20000, 24000)],
            )
        indexed = work()
        self.assertLessEqual(indexed, 2 * small + 5)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute(f"DROP INDEX {INDEX}")
        self.assertGreater(work(), 10 * indexed)  # old shape, same result
