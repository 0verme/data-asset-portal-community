"""Downstream change assessment over one ACTIVE snapshot and current visible catalog."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from urllib.parse import quote

from ..contracts.metadata_ingestion import PAIRED_TOOLKIT_COLLECTOR
from ..db.lineage_time import time_text
from .lineage_impact_catalog import CONSUMERS, ImpactReader, catalog_relations
from .lineage_service import (
    LINEAGE_SUBGRAPH_EDGE_READS_PER_NODE,
    MAX_LINEAGE_SUBGRAPH_EDGE_ROWS,
    LineageNoActiveSnapshotError,
    LineageNotFoundError,
    LineageValidationError,
    _database_node,
    _decode_json,
    _run_persistent_read,
    lineage_storage_status,
)


class ImpactSnapshotChanged(LineageValidationError):
    status_code = 409

    def to_dict(self):
        return {
            "code": "LINEAGE_SNAPSHOT_CHANGED",
            "message": "Refresh the root from the current snapshot.",
        }


class ImpactRestricted(LineageValidationError):
    status_code = 403

    def to_dict(self):
        return {
            "code": "LINEAGE_IMPACT_RESTRICTED",
            "message": "Impact analysis is outside your visible catalog.",
        }


def _scope(attrs):
    return tuple(
        v if isinstance(v, str) and v.strip() else None
        for v in (attrs.get("environment"), attrs.get("sourceProfile"))
    )


def _walk(reader, snapshot_id, root, depth, max_nodes):
    nodes = {root["id"]: root}
    distances = {root["id"]: 0}
    parents = {}
    evidence = defaultdict(list)
    reasons = set()
    frontier = [root["id"]]
    scope = _scope(root["attributes"])
    remaining = min(MAX_LINEAGE_SUBGRAPH_EDGE_ROWS, max_nodes * LINEAGE_SUBGRAPH_EDGE_READS_PER_NODE)
    found_fact = False
    scope_valid = True
    for level in range(1, depth + 2):
        if not frontier:
            break
        rows = reader.adjacent(snapshot_id, frontier, "downstream", remaining + 1, view="impact")
        incomplete = len(rows) > remaining
        next_level = []
        for row in sorted(rows[:remaining], key=lambda row: row["edge_edge_id"]):
            node = _database_node(row, joined=True)
            program = _decode_json(row["program_attributes_json"], {})
            if not all(scope) or any(_scope(attrs) != scope for attrs in (node["attributes"], program)):
                scope_valid = False
                continue
            src, dst = row["edge_source_node_id"], node["id"]
            found_fact = True
            if dst not in nodes:
                if level > depth:
                    reasons.add("depth")
                    continue
                if len(nodes) >= max_nodes:
                    reasons.add("maxNodes")
                    continue
                nodes[dst] = node
                distances[dst] = level
                parents[dst] = src
                next_level.append(dst)
            if parents.get(dst) == src:
                evidence[dst].append(
                    {
                        "kind": "business_fact_v1",
                        "id": row["edge_edge_id"],
                        "programId": row["program_id"],
                        "program": row["program_name"],
                        "confidence": row["edge_confidence_code"],
                    }
                )
        if incomplete:
            reasons.add("edgeBudget")
            # An incomplete frontier cannot establish shortest distances beyond it.
            break
        remaining -= len(rows)
        frontier = next_level
    return nodes, distances, parents, evidence, reasons, found_fact, scope_valid


def _analyze(
    reader, active, root_id, expected, depth, max_nodes, permissions, admin, profile, asset_type
):
    visible = reader.visible_kinds(permissions, admin)
    if "table" not in visible:
        raise ImpactRestricted()
    if active is None:
        raise LineageNoActiveSnapshotError("No ACTIVE lineage snapshot.")
    snapshot_id = active["snapshot_id"]
    if expected is not None and expected != snapshot_id:
        raise ImpactSnapshotChanged()
    root_row = reader.node(snapshot_id, root_id)
    if root_row is None:
        raise LineageNotFoundError("Root is unavailable in the current snapshot.")
    root = _database_node(root_row)
    if root["kind"] != "table":
        raise LineageValidationError("Impact analysis requires a table root.")
    nodes, distances, parents, evidence, reasons, has_fact, scope_valid = _walk(
        reader, snapshot_id, root, depth, max_nodes
    )
    table_truncated = bool(reasons)
    scope = dict(zip(("environment", "sourceProfile"), _scope(root["attributes"])))
    full = (
        (active["generator_name"], active["generator_version"]) == PAIRED_TOOLKIT_COLLECTOR
        and all(scope.values())
        and scope_valid
    )
    coverage = "snapshot" if full else "local" if has_fact else "unverified"
    bindings, candidates, statuses, catalog_reasons = catalog_relations(
        reader, active, list(nodes.values()), visible, min(1200, max(64, max_nodes * 4))
    )
    reasons.update(catalog_reasons)
    paths = {}
    assets = {}
    root_key = "table/" + root_id
    for ident, node in nodes.items():
        key = "table/" + ident
        binding = bindings.get(ident)
        layer = node["attributes"].get("layer") or (binding and binding["layer_code"])
        detail = (
            (
                "/data-warehouse/"
                + quote(binding["table_name"], safe="")
                + "?assetId="
                + str(binding["asset_id"])
            )
            if binding
            else None
        )
        labels = (
            binding and binding["table_cn_name"],
            node["attributes"].get("displayName"),
            node["displayName"],
        )
        title = next((v for v in labels if isinstance(v, str) and v.strip()), node["name"])
        assets[key] = {
            "id": key,
            "kind": "table",
            "name": node["name"],
            "title": title,
            "schema": node.get("schema"),
            "layer": layer if isinstance(layer, str) else None,
            "distance": distances[ident],
            "detail": detail,
        }
        if ident in parents:
            paths[key] = {
                "source": "table/" + parents[ident],
                "target": key,
                "evidence": evidence[ident],
            }

    # Process outgoing registrations in increasing distance. Keeping the first
    # predecessor preserves one shortest witness, including direct report links.
    outgoing = defaultdict(list)
    for parent, target, ref in candidates:
        outgoing[parent].append((target, ref))
    levels = defaultdict(list)
    for asset in assets.values():
        levels[asset["distance"]].append(asset["id"])
    for level in range(depth + 2):
        for parent in sorted(levels[level]):
            for target, ref in sorted(
                outgoing.get(parent, ()), key=lambda pair: (pair[0]["id"], pair[1]["id"])
            ):
                key = target["id"]
                if key in assets:
                    continue
                if len(assets) >= max_nodes:
                    reasons.add("maxNodes")
                    continue
                assets[key] = {**target, "distance": level + 1}
                paths[key] = {"source": parent, "target": key, "evidence": [ref]}
                levels[level + 1].append(key)

    # Counts describe retained witnesses. A skipped indicator can also hide the
    # only path to an otherwise known report, even after the catalog was fully read.
    omitted_kinds = {target["kind"] for _, target, _ in candidates if target["id"] not in assets}
    for kind, status in statuses.items():
        if (table_truncated or kind in omitted_kinds) and status in ("registered", "observed"):
            statuses[kind] = "partial"

    by_type = Counter(a["kind"] for k, a in assets.items() if k != root_key)
    direct = sum(d == 1 for d in distances.values())
    stats = {
        "direct": direct if coverage != "unverified" else None,
        "indirect": len(nodes) - 1 - direct if coverage != "unverified" else None,
        "maxDepth": max(distances.values()) if coverage != "unverified" else None,
        "layers": dict(
            Counter(
                a["layer"] or "" for k, a in assets.items() if k != root_key and a["kind"] == "table"
            )
        ),
        "consumers": {
            k: {
                "status": statuses[k],
                "count": (
                    None
                    if statuses[k] in ("restricted", "unbound")
                    or (statuses[k] == "partial" and not by_type[k])
                    else by_type[k]
                ),
            }
            for k in CONSUMERS
        },
    }
    # Keep the path nodes even if the caller only requests a particular type.
    items = sorted(
        (k for k, a in assets.items() if k != root_key and (not asset_type or asset_type == a["kind"])),
        key=lambda k: (assets[k]["distance"], k),
    )
    latest = reader.active_snapshot()
    if not latest or latest["snapshot_id"] != snapshot_id:
        raise ImpactSnapshotChanged()
    if profile == "strict":
        # Stable fact IDs and node IDs may embed a physical schema or source profile.
        # Use opaque references within this projection, including predecessor links.
        def opaque(value):
            return sha256(str(value).encode()).hexdigest()

        for asset in assets.values():
            asset["id"] = opaque(asset["id"])
            asset.pop("schema", None)
            for field in ("name", "title"):
                asset[field] = asset[field].rsplit(".", 1)[-1]
        for step in paths.values():
            step["source"], step["target"] = opaque(step["source"]), opaque(step["target"])
            for ref in step["evidence"]:
                ref["id"] = opaque(ref["id"])
                ref.pop("programId", None)
                ref.pop("program", None)
        items = [opaque(k) for k in items]
        scope = {}
    return {
        "snapshot": {
            "id": snapshot_id,
            "generatedAt": time_text(active["generated_at"], active.get("time_is_utc")),
            "scope": scope,
        },
        "catalogObservedAt": datetime.now(timezone.utc).isoformat(),
        "root": assets[root_key],
        "coverage": coverage,
        "tableCountsComplete": bool(full and not table_truncated),
        "truncated": bool(reasons),
        "reasons": sorted(reasons),
        "visibility": {"profile": profile, "restricted": len(visible) != 5 or profile == "strict"},
        "summary": stats,
        "assets": list(assets.values()),
        "paths": list(paths.values()),
        "items": items,
    }


def get_impact(root_id, snapshot_id, depth, max_nodes, permissions, admin, profile, asset_type=None):
    return _run_persistent_read(
        lineage_storage_status()["profile"],
        lambda reader, active: _analyze(
            reader,
            active,
            root_id,
            snapshot_id,
            depth,
            max_nodes,
            permissions,
            admin,
            profile,
            asset_type,
        ),
        reader_type=ImpactReader,
    )
