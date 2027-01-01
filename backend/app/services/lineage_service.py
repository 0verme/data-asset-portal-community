"""Lineage graph services backed by the selected DAP metadata database.

There is exactly one read path: the `ASSET_DB_PROFILE` metadata database that
also holds every other DAP asset table. Synthetic in-memory graphs are not part
of this module, so a missing profile, an unreachable database, a missing
lineage table and an ACTIVE-snapshot-free database stay distinguishable instead
of collapsing into demo data.
"""

# pyright: reportMissingImports=false

from __future__ import annotations

from copy import deepcopy
import hmac
import json
import logging
import re

from ..contracts.metadata_ingestion import PAIRED_TOOLKIT_COLLECTOR
from ..db.facade import database_read_snapshot, database_transaction, get_db_profile, resolve_db_profile_name
from ..db.lineage_time import time_text
from ..db.registry import get_provider
from ..db.service import CoreAccess
from ..settings import get_session_secret
from .lineage_database_reader import LineageDatabaseReader, escape_like_operand


LOGGER = logging.getLogger(__name__)
LINEAGE_SEARCH_DEFAULT_LIMIT = 100
LINEAGE_SEARCH_MAX_LIMIT = 300
MAX_LINEAGE_SUBGRAPH_EDGE_ROWS = 10_000
LINEAGE_SUBGRAPH_EDGE_READS_PER_NODE = 16


class LineageValidationError(ValueError):
    def to_dict(self):
        return {"code": "LINEAGE_VALIDATION_FAILED", "message": str(self)}


class _TableRootRequired(LineageValidationError):
    pass


class LineageNotFoundError(LineageValidationError):
    status_code = 404

    def to_dict(self):
        return {"code": "LINEAGE_NOT_FOUND", "message": str(self)}


class LineageNoActiveSnapshotError(LineageNotFoundError):
    def to_dict(self):
        return {"code": "NO_ACTIVE_SNAPSHOT", "message": str(self)}


class LineageDataSourceError(LineageValidationError):
    status_code = 503

    def to_dict(self):
        return {"code": "LINEAGE_DATA_SOURCE_ERROR", "message": str(self)}


class LineageConfigurationError(LineageDataSourceError):
    def to_dict(self):
        return {"code": "LINEAGE_CONFIGURATION_ERROR", "message": str(self)}


def lineage_storage_status():
    """Resolve lineage storage from the same DB profile as all DAP metadata."""
    try:
        profile = resolve_db_profile_name()
        config = get_db_profile(profile)
        provider = get_provider(config["type"])
        schema = provider.physical_schema(config) or config.get("database")
    except Exception as error:
        # Fail closed: a missing/misconfigured DAP DB is never a demo graph.
        raise LineageConfigurationError(
            "血缘使用 ASSET_DB_PROFILE 对应的 DAP 参数库，请检查数据库配置。"
        ) from error
    return {"mode": "persistent", "profile": profile, "schema": schema}


def log_lineage_storage_status():
    """Log only mode, profile name, and schema; never connection details."""
    try:
        status = lineage_storage_status()
    except LineageConfigurationError as error:
        LOGGER.error("Lineage storage is not configured: %s", error)
        return
    LOGGER.info(
        "Lineage storage mode: %s; DAP DB profile: %s; DAP schema: %s",
        status["mode"],
        status["profile"],
        status["schema"],
    )


def _missing_snapshot_bootstrap(storage_mode):
    return {
        "mode": storage_mode,
        "status": "no_active_snapshot",
        "defaultRootId": None,
        "nodeCount": 0,
        "edgeCount": 0,
    }


def _decode_json(value, fallback):
    if value is None or value == "":
        return fallback
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError) as error:
        raise LineageDataSourceError("血缘持久化数据格式无效，请联系管理员核查。") from error
    if not isinstance(parsed, type(fallback)):
        raise LineageDataSourceError("血缘持久化数据格式无效，请联系管理员核查。")
    return parsed


