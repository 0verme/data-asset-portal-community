"""Serve the public #711 fixture from a disposable, migrated DAP database."""

import argparse
import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[3]


def serve(directory: Path, port: int) -> None:
    database = directory / "dap.db"
    config = directory / "database.json"
    config.write_text(json.dumps({"profiles": {"viewer": {"type": "sqlite", "database": str(database)}}}))
    os.environ.update(ASSET_DB_PROFILE="viewer", ASSET_DB_CONFIG_PATH=str(config),
                      APP_SECRET_KEY=secrets.token_hex(32))
    sys.path.insert(0, str(ROOT))
    from backend.app.contracts.metadata_ingestion import LineageMetadataIngestionRequest
    from backend.app.services.metadata_ingestion_service import MetadataIngestionService
    from backend.app.contracts.reconciliation import Publication
    from backend.app.services.reconciliation import publish
    from backend.app.contracts.lineage_coverage import CoveragePublication
    from backend.app.services.lineage_coverage import publish as publish_coverage
    from backend.app.contracts.lineage_audit import Publication as AuditPublication
    from backend.app.services.lineage_audit import publish as publish_audit
    from demo.seed_sqlite import seed

    subprocess.run([sys.executable, str(ROOT / "backend/scripts/schema_migrate.py"),
                    "apply", "--profile", "viewer", "--config", str(config)], check=True)
    seed(database)
    fixture = ROOT / "examples/metadata_ingestion/retail-reconciliation.json"
    publish(Publication.model_validate_json(fixture.read_bytes()))
    coverage = ROOT / "examples/metadata_ingestion/coverage/rebuilt.publication.json"
    publish_coverage(CoveragePublication.model_validate_json(coverage.read_bytes()))
    audit = ROOT / "examples/metadata_ingestion/retail-audit.json"
    publish_audit(AuditPublication.model_validate_json(audit.read_bytes()))
    contract = json.loads((ROOT / "examples/metadata_ingestion/toolkit-business-facts.golden.json").read_text())
    # Same table pair, different programs. A second target adds a branch to the same query.
    job = next(node for node in contract["nodes"] if node["type"] == "task")
    fact = next(edge for edge in contract["edges"] if edge["type"] == "business_fact_v1"
                and edge["sourceId"] == "table:DEMO:DEMO.A")
    alternate = {**job, "externalId": "fixture:alternate-program", "name": "ALT_JOB"}
    contract["nodes"].append(alternate)
    evidence = {**fact["evidence"], "sourceRecordId": alternate["externalId"], "description": "Alternate program"}
    contract["edges"].extend([
        {**fact, "externalId": "fixture:alternate-fact", "evidence": evidence},
        {**fact, "externalId": "fixture:branch", "targetId": "table:DEMO:DEMO.Y"},
    ])
    # An independent high fan-out root exercises the production 100-node limit.
    root_b = "table:DEMO:DEMO.B"
    table = next(node for node in contract["nodes"] if node["externalId"] == root_b)
    for index in range(128):
        name = f"LEAF_{index}"
        leaf = {**table, "externalId": f"table:DEMO:{name}", "name": name, "qualifiedName": f"DEMO.{name}"}
        contract["nodes"].append(leaf)
        contract["edges"].append({**fact, "externalId": f"fixture:fan:{index}",
                                  "sourceId": root_b, "targetId": leaf["externalId"]})
    contract["snapshot"]["externalSnapshotId"] = "viewer-pointer-fixture"
    MetadataIngestionService().ingest_lineage(LineageMetadataIngestionRequest.model_validate(contract))
    uvicorn.run("backend.asgi:app", host="127.0.0.1", port=port)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    with tempfile.TemporaryDirectory(prefix="dap-lineage-") as tmp:
        serve(Path(tmp), parser.parse_args().port)
