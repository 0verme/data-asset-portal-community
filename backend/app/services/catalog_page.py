"""Shared SQL for report and indicator catalogs with global sidebar counts."""

from sqlalchemy import and_, case, func, or_, select

from ..db.catalog_labels import public_catalog_label
from ..db.code_ownership import ExactCode
from ..security.public_field_policy import redact_public_text
from ..utils.indicator_dimension import normalize_dimension_code
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword


def visible_keyword(columns, keyword, profile):
    """Use literal LIKE on the same labels that leave the API."""
    pattern = "%" + escape_like_keyword(str(keyword).strip().lower()) + "%"
    return or_(*(
        func.lower(func.coalesce(public_catalog_label(column, profile), "")).like(
            pattern, escape=LIKE_ESCAPE_CHAR
        )
        for column in columns
    ))


def visible_value(column, value, profile):
    # Sidebar keys are case, accent and trailing-space sensitive, including
    # on MySQL databases whose default collation ignores the differences.
    return ExactCode(public_catalog_label(column, profile)) == value


def matching_count(conditions):
    return func.count(case((and_(*conditions), 1))) if conditions else func.count()


def _counts(fetch, fields, live, conditions, profile):
    # Group the stored spelling first. Normalize and redact each bucket once,
    # merging counts when different spellings share one visible label.
    columns = list(fields.values())
    statement = select(
        *(func.min(column).label(column.name) for column in columns),
        func.count().label("total"),
    ).where(live).group_by(*(ExactCode(column) for column in columns))
    if conditions:
        statement = statement.add_columns(matching_count(conditions).label("matched"))
    facets = {key: {} for key in fields}
    total = matched = 0
    for row in fetch(statement):
        count = int(row["total"])
        total += count
        matched += int(row["matched"]) if conditions else count
        for key, column in fields.items():
            value = row[column.name]
            if key == "dimension":
                value = normalize_dimension_code(value)
            elif not value:
                continue
            else:
                value = redact_public_text(value, profile)
            group = facets[key]
            group[value] = group.get(value, 0) + count
    return total, matched, facets


def catalog_page(fetch, statement, key, fields, filters, ordering, page, size, *, keyword, profile):
    """Return ordered rows, matching total, global total and global facets.

    The leading predicate is the catalog's live-row scope. Simple filters
    share that aggregation. For substring searches, count over narrow keys
    so source matches run once and wide JSON stays out of the window.
    """
    live, *conditions = filters
    total, matched, facets = _counts(fetch, fields, live, [] if keyword else conditions, profile)
    offset = (page - 1) * size
    rows = []
    if keyword:
        filtered = statement.where(*filters)
        if offset < total:
            keys = filtered.with_only_columns(
                key.label("page_key"), func.count().over().label("matches"),
                maintain_column_froms=True,
            ).order_by(*ordering).limit(size).offset(offset).subquery()
            rows = fetch(
                statement.add_columns(keys.c.matches).join(keys, key == keys.c.page_key)
                .order_by(*ordering)
            )
        if rows:
            matched = int(rows[0]["matches"])
        elif offset and total:
            # A non-first empty window carries no count. Never bind a caller's
            # oversized offset when the global count already rules out rows.
            count = filtered.with_only_columns(func.count().label("total"), maintain_column_froms=True)
            matched = int(fetch(count)[0]["total"])
        else:
            matched = 0
    elif offset < matched:
        rows = fetch(statement.where(*filters).order_by(*ordering).limit(size).offset(offset))
    return rows, matched, total, facets
