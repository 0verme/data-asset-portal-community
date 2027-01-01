# Copyright 2025 Jearhe
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""CLI contract tests for the schema migration command.

The migration CLI mirrors native backend startup by loading runtime env files
and resolving the explicit database config/profile without a module allowlist.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from backend.app.db.sqlite_adapter import connect  # type: ignore
from backend.app.migrations.schema import initialize  # type: ignore
from backend.scripts.schema_migrate import repository_alembic_head  # type: ignore

BACKEND = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND.parent

PYTHON = sys.executable
MIGRATE = BACKEND / "scripts" / "schema_migrate.py"
MENU_INIT = BACKEND / "scripts" / "init_menu_data.py"


def _run_cli(args, env_extra=None, *, script=MIGRATE):
    env = dict(os.environ)
    env.setdefault("APP_SECRET_KEY", "test-only-migration-secret")
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [PYTHON, str(script), *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


class SchemaMigrateCliContractTests(unittest.TestCase):
    def test_head_reports_repository_alembic_head(self):
        result = _run_cli(["head"])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(repository_alembic_head(), result.stdout.strip())

    def test_fresh_sqlite_baseline_upgrades_to_alembic_head(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "fresh.sqlite"
            config = root / "database.yaml"
            config.write_text(
                "profiles:\n  fresh:\n    type: sqlite\n"
                f"    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            apply = _run_cli(["apply", "--profile", "fresh", "--config", str(config)])
            self.assertEqual(0, apply.returncode, apply.stderr)
            self.assertIn("rbac_seed=inserted:", apply.stdout)
            self.assertIn("menu_seed=inserted:12 total:12", apply.stdout)
            self.assertIn("applied=0001_baseline", apply.stdout)
            self.assertLess(apply.stdout.index("rbac_seed="), apply.stdout.index("menu_seed="))
            self.assertLess(apply.stdout.index("menu_seed="), apply.stdout.index("applied="))

            repeat = _run_cli(["apply", "--profile", "fresh", "--config", str(config)])
            self.assertEqual(0, repeat.returncode, repeat.stderr)
            self.assertIn("menu_seed=inserted:0 total:12", repeat.stdout)

            legacy_wrapper = _run_cli(
                ["--profile", "fresh", "--config", str(config)],
                script=MENU_INIT,
            )
            self.assertEqual(0, legacy_wrapper.returncode, legacy_wrapper.stderr)
            self.assertIn("menu_seed=inserted:0 total:12", legacy_wrapper.stdout)

            status = _run_cli(["status", "--profile", "fresh", "--config", str(config)])
            self.assertEqual(0, status.returncode, status.stderr)
            self.assertIn(f"revision={repository_alembic_head()}", status.stdout)
            connection = sqlite3.connect(database)
            try:
                row = connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='index' "
                    "AND name='idx_p_asset_table_filter'"
                ).fetchone()
                semantic_index = connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='index' "
                    "AND name='idx_p_indicator_semantic_ref'"
                ).fetchone()
                indicator_columns = {
                    item[1] for item in connection.execute("PRAGMA table_info(p_indicator_item)")
                }
                upstream_db_type = connection.execute(
                    "SELECT item_code, item_value FROM p_code_item "
                    "WHERE category_code = 'UPSTREAM_DB_TYPE' ORDER BY display_order"
                ).fetchall()
                upstream_dept = connection.execute(
                    "SELECT item_code, item_value FROM p_code_item "
                    "WHERE category_code = 'UPSTREAM_DEPT' ORDER BY display_order"
                ).fetchall()
                menus = connection.execute(
                    "SELECT menu_code FROM p_menu ORDER BY display_order"
                ).fetchall()
                quota_category = connection.execute(
                    "SELECT category_name, is_active FROM p_code_category "
                    "WHERE category_code = 'AI_LLM_QUOTA_CONFIG'"
                ).fetchall()
                quota_item = connection.execute(
                    "SELECT item_code, item_value, is_active FROM p_code_item "
                    "WHERE category_code = 'AI_LLM_QUOTA_CONFIG'"
                ).fetchall()
                quota_usage = connection.execute(
                    "SELECT scope_key, used_count FROM p_ai_llm_daily_usage"
                ).fetchall()
            finally:
                connection.close()
            self.assertEqual(("idx_p_asset_table_filter",), row)
            self.assertEqual(("idx_p_indicator_semantic_ref",), semantic_index)
            self.assertEqual(12, len(menus))
            self.assertEqual([("AI 问答配置", "N")], quota_category)
            self.assertEqual([("AI_LLM_DAILY_LIMIT", "50", "N")], quota_item)
            self.assertEqual([("GLOBAL", 0)], quota_usage)
            self.assertTrue(
                {
                    "source_asset_id",
                    "result_field_id",
                    "aggregation_code",
                    "semantic_state",
                } <= indicator_columns
            )
            self.assertIn(("POSTGRESQL", "PostgreSQL"), upstream_db_type)
            self.assertEqual([], upstream_dept)

            # Retail department options remain available through the explicit
            # Community Demo seed, not through ordinary profile migration.
            from demo.seed_sqlite import seed as seed_community_demo

            seed_community_demo(database.resolve())
            connection = sqlite3.connect(database)
            try:
                demo_departments = connection.execute(
                    "SELECT item_code, item_value FROM p_code_item "
                    "WHERE category_code = 'UPSTREAM_DEPT' ORDER BY display_order"
                ).fetchall()
            finally:
                connection.close()
            self.assertEqual(
                [
                    ("PRODUCT_OPERATIONS", "商品运营部"),
                    ("MEMBER_OPERATIONS", "会员运营部"),
                    ("TRADE_OPERATIONS", "交易运营部"),
                    ("STORE_OPERATIONS", "门店运营部"),
                    ("SUPPLY_CHAIN", "供应链部"),
                    ("MARKETING", "市场营销部"),
                    ("FULFILLMENT", "履约运营部"),
                    ("CUSTOMER_SERVICE", "客户服务部"),
                ],
                demo_departments,
            )

    def test_upstream_interval_upgrade_preserves_fixed_times_and_resumes_after_partial_ddl(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        database = root / "upstream.sqlite"
        config = root / "database.yaml"
        config.write_text(f"profiles:\n  test:\n    type: sqlite\n    database: {database.as_posix()}\n")
        options = ["--profile", "test", "--config", str(config)]
        previous = "0033_ai_credentials"
        profile = {"type": "sqlite", "database": str(database)}
        with closing(connect(profile)) as db:
            initialize(db, profile, "sqlite", initial_revision=previous)
            db.executescript("""
                ALTER TABLE dwp.p_upstream_system DROP COLUMN unload_interval_minutes;
                ALTER TABLE dwp.p_upstream_system DROP COLUMN unload_start_time;
                ALTER TABLE dwp.p_upstream_system DROP COLUMN unload_end_time;
                INSERT INTO dwp.p_upstream_system
                    (system_pk, system_id, system_abbr, system_name, db_type, host_name, unload_count)
                    VALUES (7, 'old', 'OLD', 'Old', 'PostgreSQL', 'fixture.invalid', 3);
                INSERT INTO dwp.p_upstream_unload_time (time_pk, system_pk, unload_time) VALUES
                    (1, 7, '00:15'), (2, 7, '00:30'), (3, 7, '00:45');
            """)
        for command in ("plan", "apply", "apply", "verify"):
            result = _run_cli([command, *options])
            self.assertEqual(0, result.returncode, result.stderr)
        with closing(sqlite3.connect(database)) as db:
            self.assertEqual((None, None, None, 3), db.execute(
                "SELECT unload_interval_minutes, unload_start_time, unload_end_time, unload_count "
                "FROM p_upstream_system"
            ).fetchone())
            # Existing fixed-time readers keep their original join after the forward upgrade.
            self.assertEqual([("old", "00:15"), ("old", "00:30"), ("old", "00:45")], db.execute(
                "SELECT s.system_id, t.unload_time FROM p_upstream_system s "
                "JOIN p_upstream_unload_time t ON s.system_pk=t.system_pk ORDER BY t.unload_time"
            ).fetchall())
            db.executescript("""
                UPDATE alembic_version SET version_num = '0033_ai_credentials';
                ALTER TABLE p_upstream_system DROP COLUMN unload_interval_minutes;
                ALTER TABLE p_upstream_system DROP COLUMN unload_end_time;
                ALTER TABLE p_upstream_system ADD COLUMN unload_end_time TEXT NOT NULL DEFAULT '22:00';
            """)
        failed = _run_cli(["apply", *options])
        self.assertNotEqual(0, failed.returncode)
        self.assertIn("Incompatible p_upstream_system.unload_end_time", failed.stderr)
        with closing(sqlite3.connect(database)) as db:
            self.assertEqual((previous,), db.execute("SELECT version_num FROM alembic_version").fetchone())
            columns = {row[1] for row in db.execute("PRAGMA table_info(p_upstream_system)")}
            self.assertNotIn("unload_interval_minutes", columns)
            db.execute("ALTER TABLE p_upstream_system DROP COLUMN unload_end_time")
        for command in ("apply", "verify"):
            result = _run_cli([command, *options])
            self.assertEqual(0, result.returncode, result.stderr)

    def test_ai_credentials_upgrade_starts_empty_and_preserves_opaque_values_on_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "credentials.sqlite"
            config = Path(directory) / "database.yaml"
            config.write_text(
                f"profiles:\n  test:\n    type: sqlite\n    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            options = ["--profile", "test", "--config", str(config)]
            previous = "0032_account_activity"
            profile = {"type": "sqlite", "database": str(database)}
            with closing(connect(profile)) as db:
                initialize(db, profile, "sqlite", initial_revision=previous)
                db.executescript("""
                    DROP TABLE dwp.p_ai_credential;
                    INSERT INTO dwp.p_account_activity VALUES (43, 'saved', 'dwm', '1', 7);
                """)
            first = _run_cli(["apply", *options])
            self.assertEqual(0, first.returncode, first.stderr)
            rows = [("llm", "synthetic-" * 600), ("rag", "synthetic")]
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual([], db.execute("SELECT * FROM p_ai_credential").fetchall())
                db.executemany("INSERT INTO p_ai_credential VALUES (?, ?)", rows)
                db.execute("UPDATE alembic_version SET version_num = ?", (previous,))
                db.commit()
            for command in ("apply", "apply", "verify"):
                result = _run_cli([command, *options])
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertNotIn("synthetic", result.stdout + result.stderr)
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual(rows, db.execute("SELECT * FROM p_ai_credential ORDER BY kind").fetchall())
                self.assertEqual((7,), db.execute("SELECT sequence_no FROM p_account_activity").fetchone())
                db.executescript("""
                    UPDATE alembic_version SET version_num = '0032_account_activity';
                    ALTER TABLE p_ai_credential ADD COLUMN unexpected TEXT;
                """)
            failed = _run_cli(["apply", *options])
            self.assertNotEqual(0, failed.returncode)
            self.assertIn("p_ai_credential", failed.stderr)
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual((previous,), db.execute("SELECT version_num FROM alembic_version").fetchone())

    def test_account_upgrade_preserves_users_versions_and_existing_activity_on_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "account.sqlite"
            config = Path(directory) / "database.yaml"
            config.write_text(
                f"profiles:\n  accounts:\n    type: sqlite\n    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            options = ["--profile", "accounts", "--config", str(config)]
            previous = "0031_health_reports"
            profile = {"type": "sqlite", "database": str(database)}
            with closing(connect(profile)) as db:
                initialize(db, profile, "sqlite", initial_revision=previous)
                db.executescript("""
                    DROP TABLE dwp.p_ai_credential;
                    DROP TABLE dwp.p_account_activity;
                    ALTER TABLE dwp.p_admin_user DROP COLUMN session_version;
                    INSERT INTO dwp.p_admin_user (id, username, password_hash)
                        VALUES (43, 'alice', 'synthetic'), (44, 'bob', 'synthetic');
                """)
            first = _run_cli(["apply", *options])
            self.assertEqual(0, first.returncode, first.stderr)
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual([("alice", 0), ("bob", 0)], db.execute(
                    "SELECT username, session_version FROM p_admin_user ORDER BY id"
                ).fetchall())
                db.executescript("""
                    UPDATE p_admin_user SET session_version = 3 WHERE id = 43;
                    INSERT INTO p_account_activity VALUES
                        (43, 'recent', 'dwm', '9007199254740993', 1),
                        (43, 'saved', 'dwm', '9007199254740993', 2),
                        (44, 'saved', 'dwm', '9007199254740993', 1),
                        (44, 'seen', 'todo', 't1', 8);
                """)
                # Both physical changes completed, but an interruption left the old ledger.
                db.execute("UPDATE alembic_version SET version_num = ?", (previous,))
                db.commit()
            for command in ("apply", "apply", "verify"):
                result = _run_cli([command, *options])
                self.assertEqual(0, result.returncode, result.stderr)
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual(("0039_ref_source_page",), db.execute(
                    "SELECT version_num FROM alembic_version"
                ).fetchone())
                self.assertEqual([(3,), (0,)], db.execute(
                    "SELECT session_version FROM p_admin_user ORDER BY id"
                ).fetchall())
                self.assertEqual([(43, 2, 3), (44, 2, 9)], db.execute(
                    "SELECT user_id, COUNT(*), SUM(sequence_no) FROM p_account_activity GROUP BY user_id ORDER BY user_id"
                ).fetchall())
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("INSERT INTO p_account_activity VALUES (43, 'saved', 'dwm', '9007199254740993', 9)")

    def test_account_upgrade_checks_incompatible_partial_state_before_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "account.sqlite"
            config = Path(directory) / "database.yaml"
            config.write_text(
                f"profiles:\n  accounts:\n    type: sqlite\n    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            options = ["--profile", "accounts", "--config", str(config)]
            previous = "0031_health_reports"
            profile = {"type": "sqlite", "database": str(database)}
            with closing(connect(profile)) as db:
                initialize(db, profile, "sqlite", initial_revision=previous)
                db.executescript("""
                    DROP TABLE dwp.p_ai_credential;
                    DROP TABLE dwp.p_account_activity;
                    ALTER TABLE dwp.p_admin_user DROP COLUMN session_version;
                    ALTER TABLE dwp.p_admin_user ADD COLUMN session_version INTEGER NOT NULL DEFAULT 1;
                """)
            failed = _run_cli(["apply", *options])
            self.assertNotEqual(0, failed.returncode)
            self.assertIn("Incompatible p_admin_user.session_version", failed.stderr)
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual((previous,), db.execute("SELECT version_num FROM alembic_version").fetchone())
                self.assertFalse(db.execute("PRAGMA table_info(p_account_activity)").fetchall())
                db.executescript("""
                    ALTER TABLE p_admin_user DROP COLUMN session_version;
                    CREATE TABLE p_account_activity (user_id BIGINT PRIMARY KEY);
                """)
            failed = _run_cli(["apply", *options])
            self.assertNotEqual(0, failed.returncode)
            self.assertIn("p_account_activity", failed.stderr)
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual((previous,), db.execute("SELECT version_num FROM alembic_version").fetchone())
                self.assertNotIn("session_version", [r[1] for r in db.execute("PRAGMA table_info(p_admin_user)")])

    def test_todo_upgrade_resumes_after_interruption_and_preserves_existing_data(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "tasks.sqlite"
            config = Path(directory) / "database.yaml"
            config.write_text(
                f"profiles:\n  tasks:\n    type: sqlite\n    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            options = ["--profile", "tasks", "--config", str(config)]
            profile = {"type": "sqlite", "database": str(database)}
            previous = "0026_asset_field_lookup"
            with closing(connect(profile)) as db:
                initialize(db, profile, "sqlite", initial_revision=previous)
                # Reconstruct the 0026 schema and occupy the new menu's preferred id.
                db.executescript("""
                    DROP TABLE dwp.p_governance_todo_asset;
                    DROP TABLE dwp.p_governance_todo_event;
                    DROP TABLE dwp.p_governance_todo;
                    INSERT INTO dwp.p_menu (menu_id, menu_code, menu_name)
                        VALUES (12, 'local', 'Local');
                """)
            upgraded = _run_cli(["apply", *options])
            self.assertEqual(0, upgraded.returncode, upgraded.stderr)
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual(("Local",), db.execute(
                    "SELECT menu_name FROM p_menu WHERE menu_id = 12"
                ).fetchone())
                self.assertEqual(1, db.execute(
                    "SELECT COUNT(*) FROM p_menu WHERE menu_code = 'governanceTodos'"
                ).fetchone()[0])
                self.assertEqual([("governance_todo:read",), ("governance_todo:write",)], db.execute(
                    "SELECT permission_code FROM p_role_permission WHERE role_code = 'maintainer' "
                    "AND permission_code LIKE 'governance_todo:%' ORDER BY permission_code"
                ).fetchall())
                db.executescript("""
                    INSERT INTO p_governance_todo VALUES (
                        'task', 'Example', '', 'medium', NULL, NULL, '', '', 'manual', 'pending',
                        'N', 1, 'member', 'member', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                    );
                    INSERT INTO p_governance_todo_event VALUES
                        ('task', 1, 'create', 'member', '', '{}', CURRENT_TIMESTAMP);
                    DROP INDEX idx_todo_mine;
                    CREATE INDEX idx_todo_mine ON p_governance_todo (is_deleted);
                    DROP TABLE p_governance_todo_asset;
                """)
                db.execute("UPDATE alembic_version SET version_num = ?", (previous,))
                db.commit()

            failed = _run_cli(["apply", *options])
            self.assertNotEqual(0, failed.returncode)
            self.assertIn("Incompatible governance index idx_todo_mine", failed.stderr)
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual((previous,), db.execute("SELECT version_num FROM alembic_version").fetchone())
                db.execute("DROP INDEX idx_todo_mine")
                db.execute("""
                    CREATE TABLE p_governance_todo_asset (
                        todo_id VARCHAR(36) NOT NULL, asset_type VARCHAR(16) NOT NULL,
                        asset_pk INTEGER NOT NULL, active VARCHAR(1) NOT NULL,
                        PRIMARY KEY (todo_id, asset_type, asset_pk)
                    )
                """)
            orphan = _run_cli(["apply", *options])
            self.assertNotEqual(0, orphan.returncode)
            self.assertIn("Incompatible governance references p_governance_todo_asset", orphan.stderr)
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual((previous,), db.execute("SELECT version_num FROM alembic_version").fetchone())
                db.execute("DROP TABLE p_governance_todo_asset")
            for command in ("apply", "apply", "verify"):
                result = _run_cli([command, *options])
                self.assertEqual(0, result.returncode, result.stderr)
            with closing(sqlite3.connect(database)) as db:
                db.execute("PRAGMA foreign_keys = ON")
                self.assertEqual([("task", 1)], db.execute(
                    "SELECT todo_id, row_version FROM p_governance_todo_event"
                ).fetchall())
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("DELETE FROM p_governance_todo WHERE todo_id = 'task'")
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("INSERT INTO p_governance_todo_asset VALUES ('missing', 'table', 9, 'Y')")

    def test_health_upgrade_recovers_partial_install_and_preserves_todos(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "health.sqlite"
            backup = Path(directory) / "before.sqlite"
            config = Path(directory) / "database.yaml"
            config.write_text(
                f"profiles:\n  test:\n    type: sqlite\n    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            options = ["--profile", "test", "--config", str(config)]
            profile = {"type": "sqlite", "database": str(database)}
            previous = "0030_catalog_write_capacity"
            with closing(connect(profile)) as db:
                initialize(db, profile, "sqlite", initial_revision=previous)
                db.executescript("""
                    DROP TABLE dwp.p_ai_credential;
                    DROP TABLE dwp.p_account_activity;
                    ALTER TABLE dwp.p_admin_user DROP COLUMN session_version;
                    DROP TABLE dwp.p_health_receipt;
                    DROP TABLE dwp.p_health_tracking;
                    DROP TABLE dwp.p_health_finding;
                    DROP TABLE dwp.p_health_report;
                    DROP TABLE dwp.p_health_binding;
                    INSERT INTO dwp.p_governance_todo VALUES (
                        'task', 'Example', '', 'medium', NULL, NULL, '', '', 'manual', 'pending',
                        'N', 1, 'member', 'member', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                    );
                """)
            with closing(sqlite3.connect(database)) as db, closing(sqlite3.connect(backup)) as snapshot:
                db.backup(snapshot)

            for command in ("plan", "apply", "verify"):
                result = _run_cli([command, *options])
                self.assertEqual(0, result.returncode, result.stderr)
            with closing(sqlite3.connect(database)) as db:
                db.executescript("""
                    PRAGMA foreign_keys = ON;
                    INSERT INTO p_health_binding VALUES ('a', 'c', 'table', 1, 't', NULL, NULL, 'Y');
                    INSERT INTO p_health_report VALUES (
                        'r', 'c', 's', 'ai', 1, 'Demo', '', '{}', CURRENT_TIMESTAMP
                    );
                    INSERT INTO p_health_finding
                        SELECT report_id, 1, 'a', 'owner', 'f', '{}', '', checked_at FROM p_health_report;
                    INSERT INTO p_health_tracking VALUES ('f', 'task', 'a', 'r', CURRENT_TIMESTAMP);
                    DROP TABLE p_health_receipt;
                    DROP INDEX idx_health_subject;
                    DROP INDEX idx_health_checked;
                    CREATE INDEX idx_health_checked ON p_health_report (title);
                """)
                db.execute("UPDATE alembic_version SET version_num = ?", (previous,))
                db.commit()
            conflict = _run_cli(["apply", *options])
            self.assertNotEqual(0, conflict.returncode)
            self.assertIn("Incompatible governance index idx_health_checked", conflict.stderr)
            with closing(sqlite3.connect(database)) as db:
                self.assertEqual((previous,), db.execute("SELECT version_num FROM alembic_version").fetchone())
                self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name = 'p_health_receipt'").fetchone())
                db.execute("DROP INDEX idx_health_checked")

            for command in ("apply", "apply", "verify"):
                result = _run_cli([command, *options])
                self.assertEqual(0, result.returncode, result.stderr)
            with closing(sqlite3.connect(database)) as db:
                db.execute("PRAGMA foreign_keys = ON")
                self.assertEqual([("f", "task")], db.execute("SELECT finding_key, todo_id FROM p_health_tracking").fetchall())
                latest = ("SELECT report_id, checked_at FROM p_health_finding WHERE finding_key=? "
                          "ORDER BY checked_at DESC, report_id DESC LIMIT 1")
                plan = " ".join(row[-1] for row in db.execute("EXPLAIN QUERY PLAN " + latest, ("f",)))
                self.assertIn("COVERING INDEX idx_health_finding", plan)
                self.assertNotIn("TEMP B-TREE", plan)
                self.assertEqual(db.execute("SELECT report_id, checked_at FROM p_health_report").fetchone(),
                                 db.execute(latest, ("f",)).fetchone())
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("INSERT INTO p_health_finding VALUES ('r', 2, 'a', 'owner', 'f', '{}', '', NULL)")
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("INSERT INTO p_health_tracking VALUES ('g', 'task', 'a', 'r', CURRENT_TIMESTAMP)")
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("DELETE FROM p_governance_todo WHERE todo_id = 'task'")
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("DELETE FROM p_health_binding WHERE binding_id = 'a'")
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("INSERT INTO p_health_receipt VALUES ('k', 'hash', 'missing', '{}', CURRENT_TIMESTAMP)")
                db.execute("INSERT INTO p_health_receipt VALUES ('k', 'hash', 'r', '{}', CURRENT_TIMESTAMP)")
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("INSERT INTO p_health_receipt VALUES ('k', 'other', 'r', '{}', CURRENT_TIMESTAMP)")

            with closing(sqlite3.connect(backup)) as snapshot, closing(sqlite3.connect(":memory:")) as restored:
                snapshot.backup(restored)
                self.assertEqual((previous,), restored.execute("SELECT version_num FROM alembic_version").fetchone())
                self.assertEqual(("Example",), restored.execute("SELECT title FROM p_governance_todo").fetchone())
                self.assertFalse(restored.execute("SELECT name FROM sqlite_master WHERE name LIKE 'p_health_%'").fetchall())

    def test_verify_accepts_only_the_known_sqlite_0017_types_at_head(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "historical.sqlite"
            config = root / "database.yaml"
            config.write_text(
                "profiles:\n  fixture:\n    type: sqlite\n"
                f"    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            profile_args = ["--profile", "fixture", "--config", str(config)]
            sqlite_config = {"type": "sqlite", "database": str(database)}
            with closing(connect(sqlite_config)) as connection:
                initialize(connection, sqlite_config, "sqlite")
                # Let the actual 0017 revision take its missing-table branch.
                connection.execute("DROP TABLE dwp.p_indicator_source")
                connection.commit()
            alembic = subprocess.run(
                [PYTHON, "-m", "alembic", "-c", str(BACKEND / "alembic.ini"),
                 "-x", "profile=fixture", "upgrade", "0017_indicator_source_lineage"],
                cwd=REPO_ROOT,
                env={**os.environ, "ASSET_DB_CONFIG_PATH": str(config)},
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertEqual(0, alembic.returncode, alembic.stderr)
            before_head = _run_cli(["verify", *profile_args])
            self.assertEqual(1, before_head.returncode, before_head.stderr)
            self.assertIn("actual: 'DATETIME'", before_head.stderr)
            self.assertNotIn("compatibility=", before_head.stdout)

            applied = _run_cli(["apply", *profile_args])
            self.assertEqual(0, applied.returncode, applied.stderr)
            with closing(sqlite3.connect(database)) as connection:
                connection.execute(
                    "INSERT INTO p_indicator_source "
                    "(source_pk, indicator_pk, created_by, created_at, is_deleted) "
                    "VALUES (8, 9, '合成来源', '2026-12-07 08:09:10.123456', 'Y')"
                )
                connection.commit()
                before_verify = database.read_bytes()
                verified = _run_cli(["verify", *profile_args])
                self.assertEqual(0, verified.returncode, verified.stderr)
                self.assertEqual(
                    [f"verify=ok revision={repository_alembic_head()}",
                     "compatibility=sqlite_0017_indicator_source_types"],
                    verified.stdout.splitlines(),
                )
                self.assertEqual(before_verify, database.read_bytes())

                # Enrollment installs an additional source index. It must not
                # silently widen the historical exception for 0017.
                from backend.app.db.metric_identity import enroll

                registered = root / "registered.sqlite"
                control = root / "control"
                control.mkdir(mode=0o700)
                with closing(sqlite3.connect(registered)) as copy:
                    connection.backup(copy)
                enroll(registered, control, "history")
                profile = root / "registered.yaml"
                profile.write_text(
                    "profiles:\n  registered:\n    type: sqlite\n"
                    f"    database: {registered.as_posix()}\n    metric_identity_dir: {control.as_posix()}\n",
                    encoding="utf-8",
                )
                rejected = _run_cli(["verify", "--profile", "registered", "--config", str(profile)])
                self.assertEqual(1, rejected.returncode, rejected.stderr)
                self.assertIn("type drift", rejected.stderr)
                self.assertNotIn("unexpected application table", rejected.stderr)
                self.assertNotIn("compatibility=", rejected.stdout)

                ddl, index, lookup = (
                    connection.execute("SELECT sql FROM sqlite_schema WHERE name = ?", (name,)).fetchone()[0]
                    for name in ("p_indicator_source", "idx_p_indicator_source_lookup", "idx_p_indicator_source_field")
                )
                connection.execute("DROP INDEX idx_p_indicator_source_field")
                connection.execute(
                    "CREATE INDEX LegacyPair ON p_indicator_source (source_asset_id,source_field_id,indicator_pk)"
                )
                connection.commit()
                adopted = _run_cli(["verify", *profile_args])
                self.assertEqual(0, adopted.returncode, adopted.stderr)
                self.assertEqual(verified.stdout, adopted.stdout)
                connection.execute("CREATE INDEX extra ON p_indicator_source (source_order)")
                connection.commit()
                rejected = _run_cli(["verify", *profile_args])
                self.assertEqual(1, rejected.returncode, rejected.stderr)
                self.assertIn("type drift", rejected.stderr)

                for changed_ddl, changed_index, error in (
                    (ddl.replace("DATETIME", "DATE", 1), index, "actual: 'DATE'"),
                    (ddl.replace("DATETIME", "DATETIME BLOB", 1), index, "type drift"),
                    (ddl.replace("VARCHAR(64)", "VARCHAR(63)", 1), index, "actual: 'VARCHAR(63)'"),
                    (ddl.replace("DEFAULT 'N'", "DEFAULT 'Y'", 1), index, "default drift"),
                    (ddl + " WITHOUT ROWID", index, "type drift"),
                    (ddl, index.replace("is_deleted", "is_deleted COLLATE NOCASE"), "type drift"),
                    (ddl, None, "missing index"),
                ):
                    with self.subTest(ddl=changed_ddl, index=changed_index):
                        connection.execute("DROP TABLE p_indicator_source")
                        connection.execute(changed_ddl)
                        connection.execute(lookup)
                        if changed_index is not None:
                            connection.execute(changed_index)
                        connection.commit()
                        rejected = _run_cli(["verify", *profile_args])
                        self.assertEqual(1, rejected.returncode, rejected.stderr)
                        self.assertIn(error, rejected.stderr)
                        self.assertNotIn("compatibility=", rejected.stdout)

                # Recreate the exact historical shape without a ledger to exercise adoption.
                connection.execute(index)
                connection.execute("DROP TABLE alembic_version")
                connection.commit()
                for args in (["verify"], ["baseline", "--dry-run"], ["baseline"]):
                    rejected = _run_cli([*args, *profile_args])
                    self.assertEqual(1, rejected.returncode, rejected.stderr)
                    self.assertIn("actual: 'DATETIME'", rejected.stderr)
                self.assertIsNone(connection.execute(
                    "SELECT 1 FROM sqlite_schema WHERE name='alembic_version'"
                ).fetchone())

    def test_0015_preserves_a_custom_limit_and_current_usage_on_reapply(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "custom-quota.sqlite"
            config = root / "database.yaml"
            config.write_text(
                "profiles:\n  quota:\n    type: sqlite\n"
                f"    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            initial = _run_cli(["apply", "--profile", "quota", "--config", str(config)])
            self.assertEqual(0, initial.returncode, initial.stderr)
            connection = sqlite3.connect(database)
            try:
                connection.execute(
                    "UPDATE p_code_item SET item_value = '73' "
                    "WHERE item_code = 'AI_LLM_DAILY_LIMIT'"
                )
                connection.execute(
                    "UPDATE p_ai_llm_daily_usage SET business_date = '2026-11-07', used_count = 12 "
                    "WHERE scope_key = 'GLOBAL'"
                )
                connection.execute(
                    "UPDATE alembic_version SET version_num = '0014_rag_search_config'"
                )
                connection.commit()
            finally:
                connection.close()

            applied = _run_cli(["apply", "--profile", "quota", "--config", str(config)])
            self.assertEqual(0, applied.returncode, applied.stderr)
            connection = sqlite3.connect(database)
            try:
                limit = connection.execute(
                    "SELECT item_value FROM p_code_item WHERE item_code = 'AI_LLM_DAILY_LIMIT'"
                ).fetchone()
                usage = connection.execute(
                    "SELECT business_date, used_count FROM p_ai_llm_daily_usage WHERE scope_key = 'GLOBAL'"
                ).fetchone()
                revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
            finally:
                connection.close()
            self.assertEqual(("73",), limit)
            self.assertEqual(("2026-11-07", 12), usage)
            self.assertEqual((repository_alembic_head(),), revision)

    def test_0015_rejects_noncanonical_existing_usage_date_without_advancing_ledger(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "invalid-quota-date.sqlite"
            config = root / "database.yaml"
            config.write_text(
                "profiles:\n  quota:\n    type: sqlite\n"
                f"    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            initial = _run_cli(["apply", "--profile", "quota", "--config", str(config)])
            self.assertEqual(0, initial.returncode, initial.stderr)
            connection = sqlite3.connect(database)
            try:
                connection.execute(
                    "UPDATE p_ai_llm_daily_usage SET business_date = '20261107' "
                    "WHERE scope_key = 'GLOBAL'"
                )
                connection.execute(
                    "UPDATE alembic_version SET version_num = '0014_rag_search_config'"
                )
                connection.commit()
            finally:
                connection.close()

            failed = _run_cli(["apply", "--profile", "quota", "--config", str(config)])
            self.assertNotEqual(0, failed.returncode)
            self.assertIn("usage row is invalid", failed.stderr)
            connection = sqlite3.connect(database)
            try:
                revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()
                stored_date = connection.execute(
                    "SELECT business_date FROM p_ai_llm_daily_usage WHERE scope_key = 'GLOBAL'"
                ).fetchone()
            finally:
                connection.close()
            self.assertEqual(("0014_rag_search_config",), revision)
            self.assertEqual(("20261107",), stored_date)

    def test_mismatched_existing_filter_index_fails_without_advancing_ledger(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "partial-filter-index.sqlite"
            config = root / "database.yaml"
            config.write_text(
                "profiles:\n  partial:\n    type: sqlite\n"
                f"    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            initial = _run_cli(["apply", "--profile", "partial", "--config", str(config)])
            self.assertEqual(0, initial.returncode, initial.stderr)

            connection = sqlite3.connect(database)
            try:
                connection.execute(
                    "UPDATE alembic_version SET version_num = '0001_baseline'"
                )
                connection.execute("DROP INDEX idx_p_asset_table_filter")
                connection.execute(
                    "CREATE INDEX idx_p_asset_table_filter "
                    "ON p_asset_table(domain_code, layer_code)"
                )
                connection.commit()
            finally:
                connection.close()

            failed = _run_cli(["apply", "--profile", "partial", "--config", str(config)])
            self.assertNotEqual(0, failed.returncode)
            self.assertIn("exists with an unexpected definition", failed.stderr)

            connection = sqlite3.connect(database)
            try:
                revision = connection.execute(
                    "SELECT version_num FROM alembic_version"
                ).fetchone()
            finally:
                connection.close()
            self.assertEqual(("0001_baseline",), revision)

    def test_unknown_ledger_revision_fails_closed_for_status_and_apply(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "unknown-revision.sqlite"
            config = root / "database.yaml"
            config.write_text(
                "profiles:\n  unknown:\n    type: sqlite\n"
                f"    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            initial = _run_cli(["apply", "--profile", "unknown", "--config", str(config)])
            self.assertEqual(0, initial.returncode, initial.stderr)

            connection = sqlite3.connect(database)
            try:
                connection.execute(
                    "UPDATE alembic_version SET version_num = 'legacy_unknown'"
                )
                connection.commit()
            finally:
                connection.close()

            for command in ("status", "apply"):
                with self.subTest(command=command):
                    result = _run_cli(
                        [command, "--profile", "unknown", "--config", str(config)]
                    )
                    self.assertNotEqual(0, result.returncode)
                    self.assertIn("not known to this repository", result.stderr)

            connection = sqlite3.connect(database)
            try:
                self.assertEqual(
                    ("legacy_unknown",),
                    connection.execute("SELECT version_num FROM alembic_version").fetchone(),
                )
            finally:
                connection.close()

    def test_plan_lists_pending_revisions_in_upgrade_order(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "plan.sqlite"
            config = root / "database.yaml"
            config.write_text(
                "profiles:\n  plan:\n    type: sqlite\n"
                f"    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            initial = _run_cli(["apply", "--profile", "plan", "--config", str(config)])
            self.assertEqual(0, initial.returncode, initial.stderr)
            connection = sqlite3.connect(database)
            try:
                connection.execute(
                    "UPDATE alembic_version SET version_num = '0005_rbac_persistence'"
                )
                connection.commit()
            finally:
                connection.close()

            plan = _run_cli(["plan", "--profile", "plan", "--config", str(config)])
            self.assertEqual(0, plan.returncode, plan.stderr)
            revisions = plan.stdout.splitlines()
            expected = [
                "0006_field_mapping_upstream_id",
                "0007_binary_status_contract",
                "0008_indicator_semantic_contract",
                "0009_upstream_option_contract",
                "0010_field_mapping_identity",
            ]
            positions = [revisions.index(revision) for revision in expected]
            self.assertEqual(sorted(positions), positions)
            self.assertNotIn("0005_rbac_persistence", revisions)

    def test_apply_menu_seed_failure_exits_nonzero_without_success_revision_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "menu-seed-failure.sqlite"
            config = root / "database.yaml"
            config.write_text(
                "profiles:\n  menu_failure:\n    type: sqlite\n"
                f"    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            initial = _run_cli(["apply", "--profile", "menu_failure", "--config", str(config)])
            self.assertEqual(0, initial.returncode, initial.stderr)

            connection = sqlite3.connect(database)
            try:
                connection.execute(
                    "DELETE FROM p_menu WHERE menu_code IN ('report', 'apiAsset')"
                )
                connection.execute(
                    "CREATE TRIGGER fail_menu_seed BEFORE INSERT ON p_menu "
                    "WHEN NEW.menu_code = 'apiAsset' BEGIN "
                    "SELECT RAISE(ABORT, 'injected menu seed failure'); END"
                )
                connection.commit()
            finally:
                connection.close()

            failed = _run_cli(
                ["apply", "--profile", "menu_failure", "--config", str(config)]
            )
            self.assertNotEqual(0, failed.returncode)
            self.assertIn("schema migration failed", failed.stderr)
            self.assertNotIn("menu_seed=", failed.stdout)
            self.assertNotIn("applied=", failed.stdout)

            connection = sqlite3.connect(database)
            try:
                menu_codes = {
                    row[0] for row in connection.execute("SELECT menu_code FROM p_menu")
                }
            finally:
                connection.close()
            self.assertEqual(10, len(menu_codes))
            self.assertNotIn("report", menu_codes)
            self.assertNotIn("apiAsset", menu_codes)

    def test_upstream_option_migration_preserves_legacy_items(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "legacy-upstream-options.sqlite"
            config = root / "database.yaml"
            config.write_text(
                "profiles:\n  legacy_options:\n    type: sqlite\n"
                f"    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            connection = connect({"type": "sqlite", "database": str(database)})
            try:
                self.assertTrue(initialize(connection, {"type": "sqlite", "database": str(database)}, "sqlite"))
                connection.execute(
                    "INSERT INTO dwp.p_code_category "
                    "(category_id, category_code, category_name, category_desc, display_order, is_active) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (100, "UPSTREAM_DB_TYPE", "Legacy database types", "legacy", 10, "Y"),
                )
                connection.execute(
                    "INSERT INTO dwp.p_code_item "
                    "(item_id, category_code, item_code, item_name, item_value, display_order, is_active) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (100, "UPSTREAM_DB_TYPE", "DB2", "Legacy DB2", "legacy-db2", 10, "Y"),
                )
                connection.execute(
                    "INSERT INTO dwp.p_code_category "
                    "(category_id, category_code, category_name, category_desc, display_order, is_active) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (101, "UPSTREAM_DEPT", "Legacy departments", "legacy", 20, "Y"),
                )
                connection.execute(
                    "INSERT INTO dwp.p_code_item "
                    "(item_id, category_code, item_code, item_name, item_value, display_order, is_active) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (101, "UPSTREAM_DEPT", "CUSTOMER_OPS", "Legacy customer ops", "legacy-customer-ops", 10, "Y"),
                )
                connection.execute(
                    "UPDATE dwp.alembic_version SET version_num = '0008_indicator_semantic_contract'"
                )
                connection.commit()
            finally:
                connection.close()

            apply = _run_cli(["apply", "--profile", "legacy_options", "--config", str(config)])
            self.assertEqual(0, apply.returncode, apply.stderr)
            self.assertIn("applied=-", apply.stdout)
            connection = connect({"type": "sqlite", "database": str(database)})
            try:
                revision = connection.execute(
                    "SELECT version_num FROM dwp.alembic_version"
                ).fetchone()
                db_items = connection.execute(
                    "SELECT item_code, item_name, item_value FROM dwp.p_code_item "
                    "WHERE category_code = 'UPSTREAM_DB_TYPE' ORDER BY item_id"
                ).fetchall()
                dept_items = connection.execute(
                    "SELECT item_code, item_name, item_value FROM dwp.p_code_item "
                    "WHERE category_code = 'UPSTREAM_DEPT' ORDER BY item_id"
                ).fetchall()
            finally:
                connection.close()

            self.assertEqual((repository_alembic_head(),), revision)
            self.assertIn(("DB2", "Legacy DB2", "legacy-db2"), db_items)
            self.assertIn(("POSTGRESQL", "PostgreSQL", "PostgreSQL"), db_items)
            self.assertEqual(
                [("CUSTOMER_OPS", "Legacy customer ops", "legacy-customer-ops")],
                dept_items,
            )
            self.assertEqual(len({item[0] for item in db_items}), len(db_items))
            self.assertEqual(len({item[0] for item in dept_items}), len(dept_items))

    def test_existing_pre_116_database_upgrades_without_losing_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "legacy.sqlite"
            config = root / "database.yaml"
            config.write_text(
                "profiles:\n  legacy:\n    type: sqlite\n"
                f"    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            connection = connect({"type": "sqlite", "database": str(database)})
            try:
                self.assertTrue(initialize(connection, {"type": "sqlite", "database": str(database)}, "sqlite"))
                connection.execute(
                    "INSERT INTO dwp.p_system "
                    "(system_id, system_code, system_name, system_abbr, system_type, status_code) "
                    "VALUES (99, 'LEGACY', 'Legacy system', 'LEG', 'business', 'enabled')"
                )
                for table in (
                    "p_lineage_edge", "p_lineage_node", "p_lineage_snapshot", "p_manual_code_table",
                    "p_report_asset", "p_push_change_log", "p_push_job_field", "p_push_job",
                    "p_push_system", "p_upstream_change_log", "p_upstream_unload_time", "p_upstream_system",
                    "p_role_permission", "p_permission", "p_role",
                ):
                    connection.execute(f"DROP TABLE dwp.{table}")
                connection.execute("UPDATE dwp.alembic_version SET version_num = '0002_portable_asset_filter'")
                connection.commit()
            finally:
                connection.close()

            apply = _run_cli(["apply", "--profile", "legacy", "--config", str(config)])
            self.assertEqual(0, apply.returncode, apply.stderr)
            connection = connect({"type": "sqlite", "database": str(database)})
            try:
                self.assertEqual(("Legacy system",), connection.execute(
                    "SELECT system_name FROM dwp.p_system WHERE system_id = 99"
                ).fetchone())
                self.assertEqual((repository_alembic_head(),), connection.execute(
                    "SELECT version_num FROM dwp.alembic_version"
                ).fetchone())
                self.assertIsNotNone(connection.execute(
                    "SELECT name FROM dwp.sqlite_master WHERE name = 'p_lineage_snapshot'"
                ).fetchone())
                self.assertIsNotNone(connection.execute(
                    "SELECT name FROM dwp.sqlite_master WHERE name = 'p_role_permission'"
                ).fetchone())
                self.assertEqual(
                    (2,),
                    connection.execute("SELECT COUNT(*) FROM dwp.p_role").fetchone(),
                )
                self.assertGreater(
                    connection.execute("SELECT COUNT(*) FROM dwp.p_permission").fetchone()[0],
                    0,
                )
            finally:
                connection.close()

    def test_manual_code_table_status_migration_preserves_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "legacy-status.sqlite"
            config = root / "database.yaml"
            config.write_text(
                "profiles:\n  legacy_status:\n    type: sqlite\n"
                f"    database: {database.as_posix()}\n",
                encoding="utf-8",
            )
            connection = connect({"type": "sqlite", "database": str(database)})
            try:
                self.assertTrue(initialize(connection, {"type": "sqlite", "database": str(database)}, "sqlite"))
                connection.execute("DROP TABLE dwp.p_manual_code_table")
                connection.execute(
                    "CREATE TABLE dwp.p_manual_code_table ("
                    "table_id INTEGER PRIMARY KEY, table_code TEXT NOT NULL UNIQUE, "
                    "table_name TEXT NOT NULL, table_style TEXT NOT NULL, owner_name TEXT, "
                    "status_code TEXT NOT NULL DEFAULT 'active', remark TEXT, "
                    "created_by TEXT NOT NULL DEFAULT 'system', created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, "
                    "updated_by TEXT NOT NULL DEFAULT 'system', updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, "
                    "CHECK (table_style IN ('enum', 'dim', 'status', 'map', 'custom')), "
                    "CHECK (status_code IN ('active', 'draft', 'disabled'))"
                    ")"
                )
                connection.execute(
                    "CREATE INDEX dwp.idx_p_manual_code_table_filter "
                    "ON p_manual_code_table(table_style, status_code, updated_at)"
                )
                connection.executemany(
                    "INSERT INTO dwp.p_manual_code_table "
                    "(table_id, table_code, table_name, table_style, status_code) VALUES (?, ?, ?, ?, ?)",
                    [
                        (101, "LEGACY_ACTIVE", "legacy active", "enum", "active"),
                        (102, "LEGACY_DRAFT", "legacy draft", "enum", "draft"),
                        (103, "LEGACY_DISABLED", "legacy disabled", "enum", "disabled"),
                    ],
                )
                connection.execute("UPDATE dwp.alembic_version SET version_num = '0005_rbac_persistence'")
                connection.commit()
            finally:
                connection.close()

            apply = _run_cli(["apply", "--profile", "legacy_status", "--config", str(config)])
            self.assertEqual(0, apply.returncode, apply.stderr)
            connection = sqlite3.connect(database)
            try:
                rows = connection.execute(
                    "SELECT table_id, status_code FROM p_manual_code_table ORDER BY table_id"
                ).fetchall()
                schema = connection.execute(
                    "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'p_manual_code_table'"
                ).fetchone()[0].lower()
                index = connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'index' AND name = 'idx_p_manual_code_table_filter'"
                ).fetchone()
            finally:
                connection.close()
            self.assertEqual(
                [(101, "enabled"), (102, "disabled"), (103, "disabled")],
                rows,
            )
            self.assertIn("default 'enabled'", schema)
            self.assertIn("status_code in ('enabled', 'disabled')", schema)
            self.assertNotIn("'draft'", schema)
            self.assertEqual(("idx_p_manual_code_table_filter",), index)

    def test_offline_plan_uses_canonical_repository_schema(self):
        proc = _run_cli(["plan", "--offline", "--dialect", "sqlite"])
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("0001_baseline", proc.stdout)
        self.assertIn("sqlite.sql", proc.stdout)

    def test_offline_verify_all_sqlite_migrations(self):
        proc = _run_cli(["verify", "--offline", "--dialect", "sqlite"])
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("verify=ok", proc.stdout)
        self.assertIn("0001_baseline", proc.stdout)
        self.assertIn("tables=69", proc.stdout)

    def test_offline_verify_includes_mysql_baseline(self):
        proc = _run_cli(["verify", "--offline", "--dialect", "mysql"])
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("verify=ok", proc.stdout)
        self.assertIn("dialect=mysql", proc.stdout)

    def test_community_profile_applies_config_path(self):
        # With ASSET_DB_CONFIG_PATH pointing at database.community.yaml the CLI
        # resolves the community config file without --config, mirroring startup.
        env = {
            "ASSET_DB_CONFIG_PATH": str(BACKEND / "configs" / "database.community.yaml"),
            "ASSET_DB_PROFILE": "community_sqlite",
        }
        proc = _run_cli(["status", "--profile", "community_sqlite"], env_extra=env)
        # status against a missing sqlite file may print "ledger=unmanaged";
        # the important contract is that it does NOT fail on missing database.yaml.
        self.assertNotIn("database.yaml", proc.stderr, proc.stderr)
        self.assertIn("dialect=", proc.stdout, proc.stdout)

    def test_offline_plan_uses_the_canonical_repository_baseline(self):
        # Every fresh database receives the complete repository baseline.
        proc = _run_cli(["plan", "--offline", "--dialect", "sqlite"])
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("0001_baseline", proc.stdout)

    def test_community_profile_reads_backend_env_local(self):
        # Mirror native startup: the CLI must load backend/.env.local so a
        # configured .env.local works without hand-exported shell variables.
        env_local = BACKEND / ".env.local"
        backup = env_local.read_text(encoding="utf-8") if env_local.exists() else None
        try:
            community_cfg = BACKEND / "configs" / "database.community.yaml"
            env_local.write_text(
                f"ASSET_DB_CONFIG_PATH={community_cfg}\nASSET_DB_PROFILE=community_sqlite\n",
                encoding="utf-8",
            )
            env = {
                k: v
                for k, v in os.environ.items()
                if k not in {"ASSET_DB_CONFIG_PATH", "ASSET_DB_PROFILE"}
            }
            proc = subprocess.run(
                [PYTHON, str(MIGRATE), "status", "--profile", "community_sqlite"],
                cwd=REPO_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertNotIn("database.yaml", proc.stderr, proc.stderr)
            self.assertIn("dialect=", proc.stdout, proc.stdout)
        finally:
            if backup is None:
                env_local.unlink(missing_ok=True)
            else:
                env_local.write_text(backup, encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
