"""Frozen in-place upgrade tests. All data and service identities are synthetic."""

import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend.app.authorization.persistence import seed_rbac_for_profile
from backend.app.db.facade import clear_engine_cache
from backend.app.db.sqlite_adapter import connect
from backend.app.migrations.schema import initialize
from backend.app.navigation.persistence import seed_menus_for_profile
from backend.tests import test_demo_indicator_setup as setup
from backend.tests import test_demo_reset_sqlite as reset


def build_previous(fixture, command, *, env=None):
    if command[1:3] != ["backend/scripts/schema_migrate.py", "apply"]:
        return original(fixture, command, env=env)
    # Construct the disposable 0036 schema before seeding or enrollment.
    profile = {"type": "sqlite", "database": str(fixture.database)}
    fixture.assertEqual(fixture.database.parent, fixture.root)
    with closing(connect(profile)) as db:
        initialize(db, profile, "sqlite")
        db.executescript("""
            DROP INDEX dwp.idx_p_lineage_edge_pair;
            DROP TABLE dwp.p_ref_pair;
            DROP TABLE dwp.p_ref_source;
            DROP TABLE dwp.p_ref_directory;
        """)
    result = subprocess.run([
        sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "0036_lineage_clock",
    ], env=env, capture_output=True, text=True, timeout=45)
    fixture.assertEqual(result.returncode, 0, result.stderr)
    seed_rbac_for_profile("public_demo")
    seed_menus_for_profile("public_demo")
    clear_engine_cache()


original = reset.DemoResetTests.run_command


