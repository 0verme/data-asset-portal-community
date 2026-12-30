"""The same live catalog boundary applies to tasks, free text and their history."""

from dataclasses import dataclass

from sqlalchemy import BigInteger, and_, false, func, insert, or_, select, type_coerce, update

from ..application.errors import ApplicationError
from ..db.tables import (
    admin_user as user, api_asset, asset_table, governance_todo as todo,
    governance_todo_asset as link, indicator_item, rbac_role, rbac_role_permission,
    report_asset,
)
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword


class TodoError(ApplicationError):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status_code = status
        self.code = code


def unavailable():
    return TodoError(404, "TODO_NOT_FOUND", "待办不存在或不可见")


def search_text(q, *columns):
    term = "%" + escape_like_keyword(q.lower()) + "%"
    return or_(*(func.lower(c).like(term, escape=LIKE_ESCAPE_CHAR) for c in columns))


def page_result(db, statement, query):
    total = db.fetch_rows(select(func.count().label("n")).select_from(statement.order_by(None).subquery()))
    rows = db.fetch_rows(statement.limit(query.pageSize).offset((query.page - 1) * query.pageSize))
    return dict(items=rows, total=total[0]["n"], page=query.page, pageSize=query.pageSize)


@dataclass(frozen=True)
class Catalog:
    permission: str
    table: object
    pk: object
    key: object
    name: object

    def columns(self):
        fields = [self.pk.label("pk"), self.key.label("asset_key"), self.name.label("name")]
        if self.table is asset_table:
            fields.append(asset_table.c.schema_name)
        return fields

    def live(self):
        active = self.table.c.is_deleted == "N"
        # Numeric warehouse route IDs must round-trip through JavaScript.
        return and_(active, self.pk.between(1, 9007199254740991)) if self.table is asset_table else active


# The portable legacy declaration uses Integer; PostgreSQL and MySQL store
# BIGINT. Bind range checks and route keys without narrowing valid IDs.
_TABLE_ID = type_coerce(asset_table.c.asset_id, BigInteger())
CATALOG = {
    "table": Catalog("asset:read", asset_table, _TABLE_ID, _TABLE_ID,
                     asset_table.c.table_name),
    "indicator": Catalog("indicator:read", indicator_item, indicator_item.c.indicator_pk,
                         indicator_item.c.indicator_id, indicator_item.c.indicator_name),
    "report": Catalog("report:read", report_asset, report_asset.c.report_pk,
                      report_asset.c.report_code, report_asset.c.report_name),
    "api": Catalog("api_asset:read", api_asset, api_asset.c.api_pk, api_asset.c.api_code, api_asset.c.api_name),
}


def _asset(kind, row):
    name = f"{row['schema_name']}.{row['name']}" if kind == "table" else row["name"]
    return dict(assetType=kind, assetId=str(row["asset_key"]), name=name)


def _bad_asset():
    return TodoError(422, "ASSET_UNAVAILABLE", "关联资产不可用，请重新选择")


class TodoCatalog:
    def __init__(self, db, permissions):
        from .health_reports import modules_for
        self.modules = modules_for(permissions)
        self.db = db
        self.allowed = {k: v for k, v in CATALOG.items() if v.permission in permissions}

    def visible(self):
        # A removed link may still be described by an earlier note, title or event.
        # Reject the entire task before counting or paging if any reference fails.
        permitted = [
            and_(link.c.asset_type == kind,
                 select(1).where(spec.pk == link.c.asset_pk, spec.live()).correlate(link).exists())
            for kind, spec in self.allowed.items()
        ]
        from .health_reports import machine_task_visible
        bound = todo.c.source == "manual"
        if self.modules:
            bound = or_(bound, and_(todo.c.source.in_(("ai", "system")), machine_task_visible(self.modules)))
        return bound & ~select(1).where(
            link.c.todo_id == todo.c.todo_id, ~or_(false(), *permitted)
        ).correlate(todo).exists()

    def choices(self, query):
        kind = query.assetType
        spec = self.allowed.get(kind)
        if not spec:
            raise _bad_asset()
        stmt = select(*spec.columns()).where(spec.live())
        if query.q:
            if kind == "table":
                c = asset_table.c
                matching = search_text(query.q, c.table_name, c.table_cn_name, c.schema_name,
                                       c.schema_name + "." + c.table_name)
                if query.q.isascii() and query.q.isdigit() and len(query.q) < 19:
                    matching = or_(matching, spec.pk == int(query.q))
            else:
                matching = search_text(query.q, spec.key, spec.name)
            stmt = stmt.where(matching)
        page = page_result(self.db, stmt.order_by(spec.name, spec.pk), query)
        page["items"] = [_asset(kind, row) for row in page["items"]]
        return page

    def resolve(self, refs):
        """Accept only exact public route keys and persist stable numeric identities."""
        requested = {(a.assetType, a.assetId) for a in refs}
        if len(requested) != len(refs):
            raise _bad_asset()
        result = {}
        for kind, spec in self.allowed.items():
            ids = [key for k, key in requested if k == kind]
            if not ids:
                continue
            if kind == "table":
                ids = [int(i) for i in ids if i.isascii() and i.isdigit() and len(i) < 19]
            rows = self.db.fetch_rows(
                select(*spec.columns()).where(spec.live(), spec.key.in_(ids)).order_by(spec.pk).with_for_update()
            )
            for row in rows:
                result[(kind, row["pk"])] = _asset(kind, row)
        if {(a["assetType"], a["assetId"]) for a in result.values()} != requested:
            raise _bad_asset()
        return result

    def active(self, ids):
        """At most one join per family per page, independent of the number of tasks."""
        assets = {key: [] for key in ids}
        if not assets:
            return assets
        for kind, spec in self.allowed.items():
            rows = self.db.fetch_rows(
                select(link.c.todo_id, *spec.columns())
                .select_from(link.join(spec.table, link.c.asset_pk == spec.pk))
                .where(link.c.todo_id.in_(ids), link.c.active == "Y",
                       link.c.asset_type == kind, spec.live())
                .order_by(link.c.todo_id, spec.pk)
            )
            for row in rows:
                assets[row["todo_id"]].append(_asset(kind, row))
        return assets

    def replace(self, key, resolved):
        # Keep the historical authorization boundary, including detached links.
        self.db.execute(update(link).where(link.c.todo_id == key, link.c.active == "Y").values(active="N"))
        if not resolved:
            return
        target = or_(*(and_(link.c.asset_type == kind, link.c.asset_pk == pk) for kind, pk in resolved))
        rows = self.db.fetch_rows(
            select(link.c.asset_type, link.c.asset_pk).where(link.c.todo_id == key, target)
        )
        previous = {(r["asset_type"], r["asset_pk"]) for r in rows}
        if previous:
            self.db.execute(update(link).where(link.c.todo_id == key, target).values(active="Y"))
        new = [dict(todo_id=key, asset_type=kind, asset_pk=pk, active="Y")
               for kind, pk in resolved if (kind, pk) not in previous]
        if new:
            self.db.execute_many(insert(link), new)


def assignees():
    """A minimal picker, never the administrative directory or its protected fields."""
    role, grant = rbac_role.c, rbac_role_permission.c
    return (
        select(user.c.username, user.c.display_name)
        .join(rbac_role, role.role_code == user.c.role)
        .join(rbac_role_permission, grant.role_code == role.role_code)
        .where(user.c.status == "ACTIVE", role.enabled == "Y", grant.permission_code == "governance_todo:read")
    )
