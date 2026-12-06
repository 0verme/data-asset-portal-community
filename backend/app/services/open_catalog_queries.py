"""Bounded catalog queries shared by the asset service's machine read operations."""

from sqlalchemy import (
    Boolean,
    Integer,
    String,
    and_,
    case,
    column,
    exists,
    func,
    or_,
    select,
    values,
)

from ..db.tables import asset_field, asset_table
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword
from .asset_field_match import ASSET_FIELD_ACTIVE_VALUE


def table_grants(tables):
    return (
        values(
            column("id", Integer),
            column("name", String),
            column("searchable", Boolean),
            column("domain", String),
            column("qualified", String),
        )
        .data([(t.assetId, t.name, t.searchable, t.domain, t.qualifiedName) for t in tables])
        .cte("permitted_tables")
    )


def field_grants(tables):
    rows = [(t.assetId, f.fieldId, f.name, f.searchable, f.dataType) for t in tables for f in t.fields]
    if not rows:
        return None
    return (
        values(
            column("parent", Integer),
            column("id", Integer),
            column("name", String),
            column("searchable", Boolean),
            column("data_type", String),
        )
        .data(rows)
        .cte("permitted_fields")
    )


def visible_tables(grants):
    t = asset_table.c
    return grants.join(
        asset_table,
        and_(
            t.asset_id == grants.c.id,
            t.table_name == grants.c.name,
            t.is_deleted == "N",
            or_(t.asset_type.is_(None), t.asset_type == "table"),
        ),
    )


def visible_fields(grants):
    f = asset_field.c
    return grants.join(
        asset_field,
        and_(
            f.field_id == grants.c.id,
            f.asset_id == grants.c.parent,
            f.field_name == grants.c.name,
            f.is_deleted == ASSET_FIELD_ACTIVE_VALUE,
        ),
    )


def search(read, tables, keyword, domain, limit):
    if not tables:
        return []
    g = table_grants(tables)
    t = asset_table.c
    statement = select(t.asset_id, t.table_name).select_from(visible_tables(g))
    if domain:
        statement = statement.where(g.c.domain == domain, t.domain_code == g.c.domain)
    if keyword:
        pattern = "%" + escape_like_keyword(keyword.lower()) + "%"

        def matches(name):
            return func.lower(name).like(pattern, escape=LIKE_ESCAPE_CHAR)

        predicates = [and_(g.c.searchable.is_(True), matches(g.c.name))]
        fields = field_grants(tables)
        if fields is not None:
            match = (
                select(1)
                .select_from(visible_fields(fields))
                .where(fields.c.parent == t.asset_id, fields.c.searchable.is_(True), matches(fields.c.name))
            )
            predicates.append(exists(match))
        statement = statement.where(or_(*predicates))
    return read(statement.order_by(t.asset_id).limit(limit + 1))


def schema_page(read, tables, asset_id, after, limit):
    granted = [t for t in tables if t.assetId == asset_id]
    if not granted:
        return None, []
    g = table_grants(granted)
    t = asset_table.c
    table = read(
        select(
            t.asset_id,
            t.table_name,
            case((t.qualified_name == g.c.qualified, g.c.qualified)).label("qualified"),
        )
        .select_from(visible_tables(g))
        .limit(1)
    )
    if not table:
        return None, []
    fields = field_grants(granted)
    if fields is None:
        return table[0], []
    f = asset_field.c
    page = (
        select(
            f.field_id,
            f.field_name,
            case((f.data_type == fields.c.data_type, fields.c.data_type)).label("data_type"),
        )
        .select_from(visible_fields(fields))
        .where(f.asset_id == asset_id, f.field_id > after)
        .order_by(f.field_id)
        .limit(limit + 1)
    )
    return table[0], read(page)
