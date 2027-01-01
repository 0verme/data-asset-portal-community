"""Resolve live evidence only for the requested sources and visible relation bodies."""

from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
from itertools import chain, groupby
import json

from sqlalchemy import String, and_, case, false, func, or_, select, type_coerce

from ..contracts import metadata_ingestion as lineage
from ..contracts.reconciliation import digest, instant
from ..db.code_ownership import ExactCode
from ..db.lineage_time import publication_time
from ..db.reconciliation_v1 import batch
from ..db.reference_directory import AsciiDirectoryKey, pair
from ..db.tables import asset_table, lineage_edge, lineage_node, lineage_snapshot
from .reference_candidate_index import CLASSIFIER, db


def source_name(record):
    return record["source_schema"] + "." + record["source_name"]


def _target_name(record):
    return record["target_schema"] + "." + record["target_name"]


_IDENTITY = (
    "asset_id", "source_key", "catalog_name", "database_name", "schema_name", "table_name",
    "asset_type", "external_id", "qualified_name",
)


def _assets(config, names):
    """One entry per unambiguous physical identity. A binding cannot break ties."""
    t = asset_table.c
    conditions = [
        t.source_key == config.sourceKey, t.asset_type == "table",
        t.catalog_name == config.catalog, t.database_name == config.database,
        t.is_deleted == "N", t.external_id.is_not(None),
    ]
    columns = [t[k] for k in _IDENTITY]
    # A Turkish locale can uppercase ASCII i to a non-ASCII dotted I.
    # Fold i first so the database filter never drops a Python match.
    def physical_name(column):
        return func.upper(func.replace(column, "i", "I"))

    table, schema = physical_name(t.table_name), physical_name(t.schema_name)
    if isinstance(names, set):
        if not names:
            return {}
        by_schema = defaultdict(list)
        for key in sorted(names):
            namespace, local = key.split(".")
            by_schema[namespace].append(local)
        statement = select(*columns).where(or_(*(
            and_(schema == namespace, table.in_(local)) for namespace, local in by_schema.items()
        )))
    else:
        statement = select(*columns).select_from(names.join(
            asset_table, and_(names.c.tab == table, names.c.sch == schema),
        ))
    assets = {}
    for row in db.fetch_rows(statement.where(*conditions)):
        if (
            (row["source_key"], row["catalog_name"], row["database_name"])
            != (config.sourceKey, config.catalog, config.database)
            or row["asset_type"] != "table" or not row["external_id"]
            or not row["schema_name"].isascii() or not row["table_name"].isascii()
        ):
            continue
        name = f"{row['schema_name']}.{row['table_name']}".upper()
        if name in assets:
            assets[name] = None
        else:
            assets[name] = (row["asset_id"], digest([row[k] for k in _IDENTITY]))
    return assets


def _resolve(assets, name, bound=None):
    if name in assets and assets[name] is None:
        return None, None, "AMBIGUOUS_ASSET"
    value = assets.get(name)
    if value is None or (bound is not None and value[0] != bound):
        return None, None, "ASSET_UNAVAILABLE"
    return *value, None


class _Summary:
    def __init__(self, record, identity):
        self.record = record
        self.asset, self.physical_hash, self.issue = identity
        self.matches_binding = record["has_unbound"] == "Y"
        self.ready = False
        self._revision = hashlib.sha256(b"[")

    def include(self, r, target_hash, programs):
        # Same canonical list and order as the original evidence_revision.
        if self.ready:
            self._revision.update(b",")
        self.ready = True
        entry = [
            r["relation_id"], r["sql_batch"], r["schedule_batch"], r["sql_observed"], r["schedule_observed"],
            self.physical_hash, target_hash, r["snapshot_id"], [p["factId"] for p in programs],
        ]
        self._revision.update(json.dumps(entry, ensure_ascii=False, separators=(",", ":")).encode())

    def candidate(self, previous):
        value = self._revision.copy()
        value.update(b"]")
        revision = value.hexdigest()
        if previous is None:
            state = "PENDING"
        elif not previous["classification"]:
            state = "REVOKED"
        else:
            state = "CONFIRMED" if revision == previous["evidence_revision"] else "NEEDS_REVIEW"
        return dict(
            key=self.record["candidate_key"], sourceTable=source_name(self.record),
            relationCount=self.record["relation_count"],
            sourceAssetId=self.asset if self.matches_binding else None,
            classification=previous["classification"] if previous else None,
            version=previous["version"] if previous else 0,
            reviewState=state, canConfirm=self.ready, evidenceRevision=revision,
        )


