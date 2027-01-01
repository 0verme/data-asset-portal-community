"""Community demo seed and push-system contract tests."""

# pyright: reportMissingImports=false

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.app.db.facade import clear_engine_cache, connect_with_profile
from backend.app.migrations.schema import initialize, verify_database
from backend.app.services.common_code_service import common_code_service
from backend.app.services.push_service import (
    DEFAULT_PUSH_AUTH_TYPES,
    PushService,
    PushValidationError,
)
from backend.app.services.upstream_service import (
    UpstreamService,
    UpstreamValidationError,
)
from demo.indicator_path_contract import (
    flatten_indicator_path_tree,
    indicator_path_contract_errors,
)
from demo.seed_loader import (
    ADMIN_USER,
    DEMO_PUSH_AUTH_TYPE,
    LEGACY_DEMO_PUSH_AUTH_TYPE,
    load_dataset,
)
from demo.seed_postgres import main as render_demo_seed_sql
from werkzeug.security import check_password_hash, generate_password_hash

ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ROOT.parent
COMMUNITY_CONFIG = ROOT / "configs" / "database.community.yaml"

# Expected deterministic demo volumes (aligned with demo/validate_demo_data.py).
EXPECTED_COUNTS = {
    "p_asset_table": 40,
    "p_asset_field": 300,
    "p_manual_code_registration": 10,
    "p_manual_code_table_standard": 8,
    "p_mapping_reference": 1,
    "p_field_mapping_table": 9,
    "p_field_mapping_field": 53,
    "p_code_category": 11,
    "p_code_item": 49,
    "p_indicator_path_config": 62,
    "p_root_item": 40,
    "p_indicator_item": 16,
    "p_indicator_source": 18,
    "p_system": 8,
    "p_data_source": 9,
    "p_api_param": 21,
    "p_api_response_field": 43,
    "p_api_asset": 10,
    "p_api_relation": 24,
    "p_menu": 12,
    "p_governance_todo": 2,
    "p_governance_todo_event": 4,
    "p_health_binding": 0,
    "p_health_report": 0,
    "p_health_finding": 0,
    "p_health_tracking": 0,
    "p_health_receipt": 0,
    "p_governance_todo_asset": 2,
    "p_upstream_system": 9,
    "p_upstream_unload_time": 19,
    "p_upstream_change_log": 9,
    "p_push_system": 6,
    "p_push_job": 6,
    "p_push_job_field": 18,
    "p_push_change_log": 6,
    "p_report_asset": 8,
    "p_manual_code_table": 11,
    "p_lineage_snapshot": 1,
    "p_lineage_node": 97,
    "p_lineage_edge": 147,
}

COUNT_QUERIES = {
    "p_asset_table": "SELECT COUNT(*) FROM p_asset_table",
    "p_asset_field": "SELECT COUNT(*) FROM p_asset_field",
    "p_code_category": "SELECT COUNT(*) FROM p_code_category",
    "p_code_item": "SELECT COUNT(*) FROM p_code_item",
    "p_indicator_path_config": "SELECT COUNT(*) FROM p_indicator_path_config",
    "p_root_item": "SELECT COUNT(*) FROM p_root_item",
    "p_indicator_item": "SELECT COUNT(*) FROM p_indicator_item",
    "p_indicator_source": "SELECT COUNT(*) FROM p_indicator_source",
    "p_system": "SELECT COUNT(*) FROM p_system",
    "p_data_source": "SELECT COUNT(*) FROM p_data_source",
    "p_api_param": "SELECT COUNT(*) FROM p_api_param",
    "p_api_response_field": "SELECT COUNT(*) FROM p_api_response_field",
    "p_api_asset": "SELECT COUNT(*) FROM p_api_asset",
    "p_api_relation": "SELECT COUNT(*) FROM p_api_relation",
    "p_menu": "SELECT COUNT(*) FROM p_menu",
    "p_governance_todo": "SELECT COUNT(*) FROM p_governance_todo",
    "p_governance_todo_event": "SELECT COUNT(*) FROM p_governance_todo_event",
    "p_health_binding": "SELECT COUNT(*) FROM p_health_binding",
    "p_health_report": "SELECT COUNT(*) FROM p_health_report",
    "p_health_finding": "SELECT COUNT(*) FROM p_health_finding",
    "p_health_tracking": "SELECT COUNT(*) FROM p_health_tracking",
    "p_health_receipt": "SELECT COUNT(*) FROM p_health_receipt",
    "p_governance_todo_asset": "SELECT COUNT(*) FROM p_governance_todo_asset",
    "p_upstream_system": "SELECT COUNT(*) FROM p_upstream_system",
    "p_upstream_unload_time": "SELECT COUNT(*) FROM p_upstream_unload_time",
    "p_upstream_change_log": "SELECT COUNT(*) FROM p_upstream_change_log",
    "p_push_system": "SELECT COUNT(*) FROM p_push_system",
    "p_push_job": "SELECT COUNT(*) FROM p_push_job",
    "p_push_job_field": "SELECT COUNT(*) FROM p_push_job_field",
    "p_push_change_log": "SELECT COUNT(*) FROM p_push_change_log",
    "p_report_asset": "SELECT COUNT(*) FROM p_report_asset",
    "p_manual_code_table": "SELECT COUNT(*) FROM p_manual_code_table",
    "p_manual_code_registration": "SELECT COUNT(*) FROM p_manual_code_registration",
    "p_manual_code_table_standard": "SELECT COUNT(*) FROM p_manual_code_table_standard",
    "p_mapping_reference": "SELECT COUNT(*) FROM p_mapping_reference",
    "p_field_mapping_table": "SELECT COUNT(*) FROM p_field_mapping_table",
    "p_field_mapping_field": "SELECT COUNT(*) FROM p_field_mapping_field",
    "p_lineage_snapshot": "SELECT COUNT(*) FROM p_lineage_snapshot",
    "p_lineage_node": "SELECT COUNT(*) FROM p_lineage_node",
    "p_lineage_edge": "SELECT COUNT(*) FROM p_lineage_edge",
}


def _load_dataset(name: str) -> list[dict]:
    path = PROJECT_ROOT / "demo" / "datasets" / name
    return json.loads(path.read_text(encoding="utf-8"))