def _lineage_schema_from_attributes(attributes):
    if not isinstance(attributes, dict):
        return None
    for key in ("schema", "schemaName", "schema_name"):
        value = attributes.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _database_node(row, *, joined=False):
    if joined:
        node_id = row.get("node_id")
        kind = row.get("node_kind_code")
        name = row.get("node_name")
        display_name = row.get("node_display_name")
        namespace = row.get("node_namespace_name")
        attributes_json = row.get("node_attributes_json")
    else:
        node_id = row.get("node_id")
        kind = row.get("kind_code")
        name = row.get("node_name")
        display_name = row.get("display_name")
        namespace = row.get("namespace_name")
        attributes_json = row.get("attributes_json")
    attributes = _decode_json(attributes_json, {})
    attributes = attributes if isinstance(attributes, dict) else {}
    node = {
        "id": node_id,
        "kind": kind,
        "name": name,
        "displayName": display_name,
        "namespace": namespace,
        "attributes": attributes,
    }
    schema_name = _lineage_schema_from_attributes(attributes)
    if schema_name is not None:
        node["schema"] = schema_name
    return node


def _database_edge(row, *, joined=False):
    def value(key):
        return row.get(f"edge_{key}") if joined else row.get(key)

    diagnostics = _decode_json(value("diagnostics_json"), [])
    return {
        "id": value("edge_id"),
        "sourceId": value("source_node_id"),
        "targetId": value("target_node_id"),
        "kind": value("kind_code"),
        "evidence": {
            "type": value("evidence_type"),
            "sourceRecordId": value("source_record_id"),
            "description": value("evidence_description"),
        },
        "confidence": value("confidence_code"),
        "generatedAt": time_text(value("generated_at"), value("time_is_utc")),
        "diagnostics": diagnostics if isinstance(diagnostics, list) else [],
    }


def _run_persistent_read(profile, operation, *, reader_type=LineageDatabaseReader, consistent=False, versioned=False):
    db = CoreAccess(
        profile_getter=lambda: profile,
        error_factory=LineageDataSourceError,
    )
    reader = reader_type(db)
    try:
        # Impact analysis keeps its explicit final read for change detection.
        transaction = database_read_snapshot if consistent else database_transaction
        with transaction():
            active = reader.active_snapshot(versioned=True) if versioned else reader.active_snapshot()
            return operation(reader, active)
    except LineageValidationError:
        raise
    except Exception as error:
        raise LineageDataSourceError("血缘数据图谱暂不可用，请稍后重试") from error


def _persistent_bootstrap(reader, active_snapshot, storage_mode="persistent"):
    if active_snapshot is None:
        return _missing_snapshot_bootstrap(storage_mode)
    node_count, edge_count = reader.counts(active_snapshot["snapshot_id"])
    root_id = reader.default_root_id(active_snapshot["snapshot_id"]) if node_count else None
    return {
        "mode": storage_mode,
        "status": "ready" if node_count else "empty_snapshot",
        "snapshotId": active_snapshot["snapshot_id"],
        "snapshotName": active_snapshot["generator_name"],
        "snapshotAt": time_text(active_snapshot["generated_at"], active_snapshot.get("time_is_utc")),
        "defaultRootId": root_id,
        "nodeCount": node_count,
        "edgeCount": edge_count,
    }


def _search_limit(value):
    return _bounded_int(
        value,
        LINEAGE_SEARCH_DEFAULT_LIMIT,
        1,
        LINEAGE_SEARCH_MAX_LIMIT,
        "limit",
    )


def _validate_search_name(name):
    normalized_name = str(name or "").strip()
    if not normalized_name:
        raise LineageValidationError("name is required")
    if len(normalized_name) > 100:
        raise LineageValidationError("name must be at most 100 characters")
    return normalized_name


def _split_lineage_search_name(normalized_name):
    """Return optional business namespace and table-name search fragments."""
    if "." not in normalized_name:
        return None, normalized_name
    namespace, table_name = (part.strip() for part in normalized_name.split(".", 1))
    if not namespace or not table_name:
        raise LineageValidationError("schema.table must include both names")
    return namespace, table_name


def get_bootstrap():
    """Return safe page initialization data without exposing storage configuration."""
    status = lineage_storage_status()
    return _run_persistent_read(
        status["profile"],
        lambda reader, active: _persistent_bootstrap(reader, active, status["mode"]),
        consistent=True,
    )


