"""Disposable SQLite rehearsals. Synthetic records have no operational authority."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from backend.app.db.health_identity import FENCES
from backend.app.db.metric_identity import enroll
from backend.app.db.reviewed_admission import read_review
from backend.app.security.machine_policy import MachineError
from backend.tests import test_demo_reset_sqlite as harness


class RegisteredDemoTests(TestCase):
    def setUp(self):
        self.demo = harness.DemoResetTests()
        self.addCleanup(self.demo.doCleanups)
        self.demo.setUp()
        self.demo.reset(0)
        self.demo.commands.clear()
        self.db = self.demo.database
        self.before = self.db.stat().st_ino
        self.search = self.demo.root / "search"
        self.directory = self.demo.root / "identities"
        self.state = self.demo.root / "update"
        for directory in (self.search, self.directory, self.state):
            directory.mkdir(mode=0o700)
        self.marker = self.db.with_name(self.db.name + ".deploying")
        os.environ["DAP_INDICATOR_SEARCH_DIR"] = str(self.search)
        profile = json.loads(self.demo.config.read_text())
        profile["profiles"]["public_demo"]["metric_identity_dir"] = str(self.directory)
        self.demo.config.write_text(json.dumps(profile))
        self.review = {
            "protocol": "indicator-admission/1", "review": "a" * 64, "profile": "public_demo",
            "catalogId": "synthetic", "workloadId": "builder",
            "queryCertificate": "c" * 64, "modelRevision": "d" * 64,
        }
        self.review_file = self.search / "reviewed-admission.json"
        self.write(self.review_file, self.review)
        enroll(self.db, self.directory, "synthetic")
        with self.connect() as db:
            db.execute("INSERT INTO p_admin_user(id,username,password_hash,role) VALUES(23,'builder','disabled','maintainer')")
            db.execute("INSERT INTO p_account_activity VALUES (23,'recent','report','1',1)")
            db.execute("UPDATE p_report_asset SET report_name='edited' WHERE report_pk=1")
            db.execute("UPDATE p_ai_llm_daily_usage SET used_count=7")
            self.uid = db.execute("SELECT metric_id FROM p_machine_metric_id WHERE indicator_pk=1").fetchone()[0]
            self.policy = self.policy_for(db)
        self.policy_file = self.search / "projection.json"
        self.write(self.policy_file, self.policy)
        self.demo.commands.clear()

    @staticmethod
    def write(path, value):
        path.write_text(json.dumps(value))
        path.chmod(0o600)

    @staticmethod
    def policy_for(db):
        policy = dict(catalogId="synthetic", workloadId="builder", revision=1, scopeKey="f" * 64,
                      tables=[], metrics=[])
        for pk, name in db.execute("SELECT asset_id, table_name FROM p_asset_table"):
            fields = db.execute("SELECT DISTINCT field_id,field_name FROM p_asset_field "
                                "JOIN p_indicator_source ON source_field_id=field_id WHERE asset_id=?", (pk,)).fetchall()
            if fields:
                policy["tables"].append(dict(assetId=pk, name=name,
                                             fields=[dict(fieldId=key, name=value) for key, value in fields]))
        for metric_id, pk, *values in db.execute("""
            SELECT m.metric_id, i.indicator_pk, i.indicator_id, i.indicator_name, i.meaning_desc,
                   i.caliber_formula, i.caliber_desc FROM p_indicator_item i
            JOIN p_machine_metric_id m ON i.indicator_pk = m.indicator_pk
        """):
            sources = [dict(assetId=asset, fieldId=field) for asset, field in db.execute(
                "SELECT source_asset_id,source_field_id FROM p_indicator_source WHERE indicator_pk=?", (pk,))]
            attributes = {name: dict(digest=hashlib.sha256(value.encode()).hexdigest(), dependencies=[] if name in ("code", "name") else sources)
                          for name, value in zip(("code", "name", "meaning", "formula", "caliber"), values, strict=True)}
            policy["metrics"].append(dict(metricId=metric_id, sources=sources, attributes=attributes))
        return policy

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            yield db

    def rows(self, name):
        with self.connect() as db:
            return db.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()

    def history(self):
        return {name: self.rows(name) for name in (
            "p_role_permission", "p_role", "p_admin_user", "p_ai_credential", "p_ai_llm_daily_usage",
            "p_machine_metric_generation", "p_machine_metric_id", "p_asset_table", "p_asset_field",
            "p_indicator_item", "p_indicator_source", "p_health_binding", "p_health_receipt",
            "p_governance_todo", "p_governance_todo_event", "p_mapping_reference", "p_code_item",
        )}

    def test_two_resets_keep_every_protected_row_and_same_file(self):
        saved = self.history()
        for _ in range(2):
            self.assertIn("IN_PLACE:", self.demo.reset(0))
            self.assertNotEqual(self.rows("p_report_asset")[0][2], "edited")
            self.assertEqual(self.rows("p_account_activity"), [])
            self.assertEqual(self.history(), saved)
            self.assertEqual(self.db.stat().st_ino, self.before)
        self.assertNotIn("schema_migrate.py", self.demo.commands)
        self.assertNotIn("seed_sqlite.py", self.demo.commands)

    def test_missing_partial_or_untrusted_review_cannot_enable_reset(self):
        invalid = [
            {**self.review, "profile": "other"},
            {**self.review, "review": "AB" * 32},
            {**self.review, "queryCertificate": 1},
            {**self.review, "modelRevision": "unknown"},
            {**self.review, "extra": True},
        ]
        self.assertEqual(read_review(self.search), self.review)
        for value in invalid:
            self.write(self.review_file, value)
            with self.assertRaises(MachineError):
                read_review(self.search)
            self.demo.assert_refused_without_writes("inode-bound metric catalogs")
        self.review_file.write_text('{"review":"' + "a" * 64 + '",' + json.dumps(self.review)[1:])
        self.demo.assert_refused_without_writes("inode-bound metric catalogs")
        self.write(self.review_file, self.review)
        self.review_file.chmod(0o644)
        self.demo.assert_refused_without_writes("inode-bound metric catalogs")
        self.review_file.unlink()
        self.demo.assert_refused_without_writes("inode-bound metric catalogs")

    def test_changed_source_retirement_and_same_name_different_identity_are_refused(self):
        with self.connect() as db:
            db.execute("UPDATE p_indicator_source SET source_field_id=1 WHERE source_pk=1")
        self.demo.assert_refused_without_writes("reviewed metric projection changed")
        with self.connect() as db:
            db.execute("UPDATE p_indicator_source SET source_field_id=? WHERE source_pk=1",
                       (harness.community_seed_plan()["p_indicator_source"]["rows"][0][3],))
            db.execute("UPDATE p_machine_metric_id SET metric_id=? WHERE indicator_pk=1", (str(uuid4()),))
        self.demo.assert_refused_without_writes("reviewed metric projection changed")
        with self.connect() as db:
            db.execute("UPDATE p_machine_metric_id SET metric_id=? WHERE indicator_pk=1", (self.uid,))
        (self.directory / f"retired-{self.uid}").write_text("retired\n")
        self.demo.assert_refused_without_writes("reviewed metric projection changed")

    def test_governance_bound_data_and_history_survive(self):
        with self.connect() as db:
            for ddl in FENCES.values():
                db.execute(ddl)
            db.execute("INSERT INTO p_health_binding VALUES (?,?,?,?,?,?,?,?)",
                       (str(uuid4()), "synthetic", "report", 1, self.rows("p_report_asset")[0][1], None, None, "Y"))
        saved = self.history()
        self.demo.reset(0)
        self.assertEqual(self.rows("p_report_asset")[0][2], "edited")
        self.assertEqual(self.history(), saved)
        self.assertEqual(self.rows("p_account_activity"), [])

    def test_smoke_failure_undo_only_touches_unbound_data(self):
        saved = self.history()

        def fail(command, *, env=None):
            if command == ["smoke"]:
                with self.connect() as db:
                    db.execute("INSERT INTO p_operation_log(module_name,operation_type) VALUES('probe','failed')")
                raise RuntimeError("smoke")
            self.demo.run_command(command, env=env)

        with patch.dict(harness.GLOBALS, {"run_command": fail}):
            self.assertIn("unbound Demo data restored in place", self.demo.reset(1))
        self.assertEqual(self.db.stat().st_ino, self.before)
        self.assertEqual(self.history(), saved)
        self.assertEqual(self.rows("p_report_asset")[0][2], "edited")
        self.assertTrue(self.rows("p_account_activity"))
        self.assertEqual(self.rows("p_operation_log")[-1][4:6], ("probe", "failed"))

    def update(self, action, *, failure=False):
        fd = self.demo.lock.fileno()
        result = subprocess.run([
            "bash", "-c", 'exec 9>&"$1"; shift; exec "$@"', "bash", str(fd),
            sys.executable, str(harness.SCRIPT.with_name("update-sqlite.py")), action,
            "--lock", self.demo.lock.name, "--database", str(self.db), "--state", str(self.state),
        ], pass_fds=(fd,), text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, int(failure), result.stdout + result.stderr)
        if action == "target" and not failure:
            self.assertIn("registered-v1=", result.stdout)
            (self.state / "config.sha256").write_text(result.stdout)

    def test_update_and_code_only_rollback_keep_registration(self):
        original = self.db.read_bytes()
        for steps in (("candidate-state", "clear"), ("candidate-state", "restore", "verify-old", "clear")):
            for action in ("target", "capture", "freeze", *steps):
                self.update(action)
            self.assertEqual(self.db.read_bytes(), original)
            self.assertEqual(self.db.stat().st_ino, self.before)
            self.assertFalse(self.marker.exists())
            self.state = self.state / "next"
            self.state.mkdir(mode=0o700)

    def test_update_refuses_sequence_drift_and_does_not_restore_old_grants(self):
        for action in ("target", "capture", "freeze", "candidate-state"):
            self.update(action)
        with self.connect() as db:
            db.execute("DELETE FROM p_role_permission WHERE role_code='maintainer' AND permission_code='metadata:read'")
        changed = self.history()
        for action in ("restore", "clear"):
            self.update(action, failure=True)
        self.assertEqual(self.history(), changed)
        self.assertTrue(self.marker.exists())

    def test_no_update_checks_registration_without_migration(self):
        guard = """
            set -eu
            exec 9>&"$1"
            DB_PROFILE=public_demo SERVICE=fixture DB_FILE="$2" LOCK_FILE="$3" DEMO_CHECKPOINT_DIR="$4"
            PY="$5" DEMO_HELPERS="$6" OLD_SHA=fixture NEW_SHA=fixture
            source "$DEMO_HELPERS/update-rollback.sh"
            systemctl() { printf 'active\\n'; }
            log() { printf '%s\\n' "$*"; }
            _demo_identity() { [[ "$1" == "$OLD_SHA" ]]; }
            demo_update_guard
        """
        fd = self.demo.lock.fileno()
        args = ["bash", "-c", guard, "bash", str(fd), self.db, self.demo.lock.name, self.state,
                sys.executable, harness.SCRIPT.parent]
        data = self.db.read_bytes()
        result = subprocess.run(args, pass_fds=(fd,), text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("NO_UPDATE: registered catalog", result.stdout)
        self.review_file.unlink()
        result = subprocess.run(args, pass_fds=(fd,), text=True, capture_output=True, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.db.read_bytes(), data)
        self.assertEqual(list(self.state.iterdir()), [])

    def test_bound_catalog_replacement_and_unreviewed_dependencies_are_rejected(self):
        self.policy["tables"][0]["searchable"] = True
        self.write(self.policy_file, self.policy)
        self.demo.assert_refused_without_writes("reviewed metric projection changed")
        self.policy["tables"][0].pop("searchable")
        self.policy["metrics"][0]["attributes"]["formula"]["dependencies"] = []
        self.write(self.policy_file, self.policy)
        self.demo.assert_refused_without_writes("reviewed metric projection changed")
        with self.connect() as db:
            self.write(self.policy_file, self.policy_for(db))
        previous = self.db.rename(self.demo.root / "prior.sqlite")
        self.db.write_bytes(previous.read_bytes())
        self.demo.assert_refused_without_writes("inode-bound metric catalogs")

    def test_writes_after_probe_must_not_be_overwritten_during_reset_recovery(self):
        def fail(command, *, env=None):
            if command == ["smoke"]:
                with self.connect() as db:
                    db.execute("UPDATE p_report_asset SET report_name='concurrent' WHERE report_pk=1")
                raise RuntimeError("smoke")
            self.demo.run_command(command, env=env)

        with patch.dict(harness.GLOBALS, {"run_command": fail}):
            self.assertIn("ROLLBACK: FAIL", self.demo.reset(1))
        self.assertEqual(self.rows("p_report_asset")[0][2], "concurrent")
        self.assertEqual(self.demo.state, "inactive")

    def test_unrelated_writes_leave_failed_update_frozen(self):
        for action in ("target", "capture", "freeze"):
            self.update(action)
        with self.connect() as db:
            db.execute("PRAGMA user_version=7")
        for action in ("candidate-state", "restore", "clear"):
            self.update(action, failure=True)
        with self.connect() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (7,))
        self.assertTrue(self.marker.exists())
