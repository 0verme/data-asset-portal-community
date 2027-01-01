"""Machine lineage on real SQLite imports and the private TCP listener."""

import copy
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, nullcontext
from pathlib import Path
from unittest.mock import patch

from backend.app.contracts.metadata_ingestion import LineageMetadataIngestionRequest, metadata_source_key
from backend.app.contracts.open_catalog import LINEAGE, METRIC
from backend.app.db.machine_lineage import prepare_lineage_index
from backend.app.services.metadata_ingestion_service import MetadataIngestionService
from backend.tests.test_open_catalog import Listener, fixture, grant_table


SOURCE = {"type": "fixture", "name": "reviewed", "namespace": "SANDBOX"}
KEY = "7c" * 32
ROOT, UP, DOWN, HIDDEN, BEHIND, BOUNDARY = 10, 20, 40, 30, 50, 60
REQUEST = f"/open/v1/tables/{ROOT}/lineage"


def fact(key, src, dst, program="task-main", kind="business_fact_v1"):
    return {
        "externalId": key, "sourceId": str(src), "targetId": str(dst), "type": kind, "confidence": "unknown",
        "evidence": {"type": "business_fact_program", "sourceRecordId": program},
    }


def publish(listener, snapshot, *, extra=False, direction="both", source=SOURCE, parallel=0):
    ids = (ROOT, UP, DOWN, BEHIND, BOUNDARY)
    if extra:
        ids += (HIDDEN,)
    scope = {"environment": source["namespace"], "sourceProfile": source["name"]}
    nodes = [
        {
            "externalId": str(pk), "schema": "DWF" if pk == BOUNDARY else "sandbox",
            "name": "orders", "type": "table", "attributes": {**scope, "assetId": pk},
            "namespace": "DWF" if pk == BOUNDARY else source["namespace"],
        } for pk in ids
    ]
    nodes += [
        {"externalId": key, "name": key, "type": "task", "attributes": scope}
        for key in ("task-main", "task-restricted", *(f"task-{i}" for i in range(parallel)))
    ]
    if extra:
        nodes.append({**nodes[0], "externalId": "hidden-same-root"})
    edges = [fact("from-upstream", UP, ROOT)] if direction in ("upstream", "both") else []
    if direction in ("downstream", "both"):
        edges.append(fact("to-downstream", ROOT, DOWN))
    edges += [
        fact("to-cycle", DOWN, ROOT), fact("to-self", ROOT, ROOT),
        fact("to-boundary", BOUNDARY, UP), fact("before-boundary", BEHIND, BOUNDARY),
        fact("restricted-program", ROOT, BEHIND, "task-restricted"),
        fact("legacy", ROOT, BEHIND, kind="projection_registration"),
    ]
    if extra:
        edges += [fact("a-hidden", ROOT, HIDDEN), fact("z-hidden-bridge", HIDDEN, BEHIND)]
    edges += [fact(f"parallel-{i}", ROOT, DOWN, f"task-{i}") for i in range(parallel)]
    payload = LineageMetadataIngestionRequest.model_validate({
        "contractVersion": "1.0", "source": source,
        "collector": {"name": "reviewed-fixture", "version": "1"},
        "snapshot": {"externalSnapshotId": snapshot, "mode": "replace", "generatedAt": "2026-01-01T00:00:00Z"},
        "nodes": nodes, "edges": edges,
    })
    with patch.dict(os.environ, {"ASSET_DB_CONFIG_PATH": str(listener.config),
                                 "ASSET_DB_PROFILE": "community_sqlite", "PUBLIC_CATALOG_PROFILE": "internal"}):
        result = MetadataIngestionService().ingest_lineage(payload)
    return result["snapshotId"], metadata_source_key(payload.source)


def initialize(root, extra=False, catalog="fixture"):
    db = root / "catalog.db"
    fixture(db, extra)
    with closing(sqlite3.connect(db)) as conn, conn:
        for pk in (BEHIND, BOUNDARY):
            conn.execute("INSERT INTO p_asset_table(asset_id,table_name,domain_code) VALUES (?,'orders','sales')", (pk,))
        conn.execute("UPDATE p_asset_table SET schema_name='sandbox'")
        conn.execute("UPDATE p_asset_table SET schema_name='DWF' WHERE asset_id=?", (BOUNDARY,))
    prepare_lineage_index(db)
    prepare_lineage_index(db)
    return db, Listener(root, db, catalog=catalog)


