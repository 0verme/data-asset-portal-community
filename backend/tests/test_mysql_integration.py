from __future__ import annotations

import os
import subprocess
import sys
import unittest
import uuid
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, insert, select
from sqlalchemy.exc import IntegrityError

from backend.app.db.core import execute_core, fetch_all_core
from backend.app.db.facade import (
    clear_engine_cache,
    database_transaction,
    execute_many,
    execute_sql,
    fetch_all,
    get_db_profile,
    get_engine,
)
from backend.app.db.mysql_adapter import connect as connect_mysql
from backend.app.db.tables import admin_user
from backend.app.migrations.lineage_clock import missing_objects
from backend.app.migrations.schema import reflect_schema
from backend.scripts.schema_migrate import repository_alembic_head
from backend.tests.health_capture_mysql import MySQLHealthCaptureContract
from backend.tests.test_catalog_list_pagination import _CatalogPaginationContract


MYSQL_PROFILE = "TEST_MYSQL_DATABASE_PROFILE"
MYSQL_CONFIG = "TEST_MYSQL_DATABASE_CONFIG_PATH"
REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATE = REPO_ROOT / "backend" / "scripts" / "schema_migrate.py"
LEGACY_REVISION = "0010_field_mapping_identity"

# Mirrors the reported production maximum: 84 characters / 225 UTF-8 bytes.
REAL_WORLD_FREQ_DESC = (
    "每日早中晚三次增量推送；每周日凌晨全量推送；每月最后一天全量推送并生成对账文件，"
    "遇法定节假日顺延至节后首个工作日，结果写入推送变更日志并留痕· 07:30/23:00."
)
# PostgreSQL/MySQL count VARCHAR(n) in characters, so the pre-upgrade rejection
# probe must exceed 200 characters instead of 200 bytes.
OVER_CAPACITY_FREQ_DESC = "推送" * 125


def mysql_configured() -> bool:
    return bool(os.getenv(MYSQL_PROFILE) and Path(os.getenv(MYSQL_CONFIG, "")).is_file())


@unittest.skipUnless(mysql_configured(), "set dedicated MySQL integration profile/config")
class MySQLHealthCaptureTests(MySQLHealthCaptureContract, unittest.TestCase):
    """Run online capture under the same server and collation as portal CRUD."""


@unittest.skipUnless(mysql_configured(), "set dedicated MySQL integration profile/config")
class MySQLCatalogPaginationTests(_CatalogPaginationContract, unittest.TestCase):
    """Exercise the shared catalog suite under the real MySQL CI collation."""

    provider = "mysql"
    profile_env = MYSQL_PROFILE
    config_env = MYSQL_CONFIG

    def test_legacy_manual_enums_use_the_column_collation_for_counts_and_filters(self):
        from backend.app.db.core import next_pk
        from backend.app.db.tables import manual_code_table as header

        with self._manual_transaction() as service:
            before = service.get_tables_page()["stats"]
            start = next_pk(self.profile, header, header.c.table_id)
            service._db.insert_rows(header, [
                dict(table_id=start + i, table_code=self.prefix + str(i), table_name="历史",
                     table_style=style, status_code=status)
                for i, (style, status) in enumerate((
                    ("enum", "enabled"), ("ENUM", "ENABLED"), ("énum", "énabled"), ("DIM", "DISABLED"),
                ))
            ])
            filters = dict(keyword=self.prefix, style="enum", status="enabled")
            page = service.get_tables_page(**filters)
            self.assertEqual(3, page["total"])
            self.assertEqual(before["enabled"] + 3, page["stats"]["enabled"])
            self.assertEqual(before["disabled"] + 1, page["stats"]["disabled"])
            self.assertEqual({"enabled": 3, "disabled": 0}, page["facets"]["statuses"])
            self.assertEqual({"enum": 3}, page["facets"]["styles"])
            self.assertEqual(page["items"], service.get_tables(**filters))
            self.assertEqual({str(start + i) for i in range(3)}, {item["id"] for item in page["items"]})
            for item in page["items"]:
                self.assertEqual(("enum", "enabled"), (item["style"], item["status"]))
                self.assertEqual(item, service.get_table(item["id"]))

    def test_asset_drilldown_expansion_with_distinct_connection_collations(self):
        # Use dedicated sessions so no test can change a pooled connection.
        for collation in ("utf8mb4_unicode_ci", "utf8mb4_0900_ai_ci", "utf8mb4_bin"):
            for profile in ("internal", "strict"):
                with self.subTest(collation=collation, profile=profile):
                    def connect(_name, *, config):
                        connection = connect_mysql({**config, "collation": collation})
                        with connection.cursor() as cursor:
                            cursor.execute("SELECT @@collation_connection")
                            self.assertEqual(collation, cursor.fetchone()[0])
                        return connection

                    with patch("backend.app.services.search_provider.connect_with_profile", side_effect=connect):
                        result, reads = self._keyword(
                            self.prefix + "missing", "asset", terms=(self.prefix + "live_field", self.live_name),
                            profile=profile,
                        )
                    self.assertEqual(2, result["total"])
                    self.assertEqual(self.asset_ids, [item["assetId"] for item in result["groups"][0]["items"]])
                    self.assertEqual([0, 2, 3], reads)


