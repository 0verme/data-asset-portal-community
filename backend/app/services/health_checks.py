"""Set-based checks on reviewed registrations in a single machine catalog read view."""

from sqlalchemy import Integer, String, and_, case, column, func, or_, select, table, true, values

from ..db.catalog_labels import TrimCatalogLabel
from ..db.manual_governance import registration
from ..db.tables import (
    api_asset,
    asset_field,
    asset_table,
    indicator_item,
    indicator_source,
    manual_code_table,
    mapping_field,
    mapping_table,
    push_job,
    push_system,
    report_asset,
    root_item,
    upstream_system,
)
from .open_catalog_queries import field_grants, table_grants, visible_fields, visible_tables
from .readiness import eligible_and_ready, present


_IDENTITIES = table("p_machine_metric_id", column("metric_id"), column("indicator_pk"))
_STATUSES = ("enabled", "disabled")
_MAX_MAPPING_FIELDS = 256
_MAX_REPORT_LINKS = 256
_Result = dict[str, tuple[list[tuple[str, int]], bool] | None]

# Keep evidence and summary checks on the same data. The indicator summary
# uses the shared readiness predicate, with its two obligations split here.
_REQUIREMENTS = {
    "indicator": ("METRIC_DEFINITION_GAPS", {
        "caliber_desc": present(indicator_item.c.caliber_desc),
        "result_table": or_(indicator_item.c.source_asset_id.is_not(None),
                            present(indicator_item.c.result_table_name)),
    }),
    "root": ("ROOT_DEFINITION_GAPS", {
        "root_en_name": present(root_item.c.root_en_name),
        "root_desc": present(root_item.c.root_desc),
    }),
    "push": ("PUSH_JOB_GAPS", {
        "source_path": present(push_job.c.source_path),
        "target_path": present(push_job.c.target_path),
        "job_desc": present(push_job.c.job_desc),
    }),
    "codeTable": ("CODE_TABLE_GAPS", {
        "maintainer_principal": present(
            func.coalesce(registration.c.maintainer_principal, manual_code_table.c.owner_name)
        ),
        "purpose": present(func.coalesce(registration.c.purpose, manual_code_table.c.remark)),
    }),
}


def _reviewed(grants):
    return values(
        column("id", Integer), column("key", String),
        column("parent_id", Integer), column("parent_key", String),
    ).data([(g.recordId, g.key, g.parentId, g.parentKey) for g in grants]).cte("reviewed")


def table_registration_checks():
    """The four table-level flags shared by live and snapshot checks."""
    t = asset_table.c
    sourced = present(t.source_key)
    return {
        "MISSING_OWNER": ~present(t.owner_name),
        "MISSING_DESCRIPTION": ~present(t.table_desc),
        "MISSING_LAYER": and_(sourced, ~present(t.layer_code)),
        "MISSING_DOMAIN": and_(sourced, ~present(t.domain_code)),
    }


def _table_checks(read, approved, account):
    # Use the schema endpoint's live table/field predicates, with an extra pin
    # for any qualified name reviewed by the operator.
    tables = {t.assetId: t for t in account.tables
              if t.assetId in approved and approved[t.assetId].key == t.name}
    if not tables:
        return {}
    g = table_grants(tables.values())
    t = asset_table.c
    checks = table_registration_checks()
    rows = read(
        select(g.c.id, *(condition.label(code) for code, condition in checks.items()))
        .select_from(visible_tables(g))
        .where(or_(g.c.qualified.is_(None), g.c.qualified == t.qualified_name))
    )
    live = {row["id"]: [(code, 1) for code in checks if row[code]] for row in rows}
    fields = field_grants(tables[pk] for pk in live)
    counts = {}
    if fields is not None:
        f = asset_field.c
        gap = or_(~present(f.field_cn_name), ~present(f.field_desc))
        counts = {row["parent"]: row for row in read(
            select(fields.c.parent, func.count().label("seen"), func.count(case((gap, 1))).label("gaps"))
            .select_from(visible_fields(fields)).group_by(fields.c.parent)
        )}
    result = {}
    for pk, issues in live.items():
        row = counts.get(pk, {})
        if row.get("gaps"):
            issues.append(("FIELD_DESCRIPTION_GAPS", row["gaps"]))
        result[approved[pk].ref] = issues, row.get("seen", 0) != len(tables[pk].fields)
    return result


