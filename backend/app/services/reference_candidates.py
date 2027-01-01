"""Authenticated review state and immutable evidence pointers for the pilot."""

from datetime import datetime, timezone
import json

from sqlalchemy import BigInteger, and_, func, literal, select

from ..application import resolve_actor
from ..application.errors import ApplicationError
from ..contracts.reconciliation import digest
from ..db.facade import database_read_snapshot, database_transaction
from ..db.reconciliation_v1 import batch
from ..db.reference_candidates import decision, evidence, scope
from ..db.reference_directory import source
from ..db.tables import lineage_node
from ..db.write_conflicts import is_serialization_failure
from .audit_scope import audit_actor_matches, audit_replay
from .operation_log_service import OPERATION_TYPE_CREATE, OPERATION_TYPE_UPDATE, operation_log_service
from .reference_candidate_evidence import evaluate
from .reference_candidate_index import SLOT, CandidateUnavailable, current_directory, db, read_scope

MODULE = "静态来源候选"


class CandidateMissing(ApplicationError):
    code = "REFERENCE_CANDIDATE_NOT_FOUND"
    status_code = 404


class CandidateConflict(ApplicationError):
    code = "REFERENCE_CANDIDATE_CONFLICT"
    status_code = 409


def configure(config):
    canonical = config.model_dump()
    canonical["schemas"].sort()
    key = digest(canonical)
    try:
        with database_transaction() as transaction:
            stored_key, _ = read_scope(lock=True)
            if stored_key is None:
                with operation_log_service.audit(
                    module_name=MODULE, operation_type=OPERATION_TYPE_CREATE, operation_desc="登记试点作用域",
                    operation_object=key, transaction=transaction,
                ) as audit:
                    db.execute(scope.insert().values(slot=SLOT, scope_key=key, config_json=json.dumps(canonical)))
                    audit.after = canonical
                stored_key = key
    except CandidateUnavailable:
        # Two first-time writers can race on the empty slot on PostgreSQL.
        stored_key, _ = read_scope()
        if stored_key is None:
            raise
    if stored_key != key:
        raise CandidateConflict("已配置试点作用域。请通过独立评审更换作用域。")
    return {"scopeKey": key, "scope": canonical}


def _latest(scope_key, candidate_key=None, *, keys=None):
    if candidate_key:
        return db.fetch_rows(
            select(decision).where(decision.c.scope_key == scope_key, decision.c.candidate_key == candidate_key)
            .order_by(decision.c.version.desc()).limit(1)
        )
    versions = (
        select(decision.c.candidate_key, func.max(decision.c.version).label("version"))
        .where(decision.c.scope_key == scope_key, decision.c.candidate_key.in_(keys))
        .group_by(decision.c.candidate_key).subquery()
    )
    return db.fetch_rows(select(decision).join(versions, and_(
        decision.c.candidate_key == versions.c.candidate_key, decision.c.version == versions.c.version,
    )))


_EVENT_COLUMNS = (
    decision.c.candidate_key, decision.c.source_table, decision.c.asset_id,
    decision.c.classification, decision.c.version, decision.c.reason,
    decision.c.actor_id, decision.c.decided_at, decision.c.evidence_version,
)


def _event(record):
    return dict(
        candidateKey=record["candidate_key"], sourceTable=record["source_table"], assetId=record["asset_id"],
        classification=record["classification"], version=record["version"], reason=record["reason"],
        actor=record["actor_id"], decidedAt=record["decided_at"], evidenceVersion=record["evidence_version"],
    )


def _page(record, page, size):
    offset = (page - 1) * size
    if offset >= (record["source_count"] or 0):
        return []
    return db.fetch_rows(
        select(source).where(
            source.c.scope_key == record["scope_key"], source.c.position_no.between(offset + 1, offset + size),
        ).order_by(source.c.position_no)
    )


def list_page(page, size):
    with database_read_snapshot():
        record, config = current_directory()
        if config is None:
            return dict(state="NOT_CONFIGURED", scope=None, items=[], total=0)
        error = json.loads(record["latest_error_json"]) if record["latest_error_json"] else None
        selected = _page(record, page, size)
        results = []
        if selected:
            keys = [item["candidate_key"] for item in selected]
            saved = {
                v["candidate_key"]: v for v in _latest(record["scope_key"], keys=keys)
            }
            summaries, _ = evaluate(config, selected, error)
            results = [summaries[key].candidate(saved.get(key)) for key in keys]
        return dict(state="UNAVAILABLE" if error else "READY" if record["admitted"] else "NOT_CONNECTED",
                    scope=config.model_dump(), latestError=error, items=results, total=record["source_count"] or 0)


