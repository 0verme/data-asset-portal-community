"""Operation log indexes must support both the equality prefix and the page order."""

import os
import sqlite3
import tempfile
import unittest
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import patch

from backend.app.db.facade import clear_engine_cache
from backend.app.db.sqlite_adapter import connect
from backend.app.db.tables import operation_log
from backend.app.migrations.dws_revisions import DwsMigrationError, RevisionState
from backend.app.migrations.dws_runner import apply_revisions, inspect_revision
from backend.app.migrations.schema import baseline_schema, verify_schema
from backend.app.services.operation_log_service import OperationLogService
from backend.tests.dws_fake_database import FakeDwsDatabase
from backend.tests.test_field_mapping_filter_index_migration import HEAD_REVISION, _prepare_database, _run_apply


TABLE = "p_operation_log"
TIME = "idx_p_operation_log_time"
ACTOR = "idx_p_operation_log_user_time"
OBJECT = "idx_p_operation_log_object"
REMARK = "idx_p_operation_log_remark"
INDEXES = {
    TIME: ("created_at", "id"),
    ACTOR: ("user_id", "created_at", "id"),
    OBJECT: ("operation_object",),
    REMARK: ("remark",),
}
PREVIOUS, REVISION = "0034_upstream_interval", "0035_log_filters"


class OperationLogLookupTests(unittest.TestCase):
    def test_baselines_match_runtime(self):
        runtime = {index.name: index for index in operation_log.indexes}
        for name, columns in INDEXES.items():
            self.assertEqual(columns, tuple(runtime[name].columns.keys()))
            self.assertFalse(runtime[name].unique)
            for dialect in ("sqlite", "postgresql", "mysql", "dws"):
                index = baseline_schema(dialect).tables[TABLE].indexes[name]
                self.assertEqual(columns, index.columns)
                self.assertFalse(index.unique)

    def test_sqlite_legacy_column_case_keeps_zero_id_and_empty_page_separate(self):
        with tempfile.TemporaryDirectory() as root, ExitStack() as cleanup:
            _, config, profile = _prepare_database(Path(root))
            with closing(connect(profile)) as db:
                db.execute("ALTER TABLE dwp.p_operation_log RENAME COLUMN id TO ID")
                db.execute("INSERT INTO dwp.p_operation_log(ID, module_name, operation_type) VALUES(0, 'legacy', 'edit')")
                db.commit()
                verify_schema(db, profile, "sqlite")
            with patch.dict(os.environ, {"ASSET_DB_PROFILE": "isolated", "ASSET_DB_CONFIG_PATH": str(config)}):
                clear_engine_cache()
                cleanup.callback(clear_engine_cache)
                service = OperationLogService()
                for summary in (False, True):
                    params = dict(module="legacy", pageSize=1, summary=summary)
                    result = service.get_logs(params)
                    self.assertEqual(1, result["total"])
                    self.assertEqual([0], [item["id"] for item in result["items"]])
                    self.assertEqual({"items": [], "total": 1}, service.get_logs(dict(params, page=2)))
                self.assertEqual(0, service.get_log_detail(0)["id"])

    def test_upgrade_checks_all_names_then_installs_only_missing_lookups(self):
        with tempfile.TemporaryDirectory() as root:
            path, config, _ = _prepare_database(Path(root))
            with closing(sqlite3.connect(path)) as db:
                for name in INDEXES:
                    db.execute(f"DROP INDEX {name}")
                db.execute("UPDATE alembic_version SET version_num=?", (PREVIOUS,))
                db.execute("CREATE INDEX mixed ON p_operation_log(created_at, id DESC)")
                db.execute("CREATE INDEX backwards ON p_operation_log(created_at DESC)")
                db.execute("CREATE INDEX own ON p_operation_log(user_id DESC, created_at)")
                db.execute("CREATE INDEX nocase_key ON p_operation_log(operation_object COLLATE NOCASE)")
                db.execute("CREATE INDEX subset ON p_operation_log(operation_object) WHERE id>1")
                db.execute("CREATE INDEX local_key ON p_operation_log(remark, user_id COLLATE NOCASE)")
                db.execute(f"CREATE INDEX {REMARK} ON p_operation_log(user_id)")
                db.commit()

                def names():
                    return {row[1] for row in db.execute("PRAGMA index_list(p_operation_log)")}

                original = names()
                failure = _run_apply(config)
                self.assertNotEqual(0, failure.returncode)
                self.assertIn(f"Conflicting definition for {REMARK}", failure.stderr)
                self.assertEqual(original, names())
                self.assertEqual((PREVIOUS,), db.execute("SELECT version_num FROM alembic_version").fetchone())
                db.execute(f"DROP INDEX {REMARK}")
                db.commit()
                for _ in range(2):
                    result = _run_apply(config)
                    self.assertEqual(0, result.returncode, result.stderr)
                    self.assertEqual((original - {REMARK}) | {TIME, OBJECT}, names())
                    self.assertEqual((HEAD_REVISION,), db.execute("SELECT version_num FROM alembic_version").fetchone())

    def test_dws_partial_upgrade_preflight_adoption_and_retry(self):
        config = {"type": "gaussdb", "schema": "dap"}
        db = FakeDwsDatabase().seed_from_baseline()
        apply_revisions(db, config, "0001_baseline", PREVIOUS)
        db.remove_index(TABLE, TIME)
        db.remove_index(TABLE, ACTOR)
        db.add_index(TABLE, "mine", INDEXES[ACTOR] + ("remark",))
        indexes = db.table(TABLE).indexes
        indexes["mine"].options = (0, 3, 3, 1)
        indexes[REMARK].usable = False
        with self.assertRaises(DwsMigrationError):
            apply_revisions(db, config, PREVIOUS, REVISION)
        self.assertNotIn(TIME, indexes)
        self.assertEqual(PREVIOUS, db.ledger)
        indexes[REMARK].usable = True
        self.assertEqual(["apply"], [r.action for r in apply_revisions(db, config, PREVIOUS, REVISION)])
        self.assertIn(TIME, indexes)
        self.assertNotIn(ACTOR, indexes)
        self.assertFalse(apply_revisions(db, config, REVISION, REVISION))
        verify_schema(db, config, "dws")
        for invalid in ((), (0,), (0, 3), (1, 1), (2, 2)):
            indexes[TIME].options = invalid
            self.assertIs(RevisionState.CONFLICT, inspect_revision(db, config, REVISION).state)
        indexes[TIME].options = (3, 3)
        self.assertIs(RevisionState.APPLIED, inspect_revision(db, config, REVISION).state)
        indexes["mine"].options = (0, 3, 0, 0)
        self.assertIs(RevisionState.NOT_APPLIED, inspect_revision(db, config, REVISION).state)
