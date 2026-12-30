"""Versioned manual governance tasks, independent of risk calculations and AI."""

import json
from datetime import date, datetime
from uuid import uuid4

from sqlalchemy import and_, case, false, func, insert, literal, or_, select, update

from ..application import resolve_actor
from ..application.errors import PermissionDeniedError
from ..db.service import CoreAccess
from ..db.tables import (
    admin_user, governance_todo as todo, governance_todo_asset as link, governance_todo_event as event,
)
from .governance_todo_catalog import TodoCatalog, TodoError, assignees, page_result, search_text, unavailable
from .operation_log_service import (
    OPERATION_TYPE_CREATE, OPERATION_TYPE_DELETE, OPERATION_TYPE_UPDATE, operation_log_service,
)

OPEN = ("pending", "in_progress", "review")
TRANSITIONS = {
    "start": (("pending",), "in_progress"),
    "submit": (("in_progress",), "review"),
    "return": (("review",), "in_progress"),
    "complete": (("review",), "completed"),
    "ignore": (OPEN, "ignored"),
    "reopen": (("ignored", "completed"), "pending"),
}
FIELDS = ("title", "description", "priority", "assignee", "dueDate", "note", "resolution")
DELETE = "governance_todo:delete:write"
EXPORT_LIMIT = 2000


def _conflict():
    return TodoError(409, "VERSION_CONFLICT", "待办已变化，请刷新后重试")


def _timestamp(value):
    return str(value).replace(" ", "T")


def _references(items):
    return {(a["assetType"], a["assetId"]) for a in items}


def _assets(items):
    return ", ".join(sorted(f"{a['assetType']}:{a['assetId']}" for a in items))


def _changes(before, after):
    changes = {}
    for name in (*FIELDS, "status", "deleted", "assets"):
        old, new = before.get(name), after.get(name)
        if name == "assets":
            old, new = _assets(old or []), _assets(new or [])
        if name == "deleted":
            old, new = str(bool(old)).lower(), str(bool(new)).lower()
        if old != new:
            changes[name] = {"before": old, "after": new}
    return changes


def _to_item(row, assets, today):
    due = row["due_date"]
    deleted = row["is_deleted"] == "Y"
    return dict(
        id=row["todo_id"], title=row["title"], description=row["description"], status=row["status"],
        priority=row["priority"], assignee=row["assignee"], dueDate=due, note=row["note"],
        resolution=row["resolution"], source=row["source"], version=row["row_version"], deleted=deleted,
        overdue=bool(not deleted and due and due < today and row["status"] in OPEN),
        createdBy=row["created_by"], updatedBy=row["updated_by"],
        createdAt=_timestamp(row["created_at"]), updatedAt=_timestamp(row["updated_at"]), assets=assets,
    )


def sync_assignee(db, username, replacement):
    """Follow a renamed account or clear its assignments before username reuse.

    Called within the account audit transaction. Keep this set-based and never
    return task information to the account administrator.
    """
    c = todo.c
    actor = resolve_actor().id or "system"
    now = datetime.now()
    changes = json.dumps({"assignee": {"before": username, "after": replacement}}, ensure_ascii=False)
    owned = c.assignee == username
    db.execute_statements([
        update(todo).where(owned).values(row_version=c.row_version),
        insert(event).from_select(
            ["todo_id", "row_version", "action", "actor", "reason", "changes_json", "created_at"],
            select(c.todo_id, c.row_version + 1, literal("update"), literal(actor),
                   literal("负责人账号更名" if replacement else "负责人账号已删除"), literal(changes),
                   literal(now)).where(owned),
        ),
        update(todo).where(owned).values(assignee=replacement, row_version=c.row_version + 1,
                                         updated_by=actor, updated_at=now),
    ])