class CommunityDemoSeedTests(unittest.TestCase):
    """Repository demo seed must be deterministic, idempotent and complete."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.database = Path(self.temp_dir.name) / "community.sqlite"
        self.config_path = Path(self.temp_dir.name) / "database.yaml"
        self.config_path.write_text(
            "profiles:\n"
            "  community_sqlite:\n"
            "    type: sqlite\n"
            f"    database: '{self.database.as_posix()}'\n",
            encoding="utf-8",
        )
        self.environment = patch.dict(
            os.environ,
            {
                "ASSET_DB_CONFIG_PATH": str(self.config_path),
                "ASSET_DB_PROFILE": "community_sqlite",
                "APP_ENV": "production",
                "APP_SECRET_KEY": os.urandom(24).hex(),
            },
            clear=False,
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.addCleanup(clear_engine_cache)
        connection = connect_with_profile("community_sqlite")
        try:
            config = {"type": "sqlite", "database": str(self.database)}
            self.assertTrue(initialize(connection, config, "sqlite"))
            self.assertEqual("0001_baseline", verify_database(connection, config, "sqlite"))
        finally:
            if connection is not None:
                connection.close()

    def _seed(self):
        from demo.seed_sqlite import seed
        seed(self.database)
        common_code_service.invalidate()

    def test_seed_creates_demo_admin_with_hashed_password(self):
        self.assertEqual("admin", ADMIN_USER["username"])
        self.assertEqual("123456", ADMIN_USER["password"])
        self.assertEqual("admin", ADMIN_USER["role"])
        self.assertEqual("ACTIVE", ADMIN_USER["status"])

        self._seed()
        connection = sqlite3.connect(self.database)
        try:
            row = connection.execute(
                "SELECT username, password_hash, role, status "
                "FROM p_admin_user WHERE id = ?",
                (ADMIN_USER["id"],),
            ).fetchone()
        finally:
            connection.close()

        self.assertIsNotNone(row)
        username, password_hash, role, status = row
        self.assertEqual("admin", username)
        self.assertNotEqual("123456", password_hash)
        self.assertTrue(check_password_hash(password_hash, "123456"))
        self.assertEqual("admin", role)
        self.assertEqual("ACTIVE", status)

    def test_reseeding_does_not_reset_existing_demo_admin_password(self):
        self._seed()
        legacy_password_hash = generate_password_hash("12346")
        connection = sqlite3.connect(self.database)
        try:
            connection.execute(
                "UPDATE p_admin_user SET password_hash = ? WHERE id = ?",
                (legacy_password_hash, ADMIN_USER["id"]),
            )
            connection.commit()
        finally:
            connection.close()

        self._seed()
        connection = sqlite3.connect(self.database)
        try:
            password_hash = connection.execute(
                "SELECT password_hash FROM p_admin_user WHERE id = ?",
                (ADMIN_USER["id"],),
            ).fetchone()[0]
        finally:
            connection.close()

        self.assertEqual(legacy_password_hash, password_hash)
        self.assertTrue(check_password_hash(password_hash, "12346"))
        self.assertFalse(check_password_hash(password_hash, "123456"))

    def _counts(self):
        connection = sqlite3.connect(self.database)
        try:
            # pi-lens-ignore: python-sql-injection
            return {
                table: connection.execute(COUNT_QUERIES[table]).fetchone()[0]
                for table in EXPECTED_COUNTS
            }
        finally:
            connection.close()

    def _field_rows(self):
        connection = sqlite3.connect(self.database)
        try:
            return connection.execute(
                "SELECT field_id, asset_id, field_name, field_cn_name, data_type, "
                "field_order, nullable_flag, pk_flag, partition_flag "
                "FROM p_asset_field ORDER BY field_id"
            ).fetchall()
        finally:
            connection.close()

    def test_lineage_only_upgrade_does_not_require_unrelated_reference_assets(self):
        from demo.seed_governance import upgrade_lineage

        self._seed()
        with sqlite3.connect(self.database) as db:
            db.execute("DELETE FROM p_manual_code_registration")
            db.execute("DELETE FROM p_mapping_reference")
            db.execute("DELETE FROM p_manual_code_table_standard")
            db.execute("DELETE FROM p_asset_field WHERE asset_id > 30")
            db.execute("DELETE FROM p_asset_table WHERE asset_id > 30")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM p_asset_table").fetchone(), (30,))
            upgrade_lineage(db)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM p_asset_table").fetchone(), (30,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM p_lineage_edge").fetchone(), (147,))

    def test_seed_demo_claims_only_unchanged_legacy_headers_on_replay(self):
        from demo.seed_governance import seed_demo
        from scripts.community_demo import verify_demo_database

        subprocess.run([sys.executable, str(ROOT / "scripts" / "schema_migrate.py"), "apply",
                        "--profile", "community_sqlite", "--config", str(self.config_path)],
                       check=True, capture_output=True, text=True)
        seed_demo(self.database.resolve())
        with closing(sqlite3.connect(self.database)) as db, db:
            # The pre-binding release used different remarks. Only the channel owner was edited.
            db.execute("DELETE FROM p_manual_code_registration WHERE table_id IN (1, 2)")
            db.execute("UPDATE p_manual_code_table SET remark=? WHERE table_id=1",
                       ("全渠道零售订单生命周期状态。历史共享条目保留为只读示例。",))
            db.execute("UPDATE p_manual_code_table SET remark=?, owner_name='Operator' WHERE table_id=2",
                       ("全渠道销售与会员来源渠道标准枚举（线上/门店/小程序/直播）。",))
            headers = db.execute("SELECT * FROM p_manual_code_table ORDER BY table_id").fetchall()
        for _ in range(2):
            seed_demo(self.database.resolve())
            self.assertEqual(verify_demo_database(self.database)["p_manual_code_registration"], 9)
            with closing(sqlite3.connect(self.database)) as db:
                self.assertEqual(db.execute("SELECT * FROM p_manual_code_table ORDER BY table_id").fetchall(), headers)
                self.assertEqual(db.execute("SELECT table_id, asset_id FROM p_manual_code_registration "
                                            "WHERE table_id IN (1, 2)").fetchall(), [(1, 31)])

    def test_reference_seed_preserves_edited_headers_and_manual_first_version(self):
        self._seed()
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("DELETE FROM p_mapping_reference")
            db.execute("DELETE FROM p_manual_code_table_standard")
            db.execute("DELETE FROM p_manual_code_registration WHERE table_id <> 10")
            db.execute("UPDATE p_manual_code_registration SET purpose='Operator' WHERE table_id=10")
            db.execute("UPDATE p_manual_code_table SET owner_name=NULL WHERE table_id=1")
            db.execute("UPDATE p_manual_code_table SET remark='Revised' WHERE table_id=2")
            db.execute("UPDATE p_manual_code_table SET status_code='disabled' WHERE table_id=4")
            db.execute("UPDATE p_manual_code_table SET updated_by='operator' WHERE table_id=5")
            db.execute("UPDATE p_manual_code_table SET updated_at='2026-12-01 00:00:00' WHERE table_id=6")
            db.execute("UPDATE p_manual_code_table SET created_at='2026-11-01 00:00:00' WHERE table_id=7")
            db.execute("UPDATE p_asset_table SET database_name='another' WHERE asset_id=37")
            db.execute("UPDATE p_asset_table SET catalog_name='another' WHERE asset_id=38")
        for _ in range(2):
            self._seed()
            with closing(sqlite3.connect(self.database)) as db:
                self.assertEqual(db.execute("SELECT table_id FROM p_manual_code_registration ORDER BY table_id").fetchall(),
                                 [(10,), (11,)])
                self.assertEqual(db.execute("SELECT table_id FROM p_manual_code_table_standard").fetchall(), [(11,)])
                self.assertIsNone(db.execute("SELECT 1 FROM p_mapping_reference").fetchone())

    def test_reference_seed_rejects_padded_or_case_folded_collisions(self):
        from demo.seed_sqlite import seed_rows

        self._seed()
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("DELETE FROM p_manual_code_registration WHERE table_id IN (1, 2)")
            db.commit()
            for statement, message in (
                ("INSERT INTO p_manual_code_table(table_id, table_code, table_name, table_style) "
                 "VALUES(99, ' channel_type ', 'Other', 'enum')", "p_manual_code_table"),
                ("INSERT INTO p_code_item(item_id, category_code, item_code, item_name) "
                 "VALUES(99999, char(9) || 'channel_type', 'OTHER', 'Other')", "existing legacy reference"),
                ("INSERT INTO p_code_category(category_id, category_code, category_name) "
                 "VALUES(99999, ' order_status ', 'Other')", "existing legacy reference"),
                ("INSERT INTO p_asset_table(asset_id, table_name, source_key, asset_type, external_id) "
                 "SELECT 99, table_name, source_key, 'TABLE', lower(external_id) || ' ' "
                 "FROM p_asset_table WHERE asset_id=32", "p_asset_table"),
            ):
                with self.subTest(statement=statement):
                    db.execute(statement)
                    with self.assertRaisesRegex(ValueError, message):
                        seed_rows(db, self.database)
                    db.rollback()
                    self.assertIsNone(db.execute("SELECT 1 FROM p_manual_code_registration WHERE table_id=2").fetchone())

    def test_reference_seed_preserves_existing_governance_edits(self):
        self._seed()
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE p_manual_code_registration SET purpose='Edited', row_version=2 WHERE table_id=1")
            db.execute("UPDATE p_manual_code_registration SET asset_id=NULL, row_version=2 WHERE table_id=2")
            db.execute("""
                INSERT INTO p_manual_code_registration
                SELECT 3, 32, governance_kind, purpose, maintenance_source_kind,
                       maintenance_ref, maintainer_principal, 1
                FROM p_manual_code_registration WHERE table_id=2
            """)
        self._seed()
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("SELECT purpose, row_version FROM p_manual_code_registration WHERE table_id=1").fetchone(),
                             ("Edited", 2))
            self.assertEqual(db.execute("SELECT asset_id, row_version FROM p_manual_code_registration WHERE table_id=2").fetchone(),
                             (None, 2))
            self.assertEqual(db.execute("SELECT asset_id FROM p_manual_code_registration WHERE table_id=3").fetchone(), (32,))

    def test_reference_seed_preserves_retirement_and_revocation(self):
        self._seed()
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE p_manual_code_table_standard SET status='retired' WHERE table_id=10")
            db.execute("UPDATE p_mapping_reference SET status='REVOKED' WHERE table_id=10")
            db.execute("UPDATE p_manual_code_registration SET row_version=2 WHERE table_id=10")
        self._seed()
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("SELECT status FROM p_manual_code_table_standard WHERE table_id=10").fetchall(),
                             [("retired",)])
            self.assertEqual(db.execute("SELECT status FROM p_mapping_reference WHERE table_id=10").fetchall(),
                             [("REVOKED",)])

    def test_reference_seed_refuses_mapping_identity_collision(self):
        self._seed()
        with sqlite3.connect(self.database) as db:
            db.execute("DELETE FROM p_mapping_reference")
            db.execute("UPDATE p_field_mapping_field SET target_field_name='another_field' WHERE field_pk=49")
        with self.assertRaisesRegex(ValueError, "conflicting reference identity in p_field_mapping_field"):
            self._seed()
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM p_mapping_reference").fetchone(), (0,))

    def test_reference_seed_preserves_revised_mapping_snapshot(self):
        self._seed()
        with sqlite3.connect(self.database) as db:
            original = db.execute("SELECT mapping_snapshot FROM p_mapping_reference").fetchone()
            db.execute("UPDATE p_field_mapping_field SET mapping_rule='Revised' WHERE field_pk IN (49, 50)")
            db.execute("""
                INSERT INTO p_field_mapping_field (field_pk, table_pk, source_field_name, target_field_name)
                VALUES (990, 9, 'MARKET_ALPHA3', 'another_target')
            """)
        self._seed()
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("SELECT mapping_snapshot FROM p_mapping_reference").fetchall(), [original])
            self.assertEqual(db.execute("SELECT mapping_rule FROM p_field_mapping_field WHERE field_pk IN (49, 50) ORDER BY field_pk").fetchall(),
                             [("Revised",), ("Revised",)])
            self.assertEqual(db.execute("SELECT target_field_name FROM p_field_mapping_field WHERE field_pk=990").fetchone(),
                             ("another_target",))

    def test_reference_seed_and_bootstrap_retain_user_history_and_removed_inputs(self):
        from scripts.community_demo import verify_demo_database

        subprocess.run([sys.executable, str(ROOT / "scripts" / "schema_migrate.py"), "apply",
                        "--profile", "community_sqlite", "--config", str(self.config_path)],
                       check=True, capture_output=True, text=True)
        self._seed()
        with sqlite3.connect(self.database) as db:
            db.execute("PRAGMA foreign_keys=ON")
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone(), (1,))
            db.execute("""
                INSERT INTO p_manual_code_table_standard
                SELECT 99001, table_id, authority, standard_code, scheme, 'Operator edition',
                       'operator-edition', evidence_ref, effective_from, status, created_at
                FROM p_manual_code_table_standard WHERE standard_version_id=88607
            """)
            db.execute("""
                INSERT INTO p_mapping_reference
                SELECT 'operator-reference', field_pk, table_id, asset_id, field_id, 99001,
                       source_role, join_condition, processing_note, mapping_snapshot, 'REVOKED'
                FROM p_mapping_reference WHERE standard_version_id=88607
            """)
            db.execute("""
                INSERT INTO p_mapping_reference
                SELECT 'other-asset-reference', field_pk, 4, 33, 270, 88601,
                       source_role, join_condition, processing_note, mapping_snapshot, 'ACTIVE'
                FROM p_mapping_reference WHERE standard_version_id=88607
            """)
            db.execute("DELETE FROM p_asset_field WHERE field_id=270")
            db.execute("UPDATE p_mapping_reference SET reference_id='alternate-uuid' WHERE standard_version_id=88607")
            db.execute("DELETE FROM p_field_mapping_table WHERE table_pk=9")
            db.execute("UPDATE p_asset_table SET is_deleted='Y' WHERE asset_id=39")
            db.execute("UPDATE p_asset_field SET is_deleted='Y' WHERE asset_id=39")
        self._seed()
        counts = verify_demo_database(self.database)
        self.assertEqual(counts["p_manual_code_table_standard"], 8)
        self.assertEqual(counts["p_mapping_reference"], 1)
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM p_manual_code_table_standard").fetchone(), (9,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM p_mapping_reference").fetchone(), (3,))
            self.assertIsNone(db.execute("SELECT field_id FROM p_asset_field WHERE field_id=270").fetchone())
            self.assertIsNone(db.execute("SELECT field_pk FROM p_field_mapping_field WHERE table_pk=9").fetchone())
            self.assertIsNone(db.execute("SELECT table_pk FROM p_field_mapping_table WHERE table_pk=9").fetchone())
            self.assertEqual(db.execute("SELECT reference_id FROM p_mapping_reference WHERE standard_version_id=88607").fetchone(),
                             ("alternate-uuid",))
            self.assertEqual(db.execute("SELECT is_deleted FROM p_asset_table WHERE asset_id=39").fetchone(), ("Y",))
            self.assertEqual(db.execute("SELECT is_deleted FROM p_asset_field WHERE asset_id=39 ORDER BY field_id").fetchall(),
                             [("Y",), ("Y",)])

    def test_reference_history_does_not_bypass_checks_for_new_bindings(self):
        self._seed()
        with sqlite3.connect(self.database) as db:
            db.execute("""
                INSERT INTO p_mapping_reference
                SELECT 'operator-history', field_pk, 4, 33, 270, 88601,
                       source_role, join_condition, processing_note, mapping_snapshot, 'UNBOUND'
                FROM p_mapping_reference WHERE standard_version_id=88607
            """)
            db.execute("DELETE FROM p_mapping_reference WHERE standard_version_id=88607")
            db.execute("DELETE FROM p_manual_code_registration WHERE table_id=4")
            db.execute("UPDATE p_asset_table SET source_key='different-instance' WHERE asset_id=33")
            db.execute("UPDATE p_field_mapping_field SET source_field_name='DIFFERENT' WHERE field_pk=49")
        self._seed()
        with sqlite3.connect(self.database) as db:
            self.assertIsNone(db.execute("SELECT asset_id FROM p_manual_code_registration WHERE table_id=4").fetchone())
            self.assertEqual(db.execute("SELECT reference_id FROM p_mapping_reference").fetchall(),
                             [("operator-history",)])

    def test_mapping_reference_seed_does_not_attach_to_ambiguous_mapping(self):
        self._seed()
        with sqlite3.connect(self.database) as db:
            db.execute("""
                INSERT INTO p_mapping_reference
                SELECT 'operator-history', field_pk, 4, 33, 270, 88601,
                       source_role, join_condition, processing_note, mapping_snapshot, 'ACTIVE'
                FROM p_mapping_reference
            """)
            db.execute("DELETE FROM p_mapping_reference WHERE standard_version_id=88607")
            db.execute("""
                INSERT INTO p_field_mapping_field (field_pk, table_pk, source_field_name, target_field_name)
                VALUES (999, 9, char(9) || 'MARKET_ALPHA3', 'market_alpha2')
            """)
        self._seed()
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("SELECT reference_id FROM p_mapping_reference").fetchall(),
                             [("operator-history",)])
            db.execute("DELETE FROM p_mapping_reference")
        with self.assertRaisesRegex(ValueError, "conflicting reference identity in p_field_mapping_field"):
            self._seed()

    def test_bootstrap_skips_ineligible_governance_seed_rows(self):
        from scripts.community_demo import verify_demo_database

        subprocess.run([sys.executable, str(ROOT / "scripts" / "schema_migrate.py"), "apply",
                        "--profile", "community_sqlite", "--config", str(self.config_path)],
                       check=True, capture_output=True, text=True)
        self._seed()
        with sqlite3.connect(self.database) as db:
            db.execute("DELETE FROM p_mapping_reference")
            db.execute("UPDATE p_manual_code_table SET status_code='disabled' WHERE table_id=10")
            db.execute("DELETE FROM p_manual_code_table_standard WHERE table_id=4")
            db.execute("UPDATE p_manual_code_registration SET asset_id=NULL, row_version=2 WHERE table_id=4")
        self._seed()
        counts = verify_demo_database(self.database)
        self.assertEqual((counts["p_manual_code_table_standard"], counts["p_mapping_reference"]), (7, 0))

    def test_reference_seed_rejects_conflicting_edition_date(self):
        self._seed()
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE p_manual_code_table_standard SET effective_from='2026-01-01' WHERE standard_version_id=88607")
        with self.assertRaisesRegex(ValueError, "conflicting reference identity in p_manual_code_table_standard"):
            self._seed()

    def test_reference_seed_refuses_wrong_upstream_and_duplicate_mapping(self):
        self._seed()
        with sqlite3.connect(self.database) as db:
            db.execute("DELETE FROM p_mapping_reference")
            db.execute("UPDATE p_upstream_system SET data_source_id=2 WHERE system_pk=4")
        with self.assertRaisesRegex(ValueError, "conflicting reference identity in p_upstream_system"):
            self._seed()
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE p_upstream_system SET data_source_id=4 WHERE system_pk=4")
            db.execute("""
                INSERT INTO p_field_mapping_table
                  (table_pk, data_source_id, upstream_system_id, source_table_name, target_layer_code, target_table_name, load_mode)
                VALUES (99, 4, 4, ' store_market_calendar ', 'dwd', 'dwd_ref_business_calendar', 'FULL')
            """)
        with self.assertRaisesRegex(ValueError, "conflicting reference identity in p_field_mapping_table"):
            self._seed()
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM p_mapping_reference").fetchone(), (0,))

    def test_reference_seed_does_not_claim_non_demo_header(self):
        self._seed()
        with sqlite3.connect(self.database) as db:
            db.execute("DELETE FROM p_manual_code_registration WHERE table_id=2")
            db.execute("UPDATE p_manual_code_table SET created_by='operator' WHERE table_id=2")
        with self.assertRaisesRegex(ValueError, "conflicting reference identity in p_manual_code_table"):
            self._seed()
        with sqlite3.connect(self.database) as db:
            self.assertIsNone(db.execute("SELECT table_id FROM p_manual_code_registration WHERE table_id=2").fetchone())

    def test_reference_seed_refuses_legacy_channel_values_and_another_claim(self):
        self._seed()
        with sqlite3.connect(self.database) as db:
            db.execute("DELETE FROM p_manual_code_registration WHERE table_id=2")
            db.execute("INSERT INTO p_code_item (item_id, category_code, item_code, item_name) "
                       "VALUES (99999, 'CHANNEL_TYPE', 'LOCAL', 'Operator value')")
        with self.assertRaisesRegex(ValueError, "existing legacy reference values"):
            self._seed()
        with sqlite3.connect(self.database) as db:
            db.execute("DELETE FROM p_code_item WHERE item_id=99999")
            db.execute("""
                INSERT INTO p_manual_code_registration
                SELECT 3, 32, governance_kind, purpose, maintenance_source_kind,
                       maintenance_ref, maintainer_principal, 1
                FROM p_manual_code_registration WHERE table_id=1
            """)
        with self.assertRaisesRegex(ValueError, "already registered to another header"):
            self._seed()
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("SELECT table_id FROM p_manual_code_registration WHERE asset_id=32").fetchone(),
                             (3,))

    def test_reference_seed_refuses_conflicting_catalog_identity(self):
        self._seed()
        with sqlite3.connect(self.database) as db:
            db.execute("DELETE FROM p_manual_code_registration")
            db.execute("UPDATE p_asset_table SET source_key='another-source' WHERE asset_id=31")
        with self.assertRaisesRegex(ValueError, "conflicting reference identity in p_asset_table"):
            self._seed()
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM p_manual_code_registration").fetchone(), (0,))
            self.assertEqual(db.execute("SELECT source_key FROM p_asset_table WHERE asset_id=31").fetchone(),
                             ("another-source",))

    def test_seed_is_idempotent(self):
        self._seed()
        first = self._counts()
        self._seed()
        second = self._counts()
        self.assertEqual(first, second)
        for table, count in EXPECTED_COUNTS.items():
            self.assertEqual(second[table], count, f"unexpected volume for {table}")

    def test_retail_graph_matches_declared_pairs_and_program_topology(self):
        from backend.app.services.lineage_service import get_initial_view, get_subgraph

        self._seed()
        relations = _load_dataset("lineage.json")
        expected = {(r["source"], r["program"], r["target"]) for r in relations
                    if r["type"] == "business_fact_v1"}
        view = get_initial_view()
        self.assertEqual((97, 147), (view["bootstrap"]["nodeCount"], view["bootstrap"]["edgeCount"]))
        self.assertEqual("explicit", view["graph"]["businessFactStatus"])
        self.assertEqual((4, 3), (len(view["graph"]["nodes"]), len(view["graph"]["edges"])))
        reads, writes, facts = set(), set(), set()
        for source in {s for s, _, _ in expected}:
            graph = get_subgraph(root_id=source, direction="downstream", depth=1)
            for edge in graph["edges"]:
                self.assertEqual("business_fact_v1", edge["kind"])
                self.assertEqual("business_fact_program", edge["evidence"]["type"])
                self.assertEqual("unknown", edge["confidence"])
                program, = edge["viaJobs"]
                self.assertEqual(f"task:RETAIL_DEMO:retail-fixture:{program}", edge["programId"])
                facts.add((edge["sourceId"], program, edge["targetId"]))
        for program in {p for _, p, _ in expected}:
            program_id = f"task:RETAIL_DEMO:retail-fixture:{program}"
            graph = get_subgraph(root_id=program_id, view="detail", depth=1)
            for edge in graph["edges"]:
                if edge["kind"] == "table_to_task":
                    self.assertEqual(program_id, edge["targetId"])
                    reads.add((edge["sourceId"], program))
                else:
                    self.assertEqual("task_to_table", edge["kind"])
                    self.assertEqual(program_id, edge["sourceId"])
                    writes.add((program, edge["targetId"]))
        self.assertEqual(expected, facts)
        self.assertEqual({(s, p) for s, p, _ in expected}, reads)
        self.assertEqual({(p, t) for _, p, t in expected}, writes)

    def test_public_demo_showcase_respects_explicit_queries_and_missing_root(self):
        from fastapi.testclient import TestClient
        from backend.app.fastapi_app import create_fastapi_app

        self._seed()
        self.config_path.write_text(json.dumps({"profiles": {
            profile: {"type": "sqlite", "database": str(self.database)}
            for profile in ("public_demo", "community_sqlite")
        }}))
        sales = "DWS_TRADE_SALES_STAT_1D"
        delivery = "DWM_FULFILLMENT_DELIVERY_1D"
        route = "/api/lineage/initial-view"

        with patch.dict(os.environ, {"ASSET_DB_PROFILE": "public_demo", "PUBLIC_CATALOG_PROFILE": "strict"}):
            with TestClient(create_fastapi_app()) as client:
                def initial(**params):
                    response = client.get(route, params=params)
                    self.assertEqual(200, response.status_code, response.text)
                    return response.json()["data"]

                featured = initial(useShowcaseDefault=True)
                graph = featured["graph"]
                self.assertEqual((sales, "detail", 3), (graph["rootId"], graph["view"], featured["appliedDepth"]))
                self.assertEqual((16, 17), (len(graph["nodes"]), len(graph["edges"])))
                self.assertEqual(sales, featured["bootstrap"]["recommendedAssets"][0]["id"])
                self.assertEqual(5, len(featured["bootstrap"]["recommendedAssets"]))

                for options in ({}, {"rootId": delivery}, {"direction": "upstream"},
                                {"depth": "1"}, {"view": "table"}):
                    with self.subTest(options=options):
                        # The no-flag API and every explicit route retain existing defaults.
                        result = initial(**({"useShowcaseDefault": True, **options} if options else {}))
                        self.assertEqual(delivery, result["graph"]["rootId"])
                        self.assertEqual("table", result["graph"]["view"])
                        self.assertNotIn("appliedDepth", result)
                explicit = initial(useShowcaseDefault=True, rootId=sales, direction="downstream", depth=1, view="table")
                self.assertEqual([sales], [node["id"] for node in explicit["graph"]["nodes"]])

                with closing(sqlite3.connect(self.database)) as db:
                    db.execute("DELETE FROM p_lineage_edge WHERE source_node_id = ? OR target_node_id = ?", (sales, sales))
                    db.execute("DELETE FROM p_lineage_node WHERE node_id = ?", (sales,))
                    db.commit()
                fallback = initial(useShowcaseDefault=True)
                self.assertEqual(delivery, fallback["graph"]["rootId"])
                self.assertEqual("table", fallback["graph"]["view"])
                self.assertNotIn("appliedDepth", fallback)
                self.assertNotIn(sales, {node["id"] for node in fallback["bootstrap"]["recommendedAssets"]})

        with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}):
            with TestClient(create_fastapi_app()) as client:
                result = client.get(route, params={"useShowcaseDefault": True}).json()["data"]
                self.assertEqual(delivery, result["graph"]["rootId"])
                self.assertNotIn("recommendedAssets", result["bootstrap"])

    def test_retail_upgrade_preserves_legacy_clocks_and_rejects_conflicting_times(self):
        from demo.seed_governance import upgrade_lineage

        self._seed()
        with closing(sqlite3.connect(self.database)) as db, db:
            for name in ("p_lineage_snapshot", "p_lineage_edge"):
                self.assertEqual([("2026-12-01 18:30:00",)], db.execute(
                    f"SELECT DISTINCT generated_at_utc FROM {name}").fetchall())
                db.execute(f"UPDATE {name} SET generated_at_utc = NULL")
            upgrade_lineage(db)
            for name in ("p_lineage_snapshot", "p_lineage_edge"):
                self.assertEqual([(None,)], db.execute(
                    f"SELECT DISTINCT generated_at_utc FROM {name}").fetchall())
                db.execute(f"UPDATE {name} SET generated_at_utc = '2026-12-01 18:30:00.000001'")
                with self.assertRaisesRegex(ValueError, "Stored retail snapshot differs"):
                    upgrade_lineage(db)
                db.execute(f"UPDATE {name} SET generated_at_utc = NULL")

    def test_retail_snapshot_replacement_replay_and_conflict(self):
        from demo.retail_lineage import SNAPSHOT_ID

        previous = "demo-lineage-20261125-001"
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("INSERT INTO p_lineage_snapshot "
                       "(snapshot_id, generated_at, generator_name, generator_version, import_batch_id, status_code) "
                       "VALUES (?, '2026-11-25', 'demo-seed', '1.0', ?, 'ACTIVE')", (previous, previous))
            db.commit()
            self._seed()
            self.assertEqual([(previous, "INACTIVE"), (SNAPSHOT_ID, "ACTIVE")], db.execute(
                "SELECT snapshot_id, status_code FROM p_lineage_snapshot ORDER BY snapshot_id").fetchall())

            db.execute("UPDATE p_lineage_snapshot SET status_code='INACTIVE' WHERE snapshot_id=?", (SNAPSHOT_ID,))
            db.execute("UPDATE p_lineage_snapshot SET status_code='ACTIVE' WHERE snapshot_id=?", (previous,))
            db.commit()
            self._seed()
            self.assertEqual([(previous,)], db.execute(
                "SELECT snapshot_id FROM p_lineage_snapshot WHERE status_code='ACTIVE'").fetchall())
            db.execute("UPDATE p_lineage_snapshot SET content_hash='different' WHERE snapshot_id=?", (SNAPSHOT_ID,))
            db.commit()
            with self.assertRaisesRegex(ValueError, "Conflicting retail snapshot"):
                self._seed()

    def test_seed_keeps_foreign_active_and_rolls_back_failed_replacement(self):
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("INSERT INTO p_lineage_snapshot "
                       "(snapshot_id, generated_at, generator_name, generator_version, import_batch_id, status_code) "
                       "VALUES ('other', '2026-12-01', 'other', '1', 'other', 'ACTIVE')")
            db.commit()
            with self.assertRaisesRegex(ValueError, "unrelated ACTIVE"):
                self._seed()
            self.assertEqual([("other", "ACTIVE")], db.execute(
                "SELECT snapshot_id, status_code FROM p_lineage_snapshot").fetchall())
            db.execute("UPDATE p_lineage_snapshot SET snapshot_id='demo-lineage-20261125-001', "
                       "import_batch_id='demo-lineage-20261125-001', generator_name='demo-seed', generator_version='1.0'")
            db.execute("CREATE TRIGGER fail_lineage BEFORE INSERT ON p_lineage_edge "
                       "BEGIN SELECT RAISE(ABORT, 'injected edge failure'); END")
            db.commit()
            with self.assertRaisesRegex(sqlite3.IntegrityError, "injected edge failure"):
                self._seed()
            self.assertEqual([("demo-lineage-20261125-001", "ACTIVE")], db.execute(
                "SELECT snapshot_id, status_code FROM p_lineage_snapshot").fetchall())
            self.assertEqual((0,), db.execute("SELECT count(*) FROM p_lineage_node").fetchone())

    def test_field_plan_matches_assets_and_field_count(self):
        self._seed()
        assets = _load_dataset("assets.json")
        fields = _load_dataset("fields.json")
        asset_names = {item["table"] for item in assets}
        self.assertEqual(len(assets), EXPECTED_COUNTS["p_asset_table"])
        self.assertEqual({spec["table"] for spec in fields}, asset_names)

        connection = sqlite3.connect(self.database)
        try:
            asset_id_by_name = {
                row[0]: row[1]
                for row in connection.execute(
                    "SELECT table_name, asset_id FROM p_asset_table"
                )
            }
            declared_counts = {
                row[0]: row[1]
                for row in connection.execute(
                    "SELECT table_name, field_count FROM p_asset_table"
                )
            }
            field_count_by_asset = {}
            for row in self._field_rows():
                field_count_by_asset[row[1]] = field_count_by_asset.get(row[1], 0) + 1
        finally:
            connection.close()

        for spec in fields:
            table = spec["table"]
            asset_id = asset_id_by_name[table]
            self.assertEqual(
                len(spec["fields"]),
                field_count_by_asset.get(asset_id, 0),
                f"field rows for {table}",
            )
            self.assertEqual(declared_counts[table], len(spec["fields"]), table)

    def test_demo_indicators_use_stable_refs_when_the_field_matches_exactly(self):
        self._seed()
        connection = sqlite3.connect(self.database)
        try:
            rows = connection.execute(
                "SELECT i.indicator_id, i.source_asset_id, i.result_field_id, f.asset_id "
                "FROM p_indicator_item i "
                "LEFT JOIN p_asset_field f ON f.field_id = i.result_field_id "
                "ORDER BY i.indicator_pk"
            ).fetchall()
        finally:
            connection.close()

        self.assertEqual(16, len(rows))
        self.assertTrue(all(row[1] is not None for row in rows))
        self.assertTrue(all(row[2] is not None for row in rows))
        self.assertTrue(all(row[3] == row[1] for row in rows))

    def test_fields_have_unique_names_per_table_and_valid_pk_rules(self):
        self._seed()
        fields = _load_dataset("fields.json")
        for spec in fields:
            names = [field["name"] for field in spec["fields"]]
            self.assertEqual(len(names), len(set(names)), spec["table"])
            for field in spec["fields"]:
                self.assertTrue(field["name"].strip(), spec["table"])
                self.assertTrue(field["cn"].strip(), spec["table"])
                self.assertTrue(field["type"].strip(), spec["table"])
                if field.get("pk"):
                    self.assertFalse(field.get("nullable"), f"pk must be non-nullable: {spec['table']}.{field['name']}")

        # Persisted flags mirror the JSON contract.
        rows = self._field_rows()
        self.assertEqual(len(rows), EXPECTED_COUNTS["p_asset_field"])
        for row in rows:
            field_id, _asset_id, _name, _cn, _type, _order, nullable, pk, part = row
            self.assertIn(nullable, {"Y", "N"}, f"nullable flag {field_id}")
            self.assertIn(pk, {"Y", "N"}, f"pk flag {field_id}")
            self.assertIn(part, {"Y", "N"}, f"partition flag {field_id}")
            if pk == "Y":
                self.assertEqual(nullable, "N", f"pk field {field_id} must be non-nullable")

    def test_seed_contains_every_repository_module_table(self):
        self._seed()
        from demo.seed_loader import community_seed_plan

        connection = sqlite3.connect(self.database)
        try:
            names = {row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
        finally:
            connection.close()
        self.assertTrue(set(community_seed_plan()) <= names)
        indicators = _load_dataset("indicators.json")
        asset_tables = {item["table"] for item in _load_dataset("assets.json")}
        for indicator in indicators:
            self.assertIn(indicator["table"], asset_tables, indicator["code"])

    def test_mapping_rows_reference_upstream_system_primary_keys(self):
        self._seed()
        connection = sqlite3.connect(self.database)
        try:
            rows = connection.execute(
                "SELECT t.upstream_system_id, u.system_pk, u.system_abbr "
                "FROM p_field_mapping_table t "
                "JOIN p_upstream_system u ON u.system_pk = t.upstream_system_id "
                "ORDER BY t.table_pk"
            ).fetchall()
            foreign_keys = connection.execute(
                "PRAGMA foreign_key_list(p_field_mapping_table)"
            ).fetchall()
        finally:
            connection.close()
        self.assertEqual(9, len(rows))
        self.assertTrue(all(row[0] == row[1] for row in rows))
        self.assertEqual({"MEM", "PIM", "OMS", "POS", "IMS", "MKT", "FUL", "SVC"}, {row[2] for row in rows})
        self.assertTrue(any(row[2] == "p_upstream_system" and row[3] == "upstream_system_id" for row in foreign_keys))

    def test_upstream_demo_rules_survive_seed_replay_and_mode_changes(self):
        from scripts.community_demo import BootstrapError, verify_demo_database
        from demo.seed_governance import seed_demo

        subprocess.run([sys.executable, str(ROOT / "scripts" / "schema_migrate.py"), "apply",
                        "--profile", "community_sqlite", "--config", str(self.config_path)],
                       check=True, capture_output=True, text=True)
        seed_demo(self.database)
        common_code_service.invalidate()
        verify_demo_database(self.database)
        service = UpstreamService()
        for attempt in range(2):
            if attempt:
                self._seed()
            systems = service.get_systems()
            self.assertEqual(8, sum(bool(s["unloadTimes"]) for s in systems))
            self.assertEqual(["00:15", "00:30", "00:45"],
                             service.get_system_detail("up_fulfillment")["unloadTimes"])
            sample = service.get_system_admin_detail("up_stock_events")
            self.assertEqual({"minutes": 5, "startTime": "00:00", "endTime": None}, sample["unloadInterval"])
            self.assertEqual([], sample["unloadTimes"])
            with closing(sqlite3.connect(self.database)) as db:
                self.assertEqual([(288, 0)], db.execute(
                    "SELECT unload_count, (SELECT COUNT(*) FROM p_upstream_unload_time t "
                    "WHERE t.system_pk = u.system_pk) FROM p_upstream_system u WHERE system_id = 'up_stock_events'"
                ).fetchall())

        # New fixed times are not seed IDs. A replay must not revive the old
        # fixed children or reactivate the interval of an edited example.
        member = service.get_system_admin_detail("up_member")
        service.update_system("up_member", {**member, "unloadTimes": [], "unloadInterval": sample["unloadInterval"]})
        service.update_system("up_stock_events", {**sample, "unloadTimes": ["09:17"], "unloadInterval": None})
        seed_demo(self.database)
        counts = verify_demo_database(self.database)
        self.assertEqual(18, counts["p_upstream_unload_time"])
        self.assertEqual(11, counts["p_upstream_change_log"])
        self.assertEqual(sample["unloadInterval"], service.get_system_detail("up_member")["unloadInterval"])
        self.assertEqual(["09:17"], service.get_system_detail("up_stock_events")["unloadTimes"])
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual([], db.execute(
                "SELECT unload_time FROM p_upstream_unload_time WHERE system_pk = ?", (member["upstreamSystemId"],)
            ).fetchall())

            db.execute("UPDATE p_upstream_system SET unload_count=1 WHERE system_id='up_member'")
            db.commit()
        with self.assertRaisesRegex(BootstrapError, "Inconsistent upstream schedule"):
            verify_demo_database(self.database)

        # Prior releases changed source_code on any upstream edit. Preserve
        # only the historical binding supported by the actual update log.
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("UPDATE p_upstream_system SET unload_count=288 WHERE system_id='up_member'")
            db.execute("UPDATE p_data_source SET source_code='up_member' WHERE source_id=1")
            db.commit()
        seed_demo(self.database)
        verify_demo_database(self.database)
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("UPDATE p_data_source SET source_code='unrelated' WHERE source_id=1")
            db.commit()
        with self.assertRaisesRegex(BootstrapError, "conflicting upstream demo source"):
            verify_demo_database(self.database)

    def test_interval_example_does_not_claim_an_existing_identity(self):
        from demo.seed_loader import STOCK_EVENTS_ID
        self._seed()
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("UPDATE p_upstream_system SET system_id='independent' WHERE system_pk=?", (STOCK_EVENTS_ID,))
            db.commit()
        with self.assertRaisesRegex(ValueError, "conflicting reference identity in p_upstream_system"):
            self._seed()

        with closing(sqlite3.connect(self.database)) as db:
            db.execute("UPDATE p_upstream_system SET system_id='up_stock_events', is_deleted='Y' WHERE system_pk=?",
                       (STOCK_EVENTS_ID,))
            db.commit()
        with self.assertRaisesRegex(ValueError, "conflicting reference identity in p_upstream_system"):
            self._seed()

    def test_upstream_option_catalog_matches_form_values(self):
        self._seed()
        connection = sqlite3.connect(self.database)
        try:
            db_types = connection.execute(
                "SELECT item_code, item_name, item_value FROM p_code_item "
                "WHERE category_code = 'UPSTREAM_DB_TYPE' ORDER BY display_order"
            ).fetchall()
            depts = connection.execute(
                "SELECT item_code, item_name, item_value FROM p_code_item "
                "WHERE category_code = 'UPSTREAM_DEPT' ORDER BY display_order"
            ).fetchall()
        finally:
            connection.close()

        self.assertEqual(
            [
                ("POSTGRESQL", "PostgreSQL", "PostgreSQL"),
                ("MYSQL", "MySQL", "MySQL"),
                ("ORACLE", "Oracle", "Oracle"),
                ("SQL_SERVER", "SQL Server", "SQL Server"),
                ("MONGODB", "MongoDB", "MongoDB"),
                ("KAFKA", "Kafka", "Kafka"),
                ("OBJECT_STORAGE", "Object Storage", "Object Storage"),
                ("OTHER", "其他", "其他"),
            ],
            db_types,
        )
        self.assertEqual(
            [
                ("PRODUCT_OPERATIONS", "商品运营部", "商品运营部"),
                ("MEMBER_OPERATIONS", "会员运营部", "会员运营部"),
                ("TRADE_OPERATIONS", "交易运营部", "交易运营部"),
                ("STORE_OPERATIONS", "门店运营部", "门店运营部"),
                ("SUPPLY_CHAIN", "供应链部", "供应链部"),
                ("MARKETING", "市场营销部", "市场营销部"),
                ("FULFILLMENT", "履约运营部", "履约运营部"),
                ("CUSTOMER_SERVICE", "客户服务部", "客户服务部"),
            ],
            depts,
        )

    def test_upstream_create_read_edit_and_historical_values(self):
        self._seed()
        service = UpstreamService()
        payload = {
            "id": "uo_ccbs",
            "abbr": "UO_CCBS",
            "name": "uo_ccbs",
            "dbType": "PostgreSQL",
            "host": "uo_ccbs.demo.invalid",
            "db": "UO_CCBS",
            "schema": "PUBLIC",
            "unloadTimes": ["02:00"],
            "status": "enabled",
            "owner": "uo_ccbs",
            "dept": "供应链部",
            "desc": "uo_ccbs",
        }

        created = service._create_system(payload)
        self.assertEqual("PostgreSQL", created["dbType"])
        self.assertEqual("供应链部", created["dept"])
        self.assertEqual(
            {"dbType": "PostgreSQL", "dept": "供应链部"},
            {
                key: service.get_system_detail("uo_ccbs")[key]
                for key in ("dbType", "dept")
            },
        )

        current = service.get_system_admin_detail("uo_ccbs")
        current.update({"dbType": "MySQL", "dept": "商品运营部"})
        updated = service.update_system("uo_ccbs", current)
        self.assertEqual("MySQL", updated["dbType"])
        self.assertEqual("商品运营部", updated["dept"])
        self.assertEqual("MySQL", service.get_system_admin_detail("uo_ccbs")["dbType"])
        self.assertEqual("商品运营部", service.get_system_admin_detail("uo_ccbs")["dept"])

        connection = sqlite3.connect(self.database)
        try:
            connection.execute(
                "UPDATE p_upstream_system SET db_type = ?, dept_name = ? WHERE system_id = ?",
                ("POSTGRESQL", "SUPPLY_CHAIN", "uo_ccbs"),
            )
            connection.commit()
        finally:
            connection.close()

        historical = service.get_system_admin_detail("uo_ccbs")
        self.assertEqual("PostgreSQL", historical["dbType"])
        self.assertEqual("供应链部", historical["dept"])
        normalized = service._normalize_payload(
            {**payload, "id": "uo_ccbs", "dbType": "postgresql", "dept": "SUPPLY_CHAIN"},
            current=historical,
        )
        self.assertEqual("PostgreSQL", normalized["dbType"])
        self.assertEqual("供应链部", normalized["dept"])

    def test_upstream_invalid_options_remain_rejected(self):
        self._seed()
        service = UpstreamService()
        payload = {
            "id": "uo_invalid",
            "abbr": "UO_INVALID",
            "name": "invalid",
            "dbType": "PostgreSQL",
            "host": "invalid.demo.invalid",
            "unloadTimes": ["02:00"],
            "status": "enabled",
            "dept": "供应链部",
        }

        with self.assertRaises(UpstreamValidationError) as db_error:
            service._normalize_payload({**payload, "dbType": "__INVALID__"})
        self.assertEqual(
            [{"field": "dbType", "message": "“__INVALID__”不是有效选项"}],
            db_error.exception.details,
        )

        with self.assertRaises(UpstreamValidationError) as dept_error:
            service._normalize_payload({**payload, "dept": "__INVALID__"})
        self.assertEqual(
            [{"field": "dept", "message": "“__INVALID__”不是有效选项"}],
            dept_error.exception.details,
        )

    def test_manual_code_table_seed_uses_binary_status_values(self):
        self._seed()
        connection = sqlite3.connect(self.database)
        try:
            statuses = connection.execute(
                "SELECT table_code, status_code FROM p_manual_code_table ORDER BY table_id"
            ).fetchall()
        finally:
            connection.close()
        self.assertEqual(
            [
                ("ORDER_STATUS", "enabled"),
                ("CHANNEL_TYPE", "enabled"),
                ("DELIVERY_MODE", "disabled"),
                ("COUNTRY_CODE", "enabled"),
                ("CURRENCY_CODE", "enabled"),
                ("GENDER_CODE", "enabled"),
                ("LANGUAGE_CODE", "enabled"),
                ("ADMIN_DIVISION", "enabled"),
                ("INDUSTRY_CODE", "enabled"),
                ("COUNTRY_CODE_MAP", "enabled"),
                ("BUSINESS_CALENDAR", "enabled"),
            ],
            statuses,
        )

    def test_common_codes_and_paths_are_stable(self):
        self._seed()
        connection = sqlite3.connect(self.database)
        try:
            item_codes = connection.execute(
                "SELECT category_code, item_code FROM p_code_item"
            ).fetchall()
            paths = connection.execute(
                "SELECT id, path_code, parent_id, path_level, full_path, dimension_code "
                "FROM p_indicator_path_config ORDER BY id"
            ).fetchall()
        finally:
            connection.close()
        self.assertEqual(len({(c, i) for c, i in item_codes}), len(item_codes))
        self.assertEqual(len({p[1] for p in paths}), len(paths))
        self.assertEqual(62, len(paths))
        roots = [path for path in paths if path[2] is None]
        self.assertEqual(8, len(roots))
        root_dimensions = {path[5] for path in roots}
        self.assertEqual(
            {"prd", "mem", "ord", "str", "inv", "mkt", "ful", "svc"},
            root_dimensions,
        )
        by_id = {path[0]: path for path in paths}
        for path in paths:
            self.assertEqual(path[4].split("/")[-1], path[1], f"full_path tail for {path[1]}")
            self.assertEqual(len(path[4].split("/")), path[3], f"path_level for {path[1]}")
            self.assertIn(path[5], root_dimensions)
            if path[2] is not None:
                parent = by_id[path[2]]
                self.assertEqual(path[3], parent[3] + 1, path[1])
                self.assertEqual(path[4], f"{parent[4]}/{path[1]}", path[1])
                self.assertEqual(path[5], parent[5], path[1])

    def test_demo_indicator_paths_match_seed_tree_and_dimension_codes(self):
        path_tree = _load_dataset("indicator_paths.json")
        indicators = _load_dataset("indicators.json")
        self.assertEqual([], indicator_path_contract_errors(path_tree, indicators))
        self.assertEqual(16, len(indicators))

        self._seed()
        connection = sqlite3.connect(self.database)
        try:
            seeded = connection.execute(
                "SELECT indicator_id, dimension_code, path_desc "
                "FROM p_indicator_item ORDER BY indicator_pk"
            ).fetchall()
        finally:
            connection.close()
        expected = [
            (item["code"], item["code"][:3].lower(), item["pathDesc"])
            for item in indicators
        ]
        self.assertEqual(expected, seeded)

    def test_path_contract_reports_indicator_and_missing_node(self):
        path_tree = _load_dataset("indicator_paths.json")
        indicators = _load_dataset("indicators.json")
        indicators[0]["pathDesc"] = "PRD > Missing Group > 规模"

        errors = indicator_path_contract_errors(path_tree, indicators)

        self.assertEqual(1, len(errors))
        self.assertIn("PRD00001", errors[0])
        self.assertIn("Missing Group", errors[0])

    def test_seed_rejects_unmatched_indicator_path_before_writes(self):
        original_load = load_dataset

        def load_with_invalid_indicator_path(name):
            data = original_load(name)
            if name == "indicators.json":
                data[0]["pathDesc"] = "PRD > Missing Group > 规模"
            return data

        with patch("demo.seed_loader.load_dataset", side_effect=load_with_invalid_indicator_path):
            with self.assertRaisesRegex(ValueError, "indicator PRD00001: missing path node"):
                self._seed()

        connection = sqlite3.connect(self.database)
        try:
            self.assertEqual(0, connection.execute("SELECT COUNT(*) FROM p_system").fetchone()[0])
            self.assertEqual(0, connection.execute("SELECT COUNT(*) FROM p_indicator_path_config").fetchone()[0])
        finally:
            connection.close()

    def test_seed_rejects_legacy_indicator_path_description_without_overwrite(self):
        self._seed()
        legacy_path_desc = "PRD 商品维度 > 商品运营 > 规模"
        connection = sqlite3.connect(self.database)
        try:
            connection.execute(
                "UPDATE p_indicator_item SET path_desc = ? WHERE indicator_pk = 1",
                (legacy_path_desc,),
            )
            connection.commit()
        finally:
            connection.close()

        with self.assertRaisesRegex(
            ValueError, r"p_indicator_item row \(indicator_pk=1\) conflicts"
        ):
            self._seed()

        connection = sqlite3.connect(self.database)
        try:
            self.assertEqual(
                legacy_path_desc,
                connection.execute(
                    "SELECT path_desc FROM p_indicator_item WHERE indicator_pk = 1"
                ).fetchone()[0],
            )
            self.assertEqual(8, connection.execute("SELECT COUNT(*) FROM p_system").fetchone()[0])
        finally:
            connection.close()

    def test_postgres_and_dws_seed_sql_share_the_canonical_path_contract(self):
        path_tree = _load_dataset("indicator_paths.json")
        indicators = _load_dataset("indicators.json")
        path_codes = [
            row["pathCode"] for row in flatten_indicator_path_tree(path_tree)
        ]

        for dialect in ("postgres", "dws"):
            with self.subTest(dialect=dialect):
                schema = "SeedTarget"
                rendered_schema = '"SeedTarget"' if dialect == "dws" else "seedtarget"
                output = StringIO()
                with patch(
                    "sys.argv",
                    ["seed_postgres.py", "--dialect", dialect, "--schema", schema],
                ):
                    with redirect_stdout(output):
                        render_demo_seed_sql()
                sql = output.getvalue()
                self.assertIn("unload_interval_minutes, unload_start_time, unload_end_time", sql)
                self.assertIn("'up_stock_events','AVL'", sql)
                self.assertIn("288,5,'00:00',NULL", sql)
                self.assertIn("unload_interval_minutes IS NULL", sql)
                registration = sql.split(f"INSERT INTO {rendered_schema}.p_manual_code_registration (")[2].split(";")[0]
                self.assertIn("owner_name = '交易数仓组'", registration)
                self.assertIn("updated_by = 'demo'", registration)
                self.assertIn("全渠道销售与会员来源渠道标准枚举（线上/门店/小程序/直播）。", registration)
                self.assertIn("catalog_name IS NULL AND database_name IS NULL", registration)
                self.assertIn("lower(btrim(category_code,", sql)
                path_guard_start = sql.index(
                    f"INSERT INTO {rendered_schema}.p_indicator_path_config ("
                )
                indicator_guard_start = sql.index(
                    f"INSERT INTO {rendered_schema}.p_indicator_item ("
                )
                path_start = sql.rindex(
                    f"INSERT INTO {rendered_schema}.p_indicator_path_config "
                )
                path_end = sql.index(";", path_start)
                path_insert = sql[path_start:path_end]
                indicator_start = sql.rindex(
                    f"INSERT INTO {rendered_schema}.p_indicator_item "
                )
                indicator_end = sql.index(";", indicator_start)
                indicator_insert = sql[indicator_start:indicator_end]

                self.assertIn(
                    "-- Preflight rejects conflicting existing indicator path/indicator rows",
                    sql,
                )
                self.assertIn("existing.path_code = 'PRD'", sql)
                self.assertIn("existing.path_desc", sql)
                self.assertLess(path_guard_start, sql.index("-- p_admin_user is not seeded"))
                self.assertLess(indicator_guard_start, sql.index("-- p_admin_user is not seeded"))
                self.assertIn("ON CONFLICT (id) DO NOTHING", path_insert)
                self.assertIn("ON CONFLICT (indicator_pk) DO NOTHING", indicator_insert)
                self.assertIn(
                    f"FROM {rendered_schema}.p_indicator_path_config AS existing",
                    sql,
                )
                self.assertIn(
                    f"-- explicit application schema target: {rendered_schema}",
                    sql,
                )
                self.assertNotIn("dwp.", sql)
                write_statements = [
                    line.strip()
                    for line in sql.splitlines()
                    if line.strip().startswith(("INSERT INTO ", "UPDATE "))
                ]
                self.assertTrue(write_statements)
                expected_write_targets = (
                    f"INSERT INTO {rendered_schema}.",
                    f"UPDATE {rendered_schema}.",
                )
                for statement in write_statements:
                    self.assertTrue(
                        statement.startswith(expected_write_targets), statement
                    )
                guarded_sources = [
                    line.strip()
                    for line in sql.splitlines()
                    if line.strip().startswith("FROM ")
                ]
                self.assertTrue(guarded_sources)
                expected_from_target = f"FROM {rendered_schema}."
                self.assertTrue(
                    all(
                        line.startswith(expected_from_target)
                        for line in guarded_sources
                    )
                )
                self.assertFalse(any(f"'{code}'" not in path_insert for code in path_codes))
                self.assertFalse(
                    any(item["pathDesc"] not in indicator_insert for item in indicators)
                )
                self.assertNotIn("UPDATE", path_insert.upper())
                self.assertNotIn("DELETE", path_insert.upper())

    def test_postgres_seed_rejects_unmatched_paths_before_emitting_sql(self):
        original_load = load_dataset

        def load_with_invalid_indicator_path(name):
            data = original_load(name)
            if name == "indicators.json":
                data[0]["pathDesc"] = "PRD > Missing Group > 规模"
            return data

        output = StringIO()
        with patch("demo.seed_loader.load_dataset", side_effect=load_with_invalid_indicator_path):
            with patch(
                "sys.argv",
                ["seed_postgres.py", "--dialect", "postgres", "--schema", "dwp"],
            ):
                with redirect_stdout(output):
                    with self.assertRaisesRegex(
                        ValueError, "indicator PRD00001: missing path node"
                    ):
                        render_demo_seed_sql()
        self.assertEqual("", output.getvalue())

    def test_postgres_seed_requires_explicit_safe_schema_before_output(self):
        invalid_invocations = (
            ["seed_postgres.py", "--dialect", "postgres"],
            [
                "seed_postgres.py",
                "--dialect",
                "postgres",
                "--schema",
                "safe; DROP SCHEMA public",
            ],
        )
        for argv in invalid_invocations:
            with self.subTest(argv=argv):
                output = StringIO()
                error = StringIO()
                with patch("sys.argv", argv):
                    with redirect_stdout(output), redirect_stderr(error):
                        with self.assertRaises(SystemExit) as raised:
                            render_demo_seed_sql()
                self.assertEqual(2, raised.exception.code)
                self.assertEqual("", output.getvalue())

    def test_seed_preserves_and_rejects_legacy_path_rows_before_writes(self):
        connection = sqlite3.connect(self.database)
        try:
            connection.execute(
                "INSERT INTO p_indicator_path_config "
                "(id, parent_id, path_code, path_name, dimension_code, path_level, "
                "full_path, sort_order, status, remark) "
                "VALUES (1, NULL, 'RETL', '零售经营分析', 'retail', 1, 'RETL', 1, 'enabled', 'legacy demo row')"
            )
            connection.commit()
        finally:
            connection.close()

        with self.assertRaisesRegex(
            ValueError, r"p_indicator_path_config row \(id=1\) conflicts"
        ):
            self._seed()

        connection = sqlite3.connect(self.database)
        try:
            self.assertEqual(0, connection.execute("SELECT COUNT(*) FROM p_system").fetchone()[0])
            self.assertEqual(
                [("RETL",)],
                connection.execute(
                    "SELECT path_code FROM p_indicator_path_config WHERE id = 1"
                ).fetchall(),
            )
            self.assertEqual(0, connection.execute("SELECT COUNT(*) FROM p_indicator_item").fetchone()[0])
        finally:
            connection.close()

    def test_fresh_demo_push_auth_matches_contract_and_edit_succeeds(self):
        self._seed()
        connection = sqlite3.connect(self.database)
        try:
            rows = connection.execute(
                "SELECT system_code, auth_type FROM p_push_system ORDER BY system_code"
            ).fetchall()
        finally:
            connection.close()

        self.assertEqual({DEMO_PUSH_AUTH_TYPE}, {row[1] for row in rows})
        self.assertTrue(all(row[1] in DEFAULT_PUSH_AUTH_TYPES for row in rows))

        service = PushService()
        current = service.get_push_system_admin_detail("DEMO_BI")
        current["name"] = "零售经营看板（已编辑）"
        service.update_push_system("DEMO_BI", current)

        updated = service.get_push_system_admin_detail("DEMO_BI")
        self.assertEqual("零售经营看板（已编辑）", updated["name"])
        self.assertEqual(DEMO_PUSH_AUTH_TYPE, updated["auth"])

    def test_seed_repairs_legacy_demo_auth_idempotently_and_preserves_valid_auth(self):
        self._seed()
        connection = sqlite3.connect(self.database)
        try:
            connection.execute(
                "UPDATE p_push_system SET auth_type = ? "
                "WHERE system_code = 'DEMO_BI'",
                (LEGACY_DEMO_PUSH_AUTH_TYPE,),
            )
            connection.execute(
                "UPDATE p_push_system SET auth_type = ?, created_by = ? "
                "WHERE system_code = 'DEMO_REPL'",
                ("账号密码", "operator"),
            )
            connection.commit()
        finally:
            connection.close()

        self._seed()
        connection = sqlite3.connect(self.database)
        try:
            repaired = connection.execute(
                "SELECT system_code, auth_type, created_by FROM p_push_system "
                "WHERE system_code IN ('DEMO_BI', 'DEMO_REPL') ORDER BY system_code"
            ).fetchall()
        finally:
            connection.close()

        self.assertEqual(
            [
                ("DEMO_BI", DEMO_PUSH_AUTH_TYPE, "demo"),
                ("DEMO_REPL", "账号密码", "operator"),
            ],
            repaired,
        )

        self._seed()
        connection = sqlite3.connect(self.database)
        try:
            self.assertEqual(
                repaired,
                connection.execute(
                    "SELECT system_code, auth_type, created_by FROM p_push_system "
                    "WHERE system_code IN ('DEMO_BI', 'DEMO_REPL') ORDER BY system_code"
                ).fetchall(),
            )
        finally:
            connection.close()

    def test_push_update_keeps_auth_validation_strict(self):
        self._seed()
        service = PushService()
        current = service.get_push_system_admin_detail("DEMO_BI")
        current["auth"] = LEGACY_DEMO_PUSH_AUTH_TYPE

        with self.assertRaises(PushValidationError) as error:
            service.update_push_system("DEMO_BI", current)

        self.assertEqual(
            [
                {
                    "field": "auth",
                    "message": f"auth 不在允许范围内: {LEGACY_DEMO_PUSH_AUTH_TYPE}",
                }
            ],
            error.exception.details,
        )
        self.assertEqual(
            DEMO_PUSH_AUTH_TYPE,
            service.get_push_system_admin_detail("DEMO_BI")["auth"],
        )

    def test_demo_seed_quality_and_readiness_contract(self):
        """Regression contract for #669: realistic retail seed, clean schemas, full associations, and readiness."""
        from backend.app.services.portal_service import portal_service

        self._seed()
        connection = sqlite3.connect(self.database)
        try:
            # 1. No duplicated DWS_DWS / DWS_DWD / DWS_DWM schema prefixes.
            schemas = {
                row[0]
                for row in connection.execute("SELECT DISTINCT schema_name FROM p_asset_table")
            }
            self.assertEqual({"dwd", "dwm", "dws"}, schemas)

            # 2. Owners are split across domain groups (not a single placeholder group).
            owners = {
                row[0]
                for row in connection.execute("SELECT DISTINCT owner_name FROM p_asset_table")
            }
            self.assertGreaterEqual(len(owners), 6)
            self.assertNotIn("演示数据维护组", owners)

            # 3. All 16 indicators have non-empty formula, SQL, aggregation, and authoritative source link.
            ind_rows = connection.execute(
                "SELECT indicator_id, aggregation_code, caliber_formula, caliber_sql, registered_date "
                "FROM p_indicator_item"
            ).fetchall()
            self.assertEqual(16, len(ind_rows))
            dates = set()
            for code, agg, formula, sql_text, reg_date in ind_rows:
                self.assertTrue(agg, f"missing aggregation for {code}")
                self.assertTrue(formula, f"missing formula for {code}")
                self.assertTrue(sql_text, f"missing sql for {code}")
                dates.add(reg_date)
            self.assertGreaterEqual(len(dates), 8)

            # 4. All 8 reports have purpose, period, caliber, related tables and related indicators.
            rpt_rows = connection.execute(
                "SELECT report_code, purpose_desc, stat_period_code, date_caliber_code, "
                "related_tables_json, related_indicators_json FROM p_report_asset"
            ).fetchall()
            self.assertEqual(8, len(rpt_rows))
            for code, purpose, period, caliber, tables_json, inds_json in rpt_rows:
                self.assertTrue(purpose, f"missing purpose for {code}")
                self.assertTrue(period, f"missing period for {code}")
                self.assertTrue(caliber, f"missing caliber for {code}")
                self.assertTrue(json.loads(tables_json), f"missing relatedTables for {code}")
                self.assertTrue(json.loads(inds_json), f"missing relatedIndicators for {code}")

            # 5. All 40 roots have distinct English names, descriptions, and examples.
            root_rows = connection.execute(
                "SELECT root_abbr, root_en_name, root_desc, root_example FROM p_root_item"
            ).fetchall()
            self.assertEqual(40, len(root_rows))
            for abbr, en, desc, example in root_rows:
                self.assertNotEqual(abbr.lower(), (en or "").lower(), f"pending root {abbr}")
                self.assertTrue(desc, f"missing root_desc for {abbr}")
                self.assertTrue(example, f"missing root_example for {abbr}")

            # 6. Lineage snapshot is fresh with timezone and covers all 30 topic tables.
            snap = connection.execute(
                "SELECT snapshot_id, generated_at FROM p_lineage_snapshot WHERE status_code = 'ACTIVE'"
            ).fetchone()
            self.assertIsNotNone(snap)
            self.assertNotEqual("demo-lineage-20260712-001", snap[0])
            self.assertIn("+08:00", str(snap[1]))
        finally:
            connection.close()

        readiness = {item["moduleId"]: item for item in portal_service.get_readiness()}
        self.assertEqual((readiness["lineage"]["numerator"], readiness["lineage"]["denominator"]), (30, 40))
        self.assertEqual(readiness["lineage"]["percentage"], 75.0)
        for module_id in ("data-warehouse", "root", "indicator", "report", "apiAsset"):
            self.assertGreaterEqual(
                readiness[module_id]["percentage"],
                90.0,
                f"expected high readiness for {module_id}, got {readiness[module_id]}",
            )


if __name__ == "__main__":
    unittest.main()
