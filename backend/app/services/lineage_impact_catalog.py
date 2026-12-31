"""Read registered consumption in the same DAP transaction as the fact traversal."""

from collections import defaultdict
from urllib.parse import quote

from sqlalchemy import and_, exists, func, select

from ..db.tables import (
    api_asset,
    api_relation,
    asset_field,
    asset_table,
    indicator_item,
    indicator_source,
    lineage_edge,
    lineage_node,
    menu_table,
    push_job,
    push_system,
    report_asset,
)
from .lineage_database_reader import LineageDatabaseReader
from .lineage_service import _decode_json

KIND_ACCESS = {
    "table": ("dwm", "asset:read"),
    "indicator": ("indicator", "indicator:read"),
    "report": ("report", "report:read"),
    "api": ("apiAsset", "api_asset:read"),
    # Public job catalog and job fields share the catalog read boundary.
    # Restricted push system connection details are a separate endpoint.
    "push": ("push", "lineage:read"),
}
CONSUMERS = ("indicator", "report", "push", "api")


def _catalog_segment(code: str) -> str:
    """Reserve the literal new path for creation, as in the portal router."""
    return "%6Eew" if code == "new" else quote(code, safe="")


class ImpactReader(LineageDatabaseReader):
    def visible_kinds(self, permissions, admin):
        mod = menu_table.c
        stmt = select(mod.menu_code).where(mod.is_active == "Y")
        if not admin:
            stmt = stmt.where(mod.admin_only == "N")
        enabled = {row["menu_code"] for row in self._db.fetch_rows(stmt)}
        if "lineage" not in enabled or "lineage:read" not in permissions:
            return set()
        return {
            kind
            for kind, (module, perm) in KIND_ACCESS.items()
            if module in enabled and perm in permissions
        }

    def table_bindings(self, nodes, source_key):
        """An explicit local PK, or an external identity owned by this import source."""
        c = asset_table.c
        bindings = {}
        ids = {
            n["attributes"].get("assetId") for n in nodes if type(n["attributes"].get("assetId")) is int
        }
        cols = (
            c.asset_id,
            c.table_name,
            c.table_cn_name,
            c.schema_name,
            c.source_key,
            c.external_id,
            c.layer_code,
        )
        rows = (
            self._db.fetch_rows(select(*cols).where(c.is_deleted == "N", c.asset_id.in_(ids)))
            if ids
            else []
        )
        by_pk = {r["asset_id"]: r for r in rows}
        external = {}
        if source_key:
            rows = self._db.fetch_rows(
                select(*cols).where(
                    c.is_deleted == "N",
                    c.source_key == source_key,
                    c.asset_type == "table",
                    c.external_id.in_([n["id"] for n in nodes]),
                )
            )
            external = {r["external_id"]: r for r in rows}
        for node in nodes:
            ident = node["attributes"].get("assetId")
            row = by_pk.get(ident) if type(ident) is int else external.get(node["id"])
            if not row or (row["source_key"] and row["source_key"] != source_key):
                continue
            name, schema = row["table_name"], row["schema_name"]
            if node.get("schema") != schema or node["name"] not in (name, f"{schema}.{name}"):
                continue
            bindings[node["id"]] = row
        return bindings

    def indicators(self, asset_ids, limit):
        i, s, f = indicator_item.c, indicator_source.c, asset_field.c
        # Active multi-source rows supersede the legacy single-source columns.
        active = and_(s.indicator_pk == i.indicator_pk, s.is_deleted == "N")

        def live_field(field_id, owner):
            return field_id.is_(None) | exists(
                select(f.field_id).where(
                    f.field_id == field_id, f.asset_id == owner, f.is_deleted == "N"
                )
            )

        current = (
            select(
                s.source_asset_id.label("asset_id"),
                i.indicator_id,
                i.indicator_name,
                s.source_pk.label("ref"),
            )
            .select_from(indicator_source.join(indicator_item, active))
            .where(
                i.is_deleted == "N",
                s.source_asset_id.in_(asset_ids),
                live_field(s.source_field_id, s.source_asset_id),
            )
        )
        legacy = select(i.source_asset_id, i.indicator_id, i.indicator_name, i.indicator_pk).where(
            i.is_deleted == "N",
            i.source_asset_id.in_(asset_ids),
            ~exists(select(s.source_pk).where(active)),
            live_field(i.result_field_id, i.source_asset_id),
        )
        # Relation kind disambiguates legacy PKs from source PKs.
        for kind, stmt in (("indicator_source", current), ("indicator_legacy_source", legacy)):
            yield kind, self._db.fetch_rows(stmt.order_by(i.indicator_id).limit(limit))

    def reports(self, limit):
        r = report_asset.c
        return self._db.fetch_rows(
            select(
                r.report_pk,
                r.report_code,
                r.report_name,
                r.related_tables_json,
                r.related_indicators_json,
            )
            .where(r.is_deleted == "N")
            .order_by(r.report_pk)
            .limit(limit)
        )

    def apis(self, names, limit):
        a, r = api_asset.c, api_relation.c
        # The API registry stores table codes without a schema. A collision anywhere
        # in the active catalog makes this registration ambiguous.
        other = asset_table.alias("other_table")
        duplicate = exists(
            select(other.c.table_name)
            .where(other.c.table_name == r.target_code, other.c.is_deleted == "N")
            .group_by(other.c.table_name)
            .having(func.count() > 1)
        )
        return self._db.fetch_rows(
            select(a.api_code, a.api_name, r.relation_pk, r.target_code)
            .select_from(api_relation.join(api_asset, a.api_code == r.api_code))
            .where(a.is_deleted == "N", r.relation_type == "table", r.target_code.in_(names), ~duplicate)
            .order_by(r.relation_pk)
            .limit(limit)
        )

    def registrations(self, snapshot_id, table_ids, relation, target_kind, limit):
        e, n = lineage_edge.c, lineage_node.c
        return self._db.fetch_rows(
            select(e.edge_id, e.source_node_id, n.attributes_json)
            .select_from(
                lineage_edge.join(
                    lineage_node, and_(n.snapshot_id == e.snapshot_id, n.node_id == e.target_node_id)
                )
            )
            .where(
                e.snapshot_id == snapshot_id,
                e.source_node_id.in_(table_ids),
                e.kind_code == relation,
                n.kind_code == target_kind,
            )
            .order_by(e.source_node_id, e.edge_id)
            .limit(limit)
        )

    def indicator_catalog(self, codes, limit):
        i = indicator_item.c
        return self._db.fetch_rows(
            select(i.indicator_id, i.indicator_name)
            .where(i.is_deleted == "N", i.indicator_id.in_(codes))
            .order_by(i.indicator_id)
            .limit(limit)
        )

    def corroborated_tables(self, indicator_ids, limit):
        # An explicit snapshot registration and the same indicator's registered
        # catalog source must independently identify this physical table.
        t, i, s = asset_table.c, indicator_item.c, indicator_source.c
        return self._db.fetch_rows(
            select(
                i.indicator_id,
                t.asset_id,
                t.table_name,
                t.table_cn_name,
                t.schema_name,
                t.source_key,
                t.layer_code,
            )
            .select_from(
                indicator_item.join(indicator_source, s.indicator_pk == i.indicator_pk).join(
                    asset_table, t.asset_id == s.source_asset_id
                )
            )
            .where(
                i.indicator_id.in_(indicator_ids),
                i.is_deleted == "N",
                s.is_deleted == "N",
                t.is_deleted == "N",
                s.source_field_id.is_(None)
                | exists(
                    select(asset_field.c.field_id).where(
                        asset_field.c.field_id == s.source_field_id,
                        asset_field.c.asset_id == t.asset_id,
                        asset_field.c.is_deleted == "N",
                    )
                ),
            )
            .distinct()
            .order_by(i.indicator_id, t.asset_id)
            .limit(limit)
        )

    def push_jobs(self, codes, limit):
        j, s = push_job.c, push_system.c
        return self._db.fetch_rows(
            select(j.job_id, j.job_code, j.job_name, s.system_code)
            .select_from(push_job.join(push_system, s.system_id == j.system_id))
            .where(j.is_deleted == "N", s.is_deleted == "N", j.job_code.in_(codes))
            .order_by(j.job_id)
            .limit(limit)
        )