class GovernanceTodos:
    def __init__(self, actor, permissions):
        self.actor = actor
        self.permissions = permissions
        self.can_delete = DELETE in permissions
        self.today = date.today().isoformat()
        self.db = CoreAccess(
            profile_getter=lambda: None,
            error_factory=lambda message: TodoError(500, "TODO_STORAGE_ERROR", message),
        )
        self.catalog = TodoCatalog(self.db, permissions)

    def assignee_page(self, query):
        stmt = assignees()
        if query.q:
            stmt = stmt.where(search_text(query.q, admin_user.c.username, admin_user.c.display_name))
        result = page_result(self.db, stmt.order_by(admin_user.c.username), query)
        result["items"] = [dict(user=r["username"], name=r["display_name"] or r["username"])
                           for r in result["items"]]
        return result

    def _check_assignee(self, name):
        if name is not None:
            # Start a write transaction even on drivers that ignore FOR UPDATE.
            # Lock the account before any task rows, as in account management.
            self.db.execute(update(todo).where(false()).values(row_version=todo.c.row_version))
            rows = self.db.fetch_rows(assignees().where(admin_user.c.username == name).with_for_update())
            if not rows or rows[0]["username"] != name:
                raise TodoError(422, "ASSIGNEE_UNAVAILABLE", "负责人不可用，请重新选择")

    def _filters(self, query):
        if query.view == "deleted" and not self.can_delete:
            raise PermissionDeniedError("无权查看已删除的待办")
        c = todo.c
        live = c.is_deleted == "N"
        views = {
            "all": live,
            "mine": and_(live, c.assignee == self.actor),
            "overdue": and_(live, c.status.in_(OPEN), c.due_date < self.today),
            "review": and_(live, c.status == "review"),
            "completed": and_(live, c.status == "completed"),
            "deleted": c.is_deleted == "Y" if self.can_delete else false(),
        }
        filters = [self.catalog.visible()]
        if not self.can_delete:
            filters.append(live)
        if query.q:
            filters.append(search_text(query.q, c.title, c.description, c.note, c.resolution))
        if query.priority:
            filters.append(c.priority == query.priority)
        if query.status:
            filters.append(c.status == query.status)
        if query.unassigned:
            filters.append(c.assignee.is_(None))
        elif query.assignee:
            filters.append(c.assignee == query.assignee)
        if query.assetType:
            filters.append(select(1).where(
                link.c.todo_id == c.todo_id, link.c.active == "Y", link.c.asset_type == query.assetType
            ).exists())
        return filters, views

    @staticmethod
    def _order(query):
        c = todo.c
        field = {
            "priority": case({"urgent": 4, "high": 3, "medium": 2}, value=c.priority, else_=1),
            "dueDate": c.due_date, "title": c.title, "updatedAt": c.updated_at, "createdAt": c.created_at,
        }[query.sort]
        order = [field.asc() if query.order == "asc" else field.desc(), c.todo_id.desc()]
        if query.sort == "dueDate":
            order.insert(0, case((c.due_date.is_(None), 1), else_=0))
        return order

    def _check_page(self, rows):
        # The provider may use READ COMMITTED. Never return an old task with
        # links read after a concurrent edit, deletion or catalog removal.
        if not rows:
            return
        expected = {r["todo_id"]: r["row_version"] for r in rows}
        current = self.db.fetch_rows(select(todo.c.todo_id, todo.c.row_version).where(
            todo.c.todo_id.in_(list(expected)), self.catalog.visible()
        ))
        if len(current) != len(expected):
            raise unavailable()
        if any(expected[r["todo_id"]] != r["row_version"] for r in current):
            raise _conflict()

    def _items(self, rows):
        assets = self.catalog.active([r["todo_id"] for r in rows])
        items = [_to_item(r, assets[r["todo_id"]], self.today) for r in rows]
        machine = {item["id"]: item for item in items if item["source"] in ("ai", "system")}
        if machine:
            from .health_reports import HealthReports
            HealthReports(self).attach(machine)
        self._check_page(rows)
        return items

    def page(self, query):
        filters, views = self._filters(query)
        aggregate = [func.count(case((condition, 1))).label(name) for name, condition in views.items()]
        counts = self.db.fetch_rows(select(*aggregate).select_from(todo).where(*filters))[0]
        stmt = select(todo).where(*filters, views[query.view]).order_by(*self._order(query))
        rows = self.db.fetch_rows(stmt.limit(query.pageSize).offset((query.page - 1) * query.pageSize))
        return dict(items=self._items(rows), total=counts[query.view], page=query.page,
                    pageSize=query.pageSize, counts=counts)

    def export_rows(self, query):
        filters, views = self._filters(query)
        stmt = select(todo).where(*filters, views[query.view]).order_by(*self._order(query))
        with operation_log_service.audit(module_name="治理待办", operation_type="导出") as audit:
            rows = self.db.fetch_rows(stmt.limit(EXPORT_LIMIT + 1))
            if len(rows) > EXPORT_LIMIT:
                raise TodoError(422, "EXPORT_LIMIT", "结果超过 2000 条，请缩小筛选范围")
            audit.operation_desc = "按授权范围导出治理待办"
            for start in range(0, len(rows), 200):
                for item in self._items(rows[start:start + 200]):
                    refs = _assets(item["assets"])
                    if not refs and item.get("health"):
                        asset = item["health"]["asset"]
                        refs = f"{asset['module']}:{asset['assetId']}"
                    yield [item[k] for k in ("id", *FIELDS, "status", "source", "createdBy",
                                              "createdAt", "updatedBy", "updatedAt", "deleted", "overdue")] + [refs]

    def _scope(self, key):
        clauses = [todo.c.todo_id == key, self.catalog.visible()]
        if not self.can_delete:
            clauses.append(todo.c.is_deleted == "N")
        return clauses

    def detail(self, key):
        rows = self.db.fetch_rows(select(todo).where(*self._scope(key)))
        if not rows:
            raise unavailable()
        return self._items(rows)[0]

    def history(self, key, query):
        c = event.c
        if not self.db.fetch_rows(select(todo.c.todo_id).where(*self._scope(key))):
            raise unavailable()
        stmt = (select(event).join(todo, c.todo_id == todo.c.todo_id)
                .where(*self._scope(key)).order_by(c.row_version.desc()))
        page = page_result(self.db, stmt, query)
        page["items"] = [
            dict(version=r["row_version"], action=r["action"], actor=r["actor"], reason=r["reason"],
                 createdAt=_timestamp(r["created_at"]), changes=json.loads(r["changes_json"]))
            for r in page["items"]
        ]
        return page

    @staticmethod
    def _new(actor, key, values, now, source):
        return dict(**values, todo_id=key, row_version=1, source=source, created_by=actor,
                    created_at=now, is_deleted="N", status="pending")

    @classmethod
    def create_findings(cls, tx, actor, source, tasks):
        """Internal, bound first observations only. No update operation for machines."""
        if source not in ("ai", "system"):
            raise ValueError("invalid source")
        rows, links, events = [], [], []
        now = datetime.now()
        for task in tasks:
            key, asset = task["id"], task["asset"]
            if not asset["bindingId"]:
                raise ValueError("missing reviewed identity")
            values = dict(title=task["title"], description=task["description"], note="", resolution="",
                          priority=task["priority"], assignee=None, due_date=None, updated_by=actor, updated_at=now)
            rows.append(cls._new(actor, key, values, now, source))
            if task["native"]:
                links.append(dict(todo_id=key, asset_type=task["native"], asset_pk=task["pk"], active="Y"))
            reference = dict(assetType=task["native"] or asset["module"], assetId=asset["assetId"])
            changes = _changes({}, _to_item(rows[-1], [reference], now.date().isoformat()))
            events.append(cls._make_event(actor, key, 1, "create", "", changes))
        tx.add(todo, rows)
        tx.add(link, links)
        tx.add(event, events)

    def _event(self, key, version, action, reason, changes):
        return self._make_event(self.actor, key, version, action, reason, changes)

    @staticmethod
    def _make_event(actor, key, version, action, reason, changes):
        return dict(todo_id=key, row_version=version, actor=actor, action=action, reason=reason,
                    changes_json=json.dumps(changes, ensure_ascii=False), created_at=datetime.now())

    def _lock(self, keys):
        # A single UPDATE also starts the SQLite writer transaction before any
        # read. Always compare versions after locking, including on restore.
        self.db.execute(update(todo).where(todo.c.todo_id.in_(keys)).values(row_version=todo.c.row_version))

    @staticmethod
    def _transition(before, body):
        action = body.action
        if action == "restore":
            if not before["deleted"]:
                raise _conflict()
            return {"is_deleted": "N"}
        if before["deleted"]:
            raise _conflict()
        if action == "delete":
            return {"is_deleted": "Y"}
        allowed, status = TRANSITIONS[action]
        if before["status"] not in allowed:
            raise TodoError(409, "INVALID_TRANSITION", "当前状态不允许此操作")
        return {"status": status, **body.model_dump(include={"note", "resolution"}, exclude_none=True)}

    def save(self, body, key=None):
        action = getattr(body, "action", "update" if key else "create")
        operation = {"create": OPERATION_TYPE_CREATE, "delete": OPERATION_TYPE_DELETE}.get(
            action, OPERATION_TYPE_UPDATE
        )
        key = key or str(uuid4())
        # The generic operation log is independently readable. Keep all free
        # text, reasons and asset identities in the scope-checked history only.
        with operation_log_service.audit(module_name="治理待办", operation_type=operation,
                                         operation_object=key, operation_desc=action):
            before = {}
            if action in ("create", "update"):
                self._check_assignee(body.assignee)
            if action != "create":
                self._lock([key])
                before = self.detail(key)
                if before["version"] != body.version:
                    raise _conflict()
            if action in ("create", "update"):
                if before.get("deleted"):
                    raise _conflict()
                resolved = self.catalog.resolve(body.assets)
                if before.get("health") and _references(before["assets"]) != _references(resolved.values()):
                    raise TodoError(422, "ASSET_UNAVAILABLE", "体检关联不可变更")
                values = body.model_dump(include=set(FIELDS))
                values["due_date"] = values.pop("dueDate")
            else:
                values = self._transition(before, body)
            now = datetime.now()
            values.update(updated_by=self.actor, updated_at=now)
            if action == "create":
                self.db.execute(insert(todo).values(**self._new(self.actor, key, values, now, "manual")))
            else:
                changed = self.db.execute(update(todo).where(
                    todo.c.todo_id == key, todo.c.row_version == body.version
                ).values(**values, row_version=body.version + 1))
                if changed != 1:
                    raise _conflict()
            if action in ("create", "update") and not before.get("health"):
                self.catalog.replace(key, resolved)
            after = self.detail(key)
            changes = _changes(before, after)
            self.db.execute(insert(event).values(**self._event(key, after["version"], action, body.reason, changes)))
            return after

    def batch(self, body):
        versions = {target.id: target.version for target in body.items}
        keys = sorted(versions)
        patch = body.model_dump(include={"assignee", "priority"}, exclude_unset=True)
        if patch.get("priority") is None:
            patch.pop("priority", None)
        c = todo.c
        with operation_log_service.audit(module_name="治理待办", operation_type=OPERATION_TYPE_UPDATE,
                                         operation_desc="批量维护治理待办"):
            self._check_assignee(patch.get("assignee"))
            self._lock(keys)
            rows = self.db.fetch_rows(select(c.todo_id, c.row_version, c.assignee, c.priority).where(
                c.todo_id.in_(keys), c.is_deleted == "N", self.catalog.visible()
            ))
            if len(rows) != len(keys):
                raise unavailable()
            events = []
            for row in rows:
                key = row["todo_id"]
                if row["row_version"] != versions[key]:
                    raise _conflict()
                changes = _changes(row, {**row, **patch})
                events.append(self._event(key, versions[key] + 1, "batch", body.reason, changes))
            matched = or_(*(and_(c.todo_id == k, c.row_version == v) for k, v in versions.items()))
            changed = self.db.execute(update(todo).where(matched, c.is_deleted == "N").values(
                **patch, row_version=c.row_version + 1, updated_at=datetime.now(), updated_by=self.actor
            ))
            if changed != len(keys):
                raise _conflict()
            self.db.execute_many(insert(event), events)
            return {"updated": changed}
