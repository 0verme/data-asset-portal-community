"""Portal dictionary ownership queries. Do not normalize or rewrite legacy data."""

from sqlalchemy import and_, case, func, or_, select

from ..contracts.parameter_dictionary import PORTAL_PARAM_CATEGORIES
from ..db.code_ownership import ExactCode, HeaderCode
from ..db.tables import code_category as category, code_item as item, manual_code_table as manual

_MANUAL = "与历史手工码表共用编码，暂时只读"
_CATEGORY = "历史分类编码存在冲突，需核对后再维护"
_ITEM = "存在未归属或编码冲突的历史条目，暂时只读"


def category_payload(row, count):
    return {
        "code": row["category_code"],
        "name": row["category_name"],
        "desc": row.get("category_desc") or "",
        "status": "enabled" if str(row.get("is_active") or "").upper() == "Y" else "disabled",
        "count": int(count or 0),
    }


def headers(codes):
    code = category.c.category_code
    return select(
        category.c.category_id, code, category.c.category_name,
        category.c.category_desc, category.c.is_active,
    ).where(code.in_(codes), ExactCode(code).in_(codes))


def ownership_check(code, *, configured):
    """Probe only this group, including disabled names and orphaned items."""
    manual_owner = select(manual.c.table_id).where(HeaderCode(manual.c.table_code) == code)
    alias = select(category.c.category_id).where(
        ExactCode(category.c.category_code) != code, HeaderCode(category.c.category_code) == code,
    )
    other_items = select(item.c.item_id)
    if configured:
        other_items = other_items.where(ExactCode(item.c.category_code) != code)
    other_items = other_items.where(func.upper(func.trim(item.c.category_code)) == code)
    # Keep the same priority as the management list.
    return select(case(
        (manual_owner.exists(), _MANUAL),
        (alias.exists(), _CATEGORY),
        (other_items.exists(), _ITEM),
    ).label("conflict"))


def _portal_key(expr):
    # Map using the database's comparison rules, including MySQL's configured
    # accent and case sensitivity. Return the actual portal key to the caller.
    return case({code: code for code in PORTAL_PARAM_CATEGORIES}, value=expr)


def _owners(column, *, aliases_only=False):
    query = select(HeaderCode(column).label("normalized"))
    if aliases_only:
        query = query.where(ExactCode(column).not_in(PORTAL_PARAM_CATEGORIES))
    names = query.subquery()
    return select(_portal_key(names.c.normalized).label("code")).where(
        names.c.normalized.in_(PORTAL_PARAM_CATEGORIES)
    ).distinct()


def item_totals():
    """Reduce matching raw spellings first, then return at most one row per group."""
    code = item.c.category_code
    raw = (
        select(func.min(code).label("spelling"), func.count().label("n"))
        .where(or_(
            ExactCode(code).in_(PORTAL_PARAM_CATEGORIES),
            func.upper(func.trim(code)).in_(PORTAL_PARAM_CATEGORIES),
        ))
        .group_by(ExactCode(code))
        .subquery()
    )
    groups = select(
        _portal_key(func.upper(func.trim(raw.c.spelling))).label("code"),
        raw.c.spelling, raw.c.n,
    ).subquery()
    # Derived expressions can lose the column's collation. Join with the
    # header on the left once per spelling. Check aliases separately so
    # even a variant counted by that join still makes the group read-only.
    group = groups.c
    counted = groups.outerjoin(category, and_(
        category.c.category_code == group.spelling,
        ExactCode(category.c.category_code) == ExactCode(group.code),
    ))
    return select(
        group.code,
        func.sum(case((category.c.category_id.is_not(None), group.n), else_=0)).label("item_count"),
        func.max(case((ExactCode(group.spelling) != ExactCode(group.code), 1), else_=0)).label("has_alias"),
    ).select_from(counted).group_by(group.code)


def portal_categories(fetch):
    configured = {row["category_code"]: row for row in fetch(headers(PORTAL_PARAM_CATEGORIES))}
    conflicts = {}
    counts = {}
    for row in fetch(item_totals()):
        code = row["code"]
        if code not in configured or row["has_alias"]:
            conflicts[code] = _ITEM
        counts[code] = row["item_count"]
    for row in fetch(_owners(category.c.category_code, aliases_only=True)):
        conflicts[row["code"]] = _CATEGORY
    for row in fetch(_owners(manual.c.table_code)):
        conflicts[row["code"]] = _MANUAL

    result = []
    for code, (name, usage) in PORTAL_PARAM_CATEGORIES.items():
        payload = (
            category_payload(configured[code], counts.get(code)) if code in configured
            else {"code": code, "name": name, "desc": "", "status": "disabled", "count": 0}
        )
        result.append({
            **payload,
            "usage": usage,
            "configured": code in configured,
            "readOnlyReason": conflicts.get(code),
        })
    return result
