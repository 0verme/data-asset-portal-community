from __future__ import annotations

from contextlib import closing
import json
import sqlite3
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.application import Identity
from backend.app.authorization.core import AuthorizationService, AuthorizationSubject
from backend.app.db.service import CoreAccess
from backend.app.db.sqlite_adapter import connect
from backend.app.fastapi_app import create_fastapi_app
from backend.app.migrations.schema import initialize
from backend.app.services import lineage_service


class PersistentLineageReadTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.database = Path(self.temp_dir.name) / "lineage.sqlite"
        self.config_path = Path(self.temp_dir.name) / "database.yaml"
        self.config_path.write_text(
            "profiles:\n  lineage_test:\n    type: sqlite\n    database: "
            + self.database.as_posix()
            + "\n",
            encoding="utf-8",
        )
        self.environment = patch.dict(
            os.environ,
            {
                "ASSET_DB_CONFIG_PATH": str(self.config_path),
                "ASSET_DB_PROFILE": "lineage_test",
            },
            clear=False,
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)
        connection = connect({"type": "sqlite", "database": str(self.database)})
        try:
            initialize(connection, {"type": "sqlite", "database": str(self.database)}, "sqlite")
            self._seed(connection)
        finally:
            connection.close()

    @staticmethod
    def _seed(connection):
        connection.execute(
            "INSERT INTO dwp.p_lineage_snapshot "
            "(snapshot_id, generated_at, generator_name, generator_version, import_batch_id, status_code) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("active", "2026-10-01T00:00:00", "test-collector", "1", "active-import", "ACTIVE"),
        )
        connection.execute(
            "INSERT INTO dwp.p_lineage_snapshot "
            "(snapshot_id, generated_at, generator_name, generator_version, import_batch_id, status_code) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("inactive", "2026-09-01T00:00:00", "old-collector", "1", "inactive-import", "INACTIVE"),
        )
        nodes = {
            "table:input_a": ("table", "INPUT_A", "ODS", {}),
            "table:input_b": ("table", "INPUT_B", "ODS", {}),
            "table:out_a": ("table", "OUT_A", "DWM", {}),
            "table:out_b": ("table", "OUT_B", "DWM", {}),
            "task:shared": ("task", "JOB_SHARED", "scheduler", {}),
            "task:alternate": ("task", "JOB_ALTERNATE", "scheduler", {}),
            "table:above_dwf": ("table", "ABOVE_DWF", "ODS", {}),
            "task:load_dwf": ("task", "JOB_LOAD_DWF", "scheduler", {}),
            "table:dwf_boundary": (
                "table", "DWF.BOUNDARY", "DWF", {"dwfBoundary": True}
            ),
            "task:load_root": ("task", "JOB_LOAD_ROOT", "scheduler", {}),
            "table:lineage_root": ("table", "LINEAGE_ROOT", "DWM", {}),
            "table:match_one": ("table", "MATCHING_ONE", "ODS", {}),
            "table:match_two": ("table", "MATCHING_TWO", "ODS", {}),
            "table:match_three": ("table", "MATCHING_THREE", "ODS", {}),
        }
        connection.executemany(
            "INSERT INTO dwp.p_lineage_node "
            "(snapshot_id, node_id, kind_code, node_name, display_name, namespace_name, attributes_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                ("active", node_id, kind, name, name, namespace, json.dumps(attributes))
                for node_id, (kind, name, namespace, attributes) in nodes.items()
            ]
            + [("inactive", "table:inactive-match", "table", "MATCHING_INACTIVE", "MATCHING_INACTIVE", "ODS", "{}")],
        )
        edges = [
            ("e-in-a-1", "table:input_a", "task:shared", "reads", "input-record-a1", "input-a1", "[]"),
            ("e-in-a-2", "table:input_a", "task:shared", "reads", "input-record-a2", "input-a2", "[]"),
            ("e-in-b", "table:input_b", "task:shared", "reads", "input-record-b", "input-b", "[]"),
            ("e-shared-out-a", "task:shared", "table:out_a", "writes", "output-a", "output-a", "[]"),
            ("e-shared-out-b", "task:shared", "table:out_b", "writes", "output-b", "output-b", "[]"),
            ("e-in-a-alt", "table:input_a", "task:alternate", "reads", "input-alt", "input-alt", "[]"),
            ("e-alt-out-a", "task:alternate", "table:out_a", "writes", "output-alt", "output-alt", "[]"),
            ("e-shared-cycle", "table:out_a", "task:shared", "reads", "cycle", "cycle", "[]"),
            ("e-direct-self", "table:input_a", "table:input_a", "table_lineage", "self", "self", "[]"),
            ("e-above-dwf", "table:above_dwf", "task:load_dwf", "reads", "above", "above", "[]"),
            ("e-load-dwf", "task:load_dwf", "table:dwf_boundary", "writes", "dwf", "dwf", "[]"),
            ("e-dwf-root", "table:dwf_boundary", "task:load_root", "reads", "dwf-root", "dwf-root", "[]"),
            ("e-load-root", "task:load_root", "table:lineage_root", "writes", "root", "root", "[]"),
        ]
        connection.executemany(
            "INSERT INTO dwp.p_lineage_edge "
            "(snapshot_id, edge_id, source_node_id, target_node_id, kind_code, evidence_type, "
            "source_record_id, evidence_description, confidence_code, generated_at, diagnostics_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("active", edge_id, source, target, kind, "test", record_id, description, "high", "2026-10-01T00:00:00", diagnostics)
                for edge_id, source, target, kind, record_id, description, diagnostics in edges
            ],
        )
        connection.commit()

    def _insert_search_fixture(self):
        nodes = [
            ("active", "table:search:dwm", "table", "M_JJQD_LIST", "DWM"),
            ("active", "table:search:dwd", "table", "M_JJQD_LIST", "DWD"),
            ("active", "table:search:dwm-archive", "table", "M_JJQD_LIST_ARCHIVE", "DWM"),
            ("active", "table:search:collector-qualified", "table", "DWM.ACCOUNT", "DWM"),
            ("active", "task:search:exact-account", "task", "ACCOUNT", "scheduler"),
            ("active", "task:search:fuzzy-job", "task", "JOB_M_JJQD_LIST", "scheduler"),
            ("active", "task:search:plain-job", "task", "JOB_SEARCH_LINEAGE", "scheduler"),
            ("active", "table:search:special", "table", "A!B_C%D", "D_WM"),
            ("active", "table:search:special-decoy", "table", "AXBXCZD", "DXWM"),
            ("inactive", "table:search:inactive", "table", "M_JJQD_LIST", "DWM"),
        ]
        connection = connect({"type": "sqlite", "database": str(self.database)})
        try:
            connection.executemany(
                "INSERT INTO dwp.p_lineage_node "
                "(snapshot_id, node_id, kind_code, node_name, display_name, namespace_name, attributes_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (snapshot, node_id, kind, name, name, namespace, "{}")
                    for snapshot, node_id, kind, name, namespace in nodes
                ],
            )
            connection.executemany(
                "INSERT INTO dwp.p_lineage_edge "
                "(snapshot_id, edge_id, source_node_id, target_node_id, kind_code, evidence_type, "
                "source_record_id, evidence_description, confidence_code, generated_at, diagnostics_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        "active", edge_id, source, target, kind, "test", edge_id,
                        "lineage search regression", "high", "2026-10-01T00:00:00", "[]",
                    )
                    for edge_id, source, target, kind in (
                        ("e-search-input-job", "table:input_a", "task:search:fuzzy-job", "reads"),
                        ("e-search-job-output", "task:search:fuzzy-job", "table:search:dwm", "writes"),
                    )
                ],
            )
            connection.commit()
        finally:
            connection.close()

    def _publish(self, ingestion="batch-1"):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute(
                "UPDATE p_lineage_snapshot SET ingestion_id=?, source_key='sample', content_hash=? "
                "WHERE snapshot_id='active'", (ingestion, "a" * 64),
            )

    def test_switch_root_skips_counts_and_ranking_only_for_the_same_publication(self):
        self._publish()
        statements = []
        original = CoreAccess.fetch_rows

        def track(access, statement):
            rows = original(access, statement)
            statements.append((str(statement).lower(), len(rows)))
            return rows

        def read(version=None, root="table:input_a", audience="guest"):
            statements.clear()
            return lineage_service.get_initial_view(
                root_id=root, depth=0, bootstrap_version=version, audience=audience,
            )

        with (
            patch.dict(os.environ, APP_SECRET_KEY=os.urandom(32).hex()),
            patch.object(CoreAccess, "fetch_rows", track),
        ):
            old = read()
            full = list(statements)
            self.assertNotIn("bootstrapVersion", old)
            self.assertEqual(2, sum("count(" in sql for sql, _ in full))
            self.assertTrue(any("lineage_incoming_ids" in sql for sql, _ in full))
            first = read("initial", "table:out_a")
            version = first["bootstrapVersion"]
            self.assertEqual(old["bootstrap"], first["bootstrap"])
            second = read(version)
            self.assertEqual(old["graph"], second["graph"])
            self.assertTrue(second["bootstrapUnchanged"])
            self.assertEqual(version, second["bootstrapVersion"])
            self.assertNotIn("bootstrap", second)
            # One publication and one requested root. No graph expansion at depth zero.
            self.assertEqual([1, 1], [size for _, size in statements])
            self.assertFalse(any("count(" in sql or "lineage_incoming_ids" in sql for sql, _ in statements))
            other = read(version, audience="other")
            self.assertNotEqual(version, other["bootstrapVersion"])
            self.assertEqual(old["bootstrap"], other["bootstrap"])
            for root, notice in (
                ("missing", "ROOT_NOT_IN_SNAPSHOT"), ("task:shared", "TABLE_VIEW_REQUIRES_TABLE_ROOT"), (None, None),
            ):
                value = read(version, root)
                self.assertEqual(value["noticeCode"], notice)
                self.assertEqual(old["bootstrap"], value["bootstrap"])
                self.assertEqual(old["bootstrap"]["defaultRootId"], value["graph"]["rootId"])
            self._publish("batch-2")
            changed = read(version)
            self.assertNotEqual(version, changed["bootstrapVersion"])
            self.assertEqual(old["bootstrap"], changed["bootstrap"])
            self._publish(None)
            legacy = read(version)
            self.assertNotIn("bootstrapVersion", legacy)
            self.assertEqual(old, legacy)

    def test_publication_read_never_combines_the_header_and_a_later_graph(self):
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual("wal", db.execute("PRAGMA journal_mode=WAL").fetchone()[0])
        reader = lineage_service.LineageDatabaseReader
        original = reader.active_snapshot

        def switch(current):
            active = original(current)
            with closing(sqlite3.connect(self.database)) as other, other:
                other.execute("UPDATE p_lineage_snapshot SET generator_name='second' WHERE snapshot_id='active'")
                other.execute("UPDATE p_lineage_node SET node_name='new' WHERE node_id='table:input_a'")
            return active

        def read():
            return lineage_service.get_initial_view(root_id="table:input_a", depth=0)

        first = read()
        with patch.object(reader, "active_snapshot", switch):
            self.assertEqual(first, read())
        fresh = read()
        self.assertEqual("second", fresh["bootstrap"]["snapshotName"])
        self.assertEqual("new", fresh["graph"]["nodes"][0]["name"])

    def test_http_version_is_bound_to_catalog_projection_and_login(self):
        self._publish()
        identity = None
        with (
            patch.dict(os.environ, APP_SECRET_KEY=os.urandom(32).hex(), PUBLIC_CATALOG_PROFILE="strict"),
            TestClient(create_fastapi_app(
                identity_resolver=lambda _request: identity,
                authorization_service_instance=AuthorizationService(),
            )) as client,
        ):
            def read(version):
                response = client.get("/api/lineage/initial-view", params={
                    "rootId": "table:input_a", "bootstrapVersion": version, "depth": 0,
                })
                self.assertEqual(200, response.status_code, response.text)
                return response.json()["data"]

            guest = read("initial")
            self.assertTrue(read(guest["bootstrapVersion"])["bootstrapUnchanged"])
            identity = Identity("admin", "user-a", session_version=1)
            signed = read(guest["bootstrapVersion"])
            self.assertEqual(guest["bootstrap"]["nodeCount"], signed["bootstrap"]["nodeCount"])
            self.assertNotEqual(guest["bootstrapVersion"], signed["bootstrapVersion"])
            self.assertTrue(read(signed["bootstrapVersion"])["bootstrapUnchanged"])
            for identity in (Identity("admin", "user-a", session_version=2), Identity("admin", "user-b"), None):
                self.assertIn("bootstrap", read(signed["bootstrapVersion"]))

    def test_initial_view_preserves_original_legacy_timestamp_text(self):
        value = lineage_service.get_initial_view(root_id="table:input_a", depth=2, view="detail")
        graph = value["graph"]
        self.assertEqual("2026-10-01T00:00:00", value["bootstrap"]["snapshotAt"])
        self.assertEqual(value["bootstrap"]["snapshotAt"], graph["snapshot"]["generatedAt"])
        self.assertTrue(graph["edges"])
        self.assertEqual({"2026-10-01T00:00:00"}, {edge["generatedAt"] for edge in graph["edges"]})

    def test_switch_root_on_an_atomic_job_collector_publication(self):
        from backend.app.services.lineage_collector import build_snapshot

        # collect_lineage_snapshot.py publishes a unique job snapshot and import
        # ID in one transaction, without creating a metadata-ingestion record.
        job = build_snapshot(
            [("PLAN", "MAIN", "")], [("DM.RESULT", "MAIN")], job_table="jobs_2", program_table="mappings_3",
        )
        key = job["snapshotId"]
        with closing(sqlite3.connect(self.database)) as db, db:
            for table in ("p_lineage_snapshot", "p_lineage_node", "p_lineage_edge"):
                db.execute(f"UPDATE {table} SET snapshot_id=? WHERE snapshot_id='active'", (key,))
            db.execute(
                "UPDATE p_lineage_snapshot SET generator_name=?, generator_version=?, import_batch_id=? "
                "WHERE snapshot_id=?", (job["generator"]["name"], job["generator"]["version"], key, key),
            )

        def read(version, root):
            return lineage_service.get_initial_view(
                root_id=root, depth=0, bootstrap_version=version, audience="guest",
            )

        with patch.dict(os.environ, APP_SECRET_KEY=os.urandom(32).hex()):
            initial = read("initial", "table:input_a")
            version = initial["bootstrapVersion"]
            reader = lineage_service.LineageDatabaseReader
            with (
                patch.object(reader, "counts", side_effect=AssertionError),
                patch.object(reader, "default_root_id", side_effect=AssertionError),
            ):
                self.assertTrue(read(version, "table:out_a")["bootstrapUnchanged"])
            with closing(sqlite3.connect(self.database)) as db, db:
                db.execute("UPDATE p_lineage_snapshot SET generator_version='test' WHERE snapshot_id=?", (key,))
            unknown = read(version, "table:out_a")
            self.assertNotIn("bootstrapVersion", unknown)
            self.assertEqual(initial["bootstrap"]["nodeCount"], unknown["bootstrap"]["nodeCount"])

    def test_bootstrap_and_initial_view_do_not_load_the_full_snapshot(self):
        original_fetch_rows = CoreAccess.fetch_rows
        statements = []

        def track(db, statement):
            rows = original_fetch_rows(db, statement)
            statements.append((str(statement), len(rows)))
            return rows

        with (
            patch.object(CoreAccess, "fetch_rows", track),
        ):
            bootstrap = lineage_service.get_bootstrap()
            initial = lineage_service.get_initial_view(
                root_id="table:input_a", direction="downstream", depth=1, max_nodes=20
            )

        self.assertEqual("ready", bootstrap["status"])
        self.assertEqual(14, bootstrap["nodeCount"])
        self.assertEqual(13, bootstrap["edgeCount"])
        self.assertEqual("table:dwf_boundary", bootstrap["defaultRootId"])
        self.assertEqual("table:input_a", initial["graph"]["rootId"])
        self.assertLess(sum(count for _sql, count in statements), 50)
        self.assertTrue(all(count < bootstrap["nodeCount"] for _sql, count in statements))

    def test_search_is_active_snapshot_scoped_limited_and_does_not_read_edges(self):
        original_fetch_rows = CoreAccess.fetch_rows
        statements = []

        def track(db, statement):
            rows = original_fetch_rows(db, statement)
            statements.append((str(statement), len(rows)))
            return rows

        with patch.object(CoreAccess, "fetch_rows", track):
            results = lineage_service.search_nodes("matching", limit=2)

        self.assertEqual(2, len(results))
        self.assertTrue(all(node["kind"] == "table" for node in results))
        self.assertNotIn("table:inactive-match", {node["id"] for node in results})
        search_sql = next(sql for sql, count in statements if count == 2 and "node_name" in sql)
        self.assertIn("kind_code", search_sql)
        self.assertIn("snapshot_id", search_sql)
        self.assertNotIn("p_lineage_edge", search_sql)
        self.assertTrue(all("p_lineage_edge" not in sql for sql, _count in statements))

    def test_schema_qualified_search_prefers_exact_tables_and_keeps_schema_candidates(self):
        self._insert_search_fixture()

        qualified = lineage_service.search_nodes("DWM.M_JJQD_LIST", limit=1)
        self.assertEqual(["table:search:dwm"], [node["id"] for node in qualified])
        self.assertEqual("table", qualified[0]["kind"])

        case_insensitive = lineage_service.search_nodes("dwm.m_jjqd_list", limit=1)
        self.assertEqual(["table:search:dwm"], [node["id"] for node in case_insensitive])
        partial_qualified = lineage_service.search_nodes("dwm.m_jjqd", limit=10)
        self.assertEqual({"table:search:dwm", "table:search:dwm-archive"}, {node["id"] for node in partial_qualified})

        bare = lineage_service.search_nodes("M_JJQD_LIST", limit=10)
        exact_tables = [node for node in bare if node["kind"] == "table" and node["name"] == "M_JJQD_LIST"]
        self.assertEqual({"table:search:dwm", "table:search:dwd"}, {node["id"] for node in exact_tables})
        self.assertEqual({"DWM", "DWD"}, {node["namespace"] for node in exact_tables})
        self.assertEqual({"table:search:dwm", "table:search:dwd"}, {node["id"] for node in bare[:2]})
        self.assertLess(
            next(index for index, node in enumerate(bare) if node["kind"] == "table" and node["name"] == "M_JJQD_LIST"),
            next(index for index, node in enumerate(bare) if node["id"] == "task:search:fuzzy-job"),
        )
        self.assertNotIn("table:search:inactive", {node["id"] for node in bare})

    def test_collector_qualified_node_names_are_exact_for_bare_and_schema_search(self):
        self._insert_search_fixture()

        bare = lineage_service.search_nodes("ACCOUNT", limit=1)
        qualified = lineage_service.search_nodes("dwm.account", limit=1)

        self.assertEqual(["table:search:collector-qualified"], [node["id"] for node in bare])
        self.assertEqual(["table:search:collector-qualified"], [node["id"] for node in qualified])
        self.assertEqual("DWM.ACCOUNT", qualified[0]["name"])

    def test_search_escapes_schema_and_table_wildcards_and_preserves_job_search(self):
        self._insert_search_fixture()

        special = lineage_service.search_nodes("d_wm.a!b_c%d", limit=10)
        self.assertEqual(["table:search:special"], [node["id"] for node in special])
        job = lineage_service.search_nodes("JOB_SEARCH_LINEAGE", limit=10)
        self.assertEqual(["task:search:plain-job"], [node["id"] for node in job])
        self.assertEqual("task", job[0]["kind"])

    def test_search_results_load_table_projection_and_job_detail(self):
        self._insert_search_fixture()

        table = lineage_service.search_nodes("DWM.M_JJQD_LIST", limit=1)[0]
        table_graph = lineage_service.get_subgraph(table["id"], "both", 1, 20, "table")
        self.assertEqual(table["id"], table_graph["rootId"])
        self.assertEqual("unverified", table_graph["businessFactStatus"])
        self.assertEqual([], table_graph["edges"])

        task = lineage_service.search_nodes("JOB_M_JJQD_LIST", limit=10)[0]
        detail_graph = lineage_service.get_subgraph(task["id"], "both", 1, 20, "detail")
        self.assertEqual(task["id"], detail_graph["rootId"])
        self.assertIn("table:input_a", {node["id"] for node in detail_graph["nodes"]})
        self.assertIn("table:search:dwm", {node["id"] for node in detail_graph["nodes"]})

    def test_persistent_nodes_expose_only_explicit_schema_metadata(self):
        connection = connect({"type": "sqlite", "database": str(self.database)})
        try:
            connection.execute(
                "UPDATE dwp.p_lineage_node SET attributes_json = ? WHERE snapshot_id = ? AND node_id = ?",
                (json.dumps({"schema": "sales"}), "active", "table:input_a"),
            )
            connection.commit()
        finally:
            connection.close()

        snapshot = lineage_service.get_subgraph("task:shared", "both", 1, 20, "detail")
        snapshot_nodes = {node["id"]: node for node in snapshot["nodes"]}
        self.assertEqual("sales", snapshot_nodes["table:input_a"]["schema"])
        self.assertNotIn("schema", snapshot_nodes["table:input_b"])
        self.assertEqual("ODS", snapshot_nodes["table:input_b"]["namespace"])

        search_nodes = {node["id"]: node for node in lineage_service.search_nodes("INPUT", limit=10)}
        self.assertEqual("sales", search_nodes["table:input_a"]["schema"])
        self.assertNotIn("schema", search_nodes["table:input_b"])

    def test_search_treats_percent_underscore_and_escape_char_literally(self):
        literals = [
            ("table:escape:underscore", "F_ACCR_DAY_SUM_R"),
            ("table:escape:percent", "ABC%DEF"),
            ("table:escape:bang", "ABC!DEF"),
            ("table:escape:combo", "A!B_C%D"),
        ]
        decoys = [
            ("table:escape:wildcard-underscore", "FXACCRXDAYXSUMXR"),
            ("table:escape:wildcard-percent", "ABCZZZDEF"),
            ("table:escape:wildcard-bang", "ABCDEF"),
            ("table:escape:wildcard-combo", "AXBXCZD"),
        ]
        connection = connect({"type": "sqlite", "database": str(self.database)})
        try:
            connection.executemany(
                "INSERT INTO dwp.p_lineage_node "
                "(snapshot_id, node_id, kind_code, node_name, display_name, namespace_name, attributes_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    ("active", node_id, "table", name, name, "ODS", "{}")
                    for node_id, name in [*literals, *decoys]
                ],
            )
            connection.commit()
        finally:
            connection.close()

        original_fetch_rows = CoreAccess.fetch_rows
        statements = []

        def track(db, statement):
            rows = original_fetch_rows(db, statement)
            statements.append(str(statement))
            return rows

        cases = {
            "F_ACCR_DAY_SUM_R": "table:escape:underscore",
            "ABC%DEF": "table:escape:percent",
            "ABC!DEF": "table:escape:bang",
            "A!B_C%D": "table:escape:combo",
        }
        with patch.object(CoreAccess, "fetch_rows", track):
            for query, expected_id in cases.items():
                with self.subTest(query=query):
                    matches = lineage_service.search_nodes(query, limit=100)
                    self.assertEqual([expected_id], [node["id"] for node in matches])

        executed = [sql for sql in statements if "node_name" in sql]
        self.assertEqual(len(cases), len(executed))
        self.assertTrue(all("ESCAPE '!'" in sql for sql in executed))
        self.assertTrue(all("ESCAPE '\\'" not in sql for sql in executed))
        self.assertTrue(all("f!_accr" not in sql for sql in executed))
        self.assertTrue(all("ABC%DEF" not in sql for sql in executed))

    def test_detail_bfs_supports_directions_depth_cycles_missing_root_and_node_limit(self):
        downstream = lineage_service.get_subgraph(
            "table:input_a", "downstream", 1, 20, "detail"
        )
        self.assertEqual(
            {"table:input_a", "task:shared", "task:alternate", "table:out_a", "table:out_b"},
            {node["id"] for node in downstream["nodes"]},
        )
        self.assertFalse(downstream["truncated"])

        upstream = lineage_service.get_subgraph(
            "table:out_a", "upstream", 1, 20, "detail"
        )
        self.assertIn("task:shared", {node["id"] for node in upstream["nodes"]})
        self.assertIn("table:input_a", {node["id"] for node in upstream["nodes"]})

        both = lineage_service.get_subgraph("table:out_a", "both", 1, 20, "detail")
        self.assertIn("table:out_b", {node["id"] for node in both["nodes"]})
        self.assertLessEqual(len(both["nodes"]), 20)

        limited = lineage_service.get_subgraph(
            "table:input_a", "downstream", 2, 2, "detail"
        )
        self.assertEqual(2, len(limited["nodes"]))
        self.assertTrue(limited["truncated"])
        with self.assertRaises(lineage_service.LineageNotFoundError):
            lineage_service.get_subgraph("missing-root", view="detail")

    def test_legacy_topology_does_not_establish_business_facts(self):
        for root in ("table:input_a", "table:input_b"):
            graph = lineage_service.get_subgraph(root, "downstream", 1, 20, "table")
            self.assertEqual([root], [node["id"] for node in graph["nodes"]])
            self.assertEqual([], graph["edges"])
            self.assertEqual("unverified", graph["businessFactStatus"])

    def test_dwf_upstream_boundary_stops_before_older_tables(self):
        graph = lineage_service.get_subgraph(
            "table:lineage_root", "upstream", 3, 20, "detail"
        )
        ids = {node["id"] for node in graph["nodes"]}
        self.assertIn("table:dwf_boundary", ids)
        self.assertNotIn("table:above_dwf", ids)

    def test_catalog_profiles_scope_lineage_reads_to_active_public_metadata(self):
        class FixtureAuthorizationRepository:
            def get_subject(self, identity):
                return AuthorizationSubject(identity.user, identity.role, role_enabled=identity.role != "disabled")

            def get_permissions(self, role_code):
                return ("lineage:read",) if role_code == "maintainer" else ()

        paths = {
            "bootstrap": "/api/lineage/bootstrap",
            "assets": "/api/lineage/assets?name=MATCHING",
            "subgraph": "/api/lineage/subgraph?rootId=table:input_a&view=detail&direction=downstream",
            "initial": "/api/lineage/initial-view?rootId=table:input_a&view=detail&direction=downstream",
        }
        authorization = AuthorizationService(FixtureAuthorizationRepository())
        for profile in ("internal", "strict", "disabled"):
            for role in (None, "maintainer", "restricted", "disabled"):
                with self.subTest(profile=profile, role=role), patch.dict(
                    os.environ, {"PUBLIC_CATALOG_PROFILE": profile}
                ):
                    identity = Identity(role=role, user=f"fixture-{role}", name="Fixture user") if role else None
                    with TestClient(create_fastapi_app(
                        identity_resolver=lambda _request: identity,
                        authorization_service_instance=authorization,
                    )) as client:
                        responses = {key: client.get(path) for key, path in paths.items()}
                    if profile == "disabled" and role in (None, "disabled"):
                        status = 401 if role is None else 403
                        for response in responses.values():
                            self.assertEqual(status, response.status_code, response.text)
                            self.assertNotIn("data", response.json())
                        continue

                    for response in responses.values():
                        self.assertEqual(200, response.status_code, response.text)
                        self.assertNotIn("MATCHING_INACTIVE", response.text)
                        self.assertNotIn("input-record-a1", response.text)
                    result = {key: response.json()["data"] for key, response in responses.items()}
                    for bootstrap in (result["bootstrap"], result["initial"]["bootstrap"]):
                        self.assertEqual("active", bootstrap["snapshotId"])
                        self.assertEqual((14, 13), (bootstrap["nodeCount"], bootstrap["edgeCount"]))
                    self.assertEqual(
                        {"MATCHING_ONE", "MATCHING_TWO", "MATCHING_THREE"},
                        {node["name"] for node in result["assets"]},
                    )
                    for graph in (result["subgraph"], result["initial"]["graph"]):
                        self.assertEqual("active", graph["snapshot"]["snapshotId"])
                        nodes = {node["id"] for node in graph["nodes"]}
                        self.assertIn("table:input_a", nodes)
                        self.assertNotIn("table:inactive-match", nodes)
                        self.assertTrue(graph["edges"])
                        for edge in graph["edges"]:
                            self.assertIn(edge["sourceId"], nodes)
                            self.assertIn(edge["targetId"], nodes)
                            self.assertNotIn("sourceRecordId", edge["evidence"])
                            self.assertNotIn("diagnostics", edge)

    def test_edge_budget_reports_truncation_without_reaching_node_limit(self):
        with patch.object(lineage_service, "MAX_LINEAGE_SUBGRAPH_EDGE_ROWS", 1):
            graph = lineage_service.get_subgraph(
                "table:input_a", "downstream", 3, 25, "detail"
            )
        self.assertTrue(graph["truncated"])
        self.assertLess(len(graph["nodes"]), 25)
        self.assertLessEqual(len(graph["edges"]), 1)

    def test_large_snapshot_reads_remain_bounded_at_twenty_thousand_nodes_and_fifty_thousand_edges(self):
        connection = connect({"type": "sqlite", "database": str(self.database)})
        try:
            node_count = 20_000
            edge_count = 50_000
            synthetic_nodes = [
                (
                    "active",
                    f"table:synthetic:{index:05d}",
                    "table",
                    f"SYNTH_TABLE_{index:05d}",
                    f"SYNTH_TABLE_{index:05d}",
                    "DWM",
                    "{}",
                )
                for index in range(node_count)
            ]
            connection.executemany(
                "INSERT INTO dwp.p_lineage_node "
                "(snapshot_id, node_id, kind_code, node_name, display_name, namespace_name, attributes_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                synthetic_nodes,
            )
            synthetic_edges = [
                (
                    "active",
                    f"synthetic-edge:{index:05d}",
                    "table:synthetic:00000",
                    f"table:synthetic:{1000 + index % 18_000:05d}",
                    "table_lineage",
                    "synthetic",
                    f"record:{index}",
                    "synthetic bounded-read fixture",
                    "high",
                    "2026-10-01T00:00:00",
                    "[]",
                )
                for index in range(edge_count)
            ]
            connection.executemany(
                "INSERT INTO dwp.p_lineage_edge "
                "(snapshot_id, edge_id, source_node_id, target_node_id, kind_code, evidence_type, "
                "source_record_id, evidence_description, confidence_code, generated_at, diagnostics_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                synthetic_edges,
            )
            connection.commit()
        finally:
            connection.close()

        original_fetch_rows = CoreAccess.fetch_rows
        observed = []

        def track(db, statement):
            rows = original_fetch_rows(db, statement)
            observed.append((str(statement), len(rows)))
            return rows

        with (
            patch.object(CoreAccess, "fetch_rows", track),
        ):
            bootstrap = lineage_service.get_bootstrap()
            matches = lineage_service.search_nodes("SYNTH_TABLE", limit=100)
            graph = lineage_service.get_subgraph(
                "table:synthetic:00000", "downstream", 1, 25, "detail"
            )

        self.assertEqual(20_014, bootstrap["nodeCount"])
        self.assertEqual(50_013, bootstrap["edgeCount"])
        self.assertEqual(100, len(matches))
        self.assertEqual(25, len(graph["nodes"]))
        self.assertTrue(graph["truncated"])
        self.assertLessEqual(len(observed), 10)
        self.assertLessEqual(sum(count for _sql, count in observed), 500)
        self.assertLessEqual(max(count for _sql, count in observed), 400)

    def test_empty_active_snapshot_and_missing_active_snapshot_bootstrap(self):
        connection = connect({"type": "sqlite", "database": str(self.database)})
        try:
            connection.execute("UPDATE dwp.p_lineage_snapshot SET status_code = 'INACTIVE'")
            connection.execute(
                "INSERT INTO dwp.p_lineage_snapshot "
                "(snapshot_id, generated_at, generator_name, generator_version, import_batch_id, status_code) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                ("empty", "2026-10-02T00:00:00", "empty", "1", "empty-import", "ACTIVE"),
            )
            connection.commit()
        finally:
            connection.close()
        self.assertEqual("empty_snapshot", lineage_service.get_bootstrap()["status"])
        self.assertEqual(0, lineage_service.get_bootstrap()["edgeCount"])

        connection = connect({"type": "sqlite", "database": str(self.database)})
        try:
            connection.execute("UPDATE dwp.p_lineage_snapshot SET status_code = 'INACTIVE'")
            connection.commit()
        finally:
            connection.close()
        self.assertEqual("no_active_snapshot", lineage_service.get_bootstrap()["status"])
        with self.assertRaises(lineage_service.LineageNoActiveSnapshotError):
            lineage_service.search_nodes("anything")


if __name__ == "__main__":
    unittest.main()
