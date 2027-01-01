"""Physical upgrade, publication order and access bounds of the lineage read path."""

from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3
import tempfile
import unittest

from sqlalchemy.dialects.sqlite import dialect

from backend.app.db.lineage_time import time_text, utc_clock
from backend.app.db.sqlite_adapter import connect
from backend.app.db.tables import lineage_edge, lineage_snapshot
from backend.app.migrations.dws_revisions import DwsMigrationError, RevisionState
from backend.app.migrations.dws_runner import apply_revisions, inspect_revision
from backend.app.migrations.lineage_clock import CLOCK, LOOKUP, SNAPSHOT, missing_objects
from backend.app.migrations.schema import baseline_schema, verify_schema
from backend.app.services.lineage_database_reader import LineageDatabaseReader
from backend.tests.dws_fake_database import FakeDwsDatabase
from backend.tests.test_field_mapping_filter_index_migration import _prepare_database, _run_apply

PREVIOUS, REVISION = "0035_log_filters", "0036_lineage_clock"
EDGE = "p_lineage_edge"


class ClockUpgradeTests(unittest.TestCase):
    def test_baselines_and_runtime_include_independent_optional_clocks(self):
        for kind in ("sqlite", "postgresql", "mysql", "dws"):
            with self.subTest(kind=kind):
                model = baseline_schema(kind)
                self.assertEqual(([], False), missing_objects(model, kind))
                for table in (lineage_edge, lineage_snapshot):
                    column = model.tables[table.name].columns[CLOCK]
                    self.assertTrue(column.nullable and table.c[CLOCK].nullable)
                    self.assertIsNone(column.default)
                    self.assertEqual("DATETIME(6)" if kind == "mysql" else "TIMESTAMP", column.type_name)
                    column.nullable = False
                    with self.assertRaisesRegex(ValueError, "Conflicting definition"):
                        missing_objects(model, kind)
                    column.nullable = True
        index = next(i for i in lineage_snapshot.indexes if i.name == LOOKUP.name)
        self.assertFalse(index.unique)
        self.assertEqual(["status_code"], list(index.columns.keys()))

    def test_conflict_before_first_ddl_then_adopt_covering_key_and_retry(self):
        with tempfile.TemporaryDirectory() as root:
            path, config, profile = _prepare_database(Path(root))
            with closing(sqlite3.connect(path)) as db:
                db.execute(f"DROP INDEX {LOOKUP.name}")
                db.execute(f"ALTER TABLE {SNAPSHOT} DROP COLUMN {CLOCK}")
                db.execute(f"ALTER TABLE {EDGE} DROP COLUMN {CLOCK}")
                db.execute(f"ALTER TABLE {EDGE} ADD COLUMN {CLOCK} TIMESTAMP AS (generated_at)")
                db.execute(f"CREATE INDEX existing ON {SNAPSHOT}(status_code, snapshot_id)")
                db.execute("UPDATE alembic_version SET version_num=?", (PREVIOUS,))
                db.execute(
                    f"INSERT INTO {SNAPSHOT}(snapshot_id,generated_at,generator_name,generator_version,status_code,import_batch_id) "
                    "VALUES ('historic','2026-12-01 04:01:00','fixture','1','ACTIVE','historic')"
                )
                db.commit()

                def assert_untouched():
                    db.commit()
                    result = _run_apply(config)
                    self.assertNotEqual(0, result.returncode)
                    self.assertIn("Conflicting definition", result.stderr)
                    self.assertEqual((PREVIOUS,), db.execute("SELECT version_num FROM alembic_version").fetchone())
                    self.assertNotIn(CLOCK, [r[1] for r in db.execute(f"PRAGMA table_info({SNAPSHOT})")])

                assert_untouched()
                db.execute(f"ALTER TABLE {EDGE} DROP COLUMN {CLOCK}")
                db.execute(f"ALTER TABLE {EDGE} ADD COLUMN {CLOCK} TIMESTAMP")
                db.execute(f"CREATE INDEX {LOOKUP.name} ON {SNAPSHOT}(snapshot_id)")
                assert_untouched()
                db.execute(f"DROP INDEX {LOOKUP.name}")
                db.commit()
                for _ in range(2):
                    result = _run_apply(config)
                    self.assertEqual(0, result.returncode, result.stderr)
                    self.assertEqual((REVISION,), db.execute("SELECT version_num FROM alembic_version").fetchone())
                    self.assertNotIn(LOOKUP.name, [r[1] for r in db.execute(f"PRAGMA index_list({SNAPSHOT})")])
                    self.assertEqual(
                        [("2026-12-01 04:01:00", None)],
                        db.execute(f"SELECT generated_at,{CLOCK} FROM {SNAPSHOT}").fetchall(),
                    )
            with closing(connect(profile)) as db:
                verify_schema(db, profile, "sqlite")

    def test_dws_partial_definition_conflict_and_recovery(self):
        config = {"type": "gaussdb", "schema": "dap"}
        db = FakeDwsDatabase().seed_from_baseline()
        apply_revisions(db, config, "0001_baseline", PREVIOUS)
        db.remove_index(SNAPSHOT, LOOKUP.name)
        db.remove_column(EDGE, CLOCK)
        db.remove_column(SNAPSHOT, CLOCK)
        db.add_column(EDGE, CLOCK, "TIMESTAMP", default="CURRENT_TIMESTAMP")
        self.assertIs(RevisionState.CONFLICT, inspect_revision(db, config, REVISION).state)
        with self.assertRaises(DwsMigrationError):
            apply_revisions(db, config, PREVIOUS, REVISION)
        self.assertNotIn(CLOCK, db.table(SNAPSHOT).columns)
        self.assertEqual(PREVIOUS, db.ledger)
        db.remove_column(EDGE, CLOCK)
        db.add_column(EDGE, CLOCK, "TIMESTAMP")
        self.assertEqual(["apply"], [r.action for r in apply_revisions(db, config, PREVIOUS, REVISION)])
        self.assertFalse(apply_revisions(db, config, REVISION, REVISION))
        self.assertIs(RevisionState.APPLIED, inspect_revision(db, config, REVISION).state)
        verify_schema(db, config, "dws")


class PublicationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        _, _, profile = _prepare_database(Path(folder.name))
        self.db = connect(profile)
        self.addCleanup(self.db.close)
        self.reader = LineageDatabaseReader(self)

    def fetch_rows(self, statement):
        compiled = statement.compile(
            dialect=dialect(paramstyle="named"), schema_translate_map={"__app__": "dwp"},
            render_schema_translate=True, compile_kwargs={"render_postcompile": True},
        )
        cursor = self.db.execute(str(compiled), compiled.params)
        keys = [item[0] for item in cursor.description]
        return [dict(zip(keys, row, strict=True)) for row in cursor]

    def insert(self, rows):
        self.db.executemany(
            f"INSERT INTO dwp.{SNAPSHOT}(snapshot_id,generated_at,generated_at_utc,"
            "generator_name,generator_version,status_code,import_batch_id) VALUES (?,?,?,'sample','1',?,?)",
            ((*row, row[0]) for row in rows),
        )

    def test_order_offsets_subsecond_ties_and_presentation(self):
        self.assertIsNone(self.reader.active_snapshot())
        self.insert([
            ("z", "2026-01-01T16:00:00+08:00", None, "ACTIVE"),
            ("a", "2026-01-01 08:00:00", None, "ACTIVE"),
        ])
        legacy = self.reader.active_snapshot()
        self.assertEqual("z", legacy["snapshot_id"])
        self.assertEqual("2026-01-01T16:00:00+08:00", time_text(legacy["generated_at"], legacy["time_is_utc"]))
        exact = utc_clock("2026-01-01T08:30:00.000001+00:30")
        self.assertEqual(datetime(2026, 1, 1, 8, 0, 0, 1), exact)
        self.assertIsNone(utc_clock("2026-01-01T08:00:00"))
        self.insert([("b", "2026-01-01 01:00:00", str(exact), "ACTIVE")])
        fresh = self.reader.active_snapshot()
        self.assertEqual("b", fresh["snapshot_id"])
        self.assertEqual("2026-01-01T08:00:00.000001+00:00", time_text(fresh["generated_at"], fresh["time_is_utc"]))
        self.db.execute(f"UPDATE dwp.{SNAPSHOT} SET status_code='INACTIVE' WHERE snapshot_id='b'")
        self.assertEqual(legacy, self.reader.active_snapshot())

    def test_more_inactive_history_does_not_repeat_a_full_scan(self):
        def work():
            steps = []
            self.db.set_progress_handler(lambda: steps.append(1), 10)
            try:
                self.assertEqual("current", self.reader.active_snapshot()["snapshot_id"])
            finally:
                self.db.set_progress_handler(None, 0)
            return len(steps)

        self.insert([("current", "2026-01-01", None, "ACTIVE")])
        small = work()
        self.insert((str(i), "2026-02-01", None, "INACTIVE") for i in range(2000))
        large = work()
        self.db.execute(f"DROP INDEX dwp.{LOOKUP.name}")
        unindexed = work()
        self.assertLessEqual(large, small + 2)
        self.assertGreater(unindexed, 10 * max(large, 1))
