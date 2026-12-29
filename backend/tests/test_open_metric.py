"""Identity lifecycle, recovery, and the real private metrics HTTP contract."""

import copy
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, closing, contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from backend.app.contracts.open_catalog import METRIC
from backend.app.db.metric_identity import enroll, restore
from backend.app.db.sqlite_adapter import connect
from backend.app.security.machine_policy import MachineError
from backend.app.services.open_metric_queries import SOURCE_PAGE, select_refs
from backend.tests.test_open_catalog import Listener, fixture, grant_table

INSERT = """
    INSERT INTO dwp.p_indicator_item (
        indicator_pk,indicator_id,indicator_name,dimension_code,status_code,registrar_name,
        registered_date,caliber_desc,caliber_formula,source_asset_id,result_field_id
    ) VALUES (?,?,'Fixture amount','x','enabled','fixture','2026-01-01',
              'Total amount','SUM(amount)',10,1)
"""
REF = "SELECT metric_id FROM p_machine_metric_id WHERE indicator_pk=?"
MACHINE = "/open/v1/metrics/"


@contextmanager
def writer(path):
    config = {"database": str(path), "metric_identity_dir": str(path.parent)}
    with closing(connect(config)) as db, db:
        yield db


def backup(source, target):
    with closing(sqlite3.connect(source)) as read, closing(sqlite3.connect(target)) as write:
        read.backup(write)


def ref(path, pk=10):
    with closing(sqlite3.connect(path)) as db:
        return db.execute(REF, (pk,)).fetchone()[0]


def approval(text, *deps):
    return dict(digest=sha256(text.encode()).hexdigest(), dependencies=list(deps))


def definition(metric_id):
    return MACHINE + metric_id + "/definition"


def observe(data):
    return {key: value for key, value in data.items() if key != "observedAt"}


