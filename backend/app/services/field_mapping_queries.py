"""Core reads for field mappings. One live field belongs to exactly one table."""

from dataclasses import dataclass

from sqlalchemy import BigInteger, and_, case, distinct, false, func, literal, or_, select

from ..db.code_ownership import ExactCode
from ..db.tables import data_source, mapping_field, mapping_table, upstream_system
from ..utils.catalog_id import decimal_catalog_id
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword
from .readiness import present

_T = mapping_table.c
_F = mapping_field.c
_U = upstream_system.c
_D = data_source.c
_SUPPORTED_LOAD_MODES = ("full", "incr", "incr_zip", "full_zip")


def active_tables():
    # The upstream system owns the mapping. A legacy catalog link is optional.
    return mapping_table.join(
        upstream_system,
        and_(_T.upstream_system_id == _U.system_pk, _T.is_deleted == "N", _U.is_deleted == "N"),
    ).outerjoin(data_source, _D.source_id == _T.data_source_id)


def active_mappings():
    return active_tables().join(
        mapping_field, and_(_T.table_pk == _F.table_pk, _F.is_deleted == "N")
    )


def _identifier(column, raw):
    key = decimal_catalog_id(raw)
    return column == key if key is not None else false()


def _like(column, pattern):
    return func.lower(func.coalesce(column, "")).like(pattern, escape=LIKE_ESCAPE_CHAR)


def _length(column):
    return func.coalesce(func.length(func.trim(column)), 0)


@dataclass(frozen=True)
class MappingFilters:
    """Separate conjuncts by owner. The global keyword can match either side."""

    tables: tuple
    fields: tuple
    keyword: str

    @classmethod
    def from_params(cls, params=None):
        params = params or {}

        def value(name):
            raw = params.get(name)
            return "" if raw is None else str(raw).strip()

        tables = []
        fields = []
        source = value("sourceSystemId") or value("source_system_id") or value("upstreamSystemId")
        if source:
            # Old links can carry the technical system_id, including hyphens.
            tables.append(_identifier(_U.system_pk, source) if source.isdigit() else _U.system_id == source)
        elif value("dataSourceId"):
            tables.append(_identifier(_D.source_id, value("dataSourceId")))
        if value("srcSystem"):
            tables.append(_U.system_name == value("srcSystem"))
        if value("tablePk"):
            tables.append(_identifier(_T.table_pk, value("tablePk")))

        for clauses, name, column in (
            (tables, "srcTable", _T.source_table_name),
            (tables, "targetTable", _T.target_table_name),
            (fields, "srcField", _F.source_field_name),
            (fields, "targetField", _F.target_field_name),
        ):
            text = value(name)
            if text:
                clauses.append(_like(column, f"%{escape_like_keyword(text.lower())}%"))

        empty = value("emptyComment")
        if empty == "yes":
            fields.append(_length(_F.source_field_comment) == 0)
        elif empty == "no":
            fields.append(_length(_F.source_field_comment) > 0)
        return cls(tuple(tables), tuple(fields), value("keyword").lower())

    def _keyword(self, *, lookup):
        pattern = f"%{escape_like_keyword(self.keyword)}%"
        parent = or_(*(_like(col, pattern) for col in (
            _U.system_name, _U.system_abbr, _U.system_id, _D.source_name, _D.source_code,
            _T.source_table_name, _T.source_table_cn, _T.target_table_name,
        )))
        if lookup:
            # Evaluate the eight parent expressions once per table on broad scans.
            matched = select(_T.table_pk).select_from(active_tables()).where(parent).correlate(None)
            parent = _F.table_pk.in_(matched)
        return or_(parent, *(_like(col, pattern) for col in (
            _F.source_field_name, _F.source_field_type, _F.source_field_comment,
            _F.target_field_name, _F.mapping_rule,
        )))

    def joined(self):
        clauses = self.tables + self.fields
        return clauses + (self._keyword(lookup=False),) if self.keyword else clauses

    def active_fields(self):
        """Predicates that can run before joining table headers on broad reads."""
        if self.tables:
            raise ValueError("Parent filters require an active table join")
        clauses = (_F.is_deleted == "N", *self.fields)
        return clauses + (self._keyword(lookup=True),) if self.keyword else clauses


