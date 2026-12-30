"""Private, per-account catalog shortcuts and versioned notification read receipts."""

from datetime import datetime, timezone
from time import time_ns

from sqlalchemy import and_, delete, func, insert, or_, select

from ..application.errors import ApplicationError, AuthenticationRequiredError
from ..db.facade import database_transaction
from ..db.service import CoreAccess
from ..db.tables import (
    account_activity as activity, admin_user, asset_table, governance_todo as todo, menu_table,
)
from .governance_todo_catalog import CATALOG, TodoCatalog

ASSETS = {
    "dwm": CATALOG["table"],
    "indicator": CATALOG["indicator"],
    "report": CATALOG["report"],
    "apiAsset": CATALOG["api"],
}
RECENT_LIMIT = 30


class AccountError(ApplicationError):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status_code = status
        self.code = code


def record_password_notice(db: CoreAccess, user_id: int) -> None:
    """Keep just the latest security notice, in the password update transaction."""
    # The caller already holds the user row. Keep receipt versions independent
    # from the credential version, which must stay out of notification payloads.
    scope = and_(activity.c.user_id == user_id, activity.c.resource == "password")
    previous = db.fetch_rows(select(activity.c.resource_id).where(scope, activity.c.category == "notice"))
    version = int(previous[0]["resource_id"]) + 1 if previous else 1
    db.execute(delete(activity).where(scope))
    db.execute(insert(activity).values(
        user_id=user_id, category="notice", resource="password", resource_id=str(version),
        sequence_no=time_ns() // 1_000_000,
    ))


def _not_found():
    return AccountError(404, "ACCOUNT_ITEM_UNAVAILABLE", "该项目不存在或当前账号无权访问。")


def _entry(kind, row):
    result = dict(kind=kind, title=row["name"] or row["asset_key"], code=row["asset_key"])
    if kind == "dwm":
        # Route IDs may exceed the safe integer range in JavaScript.
        result.update(assetId=str(row["pk"]), code=row["table_name"],
                      title=row["table_cn_name"] or row["table_name"])
    return result


def _assets(kind):
    spec = ASSETS[kind]
    columns = spec.columns()
    if kind == "dwm":
        columns.extend([asset_table.c.table_name, asset_table.c.table_cn_name])
    return select(*columns).where(spec.table.c.is_deleted == "N")