def _sources(config, records):
    assets = _assets(config, {source_name(r) for r in records if r["relation_count"]})
    summaries = {
        r["candidate_key"]: _Summary(r, _resolve(assets, source_name(r)))
        for r in records
    }
    # sourceAssetId is defined even for conflicts or expired evidence.
    # Only fully bound sources need an existence check against the selected pairs.
    needed = {
        key: item.asset for key, item in summaries.items()
        if item.asset is not None and not item.matches_binding and item.record["relation_count"]
    }
    if needed:
        p = pair.c
        matches = db.fetch_rows(
            select(p.candidate_key, p.source_binding)
            .where(p.candidate_key.in_(list(needed)), p.source_binding.in_(list(needed.values()))).distinct()
        )
        for match in matches:
            key = match["candidate_key"]
            if match["source_binding"] == needed[key]:
                summaries[key].matches_binding = True
    return summaries


def _snapshot_match():
    s, p = lineage_snapshot.c, pair.c
    collector, version = lineage.PAIRED_TOOLKIT_COLLECTOR
    return and_(
        s.snapshot_id == AsciiDirectoryKey(p.snapshot_id),
        ExactCode(s.snapshot_id) == ExactCode(p.snapshot_id),
        s.generator_name == collector, s.generator_version == version,
    )


def _source_issue(summary, record):
    if summary.issue:
        return summary.issue
    if record["source_binding"] is not None and record["source_binding"] != summary.asset:
        return "ASSET_UNAVAILABLE"
    return None


def _state(record, src, dst, error, earliest, now):
    if record["has_conflict"] == "Y":
        return "CONFLICT"
    if src or dst:
        return src or dst
    if error:
        return "UNAVAILABLE"
    if not all(earliest <= record[k] <= now for k in ("sql_observed", "schedule_observed")):
        return "EXPIRED"
    return None


# MySQL may estimate a single row for a new snapshot even just after
# loading thousands of edges. Suggest the two-endpoint lookup. An older
# optimizer or a site with an equivalent differently named index can
# disregard the hint without a schema dependency.
_PAIR_HINT = "/*+ JOIN_INDEX(p_lineage_edge idx_p_lineage_edge_pair) */"


def _edge_match():
    p, edge = pair.c, lineage_edge.c
    return [
        and_(a == AsciiDirectoryKey(b), ExactCode(a) == ExactCode(b)) for a, b in (
            (edge.snapshot_id, p.snapshot_id), (edge.source_node_id, p.source_node_id),
            (edge.target_node_id, p.target_node_id),
        )
    ] + [
        edge.kind_code == lineage.BUSINESS_FACT_KIND,
        edge.evidence_type == lineage.BUSINESS_PROGRAM_EVIDENCE,
    ]


def _fact_rows(where, visible, display):
    p, edge = pair.c, lineage_edge.c
    task = lineage_node.alias("reference_program")
    projection = (
        case((visible, task.c.node_name)).label("program_name"),
    ) if display else ()
    return (
        select(
            p.candidate_key, p.position_no, p.relation_id, p.batch_key, p.snapshot_id,
            p.target_schema, p.target_name, p.sql_batch, p.schedule_batch,
            p.sql_observed, p.schedule_observed, p.source_binding, p.target_binding,
            p.program_count, p.fact_count, p.has_conflict,
            type_coerce(publication_time(lineage_snapshot), String).label("generated_at"),
            edge.edge_id, task.c.node_id, *projection,
        )
        # Drive from the requested pairs. On MySQL a single snapshot can
        # otherwise make the planner rescan a wide source once per edge.
        .prefix_with(_PAIR_HINT, "STRAIGHT_JOIN", dialect="mysql")
        .select_from(
            pair.join(lineage_snapshot, _snapshot_match()).join(lineage_edge, and_(*_edge_match()))
            .join(task, and_(task.c.snapshot_id == edge.snapshot_id, task.c.node_id == edge.source_record_id))
        )
        .where(
            where, p.program_count == p.fact_count, p.fact_count > 0,
            task.c.kind_code == "task",
        )
        # Each pair belongs to one program snapshot. Keep that grouping
        # explicit so SQLite seeks by both endpoints before sorting facts;
        # ordering by edge ID alone favors scanning every sibling edge.
        .order_by(p.candidate_key, p.position_no, task.c.snapshot_id, edge.edge_id)
    )


def _programs(first, group, *, display):
    stamp = first["generated_at"]
    if isinstance(stamp, str):
        stamp = datetime.fromisoformat(stamp)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    if instant(stamp.isoformat()) != first["sql_observed"]:
        return []
    programs = []
    seen = set()
    for item in chain((first,), group):
        program = item["node_id"]
        if program in seen or len(programs) >= first["fact_count"]:
            return []
        seen.add(program)
        result = dict(programId=program, factId=item["edge_id"])
        if display:
            result["programName"] = item["program_name"]
        programs.append(result)
    return programs if len(programs) == first["fact_count"] else []


