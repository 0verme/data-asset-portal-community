"""Bounded database reads for persistent lineage snapshots.

The reader deliberately exposes adjacency and lookup operations rather than a
whole-snapshot loader. Callers own one ``database_transaction`` around a
request so ACTIVE metadata and all subsequent bounded reads share a stable
snapshot identity.
"""

from __future__ import annotations

from sqlalchemy import Column, String, and_, case, func, or_, select, text, type_coerce, values

from ..contracts.metadata_ingestion import BUSINESS_FACT_KIND, BUSINESS_PROGRAM_EVIDENCE
from ..db.lineage_time import has_utc_time, latest_first, publication_time
from ..db.machine_lineage import ACTIVE_LOOKUP_INDEX
from ..db.tables import lineage_edge, lineage_node, lineage_snapshot


# Portal search paths use "!" as a portable single-character ``LIKE`` escape
# token (see ``services.search_provider.KeywordSearchProvider.LIKE_ESCAPE``).
# GaussDB/DWS parses ``ESCAPE '\\'`` as an invalid escape string, so lineage
# search reuses the same policy instead of a backslash literal.
LINEAGE_LIKE_ESCAPE_CHAR = "!"


def escape_like_operand(value: str, escape_char: str = LINEAGE_LIKE_ESCAPE_CHAR) -> str:
    """Escape LIKE wildcards so user input is matched literally.

    The escape token is escaped first; otherwise a user-supplied token could
    change the meaning of a later wildcard escape (e.g. ``!_``).
    """
    return (
        value.replace(escape_char, escape_char * 2)
        .replace("%", f"{escape_char}%")
        .replace("_", f"{escape_char}_")
    )


def _layer_rank_expression(node):
    layer = func.upper(func.coalesce(node.c.namespace_name, ""))
    return case(
        (layer.in_(("DWF", "DWS_DWF")), 0),
        (layer.in_(("DWM", "DWS_DWM")), 1),
        (layer.in_(("DWP", "DWS_DWP")), 2),
        (layer == "DIM", 3),
        (layer == "ODS", 4),
        (layer == "API", 5),
        (layer == "REPORT", 6),
        (layer == "PUSH", 7),
        else_=8,
    )


_NODE_COLUMNS = (
    lineage_node.c.node_id,
    lineage_node.c.kind_code,
    lineage_node.c.node_name,
    lineage_node.c.display_name,
    lineage_node.c.namespace_name,
    lineage_node.c.attributes_json,
)
_EDGE_COLUMNS = (
    lineage_edge.c.edge_id,
    lineage_edge.c.source_node_id,
    lineage_edge.c.target_node_id,
    lineage_edge.c.kind_code,
    lineage_edge.c.evidence_type,
    lineage_edge.c.source_record_id,
    lineage_edge.c.evidence_description,
    lineage_edge.c.confidence_code,
    type_coerce(publication_time(lineage_edge), String).label("generated_at"),
    has_utc_time(lineage_edge),
    lineage_edge.c.diagnostics_json,
)


