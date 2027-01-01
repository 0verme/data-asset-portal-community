"""Project reviewed table identities and formal snapshot facts before walking the graph."""

import hmac
import json
from collections import defaultdict
from datetime import timezone
from types import SimpleNamespace

from sqlalchemy import select

from ..contracts.open_catalog import Lineage, LineageEdge, LineageEvidence, LineageNode, LineageSnapshot, TableRef
from ..db.tables import asset_table
from ..security.machine_policy import MachineError
from .open_catalog_queries import table_grants, visible_tables
from .lineage_database_reader import LineageDatabaseReader
from .lineage_impact import _scope
from .lineage_service import _is_dwf_node


def active_table(read, table):
    c = asset_table.c
    rows = read(select(
        c.asset_id, c.table_name, c.schema_name, c.source_key, c.external_id,
    ).where(
        c.asset_id == table.assetId, c.table_name == table.name, c.is_deleted == "N",
        c.asset_type.is_(None) | (c.asset_type == "table"),
    ))
    return rows[0] if rows else None


def aliases(key, snapshot):
    secret = bytes.fromhex(key)

    def alias(kind, record):
        identity = [snapshot.recordId, kind, record]
        return hmac.digest(secret, json.dumps(identity, separators=(",", ":")).encode("ascii"), "sha256").hex()

    return alias


def scoped_nodes(reader, snapshot, ids):
    expected = snapshot.source.namespace, snapshot.source.name
    found = {}
    for row in reader.machine_nodes(snapshot.recordId, ids):
        try:
            attrs = json.loads(row["attributes_json"] or "{}")
        except (ValueError, RecursionError):
            continue
        if isinstance(attrs, dict) and _scope(attrs) == expected:
            found[row["node_id"]] = row, attrs
    return found


def binds(grant, row, attrs, table, source):
    if row["kind_code"] != "table" or table["source_key"] not in (None, source):
        return False
    schema = next((attrs[k] for k in ("schema", "schemaName", "schema_name") if attrs.get(k)), None)
    name = table["table_name"]
    if schema != table["schema_name"] or row["node_name"] not in (name, f"{schema}.{name}"):
        return False
    explicit = attrs.get("assetId")
    external = attrs.get("assetExternalId")
    if grant.assetExternalId != table["external_id"]:
        return False
    if external is not None and (table["source_key"] != source or external != grant.assetExternalId):
        return False
    if explicit is not None:
        # The task graph's record key can be in its own namespace. If the
        # importer also asserts an asset external ID, both cues must agree.
        return type(explicit) is int and explicit == table["asset_id"]
    return table["source_key"] == source and grant.assetExternalId == grant.recordId


def reviewed_nodes(read, account, reader, snapshot, root_row):
    current = scoped_nodes(reader, snapshot, [node.recordId for node in snapshot.nodes])
    # Only reviewed pairs in this snapshot. Fetch them together, even when
    # multiple nodes refer to one table or a binding has been retired.
    ids = {node.assetId for node in snapshot.nodes} - {root_row["asset_id"]}
    allowed = [table for table in account.tables if table.assetId in ids]
    rows = {root_row["asset_id"]: root_row}
    if allowed:
        c = asset_table.c
        query = select(c.asset_id, c.table_name, c.schema_name, c.source_key, c.external_id).select_from(
            visible_tables(table_grants(allowed))
        ).limit(len(allowed))
        rows.update((r["asset_id"], r) for r in read(query))
    bindings = defaultdict(list)
    for grant in snapshot.nodes:
        found = current.get(grant.recordId)
        if found is None:
            continue
        row, attrs = found
        table = rows.get(grant.assetId)
        if table is None or not binds(grant, row, attrs, table, snapshot.sourceKey):
            continue
        dwf = _is_dwf_node({
            "kind": row["kind_code"], "name": row["node_name"],
            "namespace": row["namespace_name"], "attributes": attrs,
        })
        if dwf == grant.dwfBoundary:
            bindings[grant.assetId].append(grant)
    return bindings


def review_facts(reader, snapshot, nodes):
    edges = [edge for edge in snapshot.edges if edge.source in nodes and edge.target in nodes]
    programs = scoped_nodes(reader, snapshot, sorted({edge.program for edge in edges}))
    allowed = [edge for edge in edges if edge.program in programs and programs[edge.program][0]["kind_code"] == "task"]
    verified = {row["edge_id"] for row in reader.machine_facts(snapshot.recordId, allowed)}
    return [edge for edge in allowed if edge.recordId in verified]