def reviewed_snapshot(db, identity, source=SOURCE):
    snapshot_id, source_key = identity
    with closing(sqlite3.connect(db)) as conn:
        content_hash, = conn.execute(
            "SELECT content_hash FROM p_lineage_snapshot WHERE snapshot_id=?", (snapshot_id,)
        ).fetchone()
    return dict(recordId=snapshot_id, sourceKey=source_key, source=source, contentHash=content_hash,
                generatedAt="2026-01-01T00:00:00+00:00", generator="reviewed-fixture",
                nodes=[dict(recordId=str(pk), assetId=pk, dwfBoundary=pk == BOUNDARY)
                       for pk in (ROOT, UP, DOWN, BEHIND, BOUNDARY)],
                programs=["task-main"], edges=[])


def edge_grant(record, src, dst, program="task-main"):
    return dict(recordId=record, source=str(src), target=str(dst), program=program)


def account(name, credentials, source, snapshots=(), root=True):
    return dict(subject=name, role="reader", tokens=credentials,
                tables=[grant_table(pk, [(1, "amount")] if pk == ROOT else [])
                        for pk in (ROOT, UP, DOWN, BEHIND, BOUNDARY)],
                lineageRoots=[dict(assetId=ROOT, sourceKey=source)] if root else [],
                lineageSnapshots=list(snapshots))


def stable(body, *, cross_catalog=False):
    result = copy.deepcopy(body["data"])
    if cross_catalog:
        result["root"].pop("catalogId")
        if result["snapshot"]:
            result["snapshot"].pop("id")
        for node in result["nodes"]:
            node["asset"].pop("catalogId")
    return result


