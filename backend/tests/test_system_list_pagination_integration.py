"""Real provider pagination contracts on isolated, explicitly opted-in databases.

SQLite always runs. PostgreSQL/MySQL use the repository's dedicated TEST_*
profiles (including CI disposable services), never an ambient application
profile. Only synthetic, uniquely named task objects are written/cleaned.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from sqlalchemy import delete, func, insert, select, update

from backend.app.db.core import execute_statements_core, fetch_all_core, next_pk
from backend.app.db.facade import (
    active_transaction_connection, clear_engine_cache, connect_with_profile, database_transaction, get_db_profile,
)
from backend.app.db.tables import (
    operation_log, push_change_log, push_job, push_job_field, push_system, upstream_system, upstream_unload_time,
)
from backend.app.migrations.schema import initialize
from backend.app.services.common_code_service import common_code_service
from backend.app.services.push_service import (
    PushDataSourceError, PushJobNotFoundError, PushService, PushSystemNotFoundError,
)
from backend.app.services.upstream_service import UpstreamService


def _configured(profile_key, config_key):
    return bool(os.getenv(profile_key) and Path(os.getenv(config_key, "")).is_file())


class _RecordingCursor:
    """Delegate to the actual driver; record only successfully executed SQL."""
    def __init__(self, cursor, record):
        self.cursor = cursor
        self.record = record

    def execute(self, sql, params=None):
        started = perf_counter()
        result = self.cursor.execute(sql) if params is None else self.cursor.execute(sql, params)
        self.record.append((str(sql), params, (perf_counter() - started) * 1000))
        return result

    def executemany(self, sql, params):
        return self.cursor.executemany(sql, params)

    def __getattr__(self, name):
        return getattr(self.cursor, name)


class _RecordingConnection:
    def __init__(self, connection, record):
        self.connection = connection
        self.record = record

    def cursor(self, *args, **kwargs):
        return _RecordingCursor(self.connection.cursor(*args, **kwargs), self.record)

    def __getattr__(self, name):
        return getattr(self.connection, name)


class _SystemPaginationContract:
    provider = "sqlite"
    profile_env = ""
    config_env = ""

    def setUp(self):
        if self.provider == "sqlite":
            temporary = tempfile.TemporaryDirectory(prefix="dap-464-provider-")
            self.addCleanup(temporary.cleanup)
            database = Path(temporary.name) / "pagination.sqlite"
            config_path = Path(temporary.name) / "config.yaml"
            config_path.write_text(
                f"profiles:\n  dap_464_sqlite:\n    type: sqlite\n    database: '{database.as_posix()}'\n",
                encoding="utf-8",
            )
            self.profile = "dap_464_sqlite"
        else:
            self.profile = os.environ[self.profile_env]
            config_path = Path(os.environ[self.config_env])
        environment = patch.dict(os.environ, {
            "ASSET_DB_PROFILE": self.profile, "ASSET_DB_CONFIG_PATH": str(config_path),
        })
        environment.start()
        self.addCleanup(environment.stop)
        # Explicit dedicated profiles must not be silently redirected by a
        # developer's ambient application connection overrides.
        for key in ("TYPE", "HOST", "PORT", "DATABASE", "USER", "PASSWORD", "DSN", "JDBC_URL"):
            os.environ.pop(f"ASSET_DB_{key}", None)
        clear_engine_cache()
        self.addCleanup(clear_engine_cache)
        config = get_db_profile(self.profile)
        self.assertEqual(self.provider, config["type"])
        if self.provider == "sqlite":
            connection = connect_with_profile(self.profile)
            try:
                self.assertTrue(initialize(connection, config, "sqlite"))
            finally:
                connection.close()
        dictionary_profile = patch.object(common_code_service, "_db_profile", self.profile)
        dictionary_profile.start()
        self.addCleanup(dictionary_profile.stop)
        self.upstream = UpstreamService()
        self.push = PushService()
        self.baseline_up = self.upstream.get_system_page(page=1, page_size=1)["stats"]["systemCount"]
        self.baseline_push = self.push.get_push_system_page(page=1, page_size=1)["stats"]
        self.prefix = f"D464_{uuid.uuid4().hex[:8]}_"
        self.job_keyword = f"jobneedle{uuid.uuid4().hex[:8]}"
        up_start = next_pk(self.profile, upstream_system, upstream_system.c.system_pk)
        push_start = next_pk(self.profile, push_system, push_system.c.system_id)
        job_start = next_pk(self.profile, push_job, push_job.c.job_id)
        field_start = next_pk(self.profile, push_job_field, push_job_field.c.field_id)
        self.up_ids = list(range(up_start, up_start + 8))
        self.push_ids = list(range(push_start, push_start + 8))
        self.up_codes = [f"{self.prefix}U{index:02}" for index in range(1, 9)]
        self.push_codes = [f"{self.prefix}P{index:02}" for index in range(1, 9)]
        self.job_codes = [f"{self.prefix}J{index:02}" for index in range(24)]
        self.addCleanup(self._clean_owned_fixture)
        statements = []
        for offset in range(8):
            index = offset + 1
            deleted = "Y" if index == 8 else "N"
            statements.extend([
                insert(upstream_system).values(
                    system_pk=self.up_ids[offset], system_id=self.up_codes[offset], system_abbr="SAME",
                    system_name=f"{self.prefix} system", db_type="PostgreSQL", host_name="fixture.demo.invalid",
                    status_code="enabled" if index % 2 else "disabled", dept_name="DAP464", is_deleted=deleted,
                ),
                insert(push_system).values(
                    system_id=self.push_ids[offset], system_code=self.push_codes[offset], system_abbr="SAME",
                    system_name=f"{self.prefix} system", protocol_type="SFTP", host_name="fixture.demo.invalid", port_no=22,
                    status_code="enabled" if index % 2 else "disabled", importance_level_code="important" if index % 3 == 1 else "normal",
                    dept_name="DAP464", job_count=999, is_deleted=deleted,
                ),
            ])
            for number in range(3):
                job_id = job_start + offset * 3 + number
                statements.extend([
                    insert(push_job).values(
                        job_id=job_id, system_id=self.push_ids[offset], job_code=self.job_codes[offset * 3 + number],
                        job_name=self.job_keyword if index % 3 == 1 else "Other fixture job",
                        target_file_name="fixture.csv", freq_type="DAP464-only-last" if index == 7 else "T+1",
                        is_deleted="Y" if number == 2 else "N",
                    ),
                    insert(push_job_field).values(
                        field_id=field_start + offset * 3 + number, job_id=job_id,
                        field_name="fixture_id", field_cn_name="Fixture", data_type="string",
                    ),
                ])
        with database_transaction():
            execute_statements_core(self.profile, statements)
        self.executed_sql = []

        def record_connection(*args, **kwargs):
            return _RecordingConnection(connect_with_profile(*args, **kwargs), self.executed_sql)

        recorder = patch("backend.app.db.facade.connect_with_profile", side_effect=record_connection)
        recorder.start()
        self.addCleanup(recorder.stop)

    def _clean_owned_fixture(self):
        owned_push = select(push_system.c.system_id).where(
            push_system.c.system_id.in_(self.push_ids), push_system.c.system_code.in_(self.push_codes),
        )
        owned_jobs = select(push_job.c.job_id).where(
            push_job.c.system_id.in_(owned_push), push_job.c.job_code.in_(self.job_codes),
        )
        with database_transaction():
            execute_statements_core(self.profile, [
                delete(push_job_field).where(push_job_field.c.job_id.in_(owned_jobs)),
                delete(push_job).where(push_job.c.system_id.in_(owned_push), push_job.c.job_code.in_(self.job_codes)),
                delete(push_system).where(push_system.c.system_id.in_(self.push_ids), push_system.c.system_code.in_(self.push_codes)),
                delete(upstream_system).where(upstream_system.c.system_pk.in_(self.up_ids), upstream_system.c.system_id.in_(self.up_codes)),
            ])
        # Exact ownership cleanup, not deletion of existing integration/demo rows.
        _, remaining = fetch_all_core(self.profile, select(push_system.c.system_id).where(push_system.c.system_code.in_(self.push_codes)))
        self.assertEqual([], remaining)

    def _assert_executed_page_sql(self, table):
        statements = [(sql, params, duration) for sql, params, duration in self.executed_sql
                      if table in sql and "ORDER BY" in sql and "LIMIT" in sql]
        self.assertTrue(statements, f"No executed, bounded {table} query")
        sql, params, duration = statements[0]
        # Synthetic query binds only; no credentials or connection configuration.
        print(f"Pagination SQL [{self.provider}] execute_ms={duration:.3f}: {sql}; binds={params!r}")

    def test_role_picker_retains_disabled_selection_and_user_id_precision(self):
        from backend.app.db.tables import admin_user, rbac_role
        from backend.app.services.system_management_service import SystemManagementService, SystemUserNotFoundError

        svc = SystemManagementService()
        prefix = self.prefix.lower()
        codes = [f"{prefix}{i}" for i in range(6)]
        target_id = 2**40 + next_pk(self.profile, admin_user, admin_user.c.id)
        with self.assertRaisesRegex(RuntimeError, "rollback role sample"), database_transaction():
            execute_statements_core(self.profile, [
                insert(rbac_role).values(
                    role_code=code, name=f"{prefix}Café%_~ {i}", builtin="N", enabled="N" if i == 2 else "y",
                ) for i, code in enumerate(codes)
            ] + [
                insert(admin_user).values(
                    id=target_id, username=prefix,
                    password_hash="synthetic", role="maintainer", status="ACTIVE",
                ),
            ])
            for term, total in ((f"{prefix}CAFÉ%_~", 5), (f"{prefix}Cafe%_~", 0), (f"{prefix}1", 1)):
                self.executed_sql.clear()
                result = svc.get_role_options(keyword=term, role_code=codes[2], page=2, page_size=2)
                self.assertEqual(1, len(self.executed_sql))
                self.assertEqual((total, 2), (result["total"], result["page"]))
                self.assertEqual(codes[3:5] if total == 5 else [], [x["roleCode"] for x in result["items"]])
                self.assertEqual({"roleCode": codes[2], "enabled": "disabled", "name": f"{prefix}Café%_~ 2"},
                                 result["selected"])
            with self.assertRaises(SystemUserNotFoundError):
                svc._update_user_status(prefix.upper(), "disabled")
            before, after = svc._update_user_status(prefix, "disabled")
            self.assertEqual(("enabled", "disabled"), (before["status"], after["status"]))
            self.assertEqual(f"USR{target_id}", after["id"])
            raise RuntimeError("rollback role sample")

    def test_role_picker_matches_literal_names_and_normalized_historical_selections(self):
        from backend.app.db.tables import rbac_role
        from backend.app.services.system_management_service import SystemManagementService

        svc = SystemManagementService()
        code = self.prefix.lower()
        term = f"{code}İstanbul"
        with self.assertRaisesRegex(RuntimeError, "rollback historical roles"), database_transaction():
            execute_statements_core(self.profile, [
                insert(rbac_role).values(role_code=f" {code}Old ", name="Retired", enabled="N"),
                insert(rbac_role).values(role_code=code, name=term, enabled="Y"),
            ])
            self.executed_sql.clear()
            result = svc.get_role_options(keyword=term, role_code=f"{code}old")
            self.assertEqual(1, len(self.executed_sql))
            with self.subTest(field="items"):
                self.assertEqual([code], [item["roleCode"] for item in result["items"]])
            with self.subTest(field="selected"):
                self.assertEqual({"roleCode": f"{code}old", "name": "Retired", "enabled": "disabled"},
                                 result["selected"])
            raise RuntimeError("rollback historical roles")

    def test_role_picker_counts_only_assignable_codes_before_paging(self):
        from backend.app.db.tables import rbac_role
        from backend.app.services.system_management_service import SystemManagementService

        svc = SystemManagementService()
        prefix = self.prefix.lower()
        entries = [("legacy", "N"), ("both", "Y"), ("Upper", "Y"), ("invalid.code", "Y"), (" spaced ", "Y")]
        expected = [f"{prefix}both"]
        if self.provider == "mysql":
            # The default case-insensitive primary key can resolve the normalized spelling.
            expected.append(f"{prefix}upper")
        else:
            # Case-sensitive keys can hold an enabled shadow of a disabled or enabled role.
            entries.extend([("Legacy", "Y"), ("BOTH", "Y")])
        with self.assertRaisesRegex(RuntimeError, "rollback aliases"), database_transaction():
            execute_statements_core(self.profile, [
                insert(rbac_role).values(role_code=prefix + suffix, name=prefix + suffix, enabled=enabled)
                for suffix, enabled in entries
            ])
            query = {"keyword": prefix, "role_code": f"{prefix}legacy"}
            result = svc.get_role_options(**query)
            self.assertEqual(len(expected), result["total"])
            self.assertCountEqual(expected, [item["roleCode"] for item in result["items"]])
            self.assertEqual("disabled", result["selected"]["enabled"])
            self.assertEqual(f"{prefix}legacy", result["selected"]["name"])
            pages = [svc.get_role_options(**query, page=page, page_size=1)
                     for page in range(1, len(expected) + 2)]
            self.assertEqual(result["items"], [item for page in pages for item in page["items"]])
            self.assertTrue(all(page["total"] == len(expected) for page in pages))
            self.assertEqual([], pages[-1]["items"])
            for code in expected:
                self.assertEqual(code, svc._ensure_assignable_role(code))
            raise RuntimeError("rollback aliases")

    def test_user_reset_matches_the_exact_account_spelling_on_all_providers(self):
        from backend.app.db.tables import admin_user
        from backend.app.services.system_management_service import SystemManagementService, SystemUserNotFoundError

        svc = SystemManagementService()
        username = self.prefix.lower()
        user_id = 2**40 + next_pk(self.profile, admin_user, admin_user.c.id)
        # Own the transaction here so both attempts can be rolled back together.
        with self.assertRaisesRegex(RuntimeError, "rollback reset sample"), database_transaction(), patch(
            "backend.app.services.system_management_service.operation_log_service.audit"
        ):
            execute_statements_core(self.profile, [
                insert(admin_user).values(id=user_id, username=username, password_hash="synthetic",
                                          role="maintainer", status="ACTIVE"),
            ])
            with self.assertRaises(SystemUserNotFoundError):
                svc.reset_user_password(username.upper())
            self.assertEqual(username, svc.reset_user_password(username)["username"])
            raise RuntimeError("rollback reset sample")

    def test_api_catalog_projects_bounded_systems_and_summaries(self):
        from backend.app.db.tables import api_asset, api_relation, system_table
        from backend.app.services.api_asset_service import ApiAssetService

        svc = ApiAssetService()
        prefix = self.prefix.upper()
        start = next_pk(self.profile, system_table, system_table.c.system_id)
        first = next_pk(self.profile, api_asset, api_asset.c.api_pk)
        relation = next_pk(self.profile, api_relation, api_relation.c.relation_pk)
        codes = [f"{prefix}A{i:02}" for i in range(32)]
        system_codes = [f"{prefix}S{i:02}" for i in range(30)]
        unsafe = 2**53 + 2 * start + 1

        def system_key(i):
            return unsafe if i == 28 else start + i

        def cleanup():
            with database_transaction():
                execute_statements_core(self.profile, [
                    delete(api_relation).where(api_relation.c.api_code == codes[0]),
                    delete(api_asset).where(api_asset.c.api_code.in_(codes)),
                    delete(system_table).where(system_table.c.system_code.in_(system_codes)),
                ])

        def seed(lo, hi):
            with database_transaction():
                svc._db.insert_rows(system_table, [
                    dict(system_id=system_key(i), system_code=system_codes[i], system_name=prefix + "Café%_~",
                         system_abbr="password=fixtureOnly" if i == 0 else "SYS", system_type="business",
                         status_code="disabled" if i == 3 else "enabled", is_deleted="Y" if i == 4 else "N")
                    for i in range(lo, min(hi, 30))
                ])
                svc._db.insert_rows(api_asset, [
                    dict(api_pk=first + i, api_code=codes[i], api_name=prefix + "API", path_text="/fixture",
                         method_code=("GET", "get", "POST", "Póst")[i % 4],
                         status_code=("enabled", "disabled", "ENABLED", "disabled")[i % 4],
                         system_id=None if i == 31 else system_key(i % 30),
                         owner_dept_name="test", owner_name="test", description_text="details", remark_desc="note",
                         is_deleted="Y" if i == 5 else "N")
                    for i in range(lo, hi)
                ])
                if not lo:
                    svc._db.insert_rows(api_relation, [
                        dict(relation_pk=relation + i, api_code=codes[0], relation_type="table",
                             target_code=f"{prefix}T{i}", sort_no=i)
                        for i in range(12)
                    ])

        def measured(read):
            sizes = []
            original = svc._rows

            def record(statement):
                rows = original(statement)
                sizes.append(len(rows))
                return rows

            self.executed_sql.clear()
            with patch.object(svc, "_rows", record):
                data = read()
            # Standalone reads use the SQLAlchemy engine. Page transactions also
            # pass through the DB-API recorder, including their actual SQL text.
            if self.executed_sql:
                self.assertEqual(len(sizes), len(self.executed_sql))
            return data, sizes

        def pick(**opts):
            return svc.get_downstream_systems_page(page_size=2, profile="strict", **opts)

        self.addCleanup(cleanup)
        for lo, hi, expected in ((0, 7, 5), (7, 32, 28)):
            seed(lo, hi)
            # Positive control for the detector. The compatibility calls still return complete collections.
            legacy, sizes = measured(lambda: svc.get_downstream_systems(prefix))
            self.assertGreater(len(legacy), 3)
            self.assertGreater(sum(sizes), 3)
            used, sizes = measured(lambda: pick(keyword=prefix, used_only=True, selected_id=str(start + 3)))
            self.assertEqual((expected, [start, start + 1]), (used["total"], [s["id"] for s in used["items"]]))
            self.assertEqual((start + 3, "disabled"), (used["selected"]["id"], used["selected"]["status"]))
            self.assertEqual(1 if lo == 0 else 2, used["items"][0]["count"])
            self.assertEqual([3], sizes)
            self.assertEqual(0, pick(keyword=prefix + "cafe")["total"])
            self.assertEqual(0, pick(keyword="fixtureOnly")["total"])
            self.assertEqual(expected + 1, pick(keyword=prefix + "CAFÉ%_~")["total"])
            self.assertIsNone(pick(keyword=prefix, selected_id=start + 4)["selected"])
            self.assertIsNone(pick(keyword=prefix, used_only=True, selected_id=start + 5)["selected"])
            deep = pick(keyword=prefix, page=50, selected_id=start + 5)
            self.assertEqual(([], expected + 1, 50, start + 5),
                             (deep["items"], deep["total"], deep["page"], deep["selected"]["id"]))

            full, sizes = measured(lambda: svc.get_assets_page(keyword=prefix, page_size=2))
            self.assertGreater(sum(sizes), 14)
            summary, sizes = measured(lambda: svc.get_assets_page(
                keyword=prefix, page_size=2, view="summary", include_system_facets=False,
            ))
            self.assertEqual(2, len(sizes))
            self.assertEqual(2, sizes[-1])
            self.assertFalse(any(token in sql for sql, _, _ in self.executed_sql
                                 for token in ("p_api_param", "p_api_response_field", "p_api_relation", "remark_desc")))
            self.assertEqual([dict(item, description="", remark="", params=[], responseFields=[], relations=[])
                              for item in full["items"]], summary["items"])
            self.assertEqual(hi - 1, summary["total"])
            for query, size, requested, matches in (
                (codes[0], 2, 99, codes[:1]),
                (prefix, 2, 2, codes[:5] + codes[6:hi]),
                (prefix, 3, 99, codes[:5] + codes[6:hi]),
                (prefix + "absent", 2, 20, []),
            ):
                last, sizes = measured(lambda: svc.get_assets_page(
                    keyword=query, page_size=size, page=requested, view="summary", include_system_facets=False,
                ))
                current = min(requested, max(1, (len(matches) + size - 1) // size))
                self.assertEqual((len(matches), current), (last["total"], last["page"]))
                self.assertEqual(matches[(current - 1) * size:current * size],
                                 [item["code"] for item in last["items"]])
                self.assertEqual(2, len(sizes), sizes)
            self.assertEqual({}, summary["facets"]["downstreamSystemId"])
            for key, column in (("method", api_asset.c.method_code), ("status", api_asset.c.status_code)):
                # MySQL ai_ci combines spellings across status/method pairs. Keep the exact database buckets.
                buckets = fetch_all_core(self.profile, select(column, func.count()).where(
                    api_asset.c.is_deleted == "N").group_by(column))[1]
                self.assertEqual(dict(buckets), summary["facets"][key])
            page, sizes = measured(lambda: svc.get_assets_page(
                downstream_system_id=str(start + 4), page=9, view="summary", include_system_facets=False,
            ))
            self.assertEqual((1, 1, codes[4]), (page["total"], page["page"], page["items"][0]["code"]))
            self.assertEqual(2, len(sizes))
            self.assertFalse(any("description_text" in sql for sql, _, _ in self.executed_sql))
            nav, sizes = measured(lambda: svc.get_assets_page(view="navigation"))
            self.assertEqual(([], summary["facets"], summary["stats"]), (nav["items"], nav["facets"], nav["stats"]))
            self.assertEqual(1, len(sizes))
            self.assertNotIn("p_system", self.executed_sql[0][0])
            reader, sizes = measured(lambda: svc.get_asset(codes[0], view="reader"))
            self.assertEqual([1, 12], sizes)
            self.assertEqual(full["items"][0], reader)

        chosen = pick(keyword=prefix, used_only=True, selected_id=str(unsafe))
        self.assertEqual(str(unsafe), chosen["selected"]["id"])
        self.assertEqual(unsafe, svc.get_asset(codes[28])["systemId"])
        edit = svc.get_asset(codes[28], view="editor")
        self.assertEqual(str(unsafe), edit["systemId"])
        self.assertEqual(unsafe, svc._validate_asset(edit, include_code=False)["systemId"])
        self.assertEqual(str(unsafe), svc.get_asset(codes[28], view="reader")["system"]["id"])
        result = svc.get_assets_page(downstream_system_id=str(unsafe), view="summary")
        self.assertEqual((1, str(unsafe)), (result["total"], result["items"][0]["systemId"]))

    def test_upstream_interval_is_stored_as_one_rule_and_switches_in_one_transaction(self):
        code = f"{self.prefix}SCHEDULE"
        base = dict(id=code, abbr="UP", name="Fixture", dbType="PostgreSQL",
                    host="fixture.demo.invalid", status="enabled")
        rule = dict(minutes=10, startTime="08:00", endTime="22:00")
        with self.assertRaisesRegex(RuntimeError, "rollback interval sample"), database_transaction():
            self.upstream._create_system(dict(base, unloadTimes=["01:15"]))
            self.upstream._update_system(code, dict(base, unloadInterval=rule))
            stored = fetch_all_core(self.profile, select(
                upstream_system.c.unload_count, upstream_system.c.unload_interval_minutes,
                upstream_system.c.unload_start_time, upstream_system.c.unload_end_time,
            ).where(upstream_system.c.system_id == code))[1]
            self.assertEqual([(84, 10, "08:00", "22:00")], [tuple(row) for row in stored])
            _, legacy = self.upstream._update_system(code, dict(base, unloadTimes=[]))
            self.assertEqual(rule, legacy["unloadInterval"])
            self.upstream._update_system(code, dict(base, unloadInterval=None, unloadTimes=["01:00"]))
            fixed = self.upstream._load_system_detail(code)
            self.assertEqual((None, ["01:00"]), (fixed["unloadInterval"], fixed["unloadTimes"]))
            raise RuntimeError("rollback interval sample")
        self.assertEqual([], self.upstream.get_systems(keyword=code))

    def test_concurrent_interval_switch_cannot_split_schedule_across_reads(self):
        original = self.upstream._fetch_rows_logged
        for index, read in enumerate(("detail", "page", "collection", "admin")):
            pk, code = self.up_ids[index], self.up_codes[index]
            rule = {"minutes": 5, "startTime": "00:03", "endTime": None}
            execute_statements_core(self.profile, [
                insert(upstream_unload_time).values(
                    time_pk=next_pk(self.profile, upstream_unload_time, upstream_unload_time.c.time_pk),
                    system_pk=pk, unload_time="01:15",
                ),
                update(upstream_system).where(upstream_system.c.system_pk == pk).values(unload_count=1, status_code="enabled"),
            ])
            switch = [
                update(upstream_system).where(upstream_system.c.system_pk == pk).values(
                    unload_interval_minutes=5, unload_start_time="00:03", unload_count=288, status_code="disabled",
                ),
                delete(upstream_unload_time).where(upstream_unload_time.c.system_pk == pk),
            ]
            commits = []

            def interleave(*args, **kwargs):
                rows = original(*args, **kwargs)
                if kwargs["purpose"] in {"upstream system list", "upstream system detail"} and not commits:
                    with ThreadPoolExecutor(max_workers=1) as executor:
                        executor.submit(execute_statements_core, self.profile, switch).result(timeout=10)
                    commits.append(True)
                return rows

            with self.subTest(read=read), patch.object(self.upstream, "_fetch_rows_logged", side_effect=interleave):
                if read == "detail":
                    item = self.upstream.get_system_detail(code)
                elif read == "admin":
                    item = self.upstream.get_system_admin_detail(code)
                elif read == "page":
                    item = self.upstream.get_system_page(keyword=code, page=1)["items"][0]
                else:
                    item = self.upstream.get_systems(keyword=code)[0]
                self.assertEqual([True], commits)
                self.assertEqual(code, item["id"])
                # MySQL can retain the old, consistent snapshot under REPEATABLE READ.
                self.assertIn(
                    (item["status"], item["unloadInterval"], item["unloadTimes"]),
                    [("disabled", rule, []), ("enabled", None, ["01:15"])],
                )
            self.assertEqual(rule, self.upstream.get_system_detail(code)["unloadInterval"])

    def test_upstream_real_filter_count_stable_pages_and_legacy(self):
        ids = []
        for page, count in ((1, 3), (2, 3), (3, 1), (4, 0)):
            result = self.upstream.get_system_page(keyword=self.prefix, page=page, page_size=3, profile="strict")
            self.assertEqual((7, count), (result["total"], len(result["items"])))
            self.assertEqual(self.baseline_up + 7, result["stats"]["systemCount"])
            ids.extend(item["id"] for item in result["items"])
        self.assertEqual(self.up_codes[:7], ids)
        filtered = self.upstream.get_system_page(keyword=self.prefix, status="enabled", page=1, page_size=2)
        self.assertEqual(4, filtered["total"])
        self.assertEqual(self.up_codes[:3:2], [item["id"] for item in filtered["items"]])
        legacy = self.upstream.get_systems(keyword=self.prefix)
        self.assertEqual(7, len(legacy))
        self.assertEqual(self.up_codes[6], self.upstream.get_system_detail(self.up_codes[6])["id"])
        self._assert_executed_page_sql("p_upstream_system")

    def test_push_real_job_search_count_importance_lightweight_and_global_options(self):
        ids = []
        for page in range(1, 5):
            result = self.push.get_push_system_page(keyword=self.prefix, page=page, page_size=3)
            self.assertEqual(7, result["total"])
            self.assertTrue(all(item["jobs"] == [] and item["jobCount"] == 2 for item in result["items"]))
            self.assertEqual(self.baseline_push["systemCount"] + 7, result["stats"]["systemCount"])
            self.assertEqual(self.baseline_push["jobCount"] + 14, result["stats"]["jobCount"])
            self.assertTrue(set(self.push_codes[:7]) <= set(result["options"]["systemIds"]))
            self.assertNotIn(self.push_codes[7], result["options"]["systemIds"])
            self.assertIn("DAP464-only-last", result["options"]["freqTypes"])
            ids.extend(item["id"] for item in result["items"])
        self.assertEqual([self.push_codes[index] for index in (0, 3, 6, 1, 2, 4, 5)], ids)
        filtered = self.push.get_push_system_page(keyword=self.job_keyword, importance_level="important", status="enabled",
                                                page=2, page_size=1)
        self.assertEqual(2, filtered["total"])
        self.assertEqual(self.push_codes[6], filtered["items"][0]["id"])
        self.assertFalse(any("p_push_job_field" in sql for sql, _params, _duration in self.executed_sql))
        self._assert_executed_page_sql("p_push_system")

    def test_exact_system_filters_share_facets_and_number_probe_is_independent(self):
        for code, exclude, expected in (
            (self.push_codes[6], None, True), (self.push_codes[6], self.push_codes[6], False),
            (self.push_codes[6], self.push_codes[0], True), (self.push_codes[7], None, False),
        ):
            with self.subTest(probe=code, exclude=exclude):
                self.assertIs(expected, self.push.system_id_exists(code, exclude))
        for table, fetch, filters in (
            ("p_push_system", self.push.get_push_system_page,
             dict(status="enabled", protocol="SFTP", dept="DAP464", importance_level="important",
                  include_system_ids=False)),
            ("p_upstream_system", self.upstream.get_system_page,
             dict(status="disabled", db_type="PostgreSQL")),
        ):
            with self.subTest(table=table):
                self.executed_sql.clear()
                result = fetch(page=1, page_size=1, **filters)
                statements = [sql for sql, _, _ in self.executed_sql if table in sql]
                if table == "p_upstream_system":
                    # One joined schedule read for a fixed system, none for an
                    # interval; the page and facet predicates still run once.
                    schedules = [sql for sql in statements if "p_upstream_unload_time" in sql]
                    self.assertEqual(int(result["items"][0]["unloadInterval"] is None), len(schedules))
                    statements = [sql for sql in statements if sql not in schedules]
                self.assertEqual(3 if table == "p_push_system" else 2, len(statements), statements)
                self.assertEqual(1, len(result["items"]))
                if table == "p_push_system":
                    self.assertEqual([], result["options"]["systemIds"])
                    count = select(func.count()).select_from(push_system).where(
                        push_system.c.is_deleted == "N", push_system.c.status_code == "enabled",
                        push_system.c.protocol_type == "SFTP", push_system.c.dept_name == "DAP464",
                        push_system.c.importance_level_code == "important",
                    )
                    self.assertEqual(fetch_all_core(self.profile, count)[1][0][0], result["total"])
                else:
                    self.assertGreaterEqual(result["total"], 3)
                deep = fetch(page=result["total"] + 1, page_size=1, **filters)
                self.assertEqual(([], result["total"]), (deep["items"], deep["total"]))

    def test_facets_keep_distinct_spellings_across_status_and_department_groups(self):
        labels = [self.prefix + suffix for suffix in ("Cafe", "Café", "cafe", "Cafe ")]
        statements = []
        for i, label in enumerate(labels):
            statements.extend([
                update(push_system).where(
                    push_system.c.system_id == self.push_ids[i],
                    push_system.c.system_code == self.push_codes[i],
                ).values(dept_name=label),
                update(upstream_system).where(
                    upstream_system.c.system_pk == self.up_ids[i],
                    upstream_system.c.system_id == self.up_codes[i],
                ).values(dept_name=label),
            ])
        with database_transaction():
            execute_statements_core(self.profile, statements)
        push = self.push.get_push_system_page(page=1, page_size=1, dept=labels[0], include_system_ids=False)
        upstream = self.upstream.get_system_page(page=1, page_size=1)
        # Push displays raw values. Upstream strips surrounding whitespace.
        self.assertEqual([1, 1, 1, 1], [push["facets"]["dept"].get(name) for name in labels])
        self.assertEqual([2, 1, 1], [upstream["facets"]["dept"].get(name) for name in labels[:3]])
        count = select(func.count()).select_from(push_system).where(
            push_system.c.is_deleted == "N", push_system.c.dept_name == labels[0],
        )
        self.assertEqual(fetch_all_core(self.profile, count)[1][0][0], push["total"])
        self.executed_sql.clear()
        navigation = self.push.get_push_navigation()
        self.assertEqual({k: v for k, v in push["facets"].items() if k != "dept"}, navigation["facets"])
        self.assertEqual(push["stats"]["systemCount"], navigation["stats"]["systemCount"])
        self.assertEqual(1, len(self.executed_sql))

    def test_job_views_preserve_legacy_order_exact_search_and_one_job_ownership(self):
        code = self.push_codes[0]
        execute_statements_core(self.profile, [
            update(push_job).where(
                push_job.c.system_id == self.push_ids[0], push_job.c.job_code == self.job_codes[0],
            ).values(job_name="Café%_~", target_file_name="password=fixtureOnly"),
        ])
        legacy = self.push.get_push_system_detail(code)
        self.executed_sql.clear()
        for page in (1, 2, 3):
            self.executed_sql.clear()
            data = self.push.get_push_system_view(code, "jobs", page=page, page_size=1)
            self.assertEqual(1, len(self.executed_sql))
            self.assertNotIn("p_push_job_field", self.executed_sql[0][0])
            self.assertEqual((2, 2, page), (data["total"], data["jobCount"], data["page"]))
            self.assertEqual([j["id"] for j in legacy["jobs"][page-1:page]], [j["id"] for j in data["jobs"]])
        for term, expected in (("CAFÉ%_~", 1), ("cafe", 0), ("fixtureOnly", 0), ("已隐藏", 1)):
            before = len(self.executed_sql)
            data = self.push.get_push_system_view(code, "jobs", keyword=term, profile="strict")
            self.assertEqual(before + 1, len(self.executed_sql))
            self.assertEqual((2, expected), (data["jobCount"], data["total"]))
            self.assertNotIn("fixtureOnly", str(data))
        self.assertFalse(any("p_push_job_field" in sql for sql, _, _ in self.executed_sql))
        for wrong in (self.job_codes[0].lower(), self.job_codes[2], self.job_codes[3]):
            with self.assertRaises(PushJobNotFoundError):
                self.push.get_push_system_view(code, "job", job_id=wrong)
        for admin in (True, False):
            self.executed_sql.clear()
            picked = self.push.get_push_system_view(code, "job", admin=admin, job_id=self.job_codes[1])
            self.assertEqual(1, len(self.executed_sql))
            self.assertEqual(admin, "host" in picked)
            self.assertEqual([self.job_codes[1]], [j["id"] for j in picked["jobs"]])
            self.assertEqual("fixture_id", picked["jobs"][0]["fields"][0]["name"])

    def test_job_search_uses_the_same_safe_uri_as_the_public_detail(self):
        from backend.app.fastapi.public_catalog import redact_public_push_system

        code = self.push_codes[0]
        addresses = [
            "https://demo.invalid/daily.csv",
            "https://demo.invalid/daily.csv?mode=visible#",
            "https://demo.invalid/daily.csv?user=hiddenZero#",
            "https://demo.invalid/daily.csv#",
            "https://demo.invalid/daily.csv?mode=visible#source#",
            "https://demo.invalid/daily.csv?mode=visible&user=hiddenLast#page",
            "Daily? Research & Development https://demo.invalid/daily.csv ready?",
            "A? https://demo.invalid/daily.csv?name=test&pwd=hiddenWord ready? &",
            "https://demo.invalid/daily.csv?mode=visible#footer&auth=visible",
            "https://demo:synthetic@demo.invalid/archive.csv?user=hiddenOne&mode=visible&pwd=hiddenTwo#view",
            "jdbc:postgresql://demo.invalid/db?auth=hiddenThree&token=hiddenFour&sslmode=verify-full",
            "https://demo.invalid/safe.csv?one=1&token=hiddenFive&two=2",
            "https://demo.invalid/daily.csv?user=hiddenSix&",
            "https://demo.invalid/daily.csv?&&user=hiddenSeven&&mode=visible&&token=hiddenEight&",
            "daily.csv https://demo.invalid/file?auth=hiddenNine second https://demo.invalid/log?mode=visible",
        ]
        for address in addresses:
            execute_statements_core(self.profile, [
                update(push_job).where(push_job.c.system_id == self.push_ids[0],
                                       push_job.c.job_code == self.job_codes[0]).values(source_file_name=address),
            ])
            original = self.push.get_push_system_detail(code)
            for profile in ("internal", "strict"):
                projected = redact_public_push_system(original, profile=profile)["jobs"]
                for term in ("", "demo.invalid", "hidden", "synthetic", "已隐藏", "mode=visible",
                             "sslmode=verify", "csv?one=1&two", "daily.csv", "daily?", "ready?", "auth=visible", "#"):
                    with self.subTest(address=address, profile=profile, keyword=term):
                        result = self.push.get_push_system_view(code, "jobs", keyword=term, profile=profile)
                        expected = [job["sourceFileName"] for job in projected
                                    if term in job["sourceFileName"].lower()]
                        self.assertEqual(len(expected), result["total"])
                        self.assertEqual(expected, [j["sourceFileName"] for j in result["jobs"]])

    def test_new_admin_views_and_metadata_require_exact_system_code(self):
        wrong = self.push_codes[0].lower()
        for view in ("summary", "job"):
            with self.subTest(view=view), self.assertRaises(PushSystemNotFoundError):
                self.push.get_push_system_view(wrong, view, admin=True, job_id=self.job_codes[0])
        with self.assertRaises(PushSystemNotFoundError), database_transaction():
            self.push._update_push_system(wrong, {}, metadata_only=True)

    def test_job_creation_requires_exact_system_code_before_writing(self):
        job = dict(id="NEW", cn="Fixture", sourceFileName="fixture.csv", targetFileName="target.csv",
                   delimiter="|", encoding="UTF-8", freqType="day", enabled=True,
                   fields=[dict(name="col", cn="测试", type="string")])
        self.executed_sql.clear()
        with patch.object(self.push, "_get_allowed_values", side_effect=lambda key, default: (
            {"day"} if key == "FREQ_TYPE" else default
        )), self.assertRaises(PushSystemNotFoundError), database_transaction():
            self.push._create_push_job(self.push_codes[0].lower(), job)
            self.fail("case-insensitive parent accepted")
        self.assertFalse(any(sql.lstrip().upper().startswith(("UPDATE", "INSERT", "DELETE"))
                             for sql, _, _ in self.executed_sql))

    def test_job_writer_reserves_parent_before_validating_child(self):
        key = self.push_ids[0]

        def contend():
            # Independent connection, without blocking this test on the outer transaction.
            with database_transaction():
                if self.provider == "sqlite":
                    active_transaction_connection(self.profile).execute("PRAGMA busy_timeout = 0")
                    execute_statements_core(self.profile, [
                        update(push_system).where(push_system.c.system_id == key).values(system_name="changed"),
                    ])
                    raise AssertionError("unprotected SQLite parent")
                fetch_all_core(self.profile, select(push_system.c.system_id)
                               .where(push_system.c.system_id == key).with_for_update(nowait=True))
                raise AssertionError("unprotected parent")

        class Verified(Exception):
            pass

        def check(*args, **kwargs):
            with ThreadPoolExecutor(max_workers=1) as executor:
                error = executor.submit(contend).exception(timeout=10)
            original = getattr(error, "orig", error)
            if self.provider == "postgres":
                self.assertEqual("55P03", getattr(original, "sqlstate", None), repr(error))
            elif self.provider == "mysql":
                self.assertEqual(3572, original.args[0], repr(error))
            else:
                self.assertIn("locked", str(original))
            raise Verified()

        with patch.object(self.push, "_normalize_job_payload", side_effect=check), self.assertRaises(Verified), database_transaction():
            self.push._create_push_job(self.push_codes[0], {})

    def test_wide_change_history_and_operation_snapshot_round_trip(self):
        marker = self.push_codes[0]
        before = {"fields": ["页" * 80] * 300}
        after = {"fields": ["项" * 80] * 300}
        snapshot = json.dumps({"before": before, "after": after}, ensure_ascii=False)
        self.assertGreater(len(snapshot.encode()), 131070)
        with self.assertRaisesRegex(RuntimeError, "rollback audit probe"):
            with database_transaction():
                execute_statements_core(self.profile, [
                    self.push._insert_change_log(
                        self.push_ids[0], None, "SYSTEM", marker, "UPDATE_SYSTEM", marker, before, after,
                    ),
                    insert(operation_log).values(
                        module_name="fixture", operation_type="update", operation_object=marker,
                        request_params=snapshot, result_status="success",
                    ),
                ])
                history = fetch_all_core(self.profile, select(push_change_log.c.before_json, push_change_log.c.after_json)
                                         .where(push_change_log.c.object_code == marker))[1]
                operation = fetch_all_core(self.profile, select(operation_log.c.request_params)
                                           .where(operation_log.c.operation_object == marker))[1]
                self.assertEqual([(before, after)], [(json.loads(a), json.loads(b)) for a, b in history])
                self.assertEqual([snapshot], [row[0] for row in operation])
                raise RuntimeError("rollback audit probe")

    def test_shared_insert_rows_bind_in_column_order_and_roll_back_the_whole_batch(self):
        job_id = fetch_all_core(self.profile, select(push_job.c.job_id).where(
            push_job.c.system_id == self.push_ids[0], push_job.c.job_code == self.job_codes[0],
        ))[1][0][0]
        start = next_pk(self.profile, push_job_field, push_job_field.c.field_id)
        rows = [
            dict(field_id=start + i, job_id=job_id, field_name=f"{self.prefix}field{i}", field_order=i,
                 field_cn_name=f"字'{i}", field_meaning=None if i == 0 else "%~", data_type="string")
            for i in range(10)
        ]
        rows[1] = dict(reversed(list(rows[1].items())))
        original = _RecordingCursor.executemany
        batches = []

        def recorded(cursor, sql, bindings):
            batches.append(len(bindings))
            return original(cursor, sql, bindings)

        def stored():
            return fetch_all_core(self.profile, select(push_job_field.c.field_cn_name, push_job_field.c.field_meaning)
                                  .where(push_job_field.c.job_id == job_id, push_job_field.c.field_id >= start)
                                  .order_by(push_job_field.c.field_id))[1]

        with patch.object(_RecordingCursor, "executemany", recorded):
            with self.assertRaises(PushDataSourceError):
                with database_transaction():
                    self.assertEqual(10, self.push._db.insert_rows(push_job_field, rows))
                    self.assertEqual([(r["field_cn_name"], r["field_meaning"]) for r in rows], [tuple(r) for r in stored()])
                    self.push._db.insert_rows(push_job_field, rows[:2])
        self.assertEqual([10, 2], batches)
        self.assertEqual([], stored())

    def test_push_real_details_legacy_fields_empty_and_descending_sort(self):
        result = self.push.get_push_system_page(keyword=self.prefix, page=1, page_size=2, sort_key="id", sort_direction="desc")
        self.assertEqual(self.push_codes[5:7][::-1], [item["id"] for item in result["items"]])
        empty = self.push.get_push_system_page(keyword=self.prefix, protocol="not-a-fixture-protocol", page=1, page_size=2)
        self.assertEqual((0, []), (empty["total"], empty["items"]))
        legacy = self.push.get_push_systems(keyword=self.prefix)
        self.assertEqual(7, len(legacy))
        self.assertTrue(all(len(system["jobs"]) == 2 for system in legacy))
        detail = self.push.get_push_system_detail(self.push_codes[6])
        self.assertEqual(self.push_codes[6], detail["id"])
        self.assertEqual(2, len(detail["jobs"]))
        self.assertTrue(all(job["fields"][0]["name"] == "fixture_id" for job in detail["jobs"]))
        self._assert_executed_page_sql("p_push_system")


class SQLiteSystemPaginationIntegrationTests(_SystemPaginationContract, unittest.TestCase):
    pass


@unittest.skipUnless(_configured("TEST_DATABASE_PROFILE", "TEST_DATABASE_CONFIG_PATH"), "dedicated PostgreSQL test profile not configured")
class PostgresSystemPaginationIntegrationTests(_SystemPaginationContract, unittest.TestCase):
    provider = "postgres"

    def _read_across_commit(self, statements, *, after, **params):
        # Commit immediately after reading the job or the page. READ COMMITTED must not splice
        # another commit into the response, including a reused numeric key.
        original = self.push._fetch_rows_logged
        commits = []

        def interleave(*args, **kwargs):
            rows = original(*args, **kwargs)
            if kwargs["purpose"] == after and not commits:
                with ThreadPoolExecutor(max_workers=1) as executor:
                    executor.submit(execute_statements_core, self.profile, statements).result(timeout=10)
                commits.append(True)
            return rows

        with patch.object(self.push, "_fetch_rows_logged", side_effect=interleave):
            result = self.push.get_push_system_view(self.push_codes[0], **params)
        self.assertEqual([True], commits)
        return result

    def test_concurrent_job_change_does_not_split_live_and_matching_counts(self):
        result = self._read_across_commit([
            update(push_job).where(push_job.c.system_id == self.push_ids[0],
                                   push_job.c.job_code == self.job_codes[2])
            .values(is_deleted="N", job_name=self.job_keyword),
        ], after="push job page", view="jobs", keyword=self.job_keyword)
        self.assertEqual((2, 2, 2), (result["jobCount"], result["total"], len(result["jobs"])))

    def test_empty_page_and_total_are_from_one_read(self):
        result = self._read_across_commit([
            update(push_job).where(push_job.c.system_id == self.push_ids[0],
                                   push_job.c.job_code == self.job_codes[2]).values(is_deleted="N"),
        ], after="push job page", view="jobs", page=3, page_size=1)
        self.assertEqual((2, 2, []), (result["jobCount"], result["total"], result["jobs"]))

    def test_single_job_does_not_mix_fields_from_another_commit(self):
        target = select(push_job.c.job_id).where(push_job.c.system_id == self.push_ids[0],
                                                 push_job.c.job_code == self.job_codes[0])
        result = self._read_across_commit([
            update(push_job_field).where(push_job_field.c.job_id.in_(target)).values(field_name="other_id"),
            update(push_job).where(push_job.c.system_id == self.push_ids[0], push_job.c.job_code == self.job_codes[0])
            .values(system_id=self.push_ids[1]),
        ], after="single push job", view="job", job_id=self.job_codes[0])
        self.assertEqual("fixture_id", result["jobs"][0]["fields"][0]["name"])

    profile_env = "TEST_DATABASE_PROFILE"
    config_env = "TEST_DATABASE_CONFIG_PATH"


@unittest.skipUnless(_configured("TEST_MYSQL_DATABASE_PROFILE", "TEST_MYSQL_DATABASE_CONFIG_PATH"), "dedicated MySQL test profile not configured")
class MySQLSystemPaginationIntegrationTests(_SystemPaginationContract, unittest.TestCase):
    provider = "mysql"
    profile_env = "TEST_MYSQL_DATABASE_PROFILE"
    config_env = "TEST_MYSQL_DATABASE_CONFIG_PATH"


if __name__ == "__main__":
    unittest.main()
