# pyright: reportMissingImports=false

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend.app.application import Identity
from backend.app.authorization.core import AuthorizationService
from backend.app.db.sqlite_adapter import connect
from backend.app.fastapi_app import create_fastapi_app
from backend.app.fastapi.routers.upstream import _upstream_error_response
from backend.app.migrations.schema import initialize
from backend.app.services.common_code_service import CommonCodeCategoryNotFoundError, common_code_service
from backend.app.services.operation_log_service import operation_log_service
from backend.app.services.upstream_service import (
    UpstreamService,
    UpstreamSystemReferencedError,
    UpstreamValidationError,
)
from sqlalchemy.dialects import mysql, postgresql, sqlite


class UpstreamOptionContractTestCase(unittest.TestCase):
    def test_missing_dictionary_categories_use_canonical_fallback_aliases(self):
        service = UpstreamService()
        payload = {
            "id": "up_fallback",
            "abbr": "FALLBACK",
            "name": "Fallback upstream",
            "dbType": "POSTGRESQL",
            "host": "fallback.demo.invalid",
            "unloadTimes": ["02:00"],
            "status": "enabled",
            "dept": "SUPPLY_CHAIN",
        }

        with patch.object(service, "_get_allowed_status_values", return_value={"enabled", "disabled"}), \
                patch(
                    "backend.app.services.upstream_service.common_code_service.get_items",
                    side_effect=CommonCodeCategoryNotFoundError("missing"),
                ):
            with self.assertRaises(UpstreamValidationError) as caught:
                service._normalize_payload(payload)

        self.assertTrue(any(item["field"] == "dept" for item in caught.exception.details))


class UpstreamDeleteRelationshipTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="upstream-delete-relationship-")
        self.addCleanup(self.temp_dir.cleanup)
        root = Path(self.temp_dir.name)
        self.database = root / "upstream.sqlite"
        self.config_path = root / "database.yaml"
        self.config_path.write_text(
            "profiles:\n"
            "  primary:\n"
            "    type: sqlite\n"
            f"    database: '{self.database.as_posix()}'\n",
            encoding="utf-8",
        )
        environment = patch.dict(
            os.environ,
            {
                "ASSET_DB_CONFIG_PATH": str(self.config_path),
                "ASSET_DB_PROFILE": "primary",
            },
            clear=False,
        )
        environment.start()
        self.addCleanup(environment.stop)

        config = {"type": "sqlite", "database": str(self.database)}
        self.connection = connect(config)
        self.addCleanup(self.connection.close)
        self.assertTrue(initialize(self.connection, config, "sqlite"))
        self.connection.execute(
            "INSERT INTO dwp.p_data_source "
            "(source_id, source_code, source_name, source_type) "
            "VALUES (1, 'upstream-db', 'Upstream DB', 'POSTGRESQL')"
        )
        self.connection.execute(
            "INSERT INTO dwp.p_upstream_system "
            "(system_pk, data_source_id, system_id, system_abbr, system_name, db_type, host_name) "
            "VALUES (7, 1, 'upstream_system', 'UP', 'Upstream System', 'POSTGRESQL', 'db.demo.invalid')"
        )
        self.connection.execute(
            "INSERT INTO dwp.p_upstream_unload_time (time_pk, system_pk, unload_time) "
            "VALUES (9, 7, '01:00')"
        )
        self.connection.execute(
            "INSERT INTO dwp.p_field_mapping_table "
            "(table_pk, data_source_id, upstream_system_id, source_table_name, is_deleted) "
            "VALUES (11, 1, 7, 'source_table', 'Y')"
        )
        self.connection.commit()
        self.service = UpstreamService()
        self.service._db_profile = "primary"

    def test_referenced_hard_delete_is_rejected_without_changing_rows(self):
        with self.assertRaises(UpstreamSystemReferencedError) as context:
            self.service.delete_system("upstream_system")

        self.assertIn("field mappings still reference it", str(context.exception))
        self.assertEqual(409, _upstream_error_response(context.exception).status_code)
        self.assertEqual(
            1,
            self.connection.execute(
                "SELECT COUNT(*) FROM dwp.p_upstream_system WHERE system_pk = 7"
            ).fetchone()[0],
        )
        self.assertEqual(
            1,
            self.connection.execute(
                "SELECT COUNT(*) FROM dwp.p_field_mapping_table "
                "WHERE table_pk = 11 AND is_deleted = 'Y'"
            ).fetchone()[0],
        )
        self.assertEqual(
            1,
            self.connection.execute(
                "SELECT COUNT(*) FROM dwp.p_upstream_unload_time "
                "WHERE time_pk = 9 AND system_pk = 7"
            ).fetchone()[0],
        )