def _metric_references(read, live, tables):
    # Only the exact metric/source pairs approved for this account may be
    # probed. Missing, moved or renamed bindings are unknown. Count a deleted
    # field only if its reviewed identity and the active source link still agree.
    assets = {t.assetId: t for t in tables}
    names = {f.fieldId: f.name for t in tables for f in t.fields}
    bindings = [
        (pk, source.assetId, assets[source.assetId].name, assets[source.assetId].qualifiedName,
         source.fieldId, names.get(source.fieldId))
        for pk, metric in live.items() for source in metric.sources
    ]
    if not bindings:
        return {}
    reviewed = values(
        column("metric", Integer), column("id", Integer), column("name", String),
        column("qualified", String), column("field", Integer), column("field_name", String),
    ).data(bindings).cte("reviewed_sources")
    g, t, f, s = reviewed.c, asset_table.c, asset_field.c, indicator_source.c
    bound = select(1).where(
        s.indicator_pk == g.metric, s.source_asset_id == g.id,
        s.source_field_id.is_not_distinct_from(g.field), s.is_deleted == "N",
    ).exists()
    rows = read(
        select(g.metric, func.count().label("seen"),
               func.count(case((f.is_deleted == "Y", 1))).label("deleted"))
        .select_from(visible_tables(reviewed).outerjoin(
            asset_field, and_(f.field_id == g.field, f.asset_id == g.id, f.field_name == g.field_name),
        ))
        .where(
            or_(g.qualified.is_(None), g.qualified == t.qualified_name),
            or_(g.field.is_(None), f.is_deleted.in_(("N", "Y"))),
            bound,
        )
        .group_by(g.metric)
    )
    return {row["metric"]: row for row in rows}


def _metric_checks(read, approved, account):
    metrics = {m.metricId: m for m in account.metrics}
    grants = [grant for grant in approved.values() if grant.key in metrics]
    if not grants:
        return {}
    result = _registration_checks(read, "indicator", _reviewed(grants))
    live = {pk: metrics[approved[pk].key] for pk, found in result.items() if found is not None}
    counts = _metric_references(read, live, account.tables)
    for pk, metric in live.items():
        issues = result[pk][0]
        count = counts.get(pk, {})
        if count.get("deleted"):
            issues.append(("DELETED_FIELD_REFERENCE", count["deleted"]))
        result[pk] = issues, count.get("seen", 0) != len(metric.sources)
    return result


def _mapping_checks(read, reviewed):
    g, m, u, f = reviewed.c, mapping_table.c, upstream_system.c, mapping_field.c
    # Bound the child index probe per reviewed table *before* grouping. The
    # extra row establishes overflow, never a partial estimate of missing fields.
    candidate = mapping_field.alias("mapping_candidate").c
    field_ids = (
        select(candidate.field_pk)
        .where(candidate.table_pk == g.id, candidate.is_deleted == "N")
        .correlate(reviewed).limit(_MAX_MAPPING_FIELDS + 1)
    )
    rows = read(
        select(g.id, func.count(f.field_pk).label("total"),
               func.count(case((~present(f.target_field_name), f.field_pk))).label("gaps"))
        .select_from(
            reviewed.join(mapping_table, and_(m.table_pk == g.id, m.source_table_name == g.key,
                                             m.upstream_system_id == g.parent_id))
            .join(upstream_system, and_(u.system_pk == g.parent_id, u.system_id == g.parent_key))
            .outerjoin(mapping_field, f.field_pk.in_(field_ids))
        )
        .where(m.is_deleted == "N", u.is_deleted == "N")
        .group_by(g.id)
    )
    result = {}
    for row in rows:
        if row["total"] > _MAX_MAPPING_FIELDS:
            continue
        issues = []
        if not row["total"]:
            issues.append(("MAPPING_FIELDS_MISSING", 1))
        elif row["gaps"]:
            issues.append(("FIELD_MAPPING_GAPS", row["gaps"]))
        result[row["id"]] = issues, False
    return result