class MetricIdentityTests(unittest.TestCase):
    def test_lifecycle_import_restore_and_rotation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, image = root / "main.db", root / "backup.db"
            fixture(path)
            with writer(path) as db:
                db.execute(INSERT, (10, "AMOUNT"))
            enroll(path, root, "fixture")
            before = ref(path)
            enroll(path, root, "fixture")
            self.assertEqual(before, ref(path))
            backup(path, image)

            with writer(path) as db:
                db.execute("UPDATE dwp.p_indicator_item SET indicator_id='NEW_CODE' WHERE indicator_pk=10")
            self.assertEqual(before, ref(path))
            restore(path, image, root, "fixture")
            self.assertEqual(before, ref(path))

            with writer(path) as db:
                db.execute("UPDATE dwp.p_indicator_item SET indicator_id='NEW_CODE' WHERE indicator_pk=10")
                db.execute(INSERT, (11, "AMOUNT"))
            second = ref(path, 11)
            self.assertNotEqual(before, second)
            with self.assertRaises(sqlite3.IntegrityError), writer(path) as db:
                db.execute(INSERT.replace("INSERT", "INSERT OR REPLACE", 1), (11, "NEW_CODE"))
            self.assertEqual(second, ref(path, 11))
            with self.assertRaises(MachineError):
                restore(path, image, root, "fixture")

            with writer(path) as db:
                db.execute("UPDATE dwp.p_indicator_item SET is_deleted='Y' WHERE indicator_pk=10")
            self.assertTrue((root / f"retired-{before}").is_file())
            with self.assertRaises(sqlite3.IntegrityError), writer(path) as db:
                db.execute("UPDATE dwp.p_indicator_item SET is_deleted='N' WHERE indicator_pk=10")
            with writer(path) as db:
                db.execute("DELETE FROM dwp.p_indicator_item WHERE indicator_pk=10")
                db.execute(INSERT, (10, "NEW_CODE"))
            third = ref(path)
            self.assertNotIn(third, (before, second))
            with writer(path) as db:
                db.execute("DELETE FROM dwp.p_indicator_item WHERE indicator_pk=11")
            self.assertTrue((root / f"retired-{second}").is_file())
            with self.assertRaises(MachineError):
                restore(path, image, root, "fixture")

            # A clone cannot claim the old generation, even with the original ledger.
            clone = root / "clone.db"
            backup(path, clone)
            with self.assertRaises(MachineError):
                enroll(clone, root, "fixture")
            # Rotation allocates both a new catalog generation and new UUIDs.
            self.assertNotEqual("fixture", enroll(path, root, rotate=True))
            self.assertNotIn(ref(path), (before, second, third))
            # An old image replayed in place cannot reactivate its superseded generation.
            backup(image, path)
            with self.assertRaises(MachineError):
                enroll(path, root, "fixture")

    def test_concurrent_import_retry_is_atomic(self):
        from concurrent.futures import ThreadPoolExecutor

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "main.db"
            fixture(path)
            enroll(path, root, "fixture")

            def insert():
                try:
                    with writer(path) as db:
                        db.execute(INSERT, (10, "AMOUNT"))
                    return True
                except sqlite3.IntegrityError:
                    return False

            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertCountEqual([True, False], list(pool.map(lambda _: insert(), range(2))))
            first = ref(path)
            with self.assertRaises(sqlite3.IntegrityError), writer(path) as db:
                db.execute(INSERT, (11, "OTHER"))
                db.execute(INSERT, (10, "AMOUNT"))
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual([(first, 10)], db.execute(
                    "SELECT metric_id,indicator_pk FROM p_machine_metric_id"
                ).fetchall())


    def test_control_commands_and_standard_indicator_service_share_the_ledger(self):
        from backend.app.services.indicator_service import IndicatorService

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, config = root / "main.db", root / "profiles.yml"
            fixture(path)
            config.write_text(
                f"profiles:\n  community_sqlite:\n    type: sqlite\n    database: '{path}'\n"
                f"    metric_identity_dir: '{root}'\n"
            )
            env = {
                "ASSET_DB_CONFIG_PATH": str(config),
                "ASSET_DB_PROFILE": "community_sqlite",
                "PUBLIC_CATALOG_PROFILE": "internal",
            }

            def cli(*args, check=True):
                return subprocess.run(
                    [sys.executable, "-m", "backend.open_catalog", "--state-dir", str(root), *args],
                    env={**os.environ, **env}, capture_output=True, text=True, check=check,
                )

            self.assertEqual("fixture", cli("metric-enroll", "--catalog", "fixture").stdout.strip())
            service = IndicatorService()
            item = {
                "id": "AMOUNT", "name": "Amount", "meaning": "Fixture",
                "dimension": "ord", "status": "enabled", "registrar": "fixture",
                "registeredAt": "2026-01-01", "sources": [{"assetId": 10, "fieldId": 1}],
            }
            with patch.dict(os.environ, env):
                service.create_indicator(item)
                first = ref(path, 1)
                service.update_indicator("AMOUNT", {**item, "id": "RENAMED"})
                self.assertEqual(first, ref(path, 1))
                service.delete_indicator("RENAMED")
                self.assertTrue((root / f"retired-{first}").is_file())
            with writer(path) as db:
                self.assertNotEqual(0, cli("metric-rotate", check=False).returncode)
                # A different physical record may now own the old business code.
                db.execute(INSERT, (2, "AMOUNT"))
            self.assertNotEqual(first, ref(path, 2))
            result = cli("metric-ref", "--catalog", "fixture", "--indicator-pk", "2")
            self.assertEqual(ref(path, 2), json.loads(result.stdout)["metricId"])
            self.assertNotEqual(0, cli(
                "metric-ref", "--catalog", "fixture", "--indicator-pk", "1", check=False
            ).returncode)

    def test_source_page_is_driven_by_reviewed_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "main.db"
            fixture(path)
            enroll(path, root, "fixture")
            with writer(path) as db:
                db.execute(INSERT, (10, "AMOUNT"))
                db.executemany(
                    "INSERT INTO dwp.p_indicator_source(source_pk,indicator_pk,source_asset_id) VALUES (?,10,?)",
                    [(1, 10)] + [(key, 30) for key in range(2, 3002)],
                )
            with closing(sqlite3.connect(path)) as db:
                db.row_factory = sqlite3.Row

                def read(statement):
                    sql = str(statement)
                    params = statement.compile().params
                    plan = [row["detail"] for row in db.execute("EXPLAIN QUERY PLAN " + sql, params)]
                    self.assertTrue(any("SEARCH source" in step and "COVERING INDEX ix_machine_metric_source" in step
                                        for step in plan), plan)
                    self.assertFalse(any("SCAN source" in step for step in plan), plan)
                    return db.execute(sql, params).fetchall()

                self.assertEqual([(10, 0)], select_refs(
                    read, [(10, 0)], {(10, 0): ("orders", None)}, SOURCE_PAGE,
                    pk=10, after_asset=0, after_field=0, limit=2,
                ))