class UpstreamStatusUpdateTestCase(unittest.TestCase):
    def test_status_update_does_not_require_or_rewrite_connection_metadata(self):
        service = UpstreamService()
        public_detail = {
            "id": "up_aml",
            "abbr": "AML",
            "name": "AML system",
            "dbType": "PostgreSQL",
            "unloadTimes": ["23:00"],
            "status": "enabled",
            "owner": "system",
            "dept": "Core Systems",
            "desc": "",
        }
        row = {"system_pk": 7, "data_source_id": 11}
        service._get_system_row = MagicMock(return_value=row)
        service._detail_from_row = MagicMock(return_value=public_detail)
        service._next_id = MagicMock(return_value=11)
        service._execute = MagicMock()

        audit = MagicMock()
        audit.__enter__.return_value = audit
        audit.__exit__.return_value = False
        with patch.object(service, "_get_allowed_status_values", return_value={"enabled", "disabled"}), \
                patch("backend.app.services.upstream_service.operation_log_service.audit", return_value=audit):
            with patch.dict(os.environ, {"PUBLIC_CATALOG_PROFILE": "strict"}):
                result = service.patch_status("up_aml", "disabled")

        service._get_system_row.assert_called_once_with("up_aml", include_connection=False, for_update=True)
        service._detail_from_row.assert_called_once_with(
            row, include_connection=False, include_person=False, purpose="upstream detail unload times",
            method="patch_status",
        )
        statements = service._execute.call_args.args[0]
        status_statement = str(statements[0].compile(dialect=sqlite.dialect()))
        self.assertIn("p_upstream_system", status_statement)
        self.assertIn("status_code", status_statement)
        self.assertNotIn("host_name", status_statement)
        self.assertFalse(any("DELETE" in str(statement.compile(dialect=sqlite.dialect())) for statement in statements))
        for dialect in (sqlite.dialect(), postgresql.dialect(), mysql.dialect()):
            for statement in statements:
                statement.compile(dialect=dialect)
        self.assertEqual(result["status"], "disabled")