def _report_links(value, *, indicator=False):
    """Check local registration shape only. Never resolve the targets."""
    entries = func.json_each(value).table_valued("type", "value")
    item = entries.c.value
    if indicator:
        # The same identifier grammar as indicator_service.INDICATOR_ID_RE.
        code = TrimCatalogLabel(func.json_extract(item, "$.indicatorId"))
        registered = and_(
            func.json_type(item, "$.indicatorId") == "text",
            code.bool_op("GLOB")("[A-Za-z]*"), ~code.bool_op("GLOB")("*[^A-Za-z0-9_]*"),
        )
    else:
        kind = func.json_type(item, "$.assetId")
        number = TrimCatalogLabel(func.json_extract(item, "$.assetId"))
        name = TrimCatalogLabel(func.json_extract(item, "$.tableName"))
        registered = or_(
            and_(kind.in_(("integer", "text")), ~number.bool_op("GLOB")("*[^0-9]*"),
                 number.cast(Integer).between(1, 9007199254740991)),
            and_(or_(kind.is_(None), kind == "null"),
                 func.json_type(item, "$.tableName") == "text", name != ""),
        )
    available = or_(func.json_type(item, "$.availability").is_(None),
                    func.json_extract(item, "$.availability") == "available")
    # json_each returns plain SQL strings for JSON strings. Guard the object
    # operations with CASE so invalid entries are unknown, not a query failure.
    valid_entry = case((entries.c.type == "object", and_(registered, available)), else_=False)
    invalid = select(1).select_from(entries).where(valid_entry.is_not(True)).correlate(report_asset).exists()
    valid = case(
        # Persisted JSON accepts only NULL / empty as legacy absence.
        # A nonempty whitespace string is corruption, not an empty list.
        (func.coalesce(func.length(value), 0) == 0, True),
        (func.json_valid(value) == 0, False),
        (func.json_type(value) != "array", False),
        (func.json_array_length(value) > _MAX_REPORT_LINKS, False),
        else_=~invalid,
    )
    empty = case((func.json_valid(value), func.json_array_length(value) == 0), else_=True)
    return valid, empty