class OpenLineageHTTPTests(unittest.TestCase):
    def test_two_subjects_two_catalogs_and_hidden_paths(self):
        views = []
        for extra in (False, True):
            with self.subTest(hidden=extra), tempfile.TemporaryDirectory(dir="/tmp") as temp:
                db, svc = initialize(Path(temp), extra, "second" if extra else "first")
                ident = publish(svc, "initial", extra=extra)
                approved = reviewed_snapshot(db, ident)
                approved["edges"] = [
                    edge_grant("from-upstream", UP, ROOT), edge_grant("to-downstream", ROOT, DOWN),
                    edge_grant("to-boundary", BOUNDARY, UP), edge_grant("before-boundary", BEHIND, BOUNDARY),
                    # Explicitly granted as a negative control. A P5-style registration
                    # edge still cannot become a formal fact by policy approval.
                    edge_grant("legacy", ROOT, BEHIND),
                ]
                shorter = {**approved, "edges": [edge_grant("to-downstream", ROOT, DOWN)]}
                svc.start()
                try:
                    alpha, a = svc.issue([LINEAGE])
                    beta, b = svc.issue([LINEAGE])
                    legacy, old = svc.issue()
                    metric, p1b1 = svc.issue([METRIC])
                    accounts = [
                        account("alpha", [a, old, p1b1], ident[1], [approved]),
                        account("beta", [b], ident[1], [shorter]),
                    ]
                    old_policy = [{k: v for k, v in item.items() if not k.startswith("lineage")} for item in accounts]
                    svc.activate(1, old_policy)
                    self.assertEqual(404, svc.get(REQUEST, alpha)[0])
                    svc.activate(2, accounts, lineageAliasKey=KEY)
                    self.assertEqual(403, svc.get(REQUEST, legacy)[0])
                    self.assertEqual(403, svc.get(REQUEST, metric)[0])
                    self.assertEqual(403, svc.get("/open/v1/tables/10/schema", alpha)[0])
                    self.assertEqual(401, svc.get(REQUEST)[0])
                    self.assertEqual(200, svc.get("/open/v1/tables/10/schema", legacy)[0])
                    self.assertEqual(404, svc.get("/open/v1/tables/30/lineage", alpha)[0])
                    self.assertEqual(404, svc.get("/open/v1/tables/999/lineage", alpha)[0])
                    self.assertEqual("UNSUPPORTED_LEVEL", svc.get(REQUEST + "?level=field", alpha)[1]["error"]["code"])
                    for invalid in ("?fieldId=1", "?depth=3", "?depth=1&depth=2", "?maxNodes=0", "?direction=east"):
                        self.assertEqual(422, svc.get(REQUEST + invalid, alpha)[0])
                    status, result = svc.get(REQUEST + "?direction=both&depth=2", alpha)
                    self.assertEqual(200, status, result)
                    data = result["data"]
                    self.assertEqual({ROOT, UP, DOWN, BOUNDARY}, {node["asset"]["assetId"] for node in data["nodes"]})
                    self.assertEqual(3, len(data["edges"]))
                    self.assertEqual("explicit", data["factState"])
                    self.assertEqual("reviewed-fixture", data["snapshot"]["generator"])
                    self.assertEqual("2026-01-01T00:00:00+00:00", data["snapshot"]["generatedAt"])
                    self.assertFalse(data["truncated"])
                    public = {node["nodeId"] for node in data["nodes"]}
                    self.assertTrue(all(edge["from"] in public and edge["to"] in public for edge in data["edges"]))
                    self.assertNotIn("task-main", json.dumps(result))
                    self.assertNotIn(ident[0], json.dumps(result))
                    pin = data["snapshot"]["id"]
                    status, smaller = svc.get(REQUEST + "?direction=both&depth=2&snapshotId=" + pin, beta)
                    self.assertEqual(200, status, smaller)
                    self.assertEqual([ROOT, DOWN], [node["asset"]["assetId"] for node in smaller["data"]["nodes"]])
                    limited_status, limited = svc.get(REQUEST + "?direction=both&depth=2&maxNodes=1", alpha)
                    self.assertEqual(200, limited_status, limited)
                    self.assertTrue(limited["data"]["truncated"])
                    self.assertEqual([], limited["data"]["edges"])
                    self.assertEqual("bounded", limited["data"]["coverage"])
                    root_only = svc.get(REQUEST + "?depth=0", alpha)[1]["data"]
                    self.assertEqual(1, len(root_only["nodes"]))
                    self.assertEqual("unverified", root_only["factState"])
                    views.append(tuple(stable(w, cross_catalog=True) for w in (result, smaller, limited)))

                    changed = copy.deepcopy(accounts)
                    changed[0]["tokens"][1]["scopes"].append(LINEAGE)
                    self.assertEqual("activation rejected", svc.activate(3, changed, expect=False, lineageAliasKey=KEY))
                    accounts[0]["tokens"] = [old, p1b1]
                    svc.activate(4, accounts, lineageAliasKey=KEY)
                    self.assertEqual(401, svc.get(REQUEST, alpha)[0])
                    events = svc.audit.read_text()
                    self.assertIn('"operation":"catalog.lineage"', events)
                    self.assertNotIn(ident[0], events)
                    svc.audit.unlink()
                    self.assertEqual(503, svc.get(REQUEST, beta)[0])
                finally:
                    svc.stop()
        self.assertEqual(2, len(views))
        self.assertEqual(*views)

    def test_reviewed_timestamp_compares_the_instant_including_the_offset(self):
        with tempfile.TemporaryDirectory() as temp:
            db, svc = initialize(Path(temp), True)
            original = publish(svc, "first", extra=True)
            grant = reviewed_snapshot(db, original)
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute(
                    "UPDATE p_lineage_snapshot SET generated_at=?, generated_at_utc=NULL WHERE snapshot_id=?",
                    ("2026-01-01T08:00:00+08:00", original[0]),
                )
            svc.start()
            try:
                bearer, credential = svc.issue([LINEAGE])
                grants = account("reader", [credential], original[1], [grant])
                svc.activate(1, [grants], lineageAliasKey=KEY)
                status, response = svc.get(REQUEST, bearer)
                self.assertEqual(200, status, response)
                self.assertEqual(grant["generatedAt"], response["data"]["snapshot"]["generatedAt"])
                with closing(sqlite3.connect(db)) as conn, conn:
                    conn.execute(
                        "UPDATE p_lineage_snapshot SET generated_at=? WHERE snapshot_id=?",
                        ("2026-01-01T00:00:00+08:00", original[0]),
                    )
                status, response = svc.get(REQUEST, bearer)
                self.assertEqual(200, status, response)
                self.assertIsNone(response["data"]["snapshot"].get("generatedAt"))
                self.assertEqual("unverified", response["data"]["factState"])
            finally:
                svc.stop()

    def test_pin_switch_ambiguity_and_inactive(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as temp:
            db, svc = initialize(Path(temp), True)
            original = publish(svc, "first", extra=True)
            approved = reviewed_snapshot(db, original)
            approved["edges"] = [edge_grant("from-upstream", UP, ROOT)]
            svc.start()
            try:
                bearer, credential = svc.issue([LINEAGE])
                grants = account("reader", [credential], original[1], [approved])
                svc.activate(1, [grants], lineageAliasKey=KEY)
                response = svc.get(REQUEST, bearer)
                self.assertEqual(200, response[0], response)
                pin = response[1]["data"]["snapshot"]["id"]
                self.assertEqual("SNAPSHOT_CHANGED", svc.get(REQUEST + "?snapshotId=wrong", bearer)[1]["error"]["code"])

                next_id = publish(svc, "next")
                self.assertEqual("SNAPSHOT_CHANGED", svc.get(REQUEST + "?snapshotId=" + pin, bearer)[1]["error"]["code"])
                self.assertEqual("unknown", svc.get(REQUEST, bearer)[1]["data"]["factState"])
                approved_next = reviewed_snapshot(db, next_id)
                grants["lineageSnapshots"].append(approved_next)
                svc.activate(2, [grants], lineageAliasKey=KEY)
                fresh = svc.get(REQUEST, bearer)[1]["data"]
                self.assertEqual("unverified", fresh["factState"])
                self.assertNotEqual(pin, fresh["snapshot"]["id"])
                self.assertEqual("SNAPSHOT_CHANGED", svc.get(REQUEST + "?snapshotId=" + pin, bearer)[1]["error"]["code"])

                with closing(sqlite3.connect(db)) as conn, conn:
                    conn.execute("UPDATE p_lineage_snapshot SET status_code='ACTIVE'")
                self.assertEqual(503, svc.get(REQUEST, bearer)[0])
                with closing(sqlite3.connect(db)) as conn, conn:
                    conn.execute("UPDATE p_lineage_snapshot SET status_code='INACTIVE' WHERE snapshot_id=?", (next_id[0],))
                approved["nodes"].append(dict(recordId="hidden-same-root", assetId=ROOT))
                svc.activate(3, [grants], lineageAliasKey=KEY)
                status, ambiguous = svc.get(REQUEST, bearer)
                self.assertEqual(409, status)
                self.assertEqual("AMBIGUOUS_BINDING", ambiguous["error"]["code"])
                self.assertNotIn("hidden-same-root", json.dumps(ambiguous))
                with closing(sqlite3.connect(db)) as conn, conn:
                    conn.execute("UPDATE p_lineage_snapshot SET status_code='INACTIVE'")
                self.assertIsNone(svc.get(REQUEST, bearer)[1]["data"]["snapshot"])
                self.assertEqual(409, svc.get(REQUEST + "?snapshotId=" + pin, bearer)[0])
            finally:
                svc.stop()

    def test_dwf_cycle_and_visible_edge_budget(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as temp:
            db, svc = initialize(Path(temp))
            identity = publish(svc, "budget", parallel=50)
            snapshot = reviewed_snapshot(db, identity)
            snapshot["programs"].extend(f"task-{i}" for i in range(50))
            snapshot["edges"] = [
                edge_grant("from-upstream", UP, ROOT), edge_grant("to-boundary", BOUNDARY, UP),
                edge_grant("before-boundary", BEHIND, BOUNDARY), edge_grant("to-self", ROOT, ROOT),
                edge_grant("to-cycle", DOWN, ROOT),
            ] + [edge_grant(f"parallel-{i}", ROOT, DOWN, f"task-{i}") for i in range(50)]
            svc.start()
            try:
                bearer, credential = svc.issue([LINEAGE])
                grants = account("reader", [credential], identity[1], [snapshot])
                svc.activate(1, [grants], lineageAliasKey=KEY)
                status, body = svc.get(REQUEST + "?direction=downstream", bearer)
                self.assertEqual(200, status, body)
                self.assertEqual(50, len(body["data"]["edges"]))
                self.assertTrue(body["data"]["truncated"])
                self.assertEqual("bounded", body["data"]["coverage"])
                snapshot["edges"] = [edge for edge in snapshot["edges"] if edge["recordId"] != "to-self"]
                svc.activate(2, [grants], lineageAliasKey=KEY)
                status, exact = svc.get(REQUEST + "?direction=downstream", bearer)
                self.assertEqual(200, status, exact)
                self.assertEqual(50, len(exact["data"]["edges"]))
                self.assertFalse(exact["data"]["truncated"])
                # A DWF node can be read as a root but cannot extend upstream.
                grants["lineageRoots"].append(dict(assetId=BOUNDARY, sourceKey=identity[1]))
                svc.activate(3, [grants], lineageAliasKey=KEY)
                status, boundary = svc.get(f"/open/v1/tables/{BOUNDARY}/lineage?depth=2", bearer)
                self.assertEqual(200, status, boundary)
                self.assertEqual("unverified", boundary["data"]["factState"])
                self.assertEqual(["dwf_boundary"], boundary["data"]["boundaries"])
                self.assertEqual([BOUNDARY], [node["asset"]["assetId"] for node in boundary["data"]["nodes"]])
            finally:
                svc.stop()

    def test_pin_is_rechecked_after_durable_audit(self):
        from fastapi.testclient import TestClient

        from backend.app.db.machine_catalog import MachineCatalog
        from backend.app.fastapi.open_catalog import Quota, audit, create_open_catalog
        from backend.app.security.machine_policy import Authority, issue

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            db, svc = initialize(root)
            identity = publish(svc, "under-audit")
            snap = reviewed_snapshot(db, identity)
            snap["edges"] = [edge_grant("from-upstream", UP, ROOT)]
            authority = Authority(root, "fixture")
            bearer, credential = issue(authority.epoch, [LINEAGE])
            (root / "audit.jsonl").touch(mode=0o600)
            policy = root / "policy.json"
            policy.touch(mode=0o600)
            policy.write_bytes(json.dumps(dict(
                epoch=authority.epoch, catalogId="fixture", revision=1, lineageAliasKey=KEY,
                accounts=[account("alpha", [credential], identity[1], [snap])],
            )).encode())
            authority.activate(policy.read_bytes())
            machine = MachineCatalog(dict(type="sqlite", database=str(db)))
            self.addCleanup(machine.engine.dispose)
            with patch.object(Quota, "acquire", return_value=nullcontext()):
                app = create_open_catalog(authority, machine, None)
                with TestClient(app, client=("127.0.0.1", 1000)) as client:
                    headers = {"Authorization": "Bearer " + bearer}
                    response = client.get(REQUEST, headers=headers)
                    self.assertEqual(200, response.status_code, response.text)
                    pin = response.json()["data"]["snapshot"]["id"]

                    def switch(*args, **kwargs):
                        audit(*args, **kwargs)
                        if args[4] == "release_check":
                            with closing(sqlite3.connect(db)) as conn, conn:
                                conn.execute("UPDATE p_lineage_snapshot SET status_code='INACTIVE'")

                    with patch("backend.app.fastapi.open_catalog.audit", side_effect=switch):
                        changed = client.get(REQUEST + "?snapshotId=" + pin, headers=headers)
                    self.assertEqual(409, changed.status_code, changed.text)
                    self.assertEqual("SNAPSHOT_CHANGED", changed.json()["error"]["code"])


class OpenLineageQueryTests(unittest.TestCase):
    def test_lineage_openapi_status_and_invariants(self):
        from backend.app.fastapi.open_catalog import create_open_catalog

        spec = create_open_catalog(None, None, None).openapi()
        operation = spec["paths"]["/open/v1/tables/{assetId}/lineage"]["get"]
        self.assertEqual("getTableLineage", operation["operationId"])
        self.assertEqual([{"machineBearer": []}], operation["security"])
        self.assertEqual(LINEAGE, operation["x-required-scope"])
        responses = operation["responses"]
        detail = responses["409"]["content"]["application/json"]["schema"]["properties"]["error"]
        self.assertEqual(["SNAPSHOT_CHANGED", "AMBIGUOUS_BINDING"], detail["properties"]["code"]["enum"])
        self.assertEqual({"const": False}, detail["properties"]["retryable"])
        self.assertEqual({"const": "2"}, responses["429"]["headers"]["Retry-After"]["schema"])
        schema = spec["components"]["schemas"]["Lineage"]
        self.assertEqual(6, len(schema["allOf"]))
        self.assertIn("evidenceKind", schema["required"])

    def test_explicit_external_and_conflicting_bindings(self):
        from backend.app.contracts.open_lineage import LineageNodeGrant
        from backend.app.services.open_lineage_queries import binds

        source = "9" * 64
        table = dict(asset_id=10, table_name="orders", schema_name="sandbox",
                     source_key=source, external_id="warehouse.orders")
        row = dict(kind_code="table", node_name="orders")
        external = LineageNodeGrant(recordId="warehouse.orders", assetId=10, assetExternalId="warehouse.orders")
        explicit = LineageNodeGrant(recordId="graph-record", assetId=10, assetExternalId="warehouse.orders")
        self.assertTrue(binds(external, row, {"schema": "sandbox"}, table, source))
        self.assertFalse(binds(explicit, row, {"schema": "sandbox"}, table, source))
        self.assertTrue(binds(explicit, row, {"schema": "sandbox", "assetId": 10}, table, source))
        self.assertFalse(binds(external, row, {"schema": "sandbox", "assetId": 20}, table, source))
        self.assertFalse(binds(explicit, row, {"schema": "sandbox", "assetId": 10,
                                              "assetExternalId": "another.orders"}, table, source))
        self.assertFalse(binds(external, row, {"schema": "other"}, table, source))
        self.assertFalse(binds(external, row, {"schema": "sandbox"}, table, "0" * 64))

    def test_source_and_edge_reads_are_point_indexed(self):
        from types import SimpleNamespace

        from sqlalchemy.dialects.sqlite import dialect

        from backend.app.contracts.open_lineage import LineageEdgeGrant
        from backend.app.services.lineage_database_reader import LineageDatabaseReader

        with tempfile.TemporaryDirectory() as temp:
            db, svc = initialize(Path(temp))
            snapshot, source = publish(svc, "indexed", extra=True)
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.row_factory = sqlite3.Row
                conn.executemany("""
                    INSERT INTO p_lineage_edge SELECT snapshot_id, ?, source_node_id, target_node_id,
                        kind_code,evidence_type,source_record_id,evidence_description,confidence_code,
                        generated_at,diagnostics_json,generated_at_utc
                    FROM p_lineage_edge WHERE snapshot_id=? AND edge_id='a-hidden'
                """, ((f"hidden-edge-{i}", snapshot) for i in range(3000)))
                plans = []

                def read(stmt):
                    comp = stmt.compile(
                        dialect=dialect(paramstyle="named"), schema_translate_map={"__app__": "main"},
                        render_schema_translate=True, compile_kwargs={"render_postcompile": True},
                    )
                    sql = str(comp)
                    plans.extend(row["detail"] for row in conn.execute("EXPLAIN QUERY PLAN " + sql, comp.params))
                    return conn.execute(sql, comp.params).fetchall()

                reader = LineageDatabaseReader(SimpleNamespace(fetch_rows=read))
                self.assertEqual([snapshot], [row["snapshot_id"] for row in reader.machine_active_ids(source)])
                self.assertEqual(["to-downstream"], [
                    row["edge_id"] for row in reader.machine_facts(snapshot, [
                        LineageEdgeGrant.model_validate(edge_grant("to-downstream", ROOT, DOWN))
                    ])
                ])
                self.assertTrue(any("SEARCH" in row and "idx_p_machine_lineage_active" in row for row in plans), plans)
                self.assertTrue(any("SEARCH" in row and "p_lineage_edge" in row and "edge_id=?" in row for row in plans), plans)
                self.assertFalse(any("SCAN" in row and "p_lineage_edge" in row for row in plans), plans)
