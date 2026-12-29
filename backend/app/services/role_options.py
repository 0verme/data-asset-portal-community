"""Read role labels for authorized user editors without fetching permission matrices."""

from sqlalchemy import case, func, literal, null, or_, select, true, union_all

from ..db.catalog_labels import ExactCatalogLabel, TrimCatalogLabel
from ..db.field_labels import FieldSearchText
from ..db.tables import rbac_role
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword

ENABLED_ROLE_FLAGS = ("Y", "YES", "TRUE", "1", "ACTIVE", "ENABLED")


def _enabled(flag):
    # Installed schemas use one-character flags. Avoid trimming every row
    # while preserving the service's historical longer spellings on SQLite.
    raw = ExactCatalogLabel(flag)
    normalized = ExactCatalogLabel(func.upper(TrimCatalogLabel(flag)))
    return case(
        (raw.in_(("Y", "y", "1")), 1),
        (raw.in_(("N", "n")), 0),
        (normalized.in_(ENABLED_ROLE_FLAGS), 1),
        else_=0,
    ) == 1


def _selected_code(column, code):
    # User and role responses have always exposed stripped, lowercase codes.
    # Prefer the indexed spelling. Only a missing key needs the historical
    # lookup, and two different legacy spellings must not pick a random role.
    exact = select(column).where(column == code, ExactCatalogLabel(column) == code)
    legacy = select(case((func.count() == 1, func.min(column)))).where(
        ExactCatalogLabel(func.lower(TrimCatalogLabel(column))) == code
    )
    return func.coalesce(exact.correlate(None).scalar_subquery(), legacy.correlate(None).scalar_subquery())


def _search_text(column, term):
    # Python expands capital dotted I to two code points. MySQL and the
    # PostgreSQL C locale do not, even when searching for the literal name.
    if "i" in term or "\u0307" in term:
        column = func.replace(column, "İ", "i\u0307")
    return FieldSearchText(column, term)


def role_options_statement(*, keyword, role_code, page, page_size):
    c = rbac_role.c
    roles = select(c.role_code, c.name, c.enabled, c.builtin)
    # The editor sends a stripped lowercase code. Compare using the primary
    # key's collation, exactly as assignment does. A case-sensitive database
    # can hold both Legacy and legacy, but only the second is addressable.
    code = func.lower(TrimCatalogLabel(c.role_code))
    matches = roles.where(
        _enabled(c.enabled),
        c.role_code == code,
        # Same shape as ROLE_CODE_RE. Checking length separately avoids a
        # costly bounded repetition for each matching row in PostgreSQL.
        func.length(c.role_code) <= 64,
        code.regexp_match(r"^[a-z][a-z0-9_-]*$"),
    )
    term = str(keyword or "").lower()
    if term:
        pattern = f"%{escape_like_keyword(term)}%"
        matches = matches.where(or_(*(
            _search_text(column, term).like(pattern, escape=LIKE_ESCAPE_CHAR)
            for column in (c.role_code, c.name)
        )))

    # Share a statement snapshot. A page beyond the last one still returns
    # the exact count. The selected role is independent of all filters.
    hits = matches.cte("role_matches")
    total = select(func.count().label("matched_total")).select_from(hits).subquery()
    chunk = (
        select(hits).order_by(hits.c.builtin.desc(), hits.c.role_code)
        .limit(page_size).offset(min((page - 1) * page_size, 2**63 - 1)).subquery()
    )
    rows = select(chunk, total.c.matched_total, literal(0).label("picked")).select_from(
        total.outerjoin(chunk, true())
    )
    if role_code:
        selected = roles.where(c.role_code == _selected_code(c.role_code, role_code))
        rows = union_all(rows, selected.add_columns(null(), literal(1)))
    result = rows.subquery()
    return select(result).order_by(result.c.picked, result.c.builtin.desc(), result.c.role_code)
