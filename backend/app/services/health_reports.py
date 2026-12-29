"""Portal projection of immutable inspections, joined to live P1 tasks and catalog grants."""

import json

from sqlalchemy import and_, or_, select

from ..application.errors import PermissionDeniedError
from ..db.governance_todos_v1 import todo
from ..db.health_assets import allowed_binding, load_assets
from ..db.health_reports_v1 import binding, finding, report, tracking
from .governance_todo_catalog import TodoError, page_result, search_text
from .open_health_queries import PERMISSIONS


def modules_for(permissions):
    if not {"metadata:read", "governance_todo:read", "asset:read"}.issubset(permissions):
        return set()
    return {m for m, required in PERMISSIONS.items() if required in permissions}


def machine_task_visible(modules):
    return select(1).select_from(tracking.join(binding)).where(
        tracking.c.todo_id == todo.c.todo_id, allowed_binding(modules)
    ).correlate(todo).exists()


def _missing():
    return TodoError(404, "REPORT_NOT_FOUND", "报告不存在或不可见")


def _time(value):
    return str(value).replace(" ", "T").removesuffix("+00:00") + "Z"


def _row(row):
    snapshot = json.loads(row["coverage_json"])
    return dict(id=row["report_id"], catalogId=row["catalog_id"], source=row["source"], title=row["title"],
                summary=row["summary"], checkedAt=_time(row["checked_at"]), policyRevision=row["policy_revision"],
                severity=snapshot["severity"], issueCount=snapshot["issueCount"], checkedCount=snapshot["checkedCount"])


class HealthReports:
    def __init__(self, workspace):
        self.workspace = workspace
        self.db = workspace.db
        self.modules = modules_for(workspace.permissions)
        if not self.modules:
            raise PermissionDeniedError("无权读取体检报告")

    def _visible(self):
        # Free text could mention any checked asset. Hide the entire report
        # before filtering and pagination if even one identity is unavailable.
        rows = select(1).select_from(finding.outerjoin(binding)).where(
            finding.c.report_id == report.c.report_id
        ).correlate(report)
        return and_(rows.exists(), ~rows.where(or_(
            binding.c.binding_id.is_(None), ~allowed_binding(self.modules),
        )).exists())

    def _verify(self, ids):
        if not ids:
            return
        visible = self.db.fetch_rows(select(report.c.report_id).where(
            report.c.report_id.in_(ids), self._visible()))
        if len(visible) != len(set(ids)):
            raise _missing()

    def page(self, query):
        stmt = select(report).where(self._visible())
        if query.q:
            stmt = stmt.where(search_text(query.q, report.c.title, report.c.summary))
        if query.bindingId:
            stmt = stmt.where(select(1).where(
                finding.c.report_id == report.c.report_id, finding.c.binding_id == query.bindingId
            ).exists())
        if query.todoId:
            self.workspace.detail(query.todoId)
            stmt = stmt.where(select(1).select_from(
                finding.join(tracking, finding.c.finding_key == tracking.c.finding_key)
            ).where(finding.c.report_id == report.c.report_id, tracking.c.todo_id == query.todoId).exists())
        result = page_result(self.db, stmt.order_by(report.c.checked_at.desc(), report.c.report_id.desc()), query)
        self._verify([item["report_id"] for item in result["items"]])
        result["items"] = [_row(item) for item in result["items"]]
        return result

    def detail(self, key):
        headers = self.db.fetch_rows(select(report).where(report.c.report_id == key, self._visible()))
        if not headers:
            raise _missing()
        row = headers[0]
        checks = self.db.fetch_rows(select(finding, binding.c.module).select_from(finding.outerjoin(binding))
                                    .where(finding.c.report_id == key).order_by(finding.c.position).limit(21))
        if not 1 <= len(checks) <= 20:
            raise _missing()
        assets = load_assets(self.db.fetch_rows, checks)
        tasks = self.db.fetch_rows(select(tracking.c.finding_key, todo.c.todo_id, todo.c.status, todo.c.is_deleted)
                                   .select_from(tracking.join(todo)).where(
            tracking.c.finding_key.in_([item["finding_key"] for item in checks if item["finding_key"]]),
            self.workspace.catalog.visible(),
            True if self.workspace.can_delete else todo.c.is_deleted == "N",
        ))
        current = {r["finding_key"]: dict(id=r["todo_id"], status=r["status"], deleted=r["is_deleted"] == "Y")
                   for r in tasks}
        records = []
        for item in checks:
            asset = assets.get(item["binding_id"])
            if not asset:
                raise _missing()
            evidence = json.loads(item["evidence_json"])
            evidence.pop("scopeDigest", None)
            records.append(dict(position=item["position"], asset=asset, ruleCode=item["rule_code"],
                                recommendation=item["recommendation"], todo=current.get(item["finding_key"]),
                                **evidence))
        self._verify([key])
        return dict(**_row(row), coverage=json.loads(row["coverage_json"])["modules"], findings=records)

    def attach(self, items):
        rows = self.db.fetch_rows(
            select(tracking, binding.c.module, finding.c.rule_code)
            .select_from(tracking.join(binding).join(finding, and_(
                finding.c.report_id == tracking.c.latest_report_id,
                finding.c.finding_key == tracking.c.finding_key,
            )))
            .where(tracking.c.todo_id.in_(list(items)), allowed_binding(self.modules))
        )
        assets = load_assets(self.db.fetch_rows, rows)
        if len(rows) != len(items):
            raise _missing()
        ids = [r["latest_report_id"] for r in rows]
        visible = {r["report_id"] for r in self.db.fetch_rows(
            select(report.c.report_id).where(report.c.report_id.in_(ids), self._visible()))}
        for row in rows:
            asset = assets.get(row["binding_id"])
            if not asset:
                raise _missing()
            key = row["latest_report_id"]
            items[row["todo_id"]]["health"] = dict(
                asset=asset, reportId=key if key in visible else None, ruleCode=row["rule_code"],
                lastSeenAt=_time(row["last_seen_at"]),
            )
