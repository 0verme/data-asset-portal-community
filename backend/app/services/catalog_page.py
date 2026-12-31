"""Shared SQL for catalog pages and their sidebar counts."""

from sqlalchemy import and_, case, false, func, or_, select

from ..db.catalog_labels import public_catalog_label
from ..db.code_ownership import ExactCode
from ..db.field_labels import CatalogSearchText
from ..security.public_field_policy import redact_public_text
from ..utils.indicator_dimension import normalize_dimension_code
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword


def visible_keyword(columns, keyword, profile):
    """Use literal LIKE on the same labels that leave the API."""
    term = str(keyword).strip().lower()
    # PostgreSQL text cannot contain NUL and SQLite LIKE silently truncates
    # the pattern at the first NUL. Never treat a truncated term as a match.
    if "\x00" in term:
        return false()
    pattern = "%" + escape_like_keyword(term) + "%"
    return or_(*(
        CatalogSearchText.folded(column, profile, term).like(pattern, escape=LIKE_ESCAPE_CHAR)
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


MAX_ROWS = 2**63 - 1


def keyed_page(fetch, build, key, filtered, ordering, offset, size, *, total=None):
    """Count narrow hits once, then build the payload only for keys on this page.

    The filtered source and the payload joins must have at most one row per
    primary key. A known catalog size bounds the rank even before filtering.
    """
    if total == 0:
        return [], 0
    if offset >= (total if total is not None else MAX_ROWS):
        # No possible page, and the caller's offset may not fit a database integer.
        count = filtered.with_only_columns(func.count().label("total"), maintain_column_froms=True)
        return [], int(fetch(count)[0]["total"])

    hits = filtered.with_only_columns(
        key.label("page_key"), func.count().over().label("matches"), maintain_column_froms=True,
    )
    if not offset:
        keys = hits.order_by(*ordering).limit(size).subquery()
        query = build(keys.join(key.table, key == keys.c.page_key)).add_columns(keys.c.matches).order_by(*ordering)
    else:
        # Keep a single count even when the last hit is before this page.
        # A count-only row must never fetch the corresponding wide JSON.
        ranked = hits.add_columns(func.row_number().over(order_by=ordering).label("position")).subquery()
        keys = select(ranked).where(or_(
            ranked.c.position.between(offset + 1, min(MAX_ROWS, offset + size)),
            and_(ranked.c.matches <= offset, ranked.c.position == 1),
        )).limit(size).subquery()
        # Start at the page keys. Wrapping all payload joins in a derived
        # table here makes SQLite materialize the entire indicator catalog.
        page_key = case((keys.c.matches > offset, keys.c.page_key))
        query = build(keys.outerjoin(key.table, key == page_key)).add_columns(keys.c.matches).order_by(keys.c.position)
    rows = fetch(query)
    matched = int(rows[0]["matches"]) if rows else 0
    return (rows if offset < matched else []), matched


def catalog_page(fetch, build, key, fields, filters, ordering, page, size, *, keyword, profile):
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
        filtered = build(key.table).where(*filters)
        rows, matched = keyed_page(fetch, build, key, filtered, ordering, offset, size, total=total)
    elif offset < matched:
        rows = fetch(build(key.table).where(*filters).order_by(*ordering).limit(size).offset(offset))
    return rows, matched, total, facets
