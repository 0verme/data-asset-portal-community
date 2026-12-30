"""Core reads for field mappings. One live field belongs to exactly one table."""

from dataclasses import dataclass

from sqlalchemy import BigInteger, and_, case, distinct, false, func, literal, or_, select, true

from ..db.catalog_labels import TrimBrowserLabel, public_catalog_label
from ..db.code_ownership import ExactCode
from ..db.field_labels import FieldSearchText
from ..db.tables import data_source, mapping_field, mapping_table, upstream_system
from ..utils.catalog_id import decimal_catalog_id
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword
from .readiness import present

_T = mapping_table.c
_F = mapping_field.c
_U = upstream_system.c
_D = data_source.c
_SUPPORTED_LOAD_MODES = ("full", "incr", "incr_zip", "full_zip")


def active_tables(*, include_data_source=True):
    # The upstream system owns the mapping. A legacy catalog link is optional.
    tables = mapping_table.join(
        upstream_system,
        and_(_T.upstream_system_id == _U.system_pk, _T.is_deleted == "N", _U.is_deleted == "N"),
    )
    if include_data_source:
        return tables.outerjoin(data_source, _D.source_id == _T.data_source_id)
    return tables


def active_mappings():
    return active_tables().join(
        mapping_field, and_(_T.table_pk == _F.table_pk, _F.is_deleted == "N")
    )


def _identifier(column, raw):
    key = decimal_catalog_id(raw)
    return column == key if key is not None else false()


def _upstream_filter(params):
    # A historical signed BIGINT can look exactly like a legacy technical
    # identifier. Explicit PK lookup must never fall through to another scope.
    raw_pk = params.get("sourceSystemPk")
    signed = "" if raw_pk is None else str(raw_pk).strip()
    if signed:
        if not signed.removeprefix("-").isdecimal():
            return false()
        try:
            key = int(signed)
        except ValueError:
            return false()
        return _U.system_pk == literal(key, BigInteger()) if -(2**63) <= key < 2**63 else false()
    # Old links can carry the technical system_id, including hyphens.
    for key in ("sourceSystemId", "source_system_id", "upstreamSystemId"):
        raw = params.get(key)
        source = "" if raw is None else str(raw).strip()
        if source:
            return _identifier(_U.system_pk, source) if source.isdigit() else _U.system_id == source
    return None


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
        source = _upstream_filter(params)
        if source is not None:
            tables.append(source)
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

    def joined(self, *, lookup_parents=False):
        clauses = self.tables + self.fields
        return clauses + (self._keyword(lookup=lookup_parents),) if self.keyword else clauses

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
        headers = active_tables(include_data_source=False)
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


def _position(value):
    # Only the comparisons saturate. The response echoes the requested page.
    return literal(min(value, 2**63 - 1), BigInteger())


def source_options_page(params, profile, size, offset):
    """An upstream appears once if any live table has a live field."""
    field_exists = select(1).where(
        _F.table_pk == _T.table_pk, _F.is_deleted == "N",
    ).correlate(mapping_table).exists()
    table_exists = select(1).where(
        _T.upstream_system_id == _U.system_pk, _T.is_deleted == "N", field_exists,
    ).correlate(upstream_system).exists()
    statement = select(
        _U.system_pk, _U.system_name, _U.system_abbr, func.count().over().label("total"),
    ).where(_U.is_deleted == "N", table_exists)
    source = _upstream_filter(params)
    if source is not None:
        statement = statement.where(source)

    keyword = (params.get("keyword") or "").strip(TrimBrowserLabel.spaces).lower()
    if keyword:
        # Match the visible name and abbreviation, including text spanning both.
        def label(column):
            return func.coalesce(TrimBrowserLabel(public_catalog_label(column, profile)), "")

        display = label(_U.system_name) + " " + label(_U.system_abbr)
        statement = statement.where(FieldSearchText(display, keyword).like(
            f"%{escape_like_keyword(keyword)}%", escape=LIKE_ESCAPE_CHAR,
        ))

    order = (_U.system_name, _U.system_abbr, _U.system_pk)
    if not offset:
        return statement.order_by(*order).limit(size)
    # Return just the first row for its exact count if the page is past the end.
    ranked = statement.add_columns(func.row_number().over(order_by=order).label("pos")).subquery()
    start = _position(offset)
    return select(ranked).where(or_(
        and_(ranked.c.pos > start, ranked.c.pos <= _position(offset + size)),
        and_(ranked.c.pos == 1, ranked.c.total <= start),
    )).order_by(ranked.c.pos).limit(size)