class MetricHTTPTests(unittest.TestCase):
    def test_two_subjects_and_directories_visibility_compatibility_and_revocation(self):
        projections = []
        earlier_cursor = None
        with ExitStack() as stack:
            for hidden in (False, True):
                root = Path(stack.enter_context(tempfile.TemporaryDirectory(dir="/tmp")))
                path = root / "catalog.db"
                fixture(path, hidden)
                with writer(path) as db:
                    db.execute(INSERT, (10, "AMOUNT"))
                    db.execute(INSERT, (11, "HIDDEN"))
                    db.executemany(
                        "INSERT INTO dwp.p_indicator_source(source_pk,indicator_pk,source_asset_id,source_field_id,source_order) VALUES (?,10,?,?,?)",
                        [(1, 10, 1, 10), (2, 20, None, 2), (3, 10, 1, 34), (4, 20, 1, 1)]
                        + ([(5, 10, 5, 0), (6, 30, None, 0), (7, 10, None, 0)] if hidden else []),
                    )
                    db.execute("UPDATE dwp.p_indicator_item SET meaning_desc=? WHERE indicator_pk=10",
                               ("hidden " * 70_000 if hidden else "",))
                catalog = "second-directory" if hidden else "first-directory"
                enroll(path, root, catalog)
                ident = ref(path)
                svc = Listener(root, path, catalog=catalog)
                stack.callback(svc.stop)
                svc.start()
                old_token, old_cred = svc.issue()
                token, cred = svc.issue([METRIC])
                other, other_cred = svc.issue([METRIC])
                dep = dict(assetId=10, fieldId=1)
                grants = dict(
                    metricId=ident,
                    attributes={
                        "code": approval("AMOUNT"),
                        "caliber": approval("Total amount"),
                        "formula": approval("SUM(amount)", dep),
                    },
                    sources=[dep, dict(assetId=20), dict(assetId=20, fieldId=4)],
                )
                account = dict(subject="alpha", role="reader", tokens=[old_cred, cred],
                               tables=[grant_table(10, [(1, "amount")]), grant_table(20, [(4, "amount")])])
                second = dict(subject="beta", role="reader", tokens=[other_cred], tables=[])
                svc.activate(1, [account, second])
                route = definition(ident)
                self.assertEqual(404, svc.get(route, token)[0])
                self.assertEqual(403, svc.get(route, old_token)[0])
                changed = copy.deepcopy(account)
                changed["tokens"][0]["scopes"].append(METRIC)
                self.assertEqual("activation rejected", svc.activate(2, [changed, second], expect=False))
                account["metrics"] = [grants]
                second["metrics"] = [dict(metricId=ident)]
                svc.activate(3, [account, second])
                self.assertEqual(403, svc.get(route, old_token)[0])
                self.assertEqual(200, svc.get("/open/v1/tables/10/schema", old_token)[0])
                status, empty = svc.get(route, other)
                self.assertEqual(200, status, empty)
                self.assertEqual([], empty["data"]["sources"])
                self.assertEqual("unknown", empty["data"]["referenceState"])
                self.assertIsNone(empty["data"]["formula"])
                self.assertEqual(404, svc.get(definition(ref(path, 11)), token)[0])
                self.assertEqual(404, svc.get(definition(str(uuid4())), token)[0])
                self.assertEqual(403, svc.get("/open/v1/tables/10/schema", token)[0])
                self.assertEqual(422, svc.get(route + "?limit=1&limit=2", token)[0])
                self.assertEqual(422, svc.get(MACHINE + "AMOUNT/definition", token)[0])

                status, first = svc.get(route + "?limit=1", token)
                self.assertEqual(200, status, first)
                self.assertEqual("SUM(amount)", first["data"]["formula"])
                self.assertIsNone(first["data"]["meaning"])
                self.assertIsNone(first["data"]["sourceUpdatedAt"])
                self.assertIsNone(first["data"]["resultField"])
                self.assertEqual([1], [s["field"]["fieldId"] for s in first["data"]["sources"]])
                cursor = first["data"]["page"]["nextCursor"]
                self.assertTrue(first["data"]["page"]["truncated"])
                if earlier_cursor:
                    self.assertEqual(409, svc.get(route + "?limit=1&cursor=" + earlier_cursor, token)[0])
                earlier_cursor = cursor
                self.assertEqual(409, svc.get(route + "?limit=1&cursor=" + cursor, other)[0])
                self.assertEqual(409, svc.get(route + "?limit=2&cursor=" + cursor, token)[0])
                status, last = svc.get(route + "?limit=1&cursor=" + cursor, token)
                self.assertEqual(200, status, last)
                self.assertIsNone(last["data"]["sources"][0]["field"])
                self.assertEqual(20, last["data"]["sources"][0]["table"]["assetId"])
                self.assertFalse(last["data"]["page"]["truncated"])
                first["data"]["page"]["nextCursor"] = "<cursor>"
                for data in (first, last):
                    data["data"]["ref"]["metricId"] = "<identity>"
                    data["data"]["ref"]["catalogId"] = "<directory>"
                    for source in data["data"]["sources"]:
                        source["table"]["catalogId"] = "<directory>"
                        if source["field"]:
                            source["field"]["catalogId"] = "<directory>"
                projections.append((observe(first), observe(last)))

                with writer(path) as db:
                    db.execute("UPDATE dwp.p_asset_field SET is_deleted='Y' WHERE field_id=1")
                status, changed = svc.get(route, token)
                self.assertEqual(200, status, changed)
                self.assertIsNone(changed["data"]["formula"])
                self.assertEqual([20], [s["table"]["assetId"] for s in changed["data"]["sources"]])
                account["tokens"] = [old_cred]
                svc.activate(4, [account, second])
                self.assertEqual(401, svc.get(route, token)[0])
                events = [json.loads(line) for line in svc.audit.read_text().splitlines()]
                self.assertTrue(any(event["operation"] == METRIC and event["decision"] == "release_check"
                                    for event in events))
                self.assertNotIn(ident, svc.audit.read_text())
                svc.audit.unlink()
                self.assertEqual(503, svc.get(route, other)[0])
            self.assertEqual(*projections)

    def test_restored_tombstone_never_reappears(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root = Path(tmp)
            path, image = root / "catalog.db", root / "backup.db"
            fixture(path)
            with writer(path) as db:
                db.execute(INSERT, (10, "AMOUNT"))
            enroll(path, root, "fixture")
            ident = ref(path)
            backup(path, image)
            with writer(path) as db:
                db.execute("UPDATE dwp.p_indicator_item SET is_deleted='Y' WHERE indicator_pk=10")
            # Simulate out-of-band page replay without copying the external retirement.
            backup(image, path)
            svc = Listener(root, path)
            self.addCleanup(svc.stop)
            try:
                svc.start()
                token, cred = svc.issue([METRIC])
                svc.activate(1, [dict(subject="alpha", role="reader", tokens=[cred], tables=[],
                                      metrics=[dict(metricId=ident)])])
                self.assertEqual(404, svc.get(definition(ident), token)[0])
            finally:
                svc.stop()

    def test_contract_only_adds_metric_inside_private_listener(self):
        from backend.app.fastapi.open_catalog import create_open_catalog
        from backend.app.fastapi.app import create_fastapi_app

        paths = create_open_catalog(None, None, None).openapi()["paths"]
        self.assertEqual({
            "/open/v1/assets/search", "/open/v1/tables/{assetId}/schema",
            "/open/v1/metrics/{metricId}/definition", "/open/v1/tables/{assetId}/lineage",
            "/open/v1/health/summary", "/open/v1/health/issues", "/open/v1/health/evidence",
        }, set(paths))
        metric = paths[MACHINE + "{metricId}/definition"]["get"]
        self.assertEqual(METRIC, metric["x-required-scope"])
        self.assertEqual("uuid", metric["parameters"][0]["schema"]["format"])
        self.assertFalse(any(path.startswith("/open/") for path in create_fastapi_app().openapi()["paths"]))