def _detail(record, summary, targets, error, earliest, now):
    pub = json.loads(record["header_json"])
    name = _target_name(record)
    src_issue = _source_issue(summary, record)
    target_id, physical, dst_issue = _resolve(targets, name, record["target_binding"])
    state = _state(record, src_issue, dst_issue, error, earliest, now)
    return dict(
        batchKey=record["batch_key"], publicationId=pub["publication_id"], publicationHash=record["content_hash"],
        rowsSha256=pub["rows_sha256"], relationId=record["relation_id"],
        sourceAssetId=summary.asset if not src_issue else None, targetAssetId=target_id,
        sourcePhysicalHash=summary.physical_hash if not src_issue else None, targetPhysicalHash=physical,
        targetTable=name, coverage=pub["coverage"], sql=pub["sql_snapshot"], schedule=pub["schedule_snapshot"],
        classifier=CLASSIFIER, rawStatus="SQL_ONLY", finalStatus="SUPPRESSED",
        reason="NO_INTERNAL_PROGRAM", sqlProgramCount=record["program_count"], sqlFactCount=record["fact_count"],
        state=state or "UNPAIRED", snapshotId=None, programs=[],
    )


def _for_review(record, summary, target_id, target_hash, programs):
    return dict(
        batchKey=record["batch_key"], relationId=record["relation_id"], sourceAssetId=summary.asset,
        targetAssetId=target_id, sourcePhysicalHash=summary.physical_hash, targetPhysicalHash=target_hash,
        targetTable=_target_name(record), state="READY", snapshotId=record["snapshot_id"], programs=programs,
    )


def evaluate(config, records, error, *, window=None, confirm=False):
    """Read one page of sources, or one source and its requested relation interval."""
    at = datetime.now(timezone.utc)
    earliest = (at - timedelta(hours=config.maxAgeHours)).isoformat(timespec="microseconds")
    now = at.isoformat(timespec="microseconds")
    summaries = _sources(config, records)
    p = pair.c
    available = [key for key, item in summaries.items() if (
        item.asset is not None and item.matches_binding and item.record["relation_count"]
    )]
    display = window is not None
    if (error or not available) and not display:
        return summaries, []

    visible = p.position_no.between(*window) if display else false()
    plausible = false()
    if available and not error:
        plausible = and_(
            p.candidate_key.in_(available), p.has_conflict == "N",
            p.program_count == p.fact_count, p.fact_count > 0,
            p.sql_observed.between(earliest, now), p.schedule_observed.between(earliest, now),
        )
    # Even a visible expired or conflicting observation can display its
    # historical program attribution. Non-visible ones never affect the hash.
    where = and_(p.candidate_key.in_(list(summaries)), p.scope_key == records[0]["scope_key"])
    table, schema = func.upper(p.target_name), func.upper(p.target_schema)
    # A paired snapshot may contain only unrelated facts. Resolve non-visible
    # targets only if a fact actually connects the two endpoints.
    connected = (
        select(lineage_edge.c.edge_id)
        .prefix_with(_PAIR_HINT, dialect="mysql")
        .where(*_edge_match()).correlate(pair).exists()
    )
    names = (
        select(table.label("tab"), schema.label("sch"))
        .select_from(pair.outerjoin(lineage_snapshot, _snapshot_match()))
        .where(where, or_(visible, and_(plausible, lineage_snapshot.c.snapshot_id.is_not(None), connected)))
        .group_by(table, schema).subquery()
    )
    targets = _assets(config, names)
    shown = {}
    if display:
        for entry in db.fetch_rows(
            select(pair, batch.c.content_hash, batch.c.header_json)
            .select_from(pair.join(batch, batch.c.batch_key == AsciiDirectoryKey(p.batch_key)))
            .where(where, visible).order_by(p.position_no)
        ):
            shown[entry["position_no"]] = _detail(
                entry, summaries[entry["candidate_key"]], targets, error, earliest, now,
            )

    ready = []
    facts = _fact_rows(and_(where, or_(visible, plausible)), visible, display)
    with closing(db.iter_row_batches(facts, 256)) as batches:
        ordered = chain.from_iterable(batches)
        for (key, number), rows in groupby(ordered, lambda r: (r["candidate_key"], r["position_no"])):
            first = next(rows)
            summary, name = summaries[key], _target_name(first)
            target_id, target_hash, dst = _resolve(targets, name, first["target_binding"])
            state = _state(first, _source_issue(summary, first), dst, error, earliest, now)
            if state and number not in shown:
                continue
            programs = _programs(first, rows, display=number in shown)
            if not programs:
                continue
            if number in shown:
                shown[number].update(snapshotId=first["snapshot_id"], programs=programs, state=state or "READY")
            if not state:
                summary.include(first, target_hash, programs)
                if confirm:
                    ready.append(_for_review(first, summary, target_id, target_hash, programs))
    return summaries, ready if confirm else list(shown.values())