def table_page(filters, order, size, offset):
    """One statement for exact total, ordered page keys and page-local detail."""
    base = _matching_table_keys(filters).add_columns(func.count().over().label("total"))
    start = _position(offset)
    if offset:
        # A later empty page still needs the total from this same snapshot. Keep
        # one key in that case, but never probe any of its fields. Cap only the
        # positional comparisons at the largest representable row count.
        end = _position(offset + size)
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


def _blank_rank(column):
    return case((_length(column) == 0, 1), else_=0)


def text_order(column, direction="ASC"):
    value = column.desc() if direction == "DESC" else column.asc()
    return [_blank_rank(column).asc(), value]


def source_order():
    return [
        *text_order(_U.system_name), *text_order(_U.system_abbr), _U.system_pk.asc(),
        *text_order(_T.source_table_name),
    ]


def _within_source_order():
    return [
        case((_F.field_order.is_(None), 1), else_=0).asc(), _F.field_order.asc(),
        *text_order(_F.source_field_name), *text_order(_T.target_table_name),
        *text_order(_F.target_field_name), _T.table_pk.asc(), _F.field_pk.asc(),
    ]


def field_order(custom):
    return [*custom, *source_order(), *_within_source_order()]


def _source_spans(filters):
    counts = select(_F.table_pk, func.count().label("n"))
    if filters.tables:
        counts = counts.select_from(active_mappings()).where(*filters.joined())
    else:
        counts = counts.where(*filters.active_fields())
    counts = counts.group_by(_F.table_pk).subquery("counts")

    # RANGE ends at the last peer. Tables with the same source interleave
    # by field order. Include the blank flag even on accent-insensitive DBs
    # where a nonblank combining mark may compare equal to an empty string.
    through = func.sum(counts.c.n).over(order_by=source_order(), range_=(None, 0))
    width = func.sum(counts.c.n).over(partition_by=(
        _U.system_pk, _blank_rank(_T.source_table_name), _T.source_table_name,
    ))
    return (
        select(_T.table_pk, through.label("through_row"), width.label("peer_count"))
        .select_from(active_tables().join(counts, counts.c.table_pk == _T.table_pk))
        .cte("spans")
    )


def _default_field_page(filters, size, start, end):
    spans = _source_spans(filters)
    total = select(func.max(spans.c.through_row).label("total")).subquery("matched")
    preceding = spans.c.through_row - spans.c.peer_count
    hits = (
        select(spans.c.table_pk, preceding.label("rows_before"))
        .where(spans.c.through_row > start, preceding < end)
        .subquery("hits")
    )
    # Each hit has at least one matching field in this statement. Preserve
    # the left side to let SQLite probe fields only for the selected sources.
    page_sources = hits.join(active_tables(), hits.c.table_pk == _T.table_pk).outerjoin(
        mapping_field, and_(_F.table_pk == _T.table_pk, _F.is_deleted == "N", *filters.joined()),
    )
    row = func.row_number().over(partition_by=hits.c.rows_before, order_by=_within_source_order())
    ranked = (
        select(_F.field_pk, _F.table_pk, (row + hits.c.rows_before).label("pos"))
        .select_from(page_sources).subquery("ranked")
    )
    keys = (
        select(ranked).where(ranked.c.pos > start, ranked.c.pos <= end)
        .limit(size).subquery("page_fields")
    )
    return total, keys, [keys.c.pos]


def _sorted_field_page(filters, order, size, start):
    # A user-selected field can order rows across unrelated sources. Guard
    # the global sort with the count and carry only the two keys to the page.
    where = filters.joined(lookup_parents=not filters.tables)
    total = (
        select(func.count().label("total")).select_from(active_mappings())
        .where(*where).cte("matched")
    )
    in_range = select(total.c.total).scalar_subquery() > start
    keys = (
        select(_F.field_pk, _F.table_pk).select_from(active_mappings()).where(*where, in_range)
        .order_by(*order).limit(size).offset(start).subquery("page_fields")
    )
    return total, keys, order


def field_page(filters, columns, custom, size, offset):
    """Hydrate page keys only. Keep one total row even on an empty page."""
    start = _position(offset)
    if custom:
        total, keys, order = _sorted_field_page(filters, field_order(custom), size, start)
    else:
        total, keys, order = _default_field_page(filters, size, start, _position(offset + size))
    page = (
        total.outerjoin(keys, true())
        .outerjoin(
            mapping_field,
            and_(_F.field_pk == keys.c.field_pk, _F.table_pk == keys.c.table_pk, _F.is_deleted == "N"),
        )
        .outerjoin(mapping_table, _T.table_pk == _F.table_pk)
        .outerjoin(upstream_system, _U.system_pk == _T.upstream_system_id)
        .outerjoin(data_source, _D.source_id == _T.data_source_id)
    )
    return select(*columns, total.c.total).select_from(page).order_by(*order)