@unittest.skipUnless(mysql_configured(), "set dedicated MySQL integration profile/config")
class MySQLIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.profile = os.environ[MYSQL_PROFILE]
        self.environment = patch.dict(
            os.environ,
            {
                "ASSET_DB_PROFILE": self.profile,
                "ASSET_DB_CONFIG_PATH": os.environ[MYSQL_CONFIG],
            },
            clear=False,
        )
        self.environment.start()
        clear_engine_cache()
        execute_core(self.profile, delete(admin_user).where(admin_user.c.username.like("contract-%")))

    def tearDown(self):
        clear_engine_cache()
        self.environment.stop()

    def test_source_directory_joins_historical_lineage_collations(self):
        from sqlalchemy import Column, MetaData, Table, true
        from backend.app.services import reference_candidate_evidence as evidence

        # 0003 could inherit the database collation. Use the real evidence
        # query and session-local relations with the two different defaults.
        with get_engine(self.profile).begin() as db:
            tables = {}
            try:
                for key in ("pair", "lineage_snapshot", "lineage_edge", "lineage_node"):
                    model = getattr(evidence, key)
                    temp = Table(
                        "test_" + model.name, MetaData(), *(Column(c.name, c.type) for c in model.c),
                        prefixes=["TEMPORARY"], mysql_charset="utf8mb4",
                        mysql_collate="utf8mb4_0900_ai_ci" if key == "pair" else "utf8mb4_unicode_ci",
                    )
                    temp.create(db)
                    tables[key] = temp
                # The final byte distinguishes these 256-character endpoints.
                snapshot = "metadata-" + "a" * 56
                src = "table:" + "x" * 249 + "a"
                dst = src[:-1] + "b"
                keys = dict(snapshot_id=snapshot, source_node_id=src, target_node_id=dst)
                collector, version = evidence.lineage.PAIRED_TOOLKIT_COLLECTOR
                db.execute(tables["lineage_snapshot"].insert(), {
                    "snapshot_id": snapshot, "generator_name": collector, "generator_version": version,
                })
                db.execute(tables["pair"].insert(), dict(keys, fact_count=1, program_count=1))
                edge = dict(keys, source_record_id="task1", kind_code=evidence.lineage.BUSINESS_FACT_KIND,
                            evidence_type=evidence.lineage.BUSINESS_PROGRAM_EVIDENCE)
                db.execute(tables["lineage_edge"].insert(), [
                    dict(edge, edge_id="match"), dict(edge, edge_id="case", source_node_id=src.upper()),
                    dict(edge, edge_id="reversed", source_node_id=dst, target_node_id=src),
                ])
                db.execute(tables["lineage_node"].insert(), {
                    "snapshot_id": snapshot, "node_id": "task1", "kind_code": "task", "node_name": "program",
                })
                with patch.multiple(evidence, **tables):
                    row = db.execute(evidence._fact_rows(true(), true(), True)).mappings().one()
                    self.assertEqual(("match", "program"), (row["edge_id"], row["program_name"]))
            finally:
                for temp in tables.values():
                    db.exec_driver_sql(f"DROP TEMPORARY TABLE {temp.name}")

    def test_lineage_clock_cannot_come_from_a_different_physical_table(self):
        config = get_db_profile(self.profile)
        with get_engine(self.profile).begin() as db:
            model = reflect_schema(db.connection, config)
            self.assertEqual(([], False), missing_objects(model, "mysql"))
            if db.exec_driver_sql("SELECT @@lower_case_table_names").scalar_one() == 0:
                # Only a case-sensitive server can hold both names at once.
                db.exec_driver_sql("CREATE TABLE P_LINEAGE_EDGE (generated_at_utc DATETIME(6))")
                try:
                    with self.assertRaisesRegex(ValueError, "Conflicting definition"):
                        reflect_schema(db.connection, config)
                finally:
                    db.exec_driver_sql("DROP TABLE P_LINEAGE_EDGE")

    def test_catalog_capacity_preflights_every_table_and_resumes_partial_upgrades(self):
        revision = import_module("backend.alembic.versions.0030_catalog_write_capacity")
        suffix = uuid.uuid4().hex
        report, metric, history = (f"{prefix}_{suffix}" for prefix in ("report", "metric", "history"))
        targets = {
            report: {"related_tables_json": False, "related_indicators_json": False},
            metric: {"caliber_sql": True},
            history: {"before_json": True, "after_json": True},
        }
        with get_engine(self.profile).begin() as db, patch.dict(revision.MYSQL_TARGETS, targets, clear=True):
            execute = db.exec_driver_sql
            definitions = {
                report: "related_tables_json TEXT COLLATE utf8mb4_bin NOT NULL, related_indicators_json LONGTEXT NOT NULL",
                metric: "caliber_sql MEDIUMTEXT, caliber_formula TEXT",
                history: "before_json TEXT, after_json VARCHAR(64)",
            }
            created = []
            try:
                for table, definition in definitions.items():
                    execute(f"CREATE TABLE {table} ({definition}) DEFAULT CHARACTER SET utf8mb4")
                    created.append(table)
                execute(f"""INSERT INTO {report} VALUES ('["旧表"]', '[]')""")
                execute(f"INSERT INTO {metric} (caliber_sql) VALUES ('原口径')")
                execute(f"INSERT INTO {history} VALUES (NULL, '旧快照')")
                with Operations.context(MigrationContext.configure(db)):
                    for invalid in ("VARCHAR(64)", "TEXT NOT NULL", "TEXT COMMENT 'preserve'"):
                        execute(f"ALTER TABLE {history} MODIFY after_json {invalid}")
                        with self.subTest(invalid=invalid), self.assertRaisesRegex(RuntimeError, "after_json"):
                            revision.upgrade()
                        self.assertEqual("text", execute(f"SHOW COLUMNS FROM {report}").first()[1])
                        self.assertEqual("mediumtext", execute(f"SHOW COLUMNS FROM {metric}").first()[1])
                    execute(f"ALTER TABLE {history} MODIFY after_json TEXT")
                    revision.upgrade()
                    revision.upgrade()
                self.assertEqual(('["旧表"]', "[]"), tuple(execute(f"SELECT * FROM {report}").one()))
                self.assertEqual("原口径", execute(f"SELECT caliber_sql FROM {metric}").scalar_one())
                self.assertEqual((None, "旧快照"), tuple(execute(f"SELECT * FROM {history}").one()))
                self.assertIn("utf8mb4_bin", execute(f"SHOW CREATE TABLE {report}").one()[1])
                for table, columns in targets.items():
                    actual = {r[0]: (r[1], r[2]) for r in execute(f"SHOW COLUMNS FROM {table}")}
                    if table == metric:
                        self.assertEqual(("text", "YES"), actual.pop("caliber_formula"))
                    self.assertEqual({
                        name: ("longtext", "YES" if nullable else "NO")
                        for name, nullable in columns.items()
                    }, actual)
                    for name in columns:
                        execute(f"UPDATE {table} SET {name} = REPEAT('🌾', 20000)")
                        self.assertEqual(80000, execute(f"SELECT OCTET_LENGTH({name}) FROM {table}").scalar_one())
            finally:
                for table in reversed(created):
                    execute(f"DROP TABLE {table}")

    def test_push_audit_upgrade_checks_both_tables_preserves_values_and_resumes(self):
        revision = import_module("backend.alembic.versions.0029_push_audit_capacity")
        suffix = uuid.uuid4().hex
        history, audit = f"history_{suffix}", f"audit_{suffix}"
        targets = {history: ("before_json", "after_json"), audit: ("request_params",)}
        with get_engine(self.profile).begin() as db, patch.dict(revision.AUDIT_COLUMNS, targets, clear=True):
            execute = db.exec_driver_sql
            execute(f"CREATE TABLE {history} (before_json TEXT COLLATE utf8mb4_bin, after_json LONGTEXT) "
                    "DEFAULT CHARACTER SET utf8mb4")
            try:
                execute(f"INSERT INTO {history} VALUES ('旧值', NULL)")
                execute(f"CREATE TABLE {audit} (request_params VARCHAR(64)) DEFAULT CHARACTER SET utf8mb4")
                try:
                    with Operations.context(MigrationContext.configure(db)):
                        with self.assertRaisesRegex(RuntimeError, "Incompatible audit column"):
                            revision.upgrade()
                        self.assertEqual("text", execute(f"SHOW COLUMNS FROM {history}").first()[1])
                        execute(f"ALTER TABLE {audit} MODIFY request_params TEXT")
                        revision.upgrade()
                        revision.upgrade()
                    self.assertEqual(("旧值", None), tuple(execute(f"SELECT * FROM {history}").one()))
                    self.assertIn("utf8mb4_bin", execute(f"SHOW CREATE TABLE {history}").one()[1])
                    for name, columns in targets.items():
                        self.assertEqual(["longtext"] * len(columns),
                                         [row[1] for row in execute(f"SHOW COLUMNS FROM {name}")])
                finally:
                    execute(f"DROP TABLE {audit}")
            finally:
                execute(f"DROP TABLE {history}")

    def test_crud_batch_pagination_unique_constraint_and_rollback(self):
        execute_many(
            self.profile,
            "INSERT INTO __app__.p_admin_user "
            "(id, username, password_hash, status, role) VALUES (?, ?, ?, ?, ?)",
            [
                (910001, "contract-a", "hash", "ACTIVE", "admin"),
                (910002, "contract-b", "hash", "ACTIVE", "admin"),
            ],
        )
        execute_core(
            self.profile,
            insert(admin_user).values(
                id=910005,
                username="contract-中文😀",
                password_hash="hash",
                display_name="演示用户😀",
                last_login_at=None,
                status="ACTIVE",
                role="admin",
            ),
        )
        columns, rows = fetch_all_core(
            self.profile,
            select(admin_user.c.username, admin_user.c.display_name, admin_user.c.last_login_at)
            .where(admin_user.c.username == "contract-中文😀"),
        )
        self.assertEqual(["username", "display_name", "last_login_at"], columns)
        self.assertEqual([("contract-中文😀", "演示用户😀", None)], rows)
        columns, rows = fetch_all_core(
            self.profile,
            select(admin_user.c.username)
            .where(admin_user.c.username.like("contract-%"))
            .order_by(admin_user.c.username)
            .limit(1)
            .offset(1),
        )
        self.assertEqual(["username"], columns)
        self.assertEqual([("contract-b",)], rows)

        with self.assertRaises(IntegrityError):
            execute_core(
                self.profile,
                insert(admin_user).values(
                    id=910003,
                    username="contract-a",
                    password_hash="hash",
                    status="ACTIVE",
                    role="admin",
                ),
            )

        with self.assertRaisesRegex(RuntimeError, "force rollback"), database_transaction():
            execute_core(
                self.profile,
                insert(admin_user).values(
                    id=910004,
                    username="contract-rollback",
                    password_hash="hash",
                    status="ACTIVE",
                    role="admin",
                ),
            )
            raise RuntimeError("force rollback")
        _, rows = fetch_all_core(
            self.profile,
            select(admin_user.c.username).where(admin_user.c.username == "contract-rollback"),
        )
        self.assertEqual([], rows)