class UpstreamScheduleApiTests(unittest.TestCase):
    systems = "/api/upstreams/systems"
    detail = f"{systems}/up_fixture"
    payload = dict(id="up_fixture", abbr="U", name="Example", dbType="PostgreSQL",
                   host="private.demo.invalid", owner="fixture-owner", status="enabled")
    interval = dict(minutes=5, startTime="00:03", endTime=None)

    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        config = directory / "database.yaml"
        database = directory / "fixture.sqlite"
        config.write_text(
            f"profiles:\n  interval:\n    type: sqlite\n    database: '{database.as_posix()}'\n",
            encoding="utf-8",
        )
        self.enterContext(patch.dict(os.environ, {
            "ASSET_DB_CONFIG_PATH": str(config), "ASSET_DB_PROFILE": "interval",
            "PUBLIC_CATALOG_PROFILE": "strict",
        }))
        for service in (common_code_service, operation_log_service):
            self.enterContext(patch.object(service, "_db_profile", "interval"))
        common_code_service.invalidate()
        self.addCleanup(common_code_service.invalidate)
        profile = {"type": "sqlite", "database": str(database)}
        self.db = connect(profile)
        self.addCleanup(self.db.close)
        initialize(self.db, profile, "sqlite")
        self.identity = Identity("admin", "admin", "Admin")
        self.client = self.enterContext(TestClient(create_fastapi_app(
            identity_resolver=lambda _request: self.identity,
            authorization_service_instance=AuthorizationService(),
            upstream_service_instance=UpstreamService(),
        )))

    def write(self, method, expected, **schedule):
        path = self.systems if method == "POST" else self.detail
        response = self.client.request(method, path, json={**self.payload, **schedule})
        self.assertEqual(expected, response.status_code, response.text)
        return response.json()["error" if expected >= 400 else "data"]

    def test_existing_clients_cannot_silently_replace_interval_and_explicit_switch_is_atomic(self):
        times = ["00:15", "00:30", "00:45"]
        created = self.write("POST", 201, unloadTimes=["00:45", " 00:15 ", "00:30", "00:30"])
        self.assertIsNone(created["unloadInterval"])
        self.assertEqual(times, created["unloadTimes"])
        self.write("PUT", 200, unloadTimes=times)
        self.assertIsNone(self.client.get(self.detail).json()["data"]["unloadInterval"])

        self.write("PUT", 200, unloadInterval=self.interval, unloadTimes=[])
        self.assertEqual((0,), self.db.execute("SELECT count(*) FROM dwp.p_upstream_unload_time").fetchone())
        for legacy in ({}, {"unloadTimes": []}):
            changed = self.write("PUT", 200, name="Renamed", **legacy)
            self.assertEqual(("Renamed", [], self.interval),
                             (changed["name"], changed["unloadTimes"], changed["unloadInterval"]))
        conflict = self.write("PUT", 422, unloadTimes=times)
        self.assertEqual("unloadInterval", conflict["details"][0]["field"])
        paused = self.client.patch(f"{self.detail}/status", json={"status": "disabled"}).json()["data"]
        self.assertEqual(("disabled", self.interval), (paused["status"], paused["unloadInterval"]))

        self.db.executescript("""
            CREATE TRIGGER dwp.fail_times BEFORE INSERT ON p_upstream_unload_time
            BEGIN SELECT RAISE(ABORT, 'fixture'); END;
        """)
        self.write("PUT", 500, unloadInterval=None, unloadTimes=times)
        self.assertEqual(self.interval, self.client.get(self.detail).json()["data"]["unloadInterval"])
        self.db.execute("DROP TRIGGER dwp.fail_times")
        self.write("PUT", 200, unloadInterval=None, unloadTimes=times)
        self.assertEqual((None, None, None, 3), self.db.execute(
            "SELECT unload_interval_minutes, unload_start_time, unload_end_time, unload_count "
            "FROM dwp.p_upstream_system"
        ).fetchone())
        restored = self.client.get(f"{self.detail}/admin-detail").json()["data"]
        self.assertEqual(times, restored["unloadTimes"])
        self.assertIsNone(restored["unloadInterval"])

    def test_schedule_edit_and_status_follow_the_link_not_an_independent_source_code(self):
        self.write("POST", 201, unloadTimes=["01:00"])
        self.db.executescript("""
            UPDATE dwp.p_data_source SET source_code='independent';
            INSERT INTO dwp.p_data_source (source_id, source_code, source_name, source_type)
            VALUES (42, 'up_fixture', 'Unrelated', 'PostgreSQL');
        """)
        self.write("PUT", 200, unloadInterval=self.interval)
        response = self.client.patch(f"{self.detail}/status", json={"status": "disabled"})
        self.assertEqual(200, response.status_code, response.text)
        hidden = {"data_source_id", "dataSourceId", "host", "db", "schema", "owner"}
        self.assertTrue(hidden.isdisjoint(response.json()["data"]))
        self.assertEqual([("independent", "disabled"), ("up_fixture", "enabled")], self.db.execute(
            "SELECT source_code, status_code FROM dwp.p_data_source ORDER BY source_id"
        ).fetchall())
        self.write("PUT", 200, id="new_up", unloadInterval=self.interval)
        self.assertEqual([("independent",), ("up_fixture",)], self.db.execute(
            "SELECT source_code FROM dwp.p_data_source ORDER BY source_id"
        ).fetchall())

    def test_rename_keeps_matching_source_codes_in_sync(self):
        self.write("POST", 201, unloadTimes=["01:00"])
        self.write("PUT", 200, id="new_up", unloadInterval=self.interval)
        self.assertEqual([("new_up",)], self.db.execute("SELECT source_code FROM dwp.p_data_source").fetchall())

    def test_historical_system_without_a_source_can_switch_modes_without_guessing_a_link(self):
        self.write("POST", 201, unloadTimes=["01:00"])
        self.db.execute("UPDATE dwp.p_upstream_system SET data_source_id=NULL")
        self.db.commit()
        before = self.db.execute("SELECT * FROM dwp.p_data_source").fetchall()
        self.write("PUT", 200, name="Edited", unloadInterval=self.interval)
        self.assertEqual(self.interval, self.client.get(self.detail).json()["data"]["unloadInterval"])
        self.write("PUT", 200, unloadInterval=None, unloadTimes=["02:00"])
        response = self.client.patch(f"{self.detail}/status", json={"status": "disabled"})
        self.assertEqual(200, response.status_code, response.text)
        restored = self.client.get(self.detail).json()["data"]
        self.assertEqual((["02:00"], None, "disabled"),
                         (restored["unloadTimes"], restored["unloadInterval"], restored["status"]))
        self.assertEqual((None,), self.db.execute("SELECT data_source_id FROM dwp.p_upstream_system").fetchone())
        self.assertEqual(before, self.db.execute("SELECT * FROM dwp.p_data_source").fetchall())

    def test_half_open_count_and_wire_contract(self):
        created = self.write("POST", 201, unloadInterval={"minutes": 5, "startTime": "00:03"})
        self.assertEqual(self.interval, created["unloadInterval"])
        for minutes, start, end, expected in (
            (30, "00:00", None, 48), (10, "00:00", None, 144), (5, "00:00", None, 288),
            (5, "00:03", None, 288), (10, "08:00", "22:00", 84), (17, "08:00", "09:00", 4),
            (9_007_199_254_740_991, "23:59", None, 1),
        ):
            with self.subTest(minutes=minutes, start=start, end=end):
                rule = dict(minutes=minutes, startTime=start, endTime=end)
                self.write("PUT", 200, unloadInterval=rule)
                result = self.client.get(f"{self.detail}/admin-detail").json()["data"]
                self.assertEqual((rule, []), (result["unloadInterval"], result["unloadTimes"]))
                self.assertEqual((minutes, start, end, expected), self.db.execute(
                    "SELECT unload_interval_minutes, unload_start_time, unload_end_time, unload_count "
                    "FROM dwp.p_upstream_system"
                ).fetchone())
        self.assertEqual((0,), self.db.execute("SELECT count(*) FROM dwp.p_upstream_unload_time").fetchone())

    def test_invalid_schedules_return_the_field_and_never_write(self):
        for schedule, field in (
            ({}, "unloadTimes"), (dict(unloadTimes=[]), "unloadTimes"),
            (dict(unloadTimes=["08:60"]), "unloadTimes[0]"),
            (dict(unloadTimes=["０8:30"]), "unloadTimes[0]"),
            (dict(unloadInterval=True), "unloadInterval"),
            (dict(unloadInterval={}), "unloadInterval.minutes"),
            (dict(unloadInterval={**self.interval, "unknown": True}), "unloadInterval"),
            (dict(unloadInterval=self.interval, unloadTimes=["03:00"]), "unloadInterval"),
            (dict(unloadInterval=self.interval, unloadTimes=None), "unloadInterval"),
            (dict(unloadInterval={"minutes": 5}), "unloadInterval.startTime"),
            *[(dict(unloadInterval={**self.interval, "minutes": value}), "unloadInterval.minutes")
              for value in (0, -1, 1.5, False, True, "10", None, 9_007_199_254_740_992)],
            *[(dict(unloadInterval={**self.interval, key: value}), f"unloadInterval.{key}")
              for key, value in (("startTime", "8:00"), ("startTime", "24:00"), ("startTime", " 08:00"),
                                 ("endTime", "00:03"), ("endTime", "00:02"), ("endTime", "24:00"),
                                 ("endTime", ""))],
        ):
            with self.subTest(schedule=schedule):
                error = self.write("POST", 422, **schedule)
                self.assertEqual("UPSTREAM_VALIDATION_FAILED", error["code"])
                self.assertIn(field, [item["field"] for item in error["details"]])
        self.assertEqual((0,), self.db.execute("SELECT count(*) FROM dwp.p_upstream_system").fetchone())

    def test_strict_public_interval_search_hides_people_connections_and_admin_routes(self):
        rule = dict(minutes=17, startTime="08:15", endTime="21:45")
        self.write("POST", 201, unloadInterval=rule)
        self.identity = None
        self.assertEqual(401, self.client.get(f"{self.detail}/admin-detail").status_code)
        self.assertEqual(401, self.client.put(self.detail, json={**self.payload, "unloadTimes": ["03:00"]}).status_code)
        for term in ("17", "08:15", "21:45", "08:32", "private.demo.invalid", "fixture-owner"):
            with self.subTest(term=term):
                page = self.client.get(self.systems, params={"page": 1, "keyword": term}).json()
                self.assertEqual(int(term in ("17", "08:15", "21:45")), page["total"])
        for system in (self.client.get(self.systems).json()["items"][0], self.client.get(self.detail).json()["data"]):
            self.assertEqual((rule, []), (system["unloadInterval"], system["unloadTimes"]))
            self.assertTrue({"host", "db", "schema", "owner"}.isdisjoint(system))


if __name__ == "__main__":
    unittest.main()
