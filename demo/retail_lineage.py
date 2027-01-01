"""Publish the explicitly paired fictional retail fixture through the V1 preflight."""

from __future__ import annotations

import hashlib
import json

from backend.app.contracts.metadata_ingestion import (
    BUSINESS_FACT_KIND,
    BUSINESS_PROGRAM_EVIDENCE,
    LineageMetadataIngestionRequest,
)
from backend.app.services.metadata_ingestion_service import MetadataIngestionService

SNAPSHOT_ID = "demo-lineage-20261202-001"
GENERATED_AT = "2026-12-02T02:30:00+08:00"
ENVIRONMENT = "RETAIL_DEMO"
PROFILE = "retail-fixture"
SCOPE = {"environment": ENVIRONMENT, "sourceProfile": PROFILE}


def retail_lineage_request(relations, registry):
    nodes = {}
    edges = {}

    def add_edge(kind, source, target, description, program_id=None):
        # Identity is independent of the snapshot, row order and mutable labels.
        identity = [ENVIRONMENT, PROFILE, kind, source]
        if program_id is not None:
            identity.append(program_id)
        identity.append(target)
        key = hashlib.sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest()
        edge = {
            "externalId": key,
            "type": kind,
            "sourceId": source,
            "targetId": target,
            "confidence": "unknown",
            "evidence": {
                "type": BUSINESS_PROGRAM_EVIDENCE if program_id else "demo_dataset",
                "sourceRecordId": program_id or key,
                "description": "虚构零售演示 · " + description,
            },
        }
        if edges.setdefault(key, edge) != edge:
            raise ValueError(f"conflicting retail relationship: {identity}")

    references = {"indicator": ("table", "indicator"), "report": ("indicator", "report"),
                  "push": ("table", "push_job")}
    for relation in relations:
        source, target = relation["source"], relation["target"]
        kind = relation["type"]
        for code in (source, target):
            nodes[code] = registry[code]
        if kind != BUSINESS_FACT_KIND:
            if references.get(kind) != (nodes[source]["type"], nodes[target]["type"]):
                raise ValueError(f"invalid retail reference {kind}: {source} -> {target}")
            add_edge(kind, source, target, relation["desc"])
            continue

        program = relation["program"]
        name = relation["programName"]
        if not program.startswith("FIXTURE_") or not name.strip() or not relation["desc"].strip():
            raise ValueError(f"missing retail fixture attribution: {source} -> {target}")
        program_id = f"task:{ENVIRONMENT}:{PROFILE}:{program}"
        task = {
            "externalId": program_id, "type": "task", "name": program, "namespace": PROFILE,
            "attributes": {**SCOPE, "programKey": program, "displayName": name},
        }
        if nodes.setdefault(program_id, task) != task:
            raise ValueError(f"inconsistent retail fixture program: {program}")
        add_edge(kind, source, target, relation["desc"], program_id)
        add_edge("table_to_task", source, program_id, f"{program} 读取 {source}")
        add_edge("task_to_table", program_id, target, f"{program} 写入 {target}")

    return LineageMetadataIngestionRequest.model_validate({
        "contractVersion": "1.0",
        "source": {"type": "fixture", "namespace": ENVIRONMENT, "name": PROFILE},
        "collector": {"name": "demo-seed", "version": "2.0"},
        "snapshot": {"externalSnapshotId": SNAPSHOT_ID, "generatedAt": GENERATED_AT},
        "nodes": [nodes[key] for key in sorted(nodes)],
        "edges": [edges[key] for key in sorted(edges)],
    })


def lineage_seed_rows(relations, registry):
    request = retail_lineage_request(relations, registry)
    # The HTTP service's database-independent preflight resolves IDs, roles,
    # schema, scope, confidence and import/content identity before either seeder writes.
    plan = MetadataIngestionService()._preflight_lineage(request)
    clock = plan["generated_at"].replace(tzinfo=None).isoformat(sep=" ")
    snapshot = (SNAPSHOT_ID, GENERATED_AT, request.collector.name, request.collector.version,
                plan["import_batch_id"], plan["source_key"], plan["content_hash"], "ACTIVE", clock)
    node_rows = [
        (SNAPSHOT_ID, n["id"], n["type"], n["name"], n["attributes"]["displayName"],
         n["namespace"], json.dumps(n["attributes"], ensure_ascii=False))
        for n in plan["nodes"]
    ]
    edge_rows = [
        (SNAPSHOT_ID, e["id"], e["sourceId"], e["targetId"], e["type"], e["evidence"]["type"],
         e["evidence"]["sourceRecordId"], e["evidence"]["description"], e["confidence"],
         GENERATED_AT, json.dumps(e["diagnostics"]), clock)
        for e in plan["edges"]
    ]
    return snapshot, node_rows, edge_rows


def snapshot_transition_sql(table, content_hash):
    """Guard first publication and archive only a recognized older retail seed.

    Both statements run inside the seed transaction. The guard copies an
    existing primary key to abort on a conflict, including in rendered SQL.
    Replaying a superseded snapshot must not reactivate it.
    """
    legacy = ("generator_name = 'demo-seed' AND generator_version = '1.0' "
              "AND import_batch_id = snapshot_id "
              "AND snapshot_id IN ('demo-lineage-20260712-001', 'demo-lineage-20261125-001')")
    first = f"NOT EXISTS (SELECT 1 FROM {table} WHERE snapshot_id = '{SNAPSHOT_ID}')"
    return (
        f"INSERT INTO {table} SELECT existing.* FROM {table} AS existing "
        f"WHERE (snapshot_id = '{SNAPSHOT_ID}' AND (content_hash IS NULL OR content_hash <> '{content_hash}')) "
        f"OR (status_code = 'ACTIVE' AND NOT ({legacy}) AND {first})",
        f"UPDATE {table} SET status_code = 'INACTIVE' WHERE status_code = 'ACTIVE' AND {legacy} AND {first}",
    )
