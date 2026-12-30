"""Idempotent health report and task commands. The client never supplies a task patch."""

import json
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import column, select, update, values

from ..contracts.open_governance import (
    RESULTS, SUBMIT, TODOS, GovernanceResult, ReportSubmission, ResultsQuery, TodoSubmission,
)
from ..db.governance_todos_v1 import todo
from ..db.health_assets import TARGETS
from ..db.health_reports_v1 import finding, receipt, report, tracking
from ..db.health_transaction import transaction
from ..db.machine_catalog import authorize
from ..security.machine_policy import MachineError
from .governance_todos import GovernanceTodos
from .health_observations import Observations, denied, digest, ensure_metrics, resolve
from .operation_log_service import OPERATION_TYPE_CREATE, operation_log_service

_OPERATIONS = {ReportSubmission: SUBMIT, TodoSubmission: TODOS, ResultsQuery: RESULTS}


def _item(position, outcome, recheck="unknown", key=None, status=None):
    return dict(position=position, outcome=outcome, recheck=recheck, todoId=key, status=status)


def _claims(account, query):
    by_ref = {(g.module, g.ref): g.bindingId for g in account.health}
    ids = [by_ref.get((c.module, c.ref)) for c in query.checks]
    if not all(ids):
        raise denied()
    return ids


def _prior(tx, catalog, account, key):
    # Never resolve another workload's report even if its ID is disclosed.
    rows = tx.read(
        select(finding)
        .select_from(finding.join(report))
        .where(report.c.report_id == key, report.c.subject == account.subject,
               report.c.source == account.governanceSource, report.c.catalog_id == catalog)
        .order_by(finding.c.position).limit(21)
    )
    if not 1 <= len(rows) <= 20:
        raise MachineError("NOT_FOUND", 404)
    return rows


def _report(tx, account, query, ids, snapshot, now):
    key = None if query.dryRun else str(uuid4())
    findings, items = [], []
    for pos, (target, check) in enumerate(zip(ids, query.checks, strict=True), start=1):
        findings.append(dict(report_id=key, position=pos, checked_at=now, **snapshot.observation(target, check)))
        items.append(_item(pos, "verified" if query.dryRun else "recorded", snapshot.recheck(target, check.ruleCode)))
    if key:
        tx.add(report, [dict(
            report_id=key, catalog_id=snapshot.catalog, subject=account.subject, source=account.governanceSource,
            policy_revision=query.policyRevision, checked_at=now, title=query.title, summary=query.summary,
            coverage_json=json.dumps(snapshot.coverage()),
        )])
        tx.add(finding, findings)
        # Reinspection appends immutable evidence, changing only machine-owned pointers.
        keys = [f["finding_key"] for f in findings if f["finding_key"]]
        if keys:
            tx.connection.execute(update(tracking).where(
                tracking.c.finding_key.in_(keys), tracking.c.last_seen_at <= now,
            ).values(latest_report_id=key, last_seen_at=now))
    return key, items


def _latest(keys):
    # A delayed command can refer to the first of many reports. Use one
    # indexed top-1 lookup per requested key inside a single bounded statement.
    requested = values(column("key")).data([(key,) for key in keys]).cte("requested")
    f = finding.c
    latest = (select(f.report_id).where(f.finding_key == requested.c.key)
              .order_by(f.checked_at.desc(), f.report_id.desc()).limit(1)
              .correlate(requested).scalar_subquery())
    return select(requested.c.key, report.c.report_id, report.c.checked_at).select_from(
        requested.join(report, report.c.report_id == latest)
    )


def _tasks(tx, actor, account, query, records, snapshot, assets):
    keys = [r["finding_key"] for r in records if r["finding_key"]]
    existing = {t["finding_key"]: t for t in tx.read(
        select(tracking, todo.c.status, todo.c.is_deleted)
        .select_from(tracking.join(todo)).where(tracking.c.finding_key.in_(keys))
    )}
    commands, pointers, items = [], [], []
    by_position = {r["position"]: r for r in records}
    results = isinstance(query, ResultsQuery)
    for pos in (by_position if results else query.positions):
        row = by_position.get(pos)
        if not row or not row["finding_key"]:
            items.append(_item(pos, "skipped"))
            continue
        key, rule, finding_key = row["binding_id"], row["rule_code"], row["finding_key"]
        state = snapshot.recheck(key, rule, row)
        prior = existing.get(finding_key)
        if prior and prior["is_deleted"] != "N":
            # Never reveal tombstones, replace them, or implicitly restore them.
            items.append(_item(pos, "skipped", state))
        elif results:
            items.append(_item(pos, "tracked", state, prior["todo_id"], prior["status"]) if prior
                         else _item(pos, "untracked", state))
        elif state != "observed":
            items.append(_item(pos, "skipped", state))
        elif prior:
            items.append(_item(pos, "reused", state, prior["todo_id"]))
        elif query.dryRun:
            items.append(_item(pos, "would_create", state))
        else:
            grant = snapshot.grants[key]
            task = str(uuid4())
            issue = snapshot.issues[key, rule]
            # Do not copy free text from a multi-asset report into a task with
            # a narrower visibility boundary. Recommendations stay in situ.
            commands.append(dict(
                id=task, asset=assets[key], title=rule, description="",
                priority="high" if issue.severity == "error" else "medium",
                native=TARGETS[grant.module].native, pk=grant.recordId,
            ))
            pointers.append(dict(finding_key=finding_key, todo_id=task, binding_id=key))
            items.append(_item(pos, "created", state, task))
    if commands:
        latest = {r["key"]: r for r in tx.read(_latest([p["finding_key"] for p in pointers]))}
        for pointer in pointers:
            row = latest[pointer["finding_key"]]
            pointer.update(latest_report_id=row["report_id"], last_seen_at=row["checked_at"])
        GovernanceTodos.create_findings(tx, actor, account.governanceSource, commands)
        tx.add(tracking, pointers)
    return query.reportId, items