def walk(root, nodes, edges, params, alias):
    distances = {root: 0}
    frontier = {root}
    selected = []
    seen_edges = set()
    truncated = False
    dwf_boundary = False
    direction = params.direction
    ordered = sorted(edges, key=lambda e: (
        alias("node", e.source), alias("node", e.target), alias("edge", e.recordId),
    ))
    for distance in range(1, params.depth + 1):
        if not frontier:
            break
        upstream = set()
        if direction != "downstream":
            upstream = {key for key in frontier if not nodes[key].dwfBoundary}
            dwf_boundary |= upstream != frontier
        following = set()
        for edge in ordered:
            if edge.recordId in seen_edges:
                continue
            downstream = direction != "upstream" and edge.source in frontier
            if not downstream and edge.target not in upstream:
                continue
            new_nodes = {edge.source, edge.target} - distances.keys()
            if len(distances) + len(new_nodes) > params.maxNodes or len(selected) == 50:
                truncated = True
                break
            for node in new_nodes:
                distances[node] = distance
            following.update(new_nodes)
            seen_edges.add(edge.recordId)
            selected.append(edge)
        if truncated:
            break
        frontier = following

    boundaries = []
    if params.depth in distances.values():
        boundaries.append("requested_depth")
    if dwf_boundary:
        boundaries.append("dwf_boundary")
    if truncated:
        boundaries.append("visible_budget")
    return distances, selected, boundaries, truncated


def read_lineage(read, account, catalog, asset_id, params, key):
    roots = {root.assetId: root.sourceKey for root in account.lineageRoots}
    tables = {table.assetId: table for table in account.tables}
    source = roots.get(asset_id)
    table = active_table(read, tables[asset_id]) if source else None
    if table is None or table["source_key"] not in (None, source):
        raise MachineError("NOT_FOUND", 404)
    root = TableRef(catalogId=catalog, assetId=asset_id)
    request = dict(root=root, direction=params.direction, depth=params.depth)

    def unknown():
        if params.snapshotId is not None:
            raise MachineError("SNAPSHOT_CHANGED", 409)
        return Lineage(**request, snapshot=None, nodes=[], edges=[], factState="unknown",
                       coverage="unknown", boundaries=[], truncated=False)

    published = {snap.recordId: snap for snap in account.lineageSnapshots if snap.sourceKey == source}
    if not published:
        return unknown()
    reader = LineageDatabaseReader(SimpleNamespace(fetch_rows=read))
    active = reader.machine_active_ids(source)
    if len(active) > 1:
        raise MachineError()
    snapshot = published.get(active[0]["snapshot_id"]) if active else None
    if snapshot is None:
        return unknown()
    header = reader.machine_snapshot(snapshot.recordId, source, snapshot.contentHash)
    if header is None:
        return unknown()
    alias = aliases(key, snapshot)
    public_id = alias("snapshot", catalog + ":" + snapshot.contentHash)
    if params.snapshotId is not None and params.snapshotId != public_id:
        raise MachineError("SNAPSHOT_CHANGED", 409)

    bindings = reviewed_nodes(read, account, reader, snapshot, table)
    root_nodes = bindings.get(asset_id, [])
    if len(root_nodes) > 1:
        raise MachineError("AMBIGUOUS_BINDING", 409)
    if not root_nodes:
        return unknown()
    nodes = {items[0].recordId: items[0] for items in bindings.values() if len(items) == 1}
    edges = review_facts(reader, snapshot, nodes) if params.depth else []
    distances, selected, boundaries, truncated = walk(root_nodes[0].recordId, nodes, edges, params, alias)

    generated = header["generated_at"]
    if generated is not None and generated.tzinfo is None:
        generated = generated.replace(tzinfo=timezone.utc)
    observed = generated.astimezone(timezone.utc).isoformat() if generated else None
    return Lineage(
        **request,
        snapshot=LineageSnapshot(
            id=public_id,
            generatedAt=observed if observed == snapshot.generatedAt else None,
            generator=header["generator_name"] if header["generator_name"] == snapshot.generator else None,
        ),
        nodes=[
            LineageNode(nodeId=alias("node", node), asset=TableRef(catalogId=catalog, assetId=nodes[node].assetId))
            for node in sorted(distances, key=lambda item: (distances[item], alias("node", item)))
        ],
        edges=[
            LineageEdge(
                edgeId=alias("edge", edge.recordId), fromId=alias("node", edge.source),
                toId=alias("node", edge.target), evidence=LineageEvidence(programId=alias("program", edge.program)),
            ) for edge in selected
        ],
        factState="explicit" if selected else "unverified",
        coverage="bounded" if truncated else ("within_visible_boundary" if selected else "unknown"),
        boundaries=boundaries,
        truncated=truncated,
    )
