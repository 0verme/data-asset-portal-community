"""Immutable audit publications, scoped reads and explicit catalog bindings."""

from contextlib import contextmanager
import json
from urllib.parse import quote

from sqlalchemy import case, func, or_, select

from ..application.errors import ApplicationError, PermissionDeniedError
from ..contracts.lineage_audit import Publication, digest, instant
from ..db.facade import database_transaction
from ..db.lineage_audit_v1 import batch, fact
from ..db.service import CoreAccess
from ..db.tables import asset_table, lineage_node, lineage_snapshot
from .lineage_impact_catalog import ImpactReader


class Unavailable(ApplicationError):
    code = "AUDIT_STORAGE_UNAVAILABLE"
    status_code = 503


class Conflict(ApplicationError):
    code = "AUDIT_PUBLICATION_CONFLICT"
    status_code = 409


class Changed(Conflict):
    code = "AUDIT_SNAPSHOT_CHANGED"


class Missing(ApplicationError):
    code = "AUDIT_FACT_NOT_FOUND"
    status_code = 404


db = CoreAccess(profile_getter=lambda: None, error_factory=Unavailable)
QUERY_BUDGET = 5000


def first(stmt):
    return next(iter(db.fetch_rows(stmt.limit(1))), None)


def replay(key, checksum):
    stored = first(select(batch.c.content_hash).where(batch.c.batch_key == key))
    if stored:
        if stored["content_hash"] != checksum:
            raise Conflict("Publication identity already contains different content.")
        return {"batch": key, "status": "already_applied"}


def publish(publication: Publication, *, transaction=None):
    pkg = publication.package
    scope = digest([pkg.environment, pkg.source_profile])
    key = digest([pkg.collector, scope, pkg.publication_id])
    canonical = publication.model_dump()
    canonical["package"]["rows"].sort(key=lambda r: r["stable_key"])
    canonical["public_facts"].sort()
    checksum = digest(canonical)
    public = set(publication.public_facts)
    header = pkg.model_dump(exclude={"rows", "row_count", "rows_sha256"})
    header["graph_snapshot"] = publication.graph_snapshot
    try:
        with database_transaction(existing=transaction):
            existing = replay(key, checksum)
            if existing:
                return existing
            db.execute(
                batch.insert().values(
                    batch_key=key,
                    scope_key=scope,
                    generated_at=instant(pkg.generated_at),
                    content_hash=checksum,
                    catalog_visible="Y" if publication.catalog_visible else "N",
                    header_json=json.dumps(header),
                )
            )
            for start in range(0, len(pkg.rows), 500):
                records = []
                for r in pkg.rows[start : start + 500]:
                    detail = r.model_dump(
                        include={
                            "evidence",
                            "node_key",
                            "branch_sink",
                            "cycle_nodes",
                            "rule_version",
                            "policy_version",
                        },
                        exclude_none=True,
                    )
                    detail.update(
                        asset_id=publication.catalog_bindings.get(r.target_table),
                        table_node=publication.graph_bindings.get("table:" + (r.target_table or "")),
                        program_node=publication.graph_bindings.get("task:" + r.program),
                    )
                    records.append(
                        dict(
                            batch_key=key,
                            **r.model_dump(include=set(LIST_FIELDS)),
                            program_search=r.program.casefold(),
                            target_schema=r.target_table.split(".")[0] if r.target_table else None,
                            is_public="Y" if r.stable_key in public else "N",
                            detail_json=json.dumps(detail, separators=(",", ":")),
                        )
                    )
                db.execute_many(fact.insert(), records)
    except Unavailable:
        if transaction is not None:
            raise
        existing = replay(key, checksum)
        if existing:
            return existing
        raise
    return {"batch": key, "status": "published"}


LIST_FIELDS = (
    "stable_key",
    "issue_type",
    "program",
    "severity",
    "confidence",
    "disposition",
    "target_table",
)


def latest(scope=None):
    stmt = select(batch)
    if scope:
        stmt = stmt.where(batch.c.scope_key == scope)
    return first(stmt.order_by(batch.c.generated_at.desc(), batch.c.batch_key.desc()))


@contextmanager
def reading(access, *, expected=None, scope=None):
    with database_transaction():
        if access.profile in ("strict", "disabled") or "table" not in ImpactReader(db).visible_kinds(
            access.permissions, access.admin
        ):
            raise PermissionDeniedError("Audit requires lineage and table catalog access.")
        if expected:
            stored = first(select(batch.c.scope_key).where(batch.c.batch_key == expected))
            if not stored:
                raise Missing("Unknown audit publication.")
            scope = stored["scope_key"]
        current = latest(scope)
        if current and not access.admin and current["catalog_visible"] != "Y":
            raise PermissionDeniedError("Audit publication is restricted.")
        if expected and (not current or expected != current["batch_key"]):
            raise Changed("Refresh the audit publication.")
        yield current
        if current and latest(scope)["batch_key"] != current["batch_key"]:
            raise Changed("The current audit publication changed.")


def visible(key, access):
    predicates = [fact.c.batch_key == key]
    if not access.admin:
        predicates.append(fact.c.is_public == "Y")
    return predicates