def _receipt(tx, catalog, account, query, operation, ids):
    key = digest(catalog, account.subject, operation, query.requestId)
    payload = query.model_dump(exclude={"dryRun", "policyRevision", "requestId"})
    if isinstance(query, ReportSubmission):
        for check, target in zip(payload["checks"], ids, strict=True):
            check["ref"] = target
    fingerprint = digest(account.governanceSource, payload)
    rows = tx.read(select(receipt).where(receipt.c.receipt_key == key))
    if rows and rows[0]["payload_hash"] != fingerprint:
        raise MachineError("IDEMPOTENCY_CONFLICT", 409)
    return key, fingerprint, rows[0] if rows else None


def _replay(tx, snapshot, query, previous, records):
    # Return the original effects, but only release current observations and
    # live task identities. In particular never disclose a deleted task ID.
    data = json.loads(previous["result_json"])
    data["policyRevision"] = query.policyRevision
    rules = {r["position"]: (r["binding_id"], r["rule_code"], r) for r in records}
    ids = [item["todoId"] for item in data["items"] if item["todoId"]]
    live = {r["todo_id"] for r in tx.read(select(todo.c.todo_id).where(
        todo.c.todo_id.in_(ids), todo.c.is_deleted == "N"))} if ids else set()
    for item in data["items"]:
        if item["position"] in rules:
            item["recheck"] = snapshot.recheck(*rules[item["position"]])
        if item["todoId"] and item["todoId"] not in live:
            item.update(todoId=None, outcome="skipped")
    return GovernanceResult.model_validate(data).model_dump()


def govern(database, authority, account, credential, query, check):
    args = database, authority, account, credential, query, check
    result = _perform(*args)
    # A WAL writer can revoke access or retire a task during the first
    # snapshot. Reauthorize and recompute only read-only operations on a
    # fresh connection under the original deadline. Never repeat a commit.
    if isinstance(query, ResultsQuery) or query.dryRun:
        if result != _perform(*args, final_read=True):
            raise MachineError()
    return result


def _perform(database, authority, account, credential, query, check, *, final_read=False):
    operation = _OPERATIONS[type(query)]
    results = operation == RESULTS
    if not account.governanceSource or operation not in credential.scopes or "catalog.health" not in credential.scopes:
        raise denied()
    if query.policyRevision != authority.revision:
        raise MachineError("CURSOR_STALE", 409)
    catalog = authority.catalog
    writing = not results and not query.dryRun
    actor = "machine/" + digest(catalog, account.subject)[:32]
    with transaction(database, check, writing, final_read=final_read) as tx:
        permissions = authorize(tx.read, account, "governance_todo:read")
        if not results and "governance_todo:write" not in permissions:
            raise denied()
        if operation == TODOS and "governance_todo:batch:write" not in permissions:
            raise denied()
        if operation == SUBMIT:
            ids = _claims(account, query)
        else:
            records = _prior(tx, catalog, account, query.reportId)
            ids = [r["binding_id"] for r in records]
        grants, assets = resolve(tx.read, account, catalog, permissions, set(ids))
        if operation == SUBMIT and any(
            (grants[key].module, grants[key].ref) != (c.module, c.ref)
            for key, c in zip(ids, query.checks, strict=True)
        ):
            raise denied()
        check.metrics = tuple(g.key for g in grants.values() if g.module == "indicator")
        snapshot = Observations(tx.read, database, authority, account, permissions, grants, credential)
        if writing:
            key, fingerprint, previous = _receipt(tx, catalog, account, query, operation, ids)
            if previous:
                if operation == SUBMIT:
                    records = _prior(tx, catalog, account, previous["report_id"])
                data = _replay(tx, snapshot, query, previous, records)
                ensure_metrics(authority.directory, grants.values())
                return data
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if operation == SUBMIT:
            report_id, items = _report(tx, account, query, ids, snapshot, now)
        else:
            report_id, items = _tasks(tx, actor, account, query, records, snapshot, assets)
        result = GovernanceResult(catalogId=catalog, policyRevision=query.policyRevision,
                                  source=account.governanceSource, reportId=report_id,
                                  dryRun=False if results else query.dryRun, items=items)
        if writing:
            tx.add(receipt, [dict(receipt_key=key, payload_hash=fingerprint, report_id=report_id,
                                  result_json=result.model_dump_json(), created_at=now)])
            tx.connection.execute(operation_log_service._build_audit_insert_statement(
                module_name="治理待办", operation_type=OPERATION_TYPE_CREATE, operation_object=key,
                operation_desc=operation, actor={"id": actor, "name": actor},
            ))
        ensure_metrics(authority.directory, grants.values())
        return result.model_dump()