def search_nodes(name, limit=None):
    normalized_name = _validate_search_name(name)
    namespace, table_name = _split_lineage_search_name(normalized_name)
    result_limit = _search_limit(limit)
    name_pattern = f"%{escape_like_operand(table_name.casefold())}%"
    namespace_pattern = (
        f"%{escape_like_operand(namespace.casefold())}%"
        if namespace is not None
        else None
    )
    status = lineage_storage_status()

    def search(reader, active):
        if active is None:
            raise LineageNoActiveSnapshotError("no active lineage snapshot is available")
        rows = reader.search_nodes(
            active["snapshot_id"],
            name_pattern,
            result_limit,
            exact_name=table_name.casefold(),
            namespace_pattern=namespace_pattern,
            exact_namespace=namespace.casefold() if namespace is not None else None,
            exact_qualified_name=(
                f"{namespace}.{table_name}".casefold()
                if namespace is not None
                else None
            ),
        )
        return [_database_node(row) for row in rows]

    return _run_persistent_read(status["profile"], search)


def _bounded_int(value, default, minimum, maximum, name):
    if value in (None, ""):
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError) as error:
        raise LineageValidationError(f"{name} must be an integer") from error
    if not minimum <= parsed <= maximum:
        raise LineageValidationError(f"{name} must be between {minimum} and {maximum}")
    return parsed


def _is_dwf_node(node):
    if node.get("kind") != "table":
        return False
    if node.get("attributes", {}).get("dwfBoundary") is True:
        return True
    name = str(node.get("name") or "").upper()
    namespace = str(node.get("namespace") or "").upper()
    return name.startswith(("DWF.", "DWS_DWF.")) or namespace in {"DWF", "DWS_DWF"}


class _PersistentAdjacencyBudget:
    """Bound rows materialized by a single persistent subgraph request."""

    def __init__(self):
        self.rows_read = 0
        self.truncated = False

    def fetch(self, reader, snapshot_id, node_ids, direction, available_nodes, view):
        if not node_ids:
            return []
        remaining = MAX_LINEAGE_SUBGRAPH_EDGE_ROWS - self.rows_read
        if remaining <= 0:
            self.truncated = True
            return []
        desired = min(
            remaining,
            max(1, available_nodes) * LINEAGE_SUBGRAPH_EDGE_READS_PER_NODE,
        )
        rows = reader.adjacent(snapshot_id, node_ids, direction, desired + 1, view=view)
        if len(rows) > desired:
            self.truncated = True
            rows = rows[:desired]
        self.rows_read += len(rows)
        return rows


def _walk_persistent_graph(
    reader, snapshot_id, root, direction, depth, max_nodes, selected_nodes, edges, budget, view
):
    branches = ("upstream", "downstream") if direction == "both" else (direction,)
    for branch in branches:
        best_cost = {root["id"]: 0}
        expanded = set()
        frontier = [(root["id"], 0)]
        while frontier:
            grouped = {}
            for node_id, table_depth in frontier:
                grouped.setdefault(table_depth, []).append(node_id)
            next_costs = {}
            for table_depth, node_ids in grouped.items():
                expandable = []
                for node_id in dict.fromkeys(node_ids):
                    node = selected_nodes.get(node_id)
                    if node is None or node_id in expanded:
                        continue
                    if branch == "upstream" and _is_dwf_node(node):
                        continue
                    if node["kind"] == "table" and table_depth >= depth:
                        continue
                    expandable.append(node_id)
                if not expandable:
                    continue
                expanded.update(expandable)

                rows = budget.fetch(
                    reader,
                    snapshot_id,
                    expandable,
                    branch,
                    max_nodes - len(selected_nodes),
                    view,
                )
                for row in rows:
                    neighbor = _database_node(row, joined=True)
                    neighbor_id = neighbor["id"]
                    next_depth = table_depth + (1 if neighbor["kind"] == "table" else 0)
                    if next_depth > depth:
                        continue
                    previous = best_cost.get(neighbor_id)
                    if previous is not None and previous <= next_depth:
                        continue
                    if neighbor_id not in selected_nodes:
                        if len(selected_nodes) >= max_nodes:
                            budget.truncated = True
                            continue
                        selected_nodes[neighbor_id] = neighbor
                    best_cost[neighbor_id] = next_depth
                    if neighbor_id not in next_costs or next_depth < next_costs[neighbor_id]:
                        next_costs[neighbor_id] = next_depth

                # Keep all fetched edges whose endpoints are selected. This
                # preserves cycles and cross-links without loading unrelated edges.
                for row in rows:
                    edge = _database_edge(row, joined=True)
                    if view == "table":
                        edge["programId"] = row["program_id"]
                        edge["viaJobs"] = [row["program_name"]]
                    if edge["sourceId"] in selected_nodes and edge["targetId"] in selected_nodes:
                        edges.setdefault(edge["id"], edge)

            if not next_costs:
                break
            frontier = list(next_costs.items())


