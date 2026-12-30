from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend.app.db.facade import clear_engine_cache
from backend.app.services.ai_credentials import _seal
from deploy.demo.personal_overrides import BaselineError, reconcile

REPO = Path(__file__).resolve().parents[2]
RESTORE = REPO / "deploy" / "demo" / "restore-personal-overrides.py"


class DemoRestorePersonalOverridesTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.database = root / "demo.sqlite"
        config = root / "database.yaml"
        config.write_text(
            f"profiles:\n  public_demo:\n    type: sqlite\n    database: '{self.database.as_posix()}'\n",
            encoding="utf-8",
        )
        self.overrides = root / "personal-overrides.json"
        self.secret = "fixture-only-rag-credential"
        self.env = {
            **os.environ,
            "ASSET_DB_CONFIG_PATH": str(config),
            "ASSET_DB_PROFILE": "public_demo",
            "APP_SECRET_KEY": "fixture-only-root",
        }
        result = self.run_python("backend/scripts/schema_migrate.py", "apply", "--profile", "public_demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        with patch.dict(os.environ, self.env):
            self.envelope = _seal("rag", "http://localhost:18081", self.secret)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT INTO p_ai_credential VALUES ('rag', ?)", (self.envelope,))

    def run_python(self, *args):
        return subprocess.run(
            [sys.executable, *args], cwd=REPO, env=self.env,
            capture_output=True, text=True, timeout=30, check=False,
        )

    def restore(self, override):
        self.overrides.write_text(json.dumps({"rag": override}), encoding="utf-8")
        result = self.run_python(str(RESTORE), "--overrides", str(self.overrides))
        self.assertNotIn(self.secret, result.stdout + result.stderr)
        self.assertNotIn(self.envelope, result.stdout + result.stderr)
        return result

    def stored(self):
        with closing(sqlite3.connect(self.database)) as connection:
            table, = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%code_item'"
            ).fetchone()
            row = connection.execute(
                f'SELECT item_id, item_code, ext_json FROM "{table}" WHERE category_code=?',
                ("RAG_SEARCH_CONFIG",),
            ).fetchone()
        self.assertEqual(row[1], "DEFAULT")
        self.assertNotIn(self.secret, row[2])
        return row[0], json.loads(row[2])

    def test_baseline_cannot_supply_or_redirect_a_stored_credential(self):
        initial = self.stored()
        for payload in (
            {"enabled": True, "serviceUrl": "http://localhost:18082", "retrievalMode": "external"},
            {"credential": None},
        ):
            self.assertNotEqual(0, self.restore(payload).returncode)
            self.assertEqual(initial, self.stored())

    def test_rejects_nonempty_credential_without_writing_it_to_a_baseline_file(self):
        initial = self.stored()
        self.addCleanup(clear_engine_cache)
        # Pass the prohibited field directly to the same validation transaction
        # used by the CLI, so even a synthetic credential stays off disk.
        with patch.dict(os.environ, self.env), self.assertRaisesRegex(BaselineError, "unknown field") as raised:
            reconcile({"rag": {"credential": self.secret, "serviceUrl": "http://localhost:18081"}}, apply=True)
        self.assertNotIn(self.secret, str(raised.exception))
        self.assertNotIn(self.envelope, str(raised.exception))
        self.assertFalse(self.overrides.exists())
        self.assertEqual(initial, self.stored())
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual([(self.envelope,)], db.execute("SELECT ciphertext FROM p_ai_credential").fetchall())

    def test_legacy_override_preserves_omitted_mode_and_is_idempotent(self):
        item_id, _ = self.stored()
        legacy = {
            "enabled": True, "serviceUrl": "http://localhost:18081",
            "strategy": "hybrid", "topK": 5, "timeoutMs": 2000,
        }
        for _ in range(2):
            result = self.restore(legacy)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.stored(), (item_id, legacy))

        runtime = self.run_python("-c", """
from backend.app.services.system_management_service import system_management_service
config = system_management_service.get_rag_search_config_public()
assert config['enabled'] and config['retrievalMode'] == 'external' and config['tokenConfigured']
assert 'token' not in config and 'serviceToken' not in config
""")
        self.assertEqual(runtime.returncode, 0, runtime.stderr)

    def test_retired_hybrid_restore_is_idempotent_and_keeps_independent_strategy(self):
        saved = {"enabled": True, "serviceUrl": "http://localhost:18081", "strategy": "hybrid",
                 "retrievalMode": "hybrid", "topK": 5, "timeoutMs": 2000}
        for enabled in (False, False, True, True):
            result = self.restore({**saved, "enabled": enabled})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Retired Hybrid", result.stderr)
            self.assertEqual({**saved, "enabled": enabled, "retrievalMode": "external" if enabled else "local",
                              "requireIndexProof": True}, self.stored()[1])
        before = self.stored()
        for invalid in ({**saved, "serviceUrl": "http://unsafe.invalid"}, {"requireIndexProof": False}):
            self.assertEqual(1, self.restore(invalid).returncode)
            self.assertEqual(before, self.stored())

    def test_exported_hybrid_proof_matches_an_unchanged_legacy_database(self):
        export = RESTORE.with_name("export-personal-overrides.py")
        database = ("--authorized-database", str(self.database))
        check = (str(RESTORE), *database, "--overrides", str(self.overrides), "--check")
        for mode, enabled in (("hybrid", True), ("hybrid", False), ("external", True)):
            with self.subTest(mode=mode, enabled=enabled):
                saved = {"retrievalMode": mode, "enabled": enabled, "serviceUrl": "http://localhost:18081"}
                with closing(sqlite3.connect(self.database)) as connection:
                    table, = connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%code_item'"
                    ).fetchone()
                    connection.execute(
                        f'UPDATE "{table}" SET ext_json=? WHERE category_code=? AND item_code=?',
                        (json.dumps(saved), "RAG_SEARCH_CONFIG", "DEFAULT"),
                    )
                    connection.commit()
                preview = self.run_python(str(export), *database)
                self.assertEqual(0, preview.returncode, preview.stderr)
                self.assertNotIn(self.secret, preview.stdout + preview.stderr)
                self.assertNotIn(self.envelope, preview.stdout + preview.stderr)
                rag = json.loads(preview.stdout)["rag"]
                self.assertEqual("external" if enabled else "local", rag["retrievalMode"])
                self.assertEqual(mode == "hybrid", rag.get("requireIndexProof", False))
                self.overrides.write_text(preview.stdout, encoding="utf-8")
                result = self.run_python(*check)
                self.assertEqual(0, result.returncode, result.stderr)
                rag["requireIndexProof"] = mode != "hybrid"
                self.overrides.write_text(json.dumps({"rag": rag}), encoding="utf-8")
                self.assertEqual(1, self.run_python(*check).returncode)
                self.assertEqual(saved, self.stored()[1])

    def test_partial_override_preserves_explicit_mode_and_rejects_invalid_input(self):
        result = self.restore({"enabled": True, "retrievalMode": "local", "topK": 9})
        self.assertEqual(result.returncode, 0, result.stderr)
        before = self.stored()
        result = self.restore({"timeoutMs": 3500})
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = (before[0], {**before[1], "timeoutMs": 3500})
        self.assertEqual(self.stored(), expected)

        for invalid in ({"retrievalMode": None}, {"topK": 0}):
            with self.subTest(fields=sorted(invalid)):
                result = self.restore(invalid)
                self.assertEqual(result.returncode, 1)
                self.assertIn("ValidationError", result.stderr)
                self.assertEqual(self.stored(), expected)
