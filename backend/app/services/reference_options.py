"""Small editor projections. Page or resolve an explicit set of keys, never expand a catalog."""

from sqlalchemy import case, func, literal, or_, select, true, union, union_all

from ..db.catalog_labels import ExactCatalogLabel, IndicatorDimensionCode, ReferenceLabel, TrimCatalogLabel
from ..db.code_ownership import ExactCode
from ..db.facade import database_transaction
from ..db.tables import asset_domain, asset_field, asset_table, indicator_item, report_asset
from ..security.public_field_policy import public_key_visible, redact_reference_text
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword
from ..utils.pagination import resolve_paging


MAX_REFERENCE_IDS = 100


def _matches(columns, keyword):
    pattern = "%" + escape_like_keyword(keyword.lower()) + "%"
    return or_(*(func.lower(column).like(pattern, escape=LIKE_ESCAPE_CHAR) for column in columns))


def _read(fetch, statement, *, order, search, key=None, ids=None, keyword="", page=None, page_size=None):
    """Return a page with its exact total, or the complete, bounded selection.

    Distinct values are deduplicated in the source subquery *before* the window.
    An empty, non-first page is the only case needing a second count.
    """
    keyword = (keyword or "").strip()
    if ids is not None:
        if key is None or keyword or page is not None or page_size is not None or len(ids) > MAX_REFERENCE_IDS:
            raise ValueError("Invalid reference selection")
        keys = list(dict.fromkeys(ids))
        rows = fetch(statement.where(key.in_(keys)).order_by(*order)) if keys else []
        return {"items": rows, "page": 1, "pageSize": len(keys), "total": len(rows)}

    page, page_size = resolve_paging(page, page_size)
    if keyword:
        statement = statement.where(_matches(search, keyword))
    query = (
        statement.add_columns(func.count().over().label("matched_count"))
        .order_by(*order).limit(page_size).offset((page - 1) * page_size)
    )
    with database_transaction():
        rows = fetch(query)
        if rows or page == 1:
            total = int(rows[0]["matched_count"]) if rows else 0
        else:
            count = statement.with_only_columns(func.count().label("matched_count"), maintain_column_froms=True)
            total = int(fetch(count)[0]["matched_count"])
    for row in rows:
        del row["matched_count"]
    return {"items": rows, "page": page, "pageSize": page_size, "total": total}


def _choices(fetch, statement, *, profile, search, **query):
    # For matching, the database must see exactly the projected text. For plain
    # paging or a keyed lookup only the returned rows need their labels masked.
    result = _read(fetch, statement, search=(ReferenceLabel(column, profile) for column in search), **query)
    for row in result["items"]:
        for key, value in row.items():
            if isinstance(value, str):
                row[key] = redact_reference_text(value, profile)
    return result


def table_options(fetch, *, profile, schema_prefix, **query):
    t = asset_table.c
    domain = func.coalesce(func.nullif(func.trim(asset_domain.c.domain_name), ""), t.domain_code, "")
    columns = {
        "tableName": t.table_name,
        "tableCn": func.coalesce(func.nullif(t.table_cn_name, ""), t.table_name),
        "layer": func.coalesce(t.layer_code, ""),
        "domain": domain,
    }
    # A hidden schema must not influence hits or their total, even for a direct HTTP request.
    if public_key_visible("schemaName", profile):
        schema = func.nullif(func.trim(t.schema_name), "")
        if schema_prefix:
            layer = func.nullif(func.upper(func.trim(t.layer_code)), "")
            schema = func.coalesce(schema, literal(schema_prefix) + layer)
        columns["schemaName"] = func.coalesce(schema, "")
    if public_key_visible("qualifiedName", profile):
        columns["qualifiedName"] = func.coalesce(t.qualified_name, "")
    statement = (
        select(t.asset_id.label("assetId"), *(column.label(name) for name, column in columns.items()))
        .select_from(asset_table.outerjoin(asset_domain, t.domain_code == asset_domain.c.domain_code))
        .where(t.is_deleted == "N")
    )
    return _choices(fetch, statement, profile=profile, key=t.asset_id, search=columns.values(),
                    order=(t.table_name, t.asset_id), **query)


def field_options(fetch, *, profile=None, asset_id=None, ids=None, **query):
    if (asset_id is None) == (ids is None):
        raise ValueError("Specify an asset or selected field IDs")
    f = asset_field.c
    # Preserve the existing display fallback without returning a second description or enum data.
    title = func.coalesce(func.nullif(f.field_cn_name, ""), func.nullif(f.field_desc, ""), f.field_name)
    statement = (
        select(f.asset_id.label("assetId"), f.field_id.label("fieldId"),
               f.field_name.label("name"), title.label("cn"))
        .where(f.is_deleted == "N")
    )
    # One lookup for the requested parent on a page. For a cross-owner selection,
    # probe by PK only for selected fields, avoiding a hash join over the whole catalog.
    owner = asset_id if asset_id is not None else f.asset_id
    state = select(asset_table.c.is_deleted).where(asset_table.c.asset_id == owner).scalar_subquery()
    statement = statement.where(state == "N")
    if asset_id is not None:
        statement = statement.where(f.asset_id == asset_id)
    return _choices(fetch, statement, profile=profile, key=f.field_id, ids=ids,
                    search=(f.field_name, title), order=(f.asset_id, f.field_order, f.field_id), **query)


def indicator_options(fetch, *, profile=None, **query):
    i = indicator_item.c
    name = func.coalesce(func.nullif(i.indicator_name, ""), i.indicator_id)
    path = func.coalesce(i.path_desc, "")
    dimension = IndicatorDimensionCode(i.dimension_code)
    statement = select(
        i.indicator_id.label("indicatorId"), name.label("indicatorName"),
        path.label("path"), dimension.label("dimension"),
    ).where(i.is_deleted == "N")
    if query.get("ids"):
        # Keep the indexed IN in _read. Even utf8mb4_bin can ignore trailing spaces.
        statement = statement.where(ExactCode(i.indicator_id).in_(query["ids"]))
    return _choices(fetch, statement, profile=profile, key=i.indicator_id,
                    search=(i.indicator_id, name, path, dimension),
                    order=(i.indicator_id, i.indicator_pk), **query)


def report_values(fetch, *, history=None, **query):
    """Distinct free-text history or the combined list of people (writers only)."""
    def label(column):
        return ExactCatalogLabel(ReferenceLabel(TrimCatalogLabel(column), "internal")).label("value")

    r = report_asset.c
    if history is None:
        # Expand the two roles from one scan, then deduplicate across catalogs.
        roles = union_all(select(literal(0).label("role_id")), select(literal(1))).subquery()
        person = case((roles.c.role_id == 0, r.owner_name), else_=r.maintainer_name)
        people = (select(ExactCatalogLabel(person).label("raw_value"))
                  .select_from(report_asset.join(roles, true())).where(r.is_deleted == "N"))
        owners = select(ExactCatalogLabel(asset_table.c.owner_name)).where(asset_table.c.is_deleted == "N")
        raw = union(people, owners).subquery()
    else:
        raw = (select(ExactCatalogLabel(history).label("raw_value"))
               .where(r.is_deleted == "N").distinct().subquery())
    # Mask once per distinct source value. Different originals may project to
    # the same display text, so deduplicate again before the exact total.
    unique = select(label(raw.c.raw_value)).distinct().subquery()
    value = unique.c.value
    result = _read(fetch, select(value).where(value != ""), search=(value,), order=(value,), **query)
    result["items"] = [row["value"] for row in result["items"]]
    return result