def _persistent_diagnostics(nodes, edges):
    diagnostics = []
    for node in nodes:
        diagnostics.extend(node.get("attributes", {}).get("diagnostics", []))
    for edge in edges:
        diagnostics.extend(edge.get("diagnostics", []))
    return list({
        json.dumps(item, ensure_ascii=False, sort_keys=True): item
        for item in diagnostics
    }.values())


def _database_subgraph(
    reader,
    active_snapshot,
    root_id=None,
    direction="both",
    depth=None,
    max_nodes=None,
    view="table",
    *,
    default_root_id=None,
):
    if active_snapshot is None:
        raise LineageNoActiveSnapshotError("no active lineage snapshot is available")
    direction = direction or "both"
    if direction not in {"upstream", "downstream", "both"}:
        raise LineageValidationError("direction must be upstream, downstream, or both")
    view = view or "table"
    if view not in {"table", "detail"}:
        raise LineageValidationError("view must be table or detail")
    depth = _bounded_int(depth, 2, 0, 5, "depth")
    max_nodes = _bounded_int(max_nodes, 100, 1, 300, "maxNodes")
    snapshot_id = active_snapshot["snapshot_id"]
    if not root_id:
        root_id = default_root_id or reader.default_root_id(snapshot_id)
    if root_id is None:
        raise LineageNotFoundError("the current snapshot has no available root node")
    root_row = reader.node(snapshot_id, root_id)
    if root_row is None:
        raise LineageNotFoundError("rootId is not available in the current snapshot")
    root = _database_node(root_row)
    if view == "table" and root["kind"] != "table":
        raise _TableRootRequired("table view requires a table root node")

    selected_nodes = {root["id"]: root}
    budget = _PersistentAdjacencyBudget()
    edges = {}
    _walk_persistent_graph(reader, snapshot_id, root, direction, depth, max_nodes,
                           selected_nodes, edges, budget, view)
    visible_edges = list(edges.values())
    collector = (active_snapshot["generator_name"], active_snapshot["generator_version"])
    explicit = bool(visible_edges) or collector == PAIRED_TOOLKIT_COLLECTOR

    nodes = sorted(selected_nodes.values(), key=lambda node: node["id"])
    visible_edges.sort(key=lambda edge: edge["id"])
    return {
        "snapshot": {
            "snapshotId": active_snapshot["snapshot_id"],
            "generatedAt": time_text(active_snapshot["generated_at"], active_snapshot.get("time_is_utc")),
            "generator": {
                "name": active_snapshot["generator_name"],
                "version": active_snapshot["generator_version"],
            },
        },
        "rootId": root_id,
        "view": view,
        **({"businessFactStatus": "explicit" if explicit else "unverified"} if view == "table" else {}),
        "nodes": deepcopy(nodes),
        "edges": deepcopy(visible_edges),
        "truncated": budget.truncated,
        "diagnostics": deepcopy(_persistent_diagnostics(nodes, visible_edges)),
    }


def _validated_graph_options(direction, depth, max_nodes, view):
    """Reject malformed graph options before any storage resolution happens."""
    direction = direction or "both"
    if direction not in {"upstream", "downstream", "both"}:
        raise LineageValidationError("direction must be upstream, downstream, or both")
    view = view or "table"
    if view not in {"table", "detail"}:
        raise LineageValidationError("view must be table or detail")
    return (
        direction,
        _bounded_int(depth, 2, 0, 5, "depth"),
        _bounded_int(max_nodes, 100, 1, 300, "maxNodes"),
        view,
    )


def get_subgraph(root_id=None, direction="both", depth=None, max_nodes=None, view="table"):
    direction, depth, max_nodes, view = _validated_graph_options(
        direction, depth, max_nodes, view
    )
    status = lineage_storage_status()
    return _run_persistent_read(
        status["profile"],
        lambda reader, active: _database_subgraph(
            reader, active, root_id, direction, depth, max_nodes, view
        ),
    )


