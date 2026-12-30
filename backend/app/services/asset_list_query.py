"""Database predicates and page keys for asset keyword drill-down."""
from __future__ import annotations

from sqlalchemy import BigInteger, String, case, cast, func, literal, or_, select

from ..db.catalog_labels import TrimCatalogLabel, asset_match_text
from ..db.tables import asset_domain, asset_field, asset_table
from ..security.public_field_policy import public_key_visible
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword
from .asset_field_match import ASSET_FIELD_ACTIVE_VALUE, ASSET_FIELD_MATCH_COLUMNS
from .search_synonyms import SearchExpansion, expand_search_query


def asset_keyword(raw, mode) -> str | SearchExpansion:
    word = str(raw or "").strip()
    if word and mode == "expanded":
        # Never accept a client-supplied list of terms or SQL patterns.
        return expand_search_query(word) or word
    return word


def _matches(columns, keyword, profile):
    terms = keyword.terms if isinstance(keyword, SearchExpansion) else (keyword,)
    # PostgreSQL can re-run like_escape for each row of a generic plan.
    # Keep an explicit escape whenever a literal could change meaning,
    # including a backslash (the default escape on some databases).
    patterns = []
    for term in terms:
        text = term.lower()
        escaped = escape_like_keyword(text)
        escape = LIKE_ESCAPE_CHAR if escaped != text or "\\" in text else None
        patterns.append((f"%{escaped}%", escape))
    # Use the same text conversion as the portal. In MySQL, CAST AS CHAR
    # compares in the connection collation, which may differ from the column.
    return or_(*(
        func.lower(func.coalesce(cast(asset_match_text(column, profile), String), "")).like(pattern, escape=escape)
        for column in columns for pattern, escape in patterns
    ))


def _matching_field(keyword, profile):
    return (
        asset_field.c.asset_id == asset_table.c.asset_id,
        asset_field.c.is_deleted == ASSET_FIELD_ACTIVE_VALUE,
        _matches((asset_field.c[name] for name, _ in ASSET_FIELD_MATCH_COLUMNS), keyword, profile),
    )


def matches_asset(keyword, profile):
    table = asset_table.c
    columns = (
        table.table_name, table.table_cn_name, asset_domain.c.domain_name, table.domain_code,
        table.schema_name, table.layer_code, table.owner_name, table.grain_desc, table.cycle_desc, table.table_desc,
    )
    visible = (column for column in columns if public_key_visible(column.name, profile))
    # One existence check for the whole union, even for six expansion terms.
    fields = select(1).where(*_matching_field(keyword, profile)).correlate(asset_table)
    return or_(_matches(visible, keyword, profile), fields.exists())


def field_preview(keyword, profile):
    """Only the first live matching field in the displayed asset's field order."""
    field = asset_field.c
    label = func.coalesce(
        func.nullif(TrimCatalogLabel(field.field_cn_name), ""), TrimCatalogLabel(field.field_desc), "",
    )
    return (
        select(TrimCatalogLabel(field.field_name).concat(" ").concat(label))
        .where(*_matching_field(keyword, profile))
        .correlate(asset_table)
        .order_by(field.field_order, field.field_name, field.field_id)
        .limit(1)
        .scalar_subquery()
        .label("field_match")
    )


def keyword_page(source, clauses, order, offset, size):
    """A deep page must not repeat a field search just to count an empty page."""
    ranked = (
        select(
            asset_table.c.asset_id,
            func.count().over().label("total_count"),
            func.row_number().over(order_by=order).label("pos"),
        )
        .select_from(source).where(*clauses)
        .subquery("ranked_assets")
    )
    start = literal(offset, BigInteger())
    end = literal(min(offset + size, 2**63 - 1), BigInteger())
    r = ranked.c
    # Keep a single count-only row on overflow. With no matches at all,
    # an empty result means zero. NULL is distinct from a valid asset ID 0.
    return (
        select(case((r.total_count > start, r.asset_id)).label("asset_id"), r.total_count)
        .where(((r.pos > start) & (r.pos <= end)) | ((r.pos == 1) & (r.total_count <= start)))
        .subquery("asset_page")
    )
