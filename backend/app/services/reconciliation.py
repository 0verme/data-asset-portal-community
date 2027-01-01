"""Read/write immutable comparison publications in the application metadata database."""

from contextlib import contextmanager
from dataclasses import dataclass
import json
from urllib.parse import quote

from sqlalchemy import case, func, select

from ..application.errors import ApplicationError, PermissionDeniedError
from ..contracts.reconciliation import Publication, digest, instant
from ..db.facade import database_transaction
from ..db.reconciliation_v1 import batch, row, target
from ..db.service import CoreAccess
from ..db.tables import asset_table
from .lineage_impact_catalog import ImpactReader
from .reference_candidate_index import admit, read_scope


class Unavailable(ApplicationError):
    code = "RECONCILIATION_UNAVAILABLE"
    status_code = 503


class Conflict(ApplicationError):
    code = "RECONCILIATION_BATCH_CONFLICT"
    status_code = 409


class Changed(Conflict):
    code = "RECONCILIATION_SNAPSHOT_CHANGED"


class Missing(ApplicationError):
    code = "RECONCILIATION_NOT_FOUND"
    status_code = 404


db = CoreAccess(profile_getter=lambda: None, error_factory=Unavailable)


def _first(statement):
    records = db.fetch_rows(statement.limit(1))
    return records[0] if records else None


def _replay(key, checksum):
    stored = _first(select(batch.c.content_hash).where(batch.c.batch_key == key))
    if stored is None:
        return None
    if stored["content_hash"] != checksum:
        raise Conflict("Publication ID already has different content or access decisions.")
    return {"status": "already_applied", "batch": key}


def publish(publication: Publication, *, transaction=None):
    package = publication.package
    key = digest([package.collector, package.publication_id])
    data = publication.model_dump()
    data["public_relations"].sort()
    for field, identity in (("rows", "relation_id"), ("target_summaries", "target_table")):
        data["package"][field].sort(key=lambda item: item[identity])
    data["package"]["targets"].sort()
    checksum = digest(data)
    public = set(publication.public_relations)
    header = package.model_dump(exclude={"rows", "target_summaries", "targets"})
    header["target_count"] = len(package.target_summaries)
    try:
        with database_transaction(existing=transaction):
            scope_key, config = read_scope(lock=True)
            admitted = config is not None and config.matches(package)
            replay = _replay(key, checksum)
            if replay:
                if admitted:
                    admit(publication, key, scope_key, config)
                return replay
            db.execute(
                batch.insert().values(
                    batch_key=key,
                    generated_at=instant(package.generated_at),
                    content_hash=checksum,
                    catalog_visible="Y" if publication.catalog_visible else "N",
                    header_json=json.dumps(header, separators=(",", ":")),
                )
            )
            db.execute_many(
                target.insert(),
                [
                    dict(
                        batch_key=key,
                        target_table=s.target_table,
                        summary_status=s.status,
                        asset_id=publication.catalog_bindings.get(s.target_table),
                    )
                    for s in package.target_summaries
                ],
            )
            for start in range(0, len(package.rows), 500):
                records = []
                for r in package.rows[start : start + 500]:
                    fields = r.model_dump(
                        include={
                            "relation_id",
                            "target_table",
                            "source_table",
                            "category",
                            "raw_status",
                            "final_status",
                        }
                    )
                    records.append(
                        dict(
                            **fields,
                            batch_key=key,
                            target_schema=r.target_table.split(".")[0],
                            is_public="Y" if r.relation_id in public else "N",
                            evidence_json=r.model_dump_json(
                                include={
                                    "sql_fact_count",
                                    "schedule_fact_count",
                                    "sql_program_count",
                                    "schedule_process_count",
                                    "suppression_reason",
                                }
                            ),
                        )
                    )
                db.execute_many(row.insert(), records)
            if admitted:
                admit(publication, key, scope_key, config)
    except Unavailable:
        if transaction is not None:
            raise
        # The winner may have read the empty slot before the first scope
        # was configured. Verify the replay and admit it together under lock.
        with database_transaction():
            scope_key, config = read_scope(lock=True)
            replay = _replay(key, checksum)
            if replay is None:
                raise
            if config is not None and config.matches(package):
                admit(publication, key, scope_key, config)
            return replay
    return {"status": "published", "batch": key}


@dataclass(frozen=True)
class Access:
    permissions: frozenset[str]
    admin: bool
    profile: str


def _latest():
    return _first(select(batch).order_by(batch.c.generated_at.desc(), batch.c.batch_key.desc()))


@contextmanager
def _read(access: Access, expected=None):
    with database_transaction():
        if access.profile in ("strict", "disabled") or "table" not in ImpactReader(db).visible_kinds(
            access.permissions, access.admin
        ):
            raise PermissionDeniedError("Reconciliation requires table and lineage catalog access.")
        current = _latest()
        if current and not access.admin and current["catalog_visible"] != "Y":
            current = None
        if expected and (not current or current["batch_key"] != expected):
            raise Changed("Reopen the current reconciliation publication.")
        yield current
        if current:
            latest = _latest()
            if latest is None or current["batch_key"] != latest["batch_key"]:
                raise Changed("The reconciliation publication changed during this query.")


def _visible(key, admin):
    clauses = [row.c.batch_key == key]
    if not admin:
        clauses.append(row.c.is_public == "Y")
    return clauses


