"""List and sidebar predicates must describe the same live, eligible records."""

from sqlalchemy import and_, case, func, or_, select, true

from ..db.catalog_labels import TrimCatalogLabel
from ..db.tables import api_asset, api_relation, asset_table, indicator_item, report_asset


TABLES = {
    "data-warehouse": asset_table,
    "indicator": indicator_item,
    "report": report_asset,
    "apiAsset": api_asset,
}


def present(column):
    # Match str.strip() even for imported rows. Length avoids both collation
    # equivalence to the empty string and providers that treat it as NULL.
    return func.coalesce(func.length(TrimCatalogLabel(column)), 0) > 0


def _has_links(column):
    # An empty array may contain whitespace between its brackets, too.
    value = TrimCatalogLabel(column)
    return and_(present(column), or_(
        func.substr(value, 1, 1) != "[", TrimCatalogLabel(func.substr(value, 2)) != "]",
    ))


def eligible_and_ready(module):
    table = TABLES[module]
    c = table.c
    if module == "data-warehouse":
        return true(), and_(present(c.owner_name), present(c.table_desc))
    if module == "indicator":
        ready = and_(present(c.caliber_desc), or_(c.source_asset_id.is_not(None), present(c.result_table_name)))
    elif module == "report":
        ready = or_(*(
            _has_links(column)
            for column in (c.related_tables_json, c.related_indicators_json)
        ))
    else:
        ready = select(1).where(api_relation.c.api_code == c.api_code).correlate(table).exists()
    return c.status_code == "enabled", ready


def incomplete(module):
    eligible, ready = eligible_and_ready(module)
    # The caller already filters soft-deleted records and applies any other list filters.
    return and_(eligible, ~ready)


def readiness_counts(module):
    table = TABLES[module]
    eligible, ready = eligible_and_ready(module)
    return (
        select(
            func.count(case((eligible, 1))).label("denominator"),
            func.count(case((and_(eligible, ready), 1))).label("numerator"),
            func.count(case((~eligible, 1))).label("excluded_disabled"),
        )
        .select_from(table)
        .where(table.c.is_deleted == "N")
    )
