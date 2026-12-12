"""Read and validate only the catalog facts named in the subject's metric grants."""

from hashlib import sha256

from sqlalchemy import LargeBinary, and_, case, cast, func, select, text

from ..db.tables import indicator_item
from ..security.machine_policy import MachineError


ATTRIBUTES = {
    "code": ("indicator_id", 64),
    "name": ("indicator_name", 256),
    "meaning": ("meaning_desc", 4000),
    "caliber": ("caliber_desc", 1000),
    "formula": ("caliber_formula", 4000),
    "aggregation": ("aggregation_code", 32),
    "semanticState": ("semantic_state", 32),
}

METRIC = text("""
    SELECT item.indicator_pk
    FROM p_machine_metric_id AS identity
    CROSS JOIN p_indicator_item AS item
    WHERE identity.metric_id = :metric_id AND item.indicator_pk = identity.indicator_pk
      AND item.is_deleted = 'N'
""")
LIVE_REFS = """
    SELECT grant.asset, grant.field FROM grants AS grant
    CROSS JOIN p_asset_table AS asset
    WHERE asset.asset_id = grant.asset AND asset.table_name = grant.table_name
      AND asset.is_deleted = 'N' AND (asset.asset_type IS NULL OR asset.asset_type = 'table')
      AND (grant.field = 0 OR EXISTS (
          SELECT 1 FROM p_asset_field AS field
          WHERE field.field_id = grant.field AND field.asset_id = grant.asset
            AND field.field_name = grant.field_name AND field.is_deleted = 'N'
      ))
"""
SOURCE_PAGE = """
    AND (grant.asset, grant.field) > (:after_asset, :after_field)
    AND EXISTS (
        SELECT 1 FROM p_indicator_source AS source INDEXED BY ix_machine_metric_source
        WHERE source.indicator_pk = :pk AND source.source_asset_id = grant.asset
          AND source.source_field_id IS NULLIF(grant.field, 0) AND source.is_deleted = 'N'
    )
    ORDER BY grant.asset, grant.field LIMIT :limit
"""


def select_refs(read, keys, tables, clause="", **params):
    if not keys:
        return []
    placeholders = []
    for index, (asset, field) in enumerate(keys):
        table_name, field_name = tables[(asset, field)]
        columns = {f"{name}_{index}": value for name, value in
                   zip(("asset", "field", "table", "name"), (asset, field, table_name, field_name))}
        params.update(columns)
        placeholders.append("(" + ",".join(":" + name for name in columns) + ")")
    stmt = text(
        "WITH grants(asset,field,table_name,field_name) AS (VALUES "
        + ",".join(placeholders) + ") " + LIVE_REFS + clause
    ).bindparams(**params)
    return [(row["asset"], row["field"]) for row in read(stmt)]


def resolve_metric(read, metric_id):
    rows = read(METRIC.bindparams(metric_id=metric_id))
    if not rows:
        raise MachineError("NOT_FOUND", 404)
    return rows[0]["indicator_pk"]


def table_refs(tables):
    refs = {(table.assetId, 0): (table.name, None) for table in tables}
    refs.update({
        (table.assetId, field.fieldId): (table.name, field.name)
        for table in tables for field in table.fields
    })
    return refs


def attribute_columns(keys):
    # Unapproved fields are never selected. Approved fields are bounded before
    # materialization and returned only if the exact reviewed value still agrees.
    columns = []
    for key in keys:
        name, bound = ATTRIBUTES[key]
        column = indicator_item.c[name]
        bounded = and_(func.length(cast(column, LargeBinary)) <= 4 * bound, func.length(column) <= bound)
        columns.append(case((bounded, column)).label(key))
    return columns


def approved_attributes(read, values, grant, refs):
    approved = {}
    for key, approval in grant.attributes.items():
        value = values[key]
        if (isinstance(value, str) and value.strip() and "\x00" not in value
                and sha256(value.encode()).hexdigest() == approval.digest
                and all(dep.key() in refs for dep in approval.dependencies)):
            approved[key] = (value, {dep.key() for dep in approval.dependencies})
    valid_dependencies = set(select_refs(
        read, set().union(*(keys for _, keys in approved.values())), refs
    ))
    attributes = dict.fromkeys(ATTRIBUTES)
    for key, (value, dependencies) in approved.items():
        if valid_dependencies.issuperset(dependencies):
            attributes[key] = value

    return attributes


def source_page(read, pk, grant, refs, after, limit):
    keys = [source.key() for source in grant.sources if source.key() in refs]
    return select_refs(
        read, keys, refs, SOURCE_PAGE, pk=pk,
        after_asset=after[0], after_field=after[1], limit=limit + 1,
    )


def read_definition(read, pk, grant, tables, after, limit):
    refs = table_refs(tables)
    columns = attribute_columns(grant.attributes)
    values = read(select(*columns).where(indicator_item.c.indicator_pk == pk))[0] if columns else {}
    return approved_attributes(read, values, grant, refs), source_page(read, pk, grant, refs, after, limit)
