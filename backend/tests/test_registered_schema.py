"""Current SQLite verification must never infer approval from table names."""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from backend.app.contracts.open_health import HealthGrant
from backend.app.contracts.typed_business import KINDS
from backend.app.db.business_identity import enroll_business
from backend.app.db.business_identity_schema import objects
from backend.app.db.health_identity import FENCES, enroll_bindings
from backend.app.db.machine_catalog import MachineCatalog
from backend.app.db.machine_lineage import prepare_lineage_index
from backend.app.db.metric_identity import enroll, registered_generation
from backend.app.db.sqlite_adapter import connect
from backend.app.migrations.registered_schema import SQLiteRegistration
from backend.app.migrations.schema import current_revision, verify_database, verify_schema
from backend.scripts.schema_migrate import repository_alembic_head
from backend.tests.test_schema_migrate_cli import _run_cli


class RegisteredSchemaTests(TestCase):
    @classmethod
    def setUpClass(cls):
        root = tempfile.TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        cls.fresh = Path(root.name).resolve() / "fresh.sqlite"
        config = cls.fresh.with_suffix(".json")
        config.write_text(json.dumps({"profiles": {"fresh": {"type": "sqlite", "database": str(cls.fresh)}}}))
        result = _run_cli(["apply", "--profile", "fresh", "--config", str(config)])
        if result.returncode:
            raise AssertionError(result.stderr)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.prepare("catalog")
        enroll(self.path, self.directory, "fixture")

    def prepare(self, name):
        self.path = self.root / f"{name}.sqlite"
        self.directory = self.root / f"{name}-control"
        self.directory.mkdir(mode=0o700)
        shutil.copyfile(self.fresh, self.path)
        self.config = {"type": "sqlite", "database": str(self.path), "metric_identity_dir": str(self.directory)}

    def run_cli(self, *args, success=False):
        profile = self.root / "profile.json"
        profile.write_text(json.dumps({"profiles": {"fixture": self.config}}))
        before = self.path.read_bytes()
        result = _run_cli([*args, "--profile", "fixture", "--config", str(profile)])
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(0 if success else 1, result.returncode, result.stderr)
        self.assertNotIn(str(self.root), result.stderr)
        if success:
            self.assertIn("verify=ok revision=" + repository_alembic_head(), result.stdout)
        else:
            self.assertNotIn("verify=ok", result.stdout)
            self.assertIn("schema migration failed", result.stderr)

    def execute(self, *commands):
        with closing(sqlite3.connect(self.path)) as db, db:
            for command in commands:
                db.execute(command)

    def verify(self):
        registration = SQLiteRegistration.capture(self.config)
        with closing(connect(self.config)) as db:
            db.execute("BEGIN")
            self.assertEqual(current_revision(db, self.config), repository_alembic_head())
            verify_schema(db, self.config, "sqlite", sqlite_registration=registration)

    def test_only_current_online_verify_accepts_the_enrollment(self):
        self.run_cli("verify", success=True)
        with closing(connect(self.config)) as db:
            with self.assertRaisesRegex(RuntimeError, "unexpected application table"):
                verify_database(db, self.config, "sqlite")
        directory = self.config.pop("metric_identity_dir")
        self.run_cli("verify")
        self.config["metric_identity_dir"] = directory
        self.execute("UPDATE alembic_version SET version_num='0001_baseline'")
        self.run_cli("verify")
        self.execute("DROP TABLE alembic_version")
        self.run_cli("baseline", "--dry-run")
        self.run_cli("baseline")

    def test_prepared_control_directory_does_not_require_enrollment(self):
        self.execute("DROP TABLE p_health_binding")
        with self.assertRaisesRegex(RuntimeError, "missing tables: p_health_binding"):
            self.verify()
        self.prepare("plain")
        self.verify()

    def test_governance_can_be_installed_before_metrics_but_requires_intact_fences(self):
        self.prepare("governance")
        self.execute("INSERT INTO p_asset_table(asset_id,table_name) VALUES (7,'orders')")
        catalog = MachineCatalog(self.config)
        self.addCleanup(catalog.engine.dispose)
        grant = HealthGrant(module="dwm", ref="orders_7", recordId=7, key="orders")
        enroll_bindings(catalog, self.directory, "fixture", [grant])
        self.verify()
        first = next(iter(FENCES))
        self.execute(f"DROP TRIGGER {first}")
        with self.assertRaisesRegex(RuntimeError, "registration"):
            self.verify()
        self.execute(f"CREATE TRIGGER {first} AFTER INSERT ON p_health_binding BEGIN SELECT 1; END")
        with self.assertRaisesRegex(RuntimeError, "registration"):
            self.verify()
        self.execute(*(f"DROP TRIGGER {name}" for name in FENCES))
        with self.assertRaisesRegex(RuntimeError, "registration"):
            self.verify()

    def test_wal_alias_cannot_pass_with_a_stale_checkpoint(self):
        alias = self.root / "alias.sqlite"
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            alias.hardlink_to(self.path)
            db.execute("DROP TRIGGER machine_metric_created")
            db.commit()
            with patch.dict(self.config, database=str(alias)):
                self.run_cli("verify")
            alias.unlink()
            self.run_cli("verify")

    def test_registered_verify_reads_pending_wal_without_checkpointing(self):
        import subprocess
        import sys

        self.prepare("catalog #1%")
        enroll(self.path, self.directory, "fixture")
        wal = self.path.with_suffix(".sqlite-wal")
        for sql, valid in (("INSERT INTO p_asset_table(asset_id,table_name) VALUES (7,'orders')", True),
                           ("DROP TRIGGER machine_metric_created", False)):
            with self.subTest(valid=valid):
                # Leave a committed WAL behind, without SQLite's last-writer checkpoint.
                subprocess.run([sys.executable, "-c", """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("PRAGMA journal_mode=WAL")
db.execute("PRAGMA wal_autocheckpoint=0")
db.execute(sys.argv[2])
db.commit()
os._exit(0)
""", str(self.path), sql], check=True, timeout=10)
                before = wal.read_bytes()
                self.assertTrue(before)
                self.run_cli("verify", success=valid)
                self.assertEqual(wal.read_bytes(), before)

    def test_single_regular_file_is_required_before_and_during_verification(self):
        with patch.dict(self.config, database=str(self.root)):
            with self.assertRaisesRegex(RuntimeError, "registration"):
                SQLiteRegistration.capture(self.config)

        def add_link(*args):
            registered_generation(*args)
            (self.root / "second").hardlink_to(self.path)

        with patch("backend.app.migrations.registered_schema.registered_generation", add_link):
            with self.assertRaisesRegex(RuntimeError, "registration"):
                self.verify()
        with self.assertRaisesRegex(RuntimeError, "registration"):
            SQLiteRegistration.capture(self.config)

    def test_exclusive_writer_and_rotation(self):
        import fcntl

        self.verify()
        with (self.directory / "metric-writers.lock").open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.run_cli("verify")
        self.run_cli("verify", success=True)
        old = (self.directory / "catalog-fixture").read_text()
        enroll(self.path, self.directory, rotate=True)
        self.verify()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE p_machine_metric_generation SET generation=?", (old,))
        with self.assertRaisesRegex(RuntimeError, "registration"):
            self.verify()

    def test_generation_must_be_unique_published_live_and_bound_to_the_same_file(self):
        marker = self.directory / "catalog-fixture"
        generation = marker.read_text()
        marker.unlink()
        with self.assertRaisesRegex(RuntimeError, "registration"):
            self.verify()
        marker.write_text(generation)
        marker.chmod(0o600)
        self.verify()
        closed = self.directory / f"closed-{generation}"
        closed.touch(mode=0o600)
        with self.assertRaisesRegex(RuntimeError, "registration"):
            self.verify()
        closed.unlink()
        copy = self.root / "copy.sqlite"
        shutil.copyfile(self.path, copy)
        self.config["database"] = str(copy)
        with self.assertRaisesRegex(RuntimeError, "registration"):
            self.verify()
        self.config["database"] = str(self.path)
        self.execute("INSERT INTO p_machine_metric_generation VALUES ('unexpected')")
        with self.assertRaisesRegex(RuntimeError, "registration"):
            self.verify()

    def test_no_unknown_table_index_or_incomplete_business_group(self):
        self.execute("CREATE TABLE p_unrecognized (id INTEGER)")
        with self.assertRaisesRegex(RuntimeError, "p_unrecognized"):
            self.verify()
        self.execute("DROP TABLE p_unrecognized", "CREATE INDEX extra ON p_machine_metric_id(indicator_pk)")
        with self.assertRaisesRegex(RuntimeError, "registration"):
            self.verify()
        self.execute("DROP INDEX extra", *objects("api").values())
        with self.assertRaisesRegex(RuntimeError, "registration"):
            self.verify()
        self.execute(*objects("system").values())
        self.verify()
        self.execute("DROP TRIGGER machine_metric_created",
                     "CREATE TRIGGER machine_metric_created AFTER INSERT ON p_indicator_item BEGIN SELECT 1; END")
        with self.assertRaisesRegex(RuntimeError, "registration"):
            self.verify()

    def test_bindings_require_all_the_original_protection_triggers(self):
        self.execute("INSERT INTO p_health_binding VALUES ('bound','fixture','report',1,'r',NULL,NULL,'N')")
        with self.assertRaisesRegex(RuntimeError, "registration"):
            self.verify()
        self.execute(*FENCES.values())
        self.verify()
        name = next(iter(FENCES))
        self.execute(f"DROP TRIGGER {name}", "DELETE FROM p_health_binding")
        with self.assertRaisesRegex(RuntimeError, "registration"):
            self.verify()
        self.execute(f"CREATE TRIGGER {name} AFTER INSERT ON p_health_binding BEGIN SELECT 1; END")
        with self.assertRaisesRegex(RuntimeError, "registration"):
            self.verify()

    def test_shared_lock_and_configured_paths_must_still_match_at_return(self):
        for key, target in (("database", self.path), ("metric_identity_dir", self.directory)):
            link = self.root / key
            link.symlink_to(target)
            with self.subTest(key=key), patch.dict(self.config, {key: str(link)}):
                self.verify()

                def change_target(*args):
                    registered_generation(*args)
                    link.unlink()
                    link.symlink_to(self.root if target.is_dir() else self.fresh)

                with patch("backend.app.migrations.registered_schema.registered_generation", change_target):
                    with self.assertRaisesRegex(RuntimeError, "registration"):
                        self.verify()
        registration = SQLiteRegistration.capture(self.config)
        with closing(connect(self.config)) as db:
            with self.assertRaisesRegex(RuntimeError, "registration"):
                registration.verified_tables(db)
            db.execute("BEGIN")
            lock = self.directory / "metric-writers.lock"
            lock.rename(self.directory / "previous")
            lock.touch(mode=0o600)
            with self.assertRaisesRegex(RuntimeError, "registration"):
                registration.verified_tables(db)

    def test_fixed_read_budget_with_all_business_ledgers(self):
        for kind in KINDS:
            enroll_business(self.config, "fixture", kind)
        prepare_lineage_index(self.path)
        self.verify()
        registration = SQLiteRegistration.capture(self.config)
        reads = set()

        def observe(action, table, column, schema, source):
            if action == sqlite3.SQLITE_READ and schema == "dwp" and table.startswith("p_"):
                reads.add((table, column))
            return sqlite3.SQLITE_OK

        for protected in (False, True):
            if protected:
                self.execute(*FENCES.values())
            reads.clear()
            with self.subTest(protected=protected), closing(connect(self.config)) as db:
                db.execute("BEGIN")
                db.execute("CREATE TABLE main.p_machine_metric_generation (fake)")
                db.set_authorizer(observe)
                queries = []
                db.set_trace_callback(queries.append)
                self.assertEqual(len(registration.verified_tables(db)), 7)
                expected = {("p_machine_metric_generation", "generation")}
                if not protected:
                    expected.add(("p_health_binding", ""))
                self.assertEqual(reads, expected)
                self.assertEqual(sum(q.startswith("SELECT") for q in queries), 2 if protected else 3)