@unittest.skipUnless(mysql_configured(), "set dedicated MySQL integration profile/config")
class MySQLCapacityMigrationTests(unittest.TestCase):
    """Run the migration CLI on disposable MySQL integration fixtures."""

    def setUp(self):
        self.profile = os.environ[MYSQL_PROFILE]
        self.config_path = Path(os.environ[MYSQL_CONFIG])
        self.environment = patch.dict(
            os.environ,
            {"ASSET_DB_PROFILE": self.profile, "ASSET_DB_CONFIG_PATH": str(self.config_path)},
            clear=False,
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)
        clear_engine_cache()
        self.addCleanup(clear_engine_cache)
        schema = get_db_profile(self.profile).get("schema")
        self.prefix = f"{schema}." if schema else ""
        self.addCleanup(self._delete_probe_rows)
        self._delete_probe_rows()

    def _delete_probe_rows(self):
        execute_sql(
            self.profile,
            f"DELETE FROM {self.prefix}p_push_job WHERE job_code LIKE 'dap315-%'",
        )
        execute_sql(
            self.profile,
            f"DELETE FROM {self.prefix}p_push_system WHERE system_code LIKE 'dap315-%'",
        )

    def _scalar(self, sql, params=None):
        _, rows = fetch_all(self.profile, sql, params=params)
        return rows[0][0]

    def _run_cli(self, command):
        environment = dict(os.environ)
        environment.setdefault("APP_SECRET_KEY", "test-only-migration-secret")
        return subprocess.run(
            [
                sys.executable,
                str(MIGRATE),
                command,
                "--profile",
                self.profile,
                "--config",
                str(self.config_path),
            ],
            cwd=REPO_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=180,
        )

    def test_catalog_capacity_cli_preserves_0029_and_stops_on_drift(self):
        report = f"{self.prefix}p_report_asset"
        metric = f"{self.prefix}p_indicator_item"
        history = f"{self.prefix}p_indicator_change_log"
        ledger = f"{self.prefix}alembic_version"
        for table in (report, metric, history):
            if self._scalar(f"SELECT EXISTS (SELECT 1 FROM {table})"):
                self.skipTest("requires empty disposable MySQL catalog fixtures")
        execute_sql(self.profile, f"ALTER TABLE {report} MODIFY related_tables_json TEXT NOT NULL, "
                                  "MODIFY related_indicators_json TEXT NOT NULL")
        execute_sql(self.profile, f"ALTER TABLE {metric} MODIFY caliber_sql TEXT, MODIFY caliber_formula MEDIUMTEXT")
        execute_sql(self.profile, f"ALTER TABLE {history} MODIFY before_json TEXT, MODIFY after_json TEXT")
        execute_sql(self.profile, f"INSERT INTO {history} (change_id, indicator_id, change_type, after_json) "
                                  "VALUES (1, 'dap-capacity', 'CREATE_INDICATOR', ?)", params=['["旧快照"]'])
        self.addCleanup(execute_sql, self.profile,
                        f"DELETE FROM {history} WHERE change_id = 1 AND indicator_id = 'dap-capacity'")
        execute_sql(self.profile, f"UPDATE {ledger} SET version_num = '0029_push_audit_capacity'")

        try:
            rejected = self._run_cli("apply")
        finally:
            execute_sql(self.profile, f"ALTER TABLE {metric} MODIFY caliber_formula TEXT")
        self.assertNotEqual(0, rejected.returncode)
        self.assertIn("caliber_formula", rejected.stderr)
        self.assertEqual("0029_push_audit_capacity", self._scalar(f"SELECT version_num FROM {ledger}"))
        self.assertEqual(5, self._scalar(
            "SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND data_type = 'text' "
            "AND ((table_name = 'p_report_asset' AND column_name IN ('related_tables_json', 'related_indicators_json')) "
            "OR (table_name = 'p_indicator_item' AND column_name = 'caliber_sql') "
            "OR (table_name = 'p_indicator_change_log' AND column_name IN ('before_json', 'after_json')))"
        ))

        for command in ("apply", "verify", "apply", "verify"):
            result = self._run_cli(command)
            self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(repository_alembic_head(), self._scalar(f"SELECT version_num FROM {ledger}"))
        self.assertEqual('["旧快照"]', self._scalar(f"SELECT after_json FROM {history} WHERE change_id = 1"))

    def test_existing_200_column_upgrades_to_1000_and_keeps_all_values(self):
        job_table = f"{self.prefix}p_push_job"
        system_table = f"{self.prefix}p_push_system"
        execute_sql(
            self.profile,
            f"INSERT INTO {system_table} "
            "(system_id, system_code, system_name, system_abbr, protocol_type, host_name, port_no) "
            "VALUES (315001, 'dap315-mysql', 'DAP 315 system', 'D315', 'SFTP', 'dap315.invalid', 22)",
        )
        execute_sql(
            self.profile,
            f"INSERT INTO {job_table} "
            "(job_id, system_id, job_code, job_name, target_file_name, freq_desc) "
            "VALUES (315001, 315001, 'dap315-mysql-legacy', 'DAP 315 legacy job', 'dap315.csv', '每日')",
        )
        execute_sql(self.profile, f"ALTER TABLE {job_table} MODIFY freq_desc VARCHAR(200)")
        execute_sql(
            self.profile,
            f"UPDATE {self.prefix}alembic_version SET version_num = '{LEGACY_REVISION}'",
        )
        self.assertEqual(
            200,
            self._scalar(
                "SELECT character_maximum_length FROM information_schema.columns "
                "WHERE table_schema = DATABASE() AND table_name = 'p_push_job' "
                "AND column_name = 'freq_desc'"
            ),
        )

        with self.assertRaises(Exception) as raised:
            execute_sql(
                self.profile,
                f"INSERT INTO {job_table} "
                "(job_id, system_id, job_code, job_name, target_file_name, freq_desc) "
                "VALUES (315002, 315001, 'dap315-mysql-too-long', 'DAP 315 long job', "
                "'dap315-long.csv', ?)",
                params=[OVER_CAPACITY_FREQ_DESC],
            )
        self.assertIn("too long", str(raised.exception).lower())

        applied = self._run_cli("apply")
        self.assertEqual(0, applied.returncode, applied.stderr)
        verified = self._run_cli("verify")
        self.assertEqual(0, verified.returncode, verified.stderr)
        self.assertIn("verify=ok", verified.stdout)

        self.assertEqual(
            repository_alembic_head(),
            self._scalar(f"SELECT version_num FROM {self.prefix}alembic_version"),
        )
        self.assertEqual(
            1000,
            self._scalar(
                "SELECT character_maximum_length FROM information_schema.columns "
                "WHERE table_schema = DATABASE() AND table_name = 'p_push_job' "
                "AND column_name = 'freq_desc'"
            ),
        )
        self.assertEqual(
            "每日",
            self._scalar(f"SELECT freq_desc FROM {job_table} WHERE job_id = 315001"),
        )
        execute_sql(
            self.profile,
            f"INSERT INTO {job_table} "
            "(job_id, system_id, job_code, job_name, target_file_name, freq_desc) "
            "VALUES (315002, 315001, 'dap315-mysql-long', 'DAP 315 long job', "
            "'dap315-long.csv', ?)",
            params=[REAL_WORLD_FREQ_DESC],
        )
        self.assertEqual(
            REAL_WORLD_FREQ_DESC,
            self._scalar(f"SELECT freq_desc FROM {job_table} WHERE job_id = 315002"),
        )
        execute_sql(
            self.profile,
            f"INSERT INTO {job_table} "
            "(job_id, system_id, job_code, job_name, target_file_name, freq_desc) "
            "VALUES (315003, 315001, 'dap315-mysql-over-capacity', 'DAP 315 over capacity', "
            "'dap315-over.csv', ?)",
            params=[OVER_CAPACITY_FREQ_DESC],
        )
        self.assertEqual(
            OVER_CAPACITY_FREQ_DESC,
            self._scalar(f"SELECT freq_desc FROM {job_table} WHERE job_id = 315003"),
        )


if __name__ == "__main__":
    unittest.main()