def _registration(module, reviewed):
    g = reviewed.c
    enabled = true()
    checks = None
    if module == "indicator":
        m, i = _IDENTITIES.c, indicator_item.c
        source = (reviewed.join(_IDENTITIES, and_(m.metric_id == g.key, m.indicator_pk == g.id))
                  .join(indicator_item, i.indicator_pk == g.id))
        active = and_(i.is_deleted == "N", i.status_code.in_(_STATUSES))
        enabled, ready = eligible_and_ready(module)
        checks = {_REQUIREMENTS[module][0]: ~ready}
    elif module == "upstream":
        u = upstream_system.c
        source = reviewed.join(upstream_system, and_(u.system_pk == g.id, u.system_id == g.key))
        active = and_(u.is_deleted == "N", u.status_code.in_(_STATUSES))
        enabled = u.status_code == "enabled"
        checks = {"MISSING_OWNER": ~present(u.owner_name), "MISSING_DESCRIPTION": ~present(u.system_desc)}
    elif module == "root":
        r = root_item.c
        source = reviewed.join(root_item, and_(r.root_id == g.id, r.root_abbr == g.key))
        active = r.is_deleted == "N"
    elif module == "codeTable":
        c, reg = manual_code_table.c, registration.c
        source = (reviewed.join(manual_code_table, and_(c.table_id == g.id, c.table_code == g.key))
                  .outerjoin(registration, reg.table_id == g.id))
        active = c.status_code.in_(_STATUSES)
        enabled = c.status_code == "enabled"
    elif module == "push":
        j, s = push_job.c, push_system.c
        source = (reviewed.join(push_job, and_(j.job_id == g.id, j.job_code == g.key, j.system_id == g.parent_id))
                  .join(push_system, and_(s.system_id == g.parent_id, s.system_code == g.parent_key)))
        active = and_(j.is_deleted == "N", s.is_deleted == "N",
                      j.enabled_flag.in_(("Y", "N")), s.status_code.in_(_STATUSES))
        enabled = and_(j.enabled_flag == "Y", s.status_code == "enabled")
    elif module == "report":
        r = report_asset.c
        source = reviewed.join(report_asset, and_(r.report_pk == g.id, r.report_code == g.key))
        enabled, ready = eligible_and_ready(module)
        tables_ok, no_tables = _report_links(r.related_tables_json)
        metrics_ok, no_metrics = _report_links(r.related_indicators_json, indicator=True)
        active = and_(r.is_deleted == "N", r.status_code.in_(_STATUSES),
                      or_(~enabled, and_(tables_ok, metrics_ok)))
        checks = {"REPORT_LINK_MISSING": or_(~ready, and_(no_tables, no_metrics))}
    elif module == "apiAsset":
        a = api_asset.c
        source = reviewed.join(api_asset, and_(a.api_pk == g.id, a.api_code == g.key))
        active = and_(a.is_deleted == "N", a.status_code.in_(_STATUSES))
        enabled, ready = eligible_and_ready(module)
        checks = {"API_LINK_MISSING": ~ready}
    else:
        raise ValueError("Unsupported health module")

    if checks is None:
        code, fields = _REQUIREMENTS[module]
        checks = {code: ~and_(*fields.values())}
    return source, active, enabled, checks


def _registration_checks(read, module, reviewed):
    source, active, enabled, checks = _registration(module, reviewed)
    rows = read(
        select(
            reviewed.c.id, enabled.label("enabled"),
            *(case((enabled, test), else_=False).label(code) for code, test in checks.items()),
        )
        .select_from(source).where(active)
    )
    return {
        row["id"]: ([(code, 1) for code in checks if row[code]], False) if row["enabled"] else None
        for row in rows
    }


def inspect_module(read, module, grants, account) -> _Result:
    """Return findings and incomplete-coverage flags. Disabled is None, unresolved is absent.

    The caller verifies live module permissions, metric enrollment and retirement
    before this call. Never convert a failed query into an empty finding list.
    """
    current = {g.recordId: g for g in account.health if g.module == module}
    approved = {g.recordId: g for g in grants if current.get(g.recordId) == g}
    if not approved:
        return {}
    if module == "dwm":
        return _table_checks(read, approved, account)
    if module == "indicator":
        results = _metric_checks(read, approved, account)
    elif module == "mapping":
        results = _mapping_checks(read, _reviewed(approved.values()))
    else:
        results = _registration_checks(read, module, _reviewed(approved.values()))
    return {approved[pk].ref: value for pk, value in results.items()}


def evidence_fields_batch(read, module, grants):
    """One flag projection per module for the requested, already verified findings."""
    _, fields = _REQUIREMENTS[module]
    reviewed = _reviewed(grants)
    source, active, enabled, _ = _registration(module, reviewed)
    ids = [reviewed.c.id] if len(grants) > 1 else []
    rows = read(
        select(*ids, *(condition.label(name) for name, condition in fields.items()))
        .select_from(source).where(active, enabled)
    )
    return {row.get("id", grants[0].recordId): [name for name in fields if not row[name]] for row in rows}


def has_evidence_fields(module, rule_code):
    return module in _REQUIREMENTS and _REQUIREMENTS[module][0] == rule_code


def evidence_fields(read, module, grant, rule_code) -> list[str]:
    if module != grant.module or not has_evidence_fields(module, rule_code):
        return []
    return evidence_fields_batch(read, module, [grant]).get(grant.recordId, [])