class FrozenMigrationTests(unittest.TestCase):
    setUpClass = classmethod(setup.DemoSetupTests.setUpClass.__func__)

    def setUp(self):
        self.fixture = setup.DemoSetupTests()
        self.fixture.pki = self.pki
        self.addCleanup(self.fixture.doCleanups)
        with patch.object(reset.DemoResetTests, "run_command", build_previous):
            self.fixture.setUp()
        self.demo = self.fixture.demo
        self.db = self.demo.database
        self.repo = self.demo.root / "checkout"
        backend = self.repo / "backend"
        # Resolve the runtime files inside the disposable checkout only.
        shutil.copytree(Path("backend/app"), backend / "app", ignore=shutil.ignore_patterns("__pycache__"))
        (backend / "scripts").symlink_to(Path("backend/scripts").resolve(), target_is_directory=True)
        (self.repo / "demo").symlink_to(Path("demo").resolve(), target_is_directory=True)
        self.runtime = backend / ".env.local"
        self.runtime.write_text("APP_ENV=production\n")
        self.inode = self.db.stat().st_ino
        self.state = self.demo.root / "update.test"
        self.state.mkdir(mode=0o700)
        self.pending = self.demo.root / "pending"
        self.pending.mkdir(mode=0o700)
        self.gate = self.db.with_name(self.db.name + ".deploying")
        self.assertEqual(setup.run("setup", self.db, self.fixture.options)["status"], "INITIALIZED")
        self.publication = self.fixture.publish_fixture()
        clear_engine_cache()

    def invoke(self, action, *, legacy=False, reject=False, lock=None):
        fd = self.demo.lock.fileno()
        tool = reset.SCRIPT.with_name("update-sqlite.py" if legacy else "registered-0039.py")
        result = subprocess.run([
            "bash", "-c", 'exec 9>&"$1"; shift; exec "$@"', "bash", str(fd),
            sys.executable, str(tool), action, "--lock", str(lock or self.demo.lock.name),
            "--database", str(self.db), "--state", str(self.state),
            *([] if legacy else ["--ops-dir", str(self.demo.root)]),
        ], cwd=self.repo, pass_fds=(fd,), capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, int(reject), result.stdout + result.stderr)
        if action == "target":
            extra = "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p}\n"
                            for p in (self.runtime, self.demo.overrides))
            (self.state / "config.sha256").write_text(result.stdout + extra)
        if reject:
            self.assertEqual(self.gate.read_text(), self.state.name)
            self.assertNotIn(str(self.demo.root), result.stderr)

    def freeze(self):
        for action in ("target", "capture", "freeze"):
            self.invoke(action, legacy=True)

    def migrate(self):
        result = subprocess.run([
            sys.executable, "backend/scripts/schema_migrate.py", "apply", "--profile",
            "public_demo", "--config", str(self.demo.config),
        ], capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_only_the_separately_verified_transition_can_release_writes(self):
        self.freeze()
        original_proof = (self.state / "database.json").read_bytes()
        self.invoke("prepare", reject=True, lock=self.demo.config)
        self.invoke("prepare")
        self.invoke("prepare", reject=True)
        self.invoke("seal", reject=True)
        self.migrate()
        self.migrate()
        self.invoke("clear", legacy=True, reject=True)
        self.invoke("clear", reject=True)
        self.invoke("seal")
        self.invoke("check")
        self.invoke("seal", reject=True)
        self.invoke("clear")
        self.assertFalse(self.gate.exists())
        self.assertEqual(self.inode, self.db.stat().st_ino)
        self.assertEqual(original_proof, (self.state / "database.json").read_bytes())
        self.assertEqual(self.publication, setup.control.publication_status(read_only=True))
        self.assertEqual(setup.run("refresh", self.db, self.fixture.options)["status"], "NO_CHANGE")

    def test_every_step_requires_the_effective_profile_and_both_live_configuration_files(self):
        self.freeze()
        alias = self.demo.root / "other.yaml"
        alias.write_bytes(self.demo.config.read_bytes())
        for action in ("prepare", "seal", "check", "clear"):
            with self.subTest(action=action):
                with patch.dict(os.environ, {"ASSET_DB_CONFIG_PATH": str(alias)}):
                    self.invoke(action, reject=True)
                for file in (self.runtime, self.demo.overrides, self.demo.config):
                    original_bytes = file.read_bytes()
                    try:
                        file.write_bytes(b"APP_ENV=development\n" if file == self.runtime else original_bytes + b"\n")
                        self.invoke(action, reject=True)
                    finally:
                        file.write_bytes(original_bytes)
                self.invoke(action)
                if action == "prepare":
                    self.migrate()
        self.assertFalse(self.gate.exists())

    def test_preserve_frozen_checkpoint_on_old_content_or_physical_drift(self):
        self.freeze()
        self.invoke("prepare")
        self.migrate()
        with closing(sqlite3.connect(self.db)) as db, db:
            before = db.execute("SELECT used_count FROM p_ai_llm_daily_usage").fetchone()[0]
            db.execute("UPDATE p_ai_llm_daily_usage SET used_count = used_count + 1")
        self.invoke("seal", reject=True)
        # Return this isolated fixture to logical equivalence. Once sealed,
        # even a byte-only change is enough to block opening the gate.
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE p_ai_llm_daily_usage SET used_count = ?", (before,))
        self.invoke("seal")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("PRAGMA user_version=7")
            db.execute("PRAGMA user_version=0")
        self.invoke("clear", reject=True)

    def test_cannot_use_another_snapshot_or_another_jobs_interlock(self):
        self.freeze()
        self.invoke("prepare")
        self.migrate()
        self.invoke("seal")
        self.pending.rename(self.state / "original")
        self.pending.mkdir(mode=0o700)
        self.invoke("clear", reject=True)
        self.pending.rmdir()
        (self.state / "original").rename(self.pending)
        snapshot = self.state / "database.sqlite"
        replacement = self.state / "other"
        replacement.write_bytes(snapshot.read_bytes())
        replacement.replace(snapshot)
        self.invoke("check", reject=True)
        self.invoke("clear", reject=True)

    def test_excludes_existing_candidate_history_before_migration(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO p_ref_candidate_release VALUES ('batch','scope')")
        self.freeze()
        self.invoke("prepare", reject=True)
        self.invoke("verify-old", legacy=True)
        self.invoke("clear", legacy=True)
        self.assertFalse(self.gate.exists())
