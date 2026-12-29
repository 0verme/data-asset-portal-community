"""Bound API asset navigation and the public system master picker."""

from sqlalchemy import and_, case, func, literal, null, or_, select, true, union_all

from ..db.catalog_labels import public_catalog_label
from ..db.field_labels import FieldSearchText
from ..db.tables import api_asset, system_table
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword


def facet_statement(provider, filters):
    """Keep low-cardinality buckets global, optionally counting an exact filter in the same pass."""
    c = api_asset.c
    active = c.is_deleted == "N"
    count = func.count().label("count")
    matched = [func.count(case((and_(*filters), 1))).label("matched")] if filters else []
    if provider == "mysql":
        # ai_ci groups GET and get together. Folding pairs in Python could
        # split an existing bucket if its spelling varies between statuses.
        return union_all(
            select(c.status_code, null().label("method_code"), count, *matched)
            .where(active).group_by(c.status_code),
            select(null(), c.method_code, count, *([literal(0)] if filters else []))
            .where(active).group_by(c.method_code),
        )
    return (
        select(c.status_code, c.method_code, count, *matched)
        .where(active)
        .group_by(c.status_code, c.method_code)
    )


def asset_page_statement(columns, source, clauses, *, page, size, window, keyword):
    """Keep late filtered pages and the clamped final page in a single search."""
    c = api_asset.c
    offset = (page - 1) * size
    total = func.count().over().label("matched_total")
    if not window or not offset:
        statement = select(*columns).select_from(source).where(*clauses)
        if window:
            statement = statement.add_columns(total)
        return statement.order_by(c.api_code).limit(size).offset(offset)

    # Only rank matching keys. Fetch wide metadata for this page after the
    # bounds are known, including when the requested offset is past the end.
    ranked = (
        select(c.api_pk, total, func.row_number().over(order_by=c.api_code).label("position_no"))
        .select_from(source if keyword else api_asset)
        .where(*clauses)
        .subquery()
    )
    last = ranked.c.matched_total - 1
    start = case((ranked.c.matched_total <= offset, last - (last % size)), else_=offset)
    keys = (
        select(ranked.c.api_pk, ranked.c.matched_total)
        .where(ranked.c.position_no > start, ranked.c.position_no <= offset + size)
        .subquery()
    )
    return (
        select(*columns, keys.c.matched_total)
        .select_from(source.join(keys, keys.c.api_pk == c.api_pk))
        .order_by(c.api_code)
        .limit(size)
    )


def browser_system_id(value):
    """Only opt-in portal views use strings for IDs outside JS safe integers."""
    return str(value) if value is not None and abs(value) >= 2**53 else value


def system_columns():
    c = system_table.c
    return (
        c.system_id.label("id"), c.system_code.label("code"), c.system_name.label("name"),
        c.system_abbr.label("short_name"), c.system_type.label("type"), c.status_code.label("status"),
    )


def system_page_statement(*, keyword, profile, used_only, selected_id, page, page_size):
    """One snapshot for the exact total, a stable page and an independent selected identity."""
    c = system_table.c
    options = select(*system_columns()).where(c.is_deleted == "N")
    if used_only:
        key = api_asset.c.system_id
        used = (
            select(key, func.count().label("count"))
            .where(api_asset.c.is_deleted == "N", key.is_not(None))
            .group_by(key)
            .cte("api_usage")
        )
        options = options.join(used, used.c.system_id == c.system_id).add_columns(used.c.count)

    # Match the native select's literal substring on the *visible* label,
    # including whitespace. Never let a hidden locator affect the count.
    term = str(keyword or "").lower()
    filtered = options
    if term:
        pattern = f"%{escape_like_keyword(term)}%"
        filtered = filtered.where(or_(*(
            FieldSearchText(public_catalog_label(column, profile), term).like(
                pattern, escape=LIKE_ESCAPE_CHAR,
            )
            for column in (c.system_name, c.system_abbr)
        )))

    if page == 1:
        # No returned row already means zero. Do not materialize and
        # rescan every matching label for the most common request.
        rows = (
            filtered.add_columns(func.count().over().label("matched_total"), literal(0).label("is_selected"))
            .order_by(c.system_name, c.system_id)
            .limit(page_size)
        )
        if selected_id is None:
            return rows
        rows = select(rows.subquery())
    else:
        # The total must survive an empty deep page, in the same snapshot.
        matches = filtered.cte("matching_systems")
        total = select(func.count().label("matched_total")).select_from(matches).subquery()
        offset = min((page - 1) * page_size, 2**63 - 1)
        chunk = select(matches).order_by(matches.c.name, matches.c.id).limit(page_size).offset(offset).subquery()
        rows = select(chunk, total.c.matched_total, literal(0).label("is_selected")).select_from(
            total.outerjoin(chunk, true())
        )
    if selected_id is not None:
        rows = union_all(rows, options.where(c.system_id == selected_id).add_columns(null(), literal(1)))
    result = rows.subquery()
    return select(result).order_by(result.c.is_selected, result.c.name, result.c.id)