def catalog_relations(reader, snapshot, nodes, visible, budget):
    """Return bounded candidate relations. Only visible kinds can become intermediate nodes."""
    scoped = [
        n
        for n in nodes
        if all(
            isinstance(n["attributes"].get(k), str) and n["attributes"][k].strip()
            for k in ("environment", "sourceProfile")
        )
    ]
    bindings = reader.table_bindings(scoped, snapshot.get("source_key")) if scoped else {}
    candidates = []
    reasons = set()
    status = {k: ("restricted" if k not in visible else "unbound") for k in CONSUMERS}

    def bounded(rows, kind):
        if len(rows) > budget:
            reasons.add("catalogBudget")
            status[kind] = "partial"
        return rows[:budget]

    def add(parent, kind, code, title, relation, ref, detail, *, name=None):
        candidates.append(
            (
                parent,
                {
                    "id": f"{kind}/{code}",
                    "kind": kind,
                    "name": code if name is None else name,
                    "title": title,
                    "detail": detail,
                    "layer": None,
                },
                {"kind": relation, "id": str(ref)},
            )
        )

    node_map = {node["id"]: node for node in scoped}

    def registrations(kind, edge_type, target_kind):
        if not node_map:
            return
        rows = reader.registrations(
            snapshot["snapshot_id"], list(node_map), edge_type, target_kind, budget + 1
        )
        for edge in bounded(rows, kind):
            target = _decode_json(edge["attributes_json"], {})
            source = node_map[edge["source_node_id"]]["attributes"]
            if all(
                source.get(k) and source[k] == target.get(k) for k in ("environment", "sourceProfile")
            ):
                yield edge, target

    indicators = set()
    if "indicator" in visible:
        refs = defaultdict(list)
        for edge, target in registrations("indicator", "indicator", "indicator"):
            if isinstance(target.get("indicatorId"), str):
                refs[target["indicatorId"]].append(edge)
        if refs:
            for row in bounded(reader.indicator_catalog(list(refs), budget + 1), "indicator"):
                code = row["indicator_id"]
                indicators.add(code)
                for edge in refs[code]:
                    add(
                        "table/" + edge["source_node_id"],
                        "indicator",
                        code,
                        row["indicator_name"],
                        "snapshot_indicator",
                        edge["edge_id"],
                        "/indicator-maintenance/" + _catalog_segment(code),
                    )
            confirmed = defaultdict(dict)
            sources = reader.corroborated_tables(list(indicators), budget + 1)
            if len(sources) <= budget:
                for row in sources:
                    for edge in refs[row["indicator_id"]]:
                        node = node_map[edge["source_node_id"]]
                        if (
                            "assetId" not in node["attributes"]
                            and node.get("schema") == row["schema_name"]
                            and node["id"] == node["name"] == row["table_name"]
                            and row["source_key"] in (None, snapshot.get("source_key"))
                        ):
                            confirmed[node["id"]][row["asset_id"]] = row
                for ident, matches in confirmed.items():
                    if len(matches) == 1 and ident not in bindings:
                        bindings[ident] = next(iter(matches.values()))
            else:
                bounded(sources, "indicator")
            if indicators and status["indicator"] == "unbound":
                status["indicator"] = "observed"
    by_asset = defaultdict(list)
    by_name = defaultdict(list)
    for node_id, row in bindings.items():
        by_asset[row["asset_id"]].append("table/" + node_id)
        by_name[row["table_name"]].append("table/" + node_id)

    if bindings:
        for kind in ("api", "indicator", "report"):
            if kind in visible and status[kind] != "partial":
                status[kind] = "registered" if len(bindings) == len(nodes) else "partial"
    if bindings and "indicator" in visible:
        for relation, rows in reader.indicators(list(by_asset), budget + 1):
            for row in bounded(rows, "indicator"):
                code = row["indicator_id"]
                indicators.add(code)
                for parent in by_asset[row["asset_id"]]:
                    add(
                        parent,
                        "indicator",
                        code,
                        row["indicator_name"],
                        relation,
                        row["ref"],
                        "/indicator-maintenance/" + _catalog_segment(code),
                    )
    if bindings and "api" in visible:
        for row in bounded(reader.apis(list(by_name), budget + 1), "api"):
            code = row["api_code"]
            for parent in by_name[row["target_code"]]:
                add(
                    parent,
                    "api",
                    code,
                    row["api_name"],
                    "api_table_registration",
                    row["relation_pk"],
                    "/api-assets/" + quote(code, safe=""),
                )
    # An unread source indicator may be the only predecessor of a report.
    if "report" in visible and status["indicator"] == "partial":
        status["report"] = "partial"
    if (bindings or indicators) and "report" in visible:
        if "indicator" not in visible:
            status["report"] = "partial"
        if indicators and status["report"] == "unbound":
            status["report"] = "partial"
        for row in bounded(reader.reports(budget + 1), "report"):
            code = row["report_code"]
            detail = "/report-assets/" + _catalog_segment(code)
            for ref in _decode_json(row["related_tables_json"], []):
                ident = ref.get("assetId") if isinstance(ref, dict) else None
                if str(ident).isdigit():
                    for parent in by_asset.get(int(ident), ()):
                        add(
                            parent,
                            "report",
                            code,
                            row["report_name"],
                            "report_table",
                            f"{row['report_pk']}/{ident}",
                            detail,
                        )
            if "indicator" in visible:
                for ref in _decode_json(row["related_indicators_json"], []):
                    ident = ref.get("indicatorId") if isinstance(ref, dict) else None
                    if isinstance(ident, str) and ident in indicators:
                        add(
                            "indicator/" + ident,
                            "report",
                            code,
                            row["report_name"],
                            "report_indicator",
                            f"{row['report_pk']}/{ident}",
                            detail,
                        )
    if "push" in visible:
        refs = defaultdict(list)
        for edge, target in registrations("push", "push", "push_job"):
            if isinstance(target.get("jobCode"), str):
                refs[target["jobCode"]].append((edge, target.get("systemCode")))
        if refs:
            jobs = defaultdict(list)
            rows = reader.push_jobs(list(refs), budget + 1)
            # A truncated lookup cannot establish uniqueness.
            if len(rows) <= budget:
                for row in rows:
                    jobs[row["job_code"]].append(row)
                for code, edges in refs.items():
                    for edge, system in edges:
                        matches = [j for j in jobs[code] if not system or j["system_code"] == system]
                        if len(matches) == 1:
                            job = matches[0]
                            detail = (
                                "/push/"
                                + quote(job["system_code"], safe="")
                                + "/"
                                + quote(code, safe="")
                            )
                            add(
                                "table/" + edge["source_node_id"],
                                "push",
                                str(job["job_id"]),
                                job["job_name"],
                                "push_registration",
                                edge["edge_id"],
                                detail,
                                name=code,
                            )
                            if status["push"] != "partial":
                                status["push"] = "observed"
            else:
                bounded(rows, "push")
    return bindings, candidates, status, reasons