def _find(record, config, key, previous, *, page=None, size=None, confirm=False):
    if config is None:
        raise CandidateMissing("候选不可用")
    rows = db.fetch_rows(select(source).where(
        source.c.scope_key == record["scope_key"], source.c.candidate_key == key,
    ))
    if not rows:
        raise CandidateMissing("候选不可用")
    count = rows[0]["relation_count"]
    window = None
    if not confirm and (page - 1) * size < count:
        window = ((page - 1) * size + 1, min(count, page * size))
    error = json.loads(record["latest_error_json"]) if record["latest_error_json"] else None
    summaries, relations = evaluate(config, rows, error, window=window, confirm=confirm)
    return summaries[key].candidate(previous), relations


def detail(key, page, size):
    with database_read_snapshot():
        record, config = current_directory()
        if not record:
            raise CandidateMissing("候选不可用")
        previous = _latest(record["scope_key"], key)
        candidate, evidence_page = _find(record, config, key, previous[0] if previous else None, page=page, size=size)
        return dict(**candidate, evidence=evidence_page)


def change(key, body, idempotency_key):
    # A concurrent publication or decision can win the scope update after
    # PostgreSQL has assigned the review snapshot. Retry an explicit abort
    # once in a new transaction, including the original replay check.
    try:
        return _change(key, body, idempotency_key)
    except CandidateUnavailable as error:
        if not is_serialization_failure(error):
            raise
    return _change(key, body, idempotency_key)


def _change(key, body, idempotency_key):
    actor_id = resolve_actor().id

    def matches_owner(user):
        exact = audit_actor_matches(decision.c.actor_id, user)
        width = decision.c.actor_id.type.length
        if user == actor_id or len(user) <= width:
            return exact
        # Old non-strict MySQL writes could shorten the actor snapshot.
        # Only the original session can retry, with its full request key.
        return exact | audit_actor_matches(decision.c.actor_id, user[:width])

    request_key, replay_query = audit_replay(
        select(*_EVENT_COLUMNS, decision.c.request_hash), decision.c.request_key, actor_id,
        lambda user: digest([user, idempotency_key]),
        matches_owner,
    )
    request_hash = digest(body.model_dump())
    with database_transaction(repeatable_read=True) as transaction:
        scope_key, config = read_scope(lock=True)
        if config is None:
            raise CandidateMissing("候选不可用")
        replay = db.fetch_rows(replay_query.where(
            decision.c.scope_key == scope_key, decision.c.candidate_key == key,
        ).limit(1))
        if replay:
            if replay[0]["request_hash"] != request_hash:
                raise CandidateConflict("该幂等键已用于其他内容")
            return _event(replay[0])
        latest = _latest(scope_key, key)
        previous = latest[0] if latest else None
        version = previous["version"] if previous else 0
        if body.expectedVersion != version:
            raise CandidateConflict("决策版本已变，请刷新候选")
        if body.action == "confirm":
            directory, _ = current_directory()
            candidate, ready = _find(directory, config, key, previous, confirm=True)
            if not candidate["canConfirm"] or candidate["evidenceRevision"] != body.evidenceRevision:
                raise CandidateConflict("有效证据已变化，请刷新候选")
            if previous and (
                previous["classification"], previous["evidence_revision"]
            ) == (body.classification, body.evidenceRevision):
                raise CandidateConflict("当前证据和分类已经确认")
            source, revision = candidate["sourceTable"], body.evidenceRevision
            asset_id = ready[0]["sourceAssetId"]
            evidence_version = version + 1
        else:
            if previous is None:
                raise CandidateMissing("候选不可用")
            if not previous["classification"]:
                raise CandidateConflict("当前决策已经撤销")
            source, revision = previous["source_table"], previous["evidence_revision"]
            asset_id, evidence_version = previous["asset_id"], previous["evidence_version"]
            ready = []

        record = dict(
            candidate_key=key, version=version + 1, scope_key=scope_key, source_table=source, asset_id=asset_id,
            classification=body.classification, reason=body.reason, evidence_revision=revision,
            evidence_version=evidence_version, actor_id=actor_id,
            decided_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
            request_key=request_key, request_hash=request_hash,
        )
        with operation_log_service.audit(
            module_name=MODULE, operation_type=OPERATION_TYPE_UPDATE, operation_object=key,
            operation_desc="确认来源分类" if body.action == "confirm" else "撤销来源分类", transaction=transaction,
        ) as audit:
            db.execute(decision.insert().values(**record))
            pointers = [
                dict(
                    candidate_key=key, version=evidence_version, relation_id=r["relationId"],
                    fact_id=p["factId"], program_id=p["programId"], batch_key=r["batchKey"],
                    snapshot_id=r["snapshotId"], target_table=r["targetTable"], target_asset_id=r["targetAssetId"],
                    source_physical_hash=r["sourcePhysicalHash"], target_physical_hash=r["targetPhysicalHash"],
                )
                for r in ready for p in r["programs"]
            ]
            for start in range(0, len(pointers), 500):
                db.execute_many(evidence.insert(), pointers[start:start + 500])
            audit.before = _event(previous) if previous else None
            audit.after = _event(record)
        return _event(record)