def overview(access, environment=None, source_profile=None):
    scope = digest([environment, source_profile]) if environment is not None else None
    with reading(access, scope=scope) as current:
        if not current:
            return {"state": "not_connected"}
        key = current["batch_key"]
        hdr = json.loads(current["header_json"])
        info = dict(
            batch=key,
            state="ready",
            environment=hdr["environment"],
            source_profile=hdr["source_profile"],
            snapshot=hdr["snapshot"],
            generated_at=hdr["generated_at"],
            coverage="PROGRAM" if hdr["program_scope"] else "FULL",
            visibility="complete" if access.admin else "catalog",
            history=hdr["history"],
            lifecycle=hdr["lifecycle"],
            error=hdr["error"],
        )
        if hdr["error"]:
            info["state"] = "failed" if hdr["error"] == "COLLECTION_FAILED" else "unverified"
            return info
        fields = {d: fact.c.disposition == d for d in ("OPEN", "ACCEPTED", "FALSE_POSITIVE", "RESOLVED")}
        fields["HIGH"] = fact.c.severity == "HIGH"
        summary = first(
            select(
                func.count().label("total"),
                *[func.count(case((predicate, 1))).label(label) for label, predicate in fields.items()],
            )
            .select_from(fact)
            .where(*visible(key, access))
        )
        info["summary"] = summary
        if access.admin:
            info["program_scope"] = hdr["program_scope"]
        return info


def list_rows(access, key, *, search="", schema="", page=1, size=25, **filters):
    with reading(access, expected=key) as current:
        if json.loads(current["header_json"])["error"]:
            raise Missing("No verified audit facts.")
        predicates = visible(key, access)
        for field in ("issue_type", "severity", "confidence", "disposition", "program", "target_table"):
            if filters.get(field):
                predicates.append(fact.c[field] == filters[field])
        if schema:
            predicates.append(fact.c.target_schema == schema.upper())
        if search:
            predicates.append(
                or_(
                    fact.c.program_search.contains(search.casefold(), autoescape=True),
                    fact.c.target_table.contains(search.upper(), autoescape=True),
                )
            )
        total = first(select(func.count().label("n")).select_from(fact).where(*predicates))["n"]
        offset = (page - 1) * size
        limit = max(0, min(QUERY_BUDGET - offset, size))
        items = (
            db.fetch_rows(
                select(*(fact.c[k] for k in LIST_FIELDS))
                .where(*predicates)
                .order_by(fact.c.stable_key)
                .limit(limit)
                .offset(offset)
            )
            if limit
            else []
        )
        return dict(
            batch=key,
            total=total,
            items=items,
            page=page,
            size=size,
            accessible=min(total, QUERY_BUDGET),
            truncated=total > QUERY_BUDGET,
        )


def graph_binding(header, node_id, kind, identity):
    if not node_id or not header["graph_snapshot"]:
        return None
    n, s = lineage_node.c, lineage_snapshot.c
    result = first(
        select(n.node_id, n.node_name, n.namespace_name, n.attributes_json, s.snapshot_id)
        .select_from(lineage_node.join(lineage_snapshot, n.snapshot_id == s.snapshot_id))
        .where(
            s.snapshot_id == header["graph_snapshot"],
            s.status_code == "ACTIVE",
            s.content_hash.is_not(None),
            n.node_id == node_id,
            n.kind_code == kind,
        )
    )
    if not result or result["node_id"] != node_id or result["snapshot_id"] != header["graph_snapshot"]:
        return None
    attrs = json.loads(result["attributes_json"] or "{}")
    if (attrs.get("environment"), attrs.get("sourceProfile")) != (
        header["environment"],
        header["source_profile"],
    ):
        return None
    name = result["node_name"]
    if kind == "task":
        matches = attrs.get("programKey") == identity
    else:
        schema = attrs.get("schema") or result["namespace_name"]
        matches = (name if "." in name else f"{schema}.{name}").upper() == identity
    return dict(node_id=node_id, snapshot=result["snapshot_id"]) if matches else None


def evidence(access, key, stable_key):
    with reading(access, expected=key) as current:
        item = first(select(fact).where(*visible(key, access), fact.c.stable_key == stable_key))
        if not item:
            raise Missing("Unknown audit fact.")
        header = json.loads(current["header_json"])
        detail = json.loads(item["detail_json"])
        target = item["target_table"]
        asset = None
        if detail["asset_id"]:
            c = asset_table.c
            bound = first(
                select(c.asset_id, c.schema_name, c.table_name, c.table_cn_name).where(
                    c.asset_id == detail["asset_id"], c.is_deleted == "N"
                )
            )
            if bound and f"{bound['schema_name']}.{bound['table_name']}".upper() == target:
                asset = {
                    "name": bound["table_cn_name"],
                    "detail": "/data-warehouse/"
                    + quote(bound["table_name"], safe="")
                    + "?assetId="
                    + str(bound["asset_id"]),
                }
        return dict(
            **{k: item[k] for k in LIST_FIELDS},
            snapshot=header["snapshot"],
            asset=asset,
            rule_version=detail["rule_version"],
            policy_version=detail["policy_version"],
            evidence=detail["evidence"],
            lifecycle=header["lifecycle"],
            locator={k: detail[k] for k in ("node_key", "branch_sink", "cycle_nodes") if detail.get(k)}
            if access.admin
            else None,
            table_node=graph_binding(header, detail["table_node"], "table", target),
            program_node=graph_binding(header, detail["program_node"], "task", item["program"]),
        )