def overview(access: Access, environment=None, sql_profile=None):
    with _read(access) as current:
        if not current:
            return {"state": "not_connected"}
        key = current["batch_key"]
        header = json.loads(current["header_json"])
        if (environment is not None and environment != header["environment"]) or (
            sql_profile is not None and sql_profile != header["sql_source_profile"]
        ):
            return {"state": "outside_scope"}
        info = dict(
            state="unavailable" if header["error"] else "ready",
            batch=key,
            coverage=header["coverage"],
            visibility="complete" if access.admin else "catalog",
            error=header["error"],
            snapshots=header if access.admin else None,
        )
        if header["error"]:
            return info
        predicates = _visible(key, access.admin)
        counts = db.fetch_rows(
            select(row.c.category, row.c.raw_status, func.count().label("n"))
            .where(*predicates)
            .group_by(row.c.category, row.c.raw_status)
        )
        totals = dict.fromkeys(("MATCH", "SQL_ONLY", "SCHEDULE_ONLY", "SUPPRESSED", "SELF_REFERENCE"), 0)
        for c in counts:
            totals[c["raw_status"] if c["category"] == "NORMAL" else c["category"]] += c["n"]
        if access.admin:
            by_target = db.fetch_rows(
                select(target.c.summary_status, func.count().label("n"))
                .where(target.c.batch_key == key)
                .group_by(target.c.summary_status)
            )
            different = sum(r["n"] for r in by_target if r["summary_status"] == "DIFFERENT")
            consistent = sum(r["n"] for r in by_target if r["summary_status"] == "CONSISTENT")
        else:
            # A target whose other upstreams are private may only be described within this visible set.
            diffs = (
                select(
                    row.c.target_table,
                    func.max(
                        case(((row.c.category == "NORMAL") & (row.c.raw_status != "MATCH"), 1), else_=0)
                    ).label("different"),
                )
                .where(*predicates)
                .group_by(row.c.target_table)
                .subquery()
            )
            count = _first(
                select(func.count().label("n"), func.sum(diffs.c.different).label("d")).select_from(diffs)
            )
            different = int(count["d"] or 0)
            consistent = count["n"] - different
        info["summary"] = dict(
            **totals,
            consistent_targets=consistent,
            different_targets=different,
            sql_actual=totals["MATCH"] + totals["SQL_ONLY"],
            configured=totals["MATCH"] + totals["SCHEDULE_ONLY"],
        )
        return info


def _rows_ready(current):
    if not current or json.loads(current["header_json"])["error"]:
        raise Missing("No verified comparison is available.")


def _target_detail(key, name):
    c = asset_table.c
    query = (
        select(target.c.target_table, c.asset_id, c.table_name, c.table_cn_name, c.schema_name)
        .select_from(target.outerjoin(asset_table, (target.c.asset_id == c.asset_id) & (c.is_deleted == "N")))
        .where(target.c.batch_key == key, target.c.target_table == name)
    )
    match = _first(query)
    if match and match["asset_id"] and name == f"{match['schema_name']}.{match['table_name']}".upper():
        return {
            "name": match["table_cn_name"],
            "identity": name,
            "detail": "/data-warehouse/"
            + quote(match["table_name"], safe="")
            + "?assetId="
            + str(match["asset_id"]),
        }
    return {"name": None, "identity": name, "detail": None}


def list_rows(
    access,
    key,
    *,
    target_search="",
    source_search="",
    schema="",
    target_table=None,
    status="DIFFERENCES",
    page=1,
    size=25,
):
    with _read(access, key) as current:
        _rows_ready(current)
        where = _visible(key, access.admin)
        for column, term in ((row.c.source_table, source_search), (row.c.target_table, target_search)):
            if term:
                where.append(column.contains(term.upper(), autoescape=True))
        if schema:
            where.append(row.c.target_schema == schema.upper())
        if target_table:
            where.append(row.c.target_table == target_table)
        if status in ("SELF_REFERENCE", "SUPPRESSED"):
            where.append(row.c.category == status)
        elif status != "ALL":
            where.append(row.c.category == "NORMAL")
            if status == "DIFFERENCES":
                where.append(row.c.raw_status != "MATCH")
            elif status != "NORMAL":
                where.append(row.c.raw_status == status)
        total = _first(select(func.count().label("n")).select_from(row).where(*where))["n"]
        cols = [
            row.c.relation_id,
            row.c.target_table,
            row.c.source_table,
            row.c.category,
            row.c.raw_status,
            row.c.final_status,
        ]
        items = db.fetch_rows(
            select(*cols)
            .where(*where)
            .order_by(row.c.target_table, row.c.source_table)
            .limit(size)
            .offset((page - 1) * size)
        )
        for item in items:
            item["sql_present"] = item["raw_status"] != "SCHEDULE_ONLY"
            item["schedule_present"] = item["raw_status"] != "SQL_ONLY"
        return dict(
            batch=key,
            items=items,
            total=total,
            page=page,
            size=size,
            target=_target_detail(key, target_table) if items and target_table else None,
            truncated=total > len(items),
        )


def evidence(access, key, relation_id):
    with _read(access, key) as current:
        _rows_ready(current)
        record = _first(select(row).where(*_visible(key, access.admin), row.c.relation_id == relation_id))
        if record is None:
            raise Missing("Relation unavailable.")
        evidence = json.loads(record["evidence_json"]) if access.admin else None
        return dict(
            relation_id=relation_id,
            target=_target_detail(key, record["target_table"]),
            source_table=record["source_table"],
            raw_status=record["raw_status"],
            final_status=record["final_status"],
            category=record["category"],
            provenance=evidence,
        )