def _history_predicates(scope_key, key, user, read_all):
    where = [decision.c.scope_key == scope_key, decision.c.candidate_key == key]
    if not read_all:
        where.append(audit_actor_matches(decision.c.actor_id, user))
    return where


def history(key, page, size, *, user, read_all):
    with database_transaction():
        scope_key, _ = read_scope()
        where = _history_predicates(scope_key, key, user, read_all)
        offset = (page - 1) * size
        totals = select(func.count().label("total")).select_from(decision).where(*where).subquery()
        versions = (
            select(decision.c.version).where(*where).order_by(decision.c.version.desc())
            .limit(size).offset(offset).subquery()
        )
        # The count anchors even an empty page in the same statement snapshot.
        # Hydrate only the selected versions, never a placeholder event.
        page_rows = totals.outerjoin(versions, totals.c.total > offset).outerjoin(
            decision, and_(decision.c.version == versions.c.version, *where),
        )
        records = db.fetch_rows(
            select(*_EVENT_COLUMNS, totals.c.total).select_from(page_rows).order_by(decision.c.version.desc())
        )
        total = records[0]["total"]
        if not total:
            raise CandidateMissing("治理历史不可用")
        return dict(items=[_event(r) for r in records if r["version"] is not None], total=total)


def _historical_decision(scope_key, key, version, user, read_all):
    if not -(2**63) <= version < 2**63:
        raise CandidateMissing("治理历史不可用")
    where = _history_predicates(scope_key, key, user, read_all)
    query = select(*_EVENT_COLUMNS).where(*where, decision.c.version == literal(version, BigInteger()))
    # The original decision must belong to the same scope even for a site
    # reader. A left join preserves the two distinct not-found responses.
    original = decision.alias("original")
    visible = [
        original.c.scope_key == decision.c.scope_key,
        original.c.candidate_key == decision.c.candidate_key,
        original.c.version == decision.c.evidence_version,
    ]
    if not read_all:
        visible.append(audit_actor_matches(original.c.actor_id, user))
    query = query.add_columns(original.c.version.label("visible_version")).outerjoin(original, and_(*visible))
    rows = db.fetch_rows(query)
    if not rows:
        raise CandidateMissing("治理历史不可用")
    chosen = rows[0]
    if chosen["visible_version"] is None:
        raise CandidateMissing("治理证据不可用")
    return chosen


def _evidence_page(where, offset, size):
    order = (evidence.c.target_table, evidence.c.relation_id, evidence.c.fact_id)
    keys = (
        select(evidence.c.relation_id, evidence.c.fact_id).where(*where)
        .order_by(*order).limit(size).offset(offset).subquery()
    )
    return db.fetch_rows(
        select(evidence, batch.c.header_json, batch.c.content_hash, lineage_node.c.node_name)
        .select_from(evidence)
        .join(keys, and_(evidence.c.relation_id == keys.c.relation_id, evidence.c.fact_id == keys.c.fact_id))
        .outerjoin(batch, batch.c.batch_key == evidence.c.batch_key)
        .outerjoin(lineage_node, (lineage_node.c.snapshot_id == evidence.c.snapshot_id)
                   & (lineage_node.c.node_id == evidence.c.program_id))
        .where(*where).order_by(*order)
    )


def historical_evidence(key, version, page, size, *, user, read_all):
    with database_transaction():
        scope_key, _ = read_scope()
        chosen = _historical_decision(scope_key, key, version, user, read_all)
        where = (evidence.c.candidate_key == key, evidence.c.version == chosen["evidence_version"])
        total = db.fetch_rows(select(func.count().label("n")).select_from(evidence).where(*where))[0]["n"]
        offset = (page - 1) * size
        rows = _evidence_page(where, offset, size) if offset < total else []
        return dict(decision=_event(chosen), total=total, items=[
            dict(
                batchKey=r["batch_key"], publicationHash=r["content_hash"],
                publication=json.loads(r["header_json"]) if r["header_json"] else None,
                relationId=r["relation_id"], factId=r["fact_id"], snapshotId=r["snapshot_id"],
                programId=r["program_id"], programName=r["node_name"],
                targetTable=r["target_table"], targetAssetId=r["target_asset_id"],
                sourcePhysicalHash=r["source_physical_hash"], targetPhysicalHash=r["target_physical_hash"],
            )
            for r in rows
        ])