def mapping_stats(filters):
    def count_if(condition):
        return func.count(case((condition, 1)))

    # Group only the mapping key. Restrict selective parent queries before grouping.
    counts = select(
        _F.table_pk,
        func.count(_F.field_pk).label("fields"),
        count_if(present(_F.target_field_name)).label("mapped"),
        count_if(_length(_F.source_field_comment) == 0).label("empty_comments"),
    )
    if filters.tables:
        counts = counts.select_from(active_mappings()).where(*filters.joined())
        headers = mapping_table
    else:
        counts = counts.where(*filters.active_fields())
        headers = active_tables()
    per_table = counts.group_by(_F.table_pk).subquery("per_table")
    configured = and_(
        _length(_T.target_layer_code) > 0,
        _length(_T.target_table_name) > 0,
        ExactCode(_T.load_mode).in_(_SUPPORTED_LOAD_MODES),
    )
    return select(
        func.count(distinct(_T.upstream_system_id)).label("source_system_count"),
        func.count().label("source_table_count"),
        count_if(configured).label("configured_table_count"),
        func.sum(per_table.c.fields).label("field_count"),
        func.sum(per_table.c.mapped).label("mapped_field_count"),
        func.sum(per_table.c.empty_comments).label("empty_comment_count"),
    ).select_from(headers.join(per_table, per_table.c.table_pk == _T.table_pk))


def _matching_table_keys(filters):
    if not filters.keyword:
        # Indexed existence keeps table counts independent of field fanout.
        found = select(1).select_from(mapping_field).where(
            _F.table_pk == _T.table_pk, _F.is_deleted == "N", *filters.fields
        ).correlate(mapping_table).exists()
        return select(_T.table_pk).select_from(active_tables()).where(*filters.tables, found)
    if not filters.tables:
        # A correlated OR across headers and fields defeats the semi-join.
        matched = select(_F.table_pk).where(*filters.active_fields()).group_by(_F.table_pk).subquery("matched")
        return select(_T.table_pk).select_from(active_tables().join(matched, matched.c.table_pk == _T.table_pk))
    return (
        select(_T.table_pk).select_from(active_mappings()).where(*filters.joined())
        .group_by(_T.table_pk, _T.source_table_name, _T.target_table_name, _U.system_name, _U.system_abbr, _U.system_pk)
    )


def table_page(filters, order, size, offset):
    """One statement for exact total, ordered page keys and page-local detail."""
    base = _matching_table_keys(filters).add_columns(func.count().over().label("total"))
    start = literal(min(offset, 2**63 - 1), BigInteger())
    if offset:
        # A later empty page still needs the total from this same snapshot. Keep
        # one key in that case, but never probe any of its fields. Cap only the
        # positional comparisons at the largest representable row count.
        end = literal(min(offset + size, 2**63 - 1), BigInteger())
        ranked = base.add_columns(func.row_number().over(order_by=order).label("pos")).subquery("ranked")
        selected = select(ranked.c.table_pk, ranked.c.total).where(or_(
            and_(ranked.c.pos > start, ranked.c.pos <= end),
            and_(ranked.c.pos == 1, ranked.c.total <= start),
        ))
    else:
        selected = base.order_by(*order)
    keys = selected.limit(size).subquery("page_keys")
    field_key = case((keys.c.total > start, keys.c.table_pk)) if offset else keys.c.table_pk
    page = keys.join(active_tables(), _T.table_pk == keys.c.table_pk).join(
        mapping_field,
        and_(_F.table_pk == field_key, _F.is_deleted == "N", *filters.joined()),
        isouter=bool(offset),
    )
    return page, func.max(keys.c.total).label("total")