class AccountActivity:
    def __init__(self, actor, session_version, grants):
        self.actor = actor
        self.session_version = session_version
        self.grants = grants
        self.db = CoreAccess(
            profile_getter=lambda: None,
            error_factory=lambda message: AccountError(503, "ACCOUNT_STORAGE_ERROR", message),
        )

    def _owner(self, *, lock=False):
        # Serialize writes for a single account, including concurrent tabs. Recheck
        # the session inside that transaction so an old cookie cannot follow a rename.
        stmt = select(admin_user.c.id).where(
            admin_user.c.username == self.actor, admin_user.c.session_version == self.session_version,
        )
        rows = self.db.fetch_rows(self.db.for_update(stmt) if lock else stmt)
        if not rows:
            raise AuthenticationRequiredError("当前登录已失效。")
        return int(rows[0]["id"])

    def _menus(self):
        menus = self.db.fetch_rows(select(menu_table.c.menu_code, menu_table.c.admin_only)
                                   .where(menu_table.c.is_active == "Y"))
        admin = any(permission in self.grants for permission in (
            "system:user:read", "system:user:write", "system:role:read", "system:role:write",
            "system:menu:read", "system:menu:write", "system:param:read", "system:param:write",
        ))
        return {m["menu_code"] for m in menus if m["admin_only"] != "Y" or admin}

    def _kinds(self):
        menus = self._menus()
        return {kind for kind, spec in ASSETS.items() if kind in menus and spec.permission in self.grants}

    def library(self):
        return self._library(self._owner(), self._kinds())

    def _library(self, owner, allowed):
        c = activity.c
        rows = self.db.fetch_rows(
            select(c.category, c.resource, c.resource_id)
            .where(c.user_id == owner, c.category.in_(("recent", "saved")))
            .order_by(c.sequence_no.desc(), c.resource, c.resource_id)
        )
        # Persist only stable numeric PKs. Resolve titles and codes in the live
        # catalog, never from the client or a snapshot taken before a revocation.
        live = {}
        for kind in allowed:
            ids = list({int(row["resource_id"]) for row in rows if row["resource"] == kind})
            for start in range(0, len(ids), 300):
                stmt = _assets(kind).where(ASSETS[kind].pk.in_(ids[start:start + 300]))
                for asset in self.db.fetch_rows(stmt):
                    live[kind, str(asset["pk"])] = _entry(kind, asset)
        result = {"saved": [], "recent": []}
        for row in rows:
            item = live.get((row["resource"], row["resource_id"]))
            if item is not None:
                result[row["category"]].append(item)
        return result

    def change(self, category, kind, key, enabled=True):
        with database_transaction():
            owner = self._owner(lock=True)
            allowed = self._kinds()
            if kind not in allowed:
                raise _not_found()
            spec = ASSETS[kind]
            if kind == "dwm":
                if not (key.isascii() and key.isdecimal() and len(key) <= 19 and 0 < int(key) < 2**63):
                    raise _not_found()
                key = int(key)
            matches = self.db.fetch_rows(_assets(kind).where(spec.key == key).limit(2))
            if len(matches) != 1 or str(matches[0]["asset_key"]) != str(key):
                raise _not_found()
            ref = str(matches[0]["pk"])
            c = activity.c
            scope = and_(c.user_id == owner, c.category == category)
            self.db.execute(delete(activity).where(scope, c.resource == kind, c.resource_id == ref))
            if enabled:
                last = self.db.fetch_rows(select(func.max(c.sequence_no).label("n")).where(scope))[0]["n"]
                self.db.execute(insert(activity).values(
                    user_id=owner, category=category, resource=kind, resource_id=ref,
                    sequence_no=max(time_ns() // 1000, int(last or 0) + 1),
                ))
                if category == "recent":
                    boundary = self.db.fetch_rows(select(c.sequence_no).where(scope)
                                                  .order_by(c.sequence_no.desc()).offset(RECENT_LIMIT).limit(1))
                    if boundary:
                        self.db.execute(delete(activity).where(scope, c.sequence_no <= boundary[0]["sequence_no"]))
            return self._library(owner, allowed)

    def clear_recent(self):
        with database_transaction():
            owner = self._owner(lock=True)
            self.db.execute(delete(activity).where(activity.c.user_id == owner, activity.c.category == "recent"))
            return self._library(owner, self._kinds())

    def _password(self, owner):
        rows = self.db.fetch_rows(select(activity.c.category, activity.c.resource_id, activity.c.sequence_no)
                                  .where(activity.c.user_id == owner, activity.c.resource == "password"))
        notices = {r["category"]: r for r in rows}
        if "notice" not in notices:
            return None
        note = notices["notice"]
        version = int(note["resource_id"])
        return dict(id="password", kind="password", title="登录密码已修改", version=version,
                    updatedAt=datetime.fromtimestamp(note["sequence_no"] / 1000, timezone.utc).isoformat(),
                    read=notices.get("seen", {}).get("sequence_no") == version)

    def _tasks(self, owner):
        if "governance_todo:read" not in self.grants or "governanceTodos" not in self._menus():
            return None
        c, a = todo.c, activity.c
        seen = and_(a.user_id == owner, a.category == "seen", a.resource == "todo",
                    a.resource_id == c.todo_id)
        return (
            select(c.todo_id, c.title, c.status, c.row_version, c.updated_at, c.due_date,
                   a.sequence_no.label("seen_version"))
            .select_from(todo.outerjoin(activity, seen))
            .where(c.assignee == self.actor, c.is_deleted == "N", TodoCatalog(self.db, self.grants).visible())
        )

    def notifications(self, page, page_size, unread_only=False):
        return self._notifications(self._owner(), page, page_size, unread_only)

    def _notifications(self, owner, page, page_size, unread_only):
        password = self._password(owner)
        tasks = self._tasks(owner)
        unread = int(password is not None and not password["read"])
        pinned = bool(password and (not unread_only or unread))
        total = int(pinned)
        items = [password] if pinned and page == 1 else []
        if tasks is not None:
            unseen = or_(activity.c.sequence_no.is_(None), activity.c.sequence_no != todo.c.row_version)
            unread_tasks = tasks.where(unseen)
            unseen_count = self._count(unread_tasks)
            unread += unseen_count
            visible = unread_tasks if unread_only else tasks
            total += unseen_count if unread_only else self._count(visible)
            limit = page_size - len(items)
            if limit and total > (page - 1) * page_size:
                start = max(0, (page - 1) * page_size - int(pinned))
                stmt = visible.order_by(todo.c.updated_at.desc(), todo.c.todo_id).limit(limit).offset(start)
                for r in self.db.fetch_rows(stmt):
                    items.append(dict(
                        id=r["todo_id"], kind="todo", title=r["title"], status=r["status"],
                        version=int(r["row_version"]), read=r["seen_version"] == r["row_version"],
                        dueDate=r["due_date"] or "", updatedAt=str(r["updated_at"]).replace(" ", "T"),
                    ))
        return dict(items=items, total=total, unread=unread, page=page, pageSize=page_size)

    def _count(self, stmt):
        return self.db.fetch_rows(select(func.count().label("n")).select_from(stmt.subquery()))[0]["n"]

    def mark_read(self, notice_id, version):
        # Save the version actually seen. A concurrent update must stay unread.
        with database_transaction():
            owner = self._owner(lock=True)
            receipts = []
            if notice_id in (None, "password"):
                password = self._password(owner)
                if password:
                    receipts.append(("password", "password", password["version"]))
            if notice_id != "password":
                tasks = self._tasks(owner)
                if tasks is not None:
                    stmt = tasks.with_only_columns(todo.c.todo_id, todo.c.row_version)
                    if notice_id is not None:
                        stmt = stmt.where(todo.c.todo_id == notice_id)
                    else:
                        stmt = stmt.where(or_(activity.c.sequence_no.is_(None),
                                              activity.c.sequence_no != todo.c.row_version))
                    receipts.extend(("todo", row["todo_id"], row["row_version"]) for row in self.db.fetch_rows(stmt))
            if notice_id is not None:
                if not receipts or receipts[0][1] != notice_id:
                    raise _not_found()
                if receipts[0][2] != version:
                    raise AccountError(409, "NOTICE_CHANGED", "通知已更新，请刷新后重新查看。")
            for offset in range(0, len(receipts), 300):
                batch = receipts[offset:offset + 300]
                self.db.execute(delete(activity).where(
                    activity.c.user_id == owner, activity.c.category == "seen",
                    or_(*(and_(activity.c.resource == kind,
                               activity.c.resource_id.in_([key for k, key, _ in batch if k == kind]))
                          for kind in {r[0] for r in batch})),
                ))
                self.db.insert_rows(activity, [
                    dict(user_id=owner, category="seen", resource=kind, resource_id=key, sequence_no=number)
                    for kind, key, number in batch
                ])
            return {"unread": self._notifications(owner, 1, 1, True)["unread"]}