class LineageDatabaseReader:
    """Small SQLAlchemy Core query surface for an already-selected profile."""

    def __init__(self, db):
        self._db = db

    def active_snapshot(self, *, versioned=False):
        identity = (
            lineage_snapshot.c.ingestion_id, lineage_snapshot.c.import_batch_id, lineage_snapshot.c.content_hash,
        ) if versioned else ()
        rows = self._db.fetch_rows(
            select(
                lineage_snapshot.c.snapshot_id,
                # SQLite snapshot readers otherwise parse and reformat historical ISO strings.
                type_coerce(publication_time(lineage_snapshot), String).label("generated_at"),
                lineage_snapshot.c.generator_name,
                lineage_snapshot.c.generator_version,
                lineage_snapshot.c.source_key,
                has_utc_time(lineage_snapshot),
                *identity,
            )
            .where(lineage_snapshot.c.status_code == "ACTIVE")
            .order_by(*latest_first(lineage_snapshot))
            .limit(1)
        )
        return rows[0] if rows else None

    def machine_active_ids(self, source_key):
        # Seek by the two-column prefix. At most two matches are needed to detect
        # an invalid ACTIVE state, even when the import history is large.
        return self._db.fetch_rows(text(f"""
            SELECT snapshot_id FROM p_lineage_snapshot INDEXED BY {ACTIVE_LOOKUP_INDEX}
            WHERE source_key = :source_key AND status_code = 'ACTIVE' LIMIT 2
        """).bindparams(source_key=source_key))

    def machine_snapshot(self, snapshot_id, source_key, content_hash):
        c = lineage_snapshot.c
        rows = self._db.fetch_rows(select(publication_time(lineage_snapshot), c.generator_name).where(
            c.snapshot_id == snapshot_id,
            c.source_key == source_key,
            c.status_code == "ACTIVE",
            c.content_hash == content_hash,
            c.ingestion_id.is_not(None),
            c.ingestion_id != "",
        ))
        return rows[0] if rows else None

    def machine_nodes(self, snapshot_id, ids):
        if not ids:
            return []
        c = lineage_node.c
        return self._db.fetch_rows(select(
            c.node_id, c.kind_code, c.node_name, c.namespace_name,
            case((func.length(c.attributes_json) <= 16384, c.attributes_json)).label("attributes_json"),
        ).where(c.snapshot_id == snapshot_id, c.node_id.in_(ids)))

    def machine_facts(self, snapshot_id, granted):
        if not granted:
            return []
        # All keys here already have a verified endpoint and program binding.
        # This equality join reads only the published fact IDs; it does not
        # perform an adjacency scan through an unreviewed neighborhood.
        keys = values(
            Column("edge", String), Column("src", String), Column("dst", String), Column("program", String),
        ).data([(e.recordId, e.source, e.target, e.program) for e in granted]).cte("granted_facts")
        e = lineage_edge.c
        fact = select(1).where(
            e.snapshot_id == snapshot_id, e.edge_id == keys.c.edge,
            e.source_node_id == keys.c.src, e.target_node_id == keys.c.dst,
            e.source_record_id == keys.c.program, e.kind_code == BUSINESS_FACT_KIND,
            e.evidence_type == BUSINESS_PROGRAM_EVIDENCE,
        )
        return self._db.fetch_rows(select(keys.c.edge.label("edge_id")).where(fact.exists()))

    def counts(self, snapshot_id: str) -> tuple[int, int]:
        node_rows = self._db.fetch_rows(
            select(func.count().label("row_count")).select_from(lineage_node).where(
                lineage_node.c.snapshot_id == snapshot_id
            )
        )
        edge_rows = self._db.fetch_rows(
            select(func.count().label("row_count")).select_from(lineage_edge).where(
                lineage_edge.c.snapshot_id == snapshot_id
            )
        )
        return (
            int(node_rows[0]["row_count"] if node_rows else 0),
            int(edge_rows[0]["row_count"] if edge_rows else 0),
        )

    def default_root_id(self, snapshot_id: str) -> str | None:
        """Choose a deterministic table-first root without loading the graph.

        The historical ranking was one ``ORDER BY`` over every node with two
        correlated ``EXISTS`` probes per node; GaussDB/DWS executed that shape
        as ~17k nodes x 2 edge lookups and took ~67s on a 45k-edge snapshot.

        Candidates are now evaluated by bounded portable SQL in the same
        product priority order, short-circuiting on the first hit:

        1. connected table (has incoming and outgoing edges)
        2. any table
        3. connected node
        4. any node

        Connectivity is derived once per candidate query as two ``DISTINCT``
        edge-endpoint sets, so the snapshot's edges are scanned set-wise
        instead of probing edges per node. Layer ranking and node_id ordering
        are unchanged, and no query materializes the full snapshot.
        """
        node = lineage_node
        layer_rank = _layer_rank_expression(node)
        incoming_ids = (
            select(lineage_edge.c.target_node_id.label("node_id"))
            .where(lineage_edge.c.snapshot_id == snapshot_id)
            .distinct()
            .subquery("lineage_incoming_ids")
        )
        outgoing_ids = (
            select(lineage_edge.c.source_node_id.label("node_id"))
            .where(lineage_edge.c.snapshot_id == snapshot_id)
            .distinct()
            .subquery("lineage_outgoing_ids")
        )

        def connected_candidates(kind: str | None):
            statement = (
                select(node.c.node_id)
                .select_from(
                    incoming_ids.join(
                        outgoing_ids,
                        outgoing_ids.c.node_id == incoming_ids.c.node_id,
                    ).join(
                        node,
                        and_(
                            node.c.snapshot_id == snapshot_id,
                            node.c.node_id == incoming_ids.c.node_id,
                        ),
                    )
                )
                .order_by(layer_rank, node.c.node_id)
                .limit(1)
            )
            if kind is not None:
                statement = statement.where(node.c.kind_code == kind)
            return statement

        def ranked_candidates(kind: str | None):
            statement = (
                select(node.c.node_id)
                .where(node.c.snapshot_id == snapshot_id)
                .order_by(layer_rank, node.c.node_id)
                .limit(1)
            )
            if kind is not None:
                statement = statement.where(node.c.kind_code == kind)
            return statement

        candidates = (
            connected_candidates("table"),
            ranked_candidates("table"),
            connected_candidates(None),
            ranked_candidates(None),
        )
        for statement in candidates:
            rows = self._db.fetch_rows(statement)
            if rows:
                return rows[0]["node_id"]
        return None

    def search_nodes(
        self,
        snapshot_id: str,
        name_pattern: str,
        limit: int,
        *,
        exact_name: str | None = None,
        namespace_pattern: str | None = None,
        exact_namespace: str | None = None,
        exact_qualified_name: str | None = None,
    ) -> list[dict]:
        node_name = func.lower(lineage_node.c.node_name)
        namespace_name = func.lower(func.coalesce(lineage_node.c.namespace_name, ""))
        kind = lineage_node.c.kind_code
        predicates = [
            lineage_node.c.snapshot_id == snapshot_id,
            node_name.like(name_pattern, escape=LINEAGE_LIKE_ESCAPE_CHAR),
        ]

        if namespace_pattern is not None:
            # A qualified search is a business namespace + table-name lookup.
            # Do not compare against DAP's physical storage schema or task namespace.
            predicates.extend(
                (
                    kind == "table",
                    namespace_name.like(
                        namespace_pattern, escape=LINEAGE_LIKE_ESCAPE_CHAR
                    ),
                )
            )
            exact_node_name = or_(
                exact_name is not None and node_name == exact_name,
                exact_qualified_name is not None and node_name == exact_qualified_name,
            )
            exact_match = and_(
                exact_node_name,
                exact_namespace is not None and namespace_name == exact_namespace,
            )
            match_rank = case((exact_match, 0), else_=1)
        else:
            predicates.append(kind.in_(("table", "task")))
            qualified_exact_pattern = (
                f"%.{escape_like_operand(exact_name)}"
                if exact_name is not None
                else None
            )
            exact_table_name = or_(
                exact_name is not None and node_name == exact_name,
                qualified_exact_pattern is not None
                and node_name.like(
                    qualified_exact_pattern, escape=LINEAGE_LIKE_ESCAPE_CHAR
                ),
            )
            exact_table = and_(kind == "table", exact_table_name)
            exact_task = and_(
                kind == "task",
                exact_name is not None and node_name == exact_name,
            )
            match_rank = case(
                (exact_table, 0),
                (exact_task, 1),
                (kind == "table", 2),
                else_=3,
            )

        return self._db.fetch_rows(
            select(*_NODE_COLUMNS)
            .where(*predicates)
            .order_by(match_rank, namespace_name, node_name, lineage_node.c.node_id)
            .limit(limit)
        )

    def node(self, snapshot_id: str, node_id: str) -> dict | None:
        rows = self._db.fetch_rows(
            select(*_NODE_COLUMNS)
            .where(
                lineage_node.c.snapshot_id == snapshot_id,
                lineage_node.c.node_id == node_id,
            )
            .limit(1)
        )
        return rows[0] if rows else None

    def tables_by_id(self, snapshot_id: str, node_ids: tuple[str, ...]) -> list[dict]:
        return self._db.fetch_rows(
            select(*_NODE_COLUMNS).where(
                lineage_node.c.snapshot_id == snapshot_id,
                lineage_node.c.kind_code == "table",
                lineage_node.c.node_id.in_(node_ids),
            )
        )

    def adjacent(self, snapshot_id: str, node_ids: list[str], direction: str, limit: int, *, view: str = "detail") -> list[dict]:
        """Fetch one bounded adjacency batch plus the opposite endpoint node."""
        if not node_ids or limit <= 0:
            return []
        neighbor = lineage_node.alias("lineage_neighbor")
        if direction == "downstream":
            endpoint_column = lineage_edge.c.target_node_id
            condition = lineage_edge.c.source_node_id.in_(node_ids)
        elif direction == "upstream":
            endpoint_column = lineage_edge.c.source_node_id
            condition = lineage_edge.c.target_node_id.in_(node_ids)
        else:
            raise ValueError("direction must be upstream or downstream")
        join_condition = and_(
            neighbor.c.snapshot_id == lineage_edge.c.snapshot_id,
            neighbor.c.node_id == endpoint_column,
        )
        columns = [column.label(f"edge_{column.name}") for column in _EDGE_COLUMNS]
        columns.extend(
            (
                neighbor.c.node_id.label("node_id"),
                neighbor.c.kind_code.label("node_kind_code"),
                neighbor.c.node_name.label("node_name"),
                neighbor.c.display_name.label("node_display_name"),
                neighbor.c.namespace_name.label("node_namespace_name"),
                neighbor.c.attributes_json.label("node_attributes_json"),
            )
        )
        statement = (
            select(*columns)
            .select_from(lineage_edge.join(neighbor, join_condition))
            .where(lineage_edge.c.snapshot_id == snapshot_id, condition)
            .order_by(lineage_edge.c.edge_id)
            .limit(limit)
        )
        if view in {"table", "impact"}:
            program = lineage_node.alias("fact_program")
            statement = (statement.join(program, and_(
                program.c.snapshot_id == lineage_edge.c.snapshot_id,
                program.c.node_id == lineage_edge.c.source_record_id,
                program.c.kind_code == "task",
            )).where(lineage_edge.c.kind_code == BUSINESS_FACT_KIND,
                     lineage_edge.c.evidence_type == BUSINESS_PROGRAM_EVIDENCE,
                     neighbor.c.kind_code == "table")
                .add_columns(program.c.node_id.label("program_id"), program.c.node_name.label("program_name")))
            if view == "impact":
                # Stream the source index up to the row budget. Sorting a high-fanout
                # neighborhood by fact ID before LIMIT would read every program.
                statement = statement.order_by(None).order_by(lineage_edge.c.source_node_id, lineage_edge.c.edge_id).add_columns(
                    program.c.attributes_json.label("program_attributes_json"))
        else:
            statement = statement.where(lineage_edge.c.kind_code != BUSINESS_FACT_KIND)
        return self._db.fetch_rows(statement)


__all__ = ["LINEAGE_LIKE_ESCAPE_CHAR", "LineageDatabaseReader", "escape_like_operand"]