def _immutable_publication(active):
    if all(active.get(k) for k in ("ingestion_id", "content_hash", "import_batch_id", "source_key")):
        return True
    # The scheduler's atomic publisher inserts a unique job import as both IDs
    # and never amends its contents. It predates metadata-ingestion identities.
    name = active["generator_name"]
    return (
        active.get("import_batch_id") == active["snapshot_id"]
        and not any(active.get(k) for k in ("ingestion_id", "content_hash", "source_key"))
        and active["generator_version"] == "2.0"
        and re.fullmatch(r"JOB_TABLE_[0-9]{20}", active["snapshot_id"]) is not None
        and re.fullmatch(r"[A-Za-z_]\w*\+[A-Za-z_]\w*-collector", name, re.ASCII) is not None
    )


def _bootstrap_version(status, active, audience, preset, recommended):
    # A restored seed can acquire missing edges without changing its public ID or hash.
    if audience is None or not _immutable_publication(active):
        return None
    # Include the selection rules, effective source and actual recommendations.
    # Avoid exposing a principal, an internal source or a publication ID in URLs.
    payload = json.dumps([
        "lineage-bootstrap-v1", audience, status["profile"], status["schema"],
        active["snapshot_id"], active["ingestion_id"], active["source_key"],
        active["import_batch_id"], active["content_hash"], active["generator_name"],
        active["generator_version"], time_text(active["generated_at"], active.get("time_is_utc")),
        preset, recommended,
    ], ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hmac.digest(get_session_secret().encode(), payload.encode(), "sha256").hex()


def get_initial_view(
    root_id=None, direction=None, depth=None, max_nodes=None, view=None,
    *, showcase=None, use_showcase_default=False, bootstrap_version=None, audience=None,
):
    """Load bootstrap metadata and the requested graph from one current snapshot."""
    use_showcase_default = use_showcase_default and all(
        value is None for value in (root_id, direction, depth, view)
    )
    direction, depth, max_nodes, view = _validated_graph_options(
        direction, depth, max_nodes, view
    )
    status = lineage_storage_status()
    versioned = bootstrap_version is not None and audience is not None

    def initial(reader, active):
        if active is None:
            return {
                "bootstrap": _missing_snapshot_bootstrap(status["mode"]),
                "graph": None,
                "noticeCode": None,
            }
        snapshot_id = active["snapshot_id"]
        preset = showcase(status["profile"], snapshot_id) if showcase else None
        recommended = []
        if preset:
            ids = preset["asset_ids"]
            tables = {row["node_id"]: row for row in reader.tables_by_id(snapshot_id, ids)}
            recommended = [
                {"id": node_id, "name": tables[node_id]["node_name"],
                 "displayName": tables[node_id]["display_name"]}
                for node_id in ids if node_id in tables
            ]

        version = _bootstrap_version(status, active, audience, preset, recommended) if versioned else None
        reuse = bool(root_id and version and version == bootstrap_version)
        result = {"graph": None, "noticeCode": None}

        def complete():
            metadata = _persistent_bootstrap(reader, active, status["mode"])
            result["bootstrap"] = metadata
            if metadata["status"] != "ready" or not metadata["defaultRootId"]:
                return None
            if version:
                result["bootstrapVersion"] = version
            if recommended:
                metadata["recommendedAssets"] = recommended
            return metadata["defaultRootId"]

        default_root = None
        if not reuse:
            default_root = complete()
            if not default_root:
                return result
            if recommended and use_showcase_default and ids[0] in tables:
                result["graph"] = _database_subgraph(
                    reader, active, ids[0], direction, preset["depth"], max_nodes, preset["view"],
                )
                result["appliedDepth"] = preset["depth"]
                return result

        # A version never substitutes for looking up the actual requested
        # root. A missing or unsuitable root needs current fallback metadata.
        try:
            result["graph"] = _database_subgraph(
                reader, active, root_id, direction, depth, max_nodes, view, default_root_id=default_root,
            )
        except (LineageNotFoundError, _TableRootRequired) as error:
            if reuse:
                default_root = complete()
                if not default_root:
                    return result
            if not root_id or root_id == default_root:
                raise
            result["noticeCode"] = (
                "TABLE_VIEW_REQUIRES_TABLE_ROOT" if isinstance(error, _TableRootRequired) else "ROOT_NOT_IN_SNAPSHOT"
            )
            result["graph"] = _database_subgraph(reader, active, default_root, direction, depth, max_nodes, "table")
        else:
            if reuse:
                result.update(bootstrapVersion=version, bootstrapUnchanged=True)
        return result

    return _run_persistent_read(status["profile"], initial, consistent=True, versioned=versioned)
