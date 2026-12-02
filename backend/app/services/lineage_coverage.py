"""Publish and read a single authorized coverage observation atomically."""

import json

from sqlalchemy import and_, or_, select

from ..application.errors import ApplicationError, PermissionDeniedError
from ..contracts.lineage_coverage import CoveragePublication, DIAGNOSTICS, STAGES
from ..contracts.reconciliation import digest, instant
from ..db.facade import database_transaction
from ..db.lineage_coverage_v1 import publication as table
from ..db.service import CoreAccess
from .lineage_impact_catalog import ImpactReader


class Unavailable(ApplicationError):
    code = "COVERAGE_UNAVAILABLE"
    status_code = 503


class Conflict(ApplicationError):
    code = "COVERAGE_PUBLICATION_CONFLICT"
    status_code = 409


class Changed(Conflict):
    code = "COVERAGE_SNAPSHOT_CHANGED"


db = CoreAccess(profile_getter=lambda: None, error_factory=Unavailable)


def _one(statement):
    rows = db.fetch_rows(statement.limit(1))
    return rows[0] if rows else None


def _replay(key, checksum):
    row = _one(select(table.c.content_hash).where(table.c.batch_key == key))
    if not row:
        return None
    if row["content_hash"] != checksum:
        raise Conflict("Coverage publication ID already has different content or access.")
    return {"batch": key, "status": "already_applied"}


def publish(body: CoveragePublication, *, transaction=None):
    p = body.package
    key = digest([p.collector, p.publication_id])
    checksum = digest(body.model_dump())
    try:
        with database_transaction(existing=transaction):
            prior = _replay(key, checksum)
            if prior:
                return prior
            db.execute(
                table.insert().values(
                    batch_key=key,
                    scope_key=digest([p.environment, p.source_profile]),
                    generated_at=instant(p.generated_at),
                    content_hash=checksum,
                    catalog_visible="Y" if body.catalog_visible else "N",
                    package_json=p.model_dump_json(),
                )
            )
    except Unavailable:
        if transaction is not None:
            raise
        prior = _replay(key, checksum)
        if prior:
            return prior
        raise
    return {"batch": key, "status": "published"}


def _current(admin, scope_key):
    c = table.c
    query = select(table)
    if scope_key:
        query = query.where(c.scope_key == scope_key)
    if not admin:
        # A restricted replacement retires the earlier catalog publication in that scope.
        newer = table.alias("newer").c
        superseded = (
            select(1)
            .where(
                newer.scope_key == c.scope_key,
                or_(
                    newer.generated_at > c.generated_at,
                    and_(newer.generated_at == c.generated_at, newer.batch_key > c.batch_key),
                ),
            )
            .exists()
        )
        query = query.where(c.catalog_visible == "Y", ~superseded)
    return _one(query.order_by(c.generated_at.desc(), c.batch_key.desc()))


def current(access, *, environment=None, source_profile=None, expected=None):
    scope_key = digest([environment, source_profile]) if environment is not None else None
    with database_transaction():
        reader = ImpactReader(db)
        if access.profile in ("strict", "disabled") or "table" not in reader.visible_kinds(
            access.permissions, access.admin
        ):
            raise PermissionDeniedError("Coverage requires lineage and table catalog access.")
        row = _current(access.admin, scope_key)
        if expected and (not row or row["batch_key"] != expected):
            raise Changed("The selected coverage publication has changed.")
        if not row:
            return {"state": "not_connected"}
        p = json.loads(row["package_json"])
        m = p["metrics"]
        d, n = m.get("parsed_programs"), m.get("programs_with_lineage_edges")
        ratio = n / d if p["complete"] and d and n is not None else None
        snapshot = reader.active_snapshot()
        # DAP snapshot IDs and Toolkit batch IDs are distinct namespaces.
        result = dict(
            state="ready" if p["complete"] else "unavailable",
            batch=row["batch_key"],
            source={
                k: p[k]
                for k in (
                    "collector",
                    "environment",
                    "source_profile",
                    "batch_id",
                    "observed_at",
                    "generated_at",
                    "pipeline_version",
                    "coverage_scope",
                    "complete",
                )
            },
            business_snapshot_id=snapshot["snapshot_id"] if snapshot else None,
            source_program_count=p["source_program_count"],
            numerator=n,
            denominator=d,
            ratio=ratio,
            unavailable_reason=p["unavailable_reason"] or ("EMPTY_SCOPE" if d == 0 else None),
            stages=[
                dict(stage=id_, programs=m.get(programs), count=m.get(outputs), unit=unit)
                for id_, programs, outputs, unit in STAGES
            ],
            reasons=[
                dict(group=group, code=k, count=v, unit="programs")
                for group in ("failure_reasons", "lineage_failure_reasons")
                for k, v in sorted(p[group].items())
            ],
            diagnostics=[dict(metric=k, count=m.get(k), unit=unit) for k, unit in DIAGNOSTICS.items()],
        )
        latest = _current(access.admin, scope_key)
        if latest is None or latest["batch_key"] != row["batch_key"] or snapshot != reader.active_snapshot():
            raise Changed("The coverage publication or business snapshot changed during the read.")
        return result
