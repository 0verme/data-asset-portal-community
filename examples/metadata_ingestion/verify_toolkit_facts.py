"""Replay public synthetic Toolkit rows through a temporary DAP SQLite database.

Run from the DAP checkout: python -m examples.metadata_ingestion.verify_toolkit_facts TOOLKIT_CHECKOUT
Install both repositories' Python dependencies in the test environment.
"""
import argparse
import sys
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend.app.contracts.metadata_ingestion import LineageMetadataIngestionRequest
from backend.app.fastapi_app import create_fastapi_app
from backend.tests.test_metadata_ingestion import MetadataSqlitePersistenceTests


def verify(toolkit):
    sys.path.insert(0, str(toolkit.resolve()))
    from shared.lineage.dap_contract import DAPLineageCapacityLimits
    from tests.shared.test_lineage_dap_contract import active_snapshot, business_row
    from tools.integrations.export_dap_lineage import export_active_business_lineage

    def export(facts, batch="pair", environment="DEMO", profile="fixture"):
        scope = dict(environment=environment, source_profile=profile)
        active = active_snapshot(batch_id=batch, **scope)
        rows = tuple(business_row(src, dst, program_name=job, batch_id=batch, **scope)
                     for src, job, dst in facts)
        reader = SimpleNamespace(get_active_snapshot_metadata=lambda: active,
                                 read_business_rows=lambda **_: rows)
        result = export_active_business_lineage(reader=reader, limits=DAPLineageCapacityLimits(), **scope)
        assert result.preflight.ready, result.preflight.errors
        return result

    pair = [("DEMO.A", "JOB", "DEMO.X"), ("DEMO.B", "JOB", "DEMO.Y")]
    base = export(pair)
    golden = Path(__file__).with_name("toolkit-business-facts.golden.json")
    assert golden.read_bytes() == base.serialized.encode()
    assert export(reversed(pair)).serialized == base.serialized
    swapped = [("DEMO.A", "JOB", "DEMO.Y"), ("DEMO.B", "JOB", "DEMO.X")]
    assert export(swapped).serialized != base.serialized

    db = MetadataSqlitePersistenceTests()
    try:
        db.setUp()
        with TestClient(create_fastapi_app()) as client:
            def graph(root, direction="downstream", view="table", depth=1, limit=100):
                response = client.get("/api/lineage/subgraph", params=dict(
                    rootId=root, direction=direction, depth=depth, view=view, maxNodes=limit))
                response.raise_for_status()
                return response.json()["data"]

            def publish(result):
                request = LineageMetadataIngestionRequest.model_validate_json(result.serialized)
                assert db.service.ingest_lineage(request, dry_run=True)["status"] == "preview"
                db.service.ingest_lineage(request)
                assert db.service.ingest_lineage(request)["status"] == "already_applied"
                return {node["qualifiedName"] if node["type"] == "table" else node["name"]: node["externalId"]
                        for node in result.contract["nodes"]}

            def check(facts, batch, **scope):
                result = export(facts, batch=batch, **scope)
                ids = publish(result)
                for src, _, _ in facts:
                    edges = graph(ids[src])["edges"]
                    assert sorted((e["sourceId"], e["programId"], e["targetId"]) for e in edges) == sorted(
                        (ids[left], ids[job], ids[right]) for left, job, right in facts if left == src)
                    assert all(e["confidence"] == "unknown" and "diagnostics" not in e
                               and "sourceRecordId" not in e["evidence"] for e in edges)
                return ids

            ids = check(pair, "pair")
            dev_ids = ids.copy()
            assert len(graph(ids["JOB"], "both", "detail")["edges"]) == 4
            assert graph(ids["DEMO.A"], limit=1)["truncated"]
            check(swapped, "swapped")
            check(pair + [("DEMO.A", "ALT", "DEMO.X"), ("DEMO.B", "JOB", "DEMO.X")], "multi")
            diamond = [("DEMO.A", "JOB", "DEMO.B"), ("DEMO.A", "JOB", "DEMO.C"),
                       ("DEMO.B", "JOB", "DEMO.D"), ("DEMO.C", "JOB", "DEMO.D")]
            ids = check(diamond, "diamond")
            for root, direction in (("DEMO.A", "downstream"), ("DEMO.D", "upstream")):
                sub = graph(ids[root], direction, depth=3)
                assert len(sub["nodes"]) == 4 and len(sub["edges"]) == 4
            ids = check([("DEMO.A", "JOB", "OTHER.A"), ("OTHER.A", "JOB", "DEMO.A"),
                         ("OTHER.A", "JOB", "OTHER.A")], "cycle")
            sub = graph(ids["DEMO.A"], "both", depth=5)
            assert len(sub["edges"]) == 3 and {n["schema"] for n in sub["nodes"]} == {"DEMO", "OTHER"}
            ids = check([("DEMO.TMP_FORMAL", "JOB", "DEMO.X")], "tmp")
            old = ids["DEMO.TMP_FORMAL"]
            other = check(pair, "pair", environment="DEMO_PROD")
            assert set(other.values()).isdisjoint(dev_ids.values())
            assert client.get("/api/lineage/subgraph", params={"rootId": old}).status_code == 404
            profile = check(pair, "pair", environment="DEMO_PROD", profile="alternate")
            assert profile["JOB"] != other["JOB"]
    finally:
        db.doCleanups()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("toolkit", type=Path)
    verify(parser.parse_args().toolkit)
    print("PASS: Toolkit export, validation, SQLite replace/replay and subgraph API")
