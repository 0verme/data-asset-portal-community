"""Read the bounded, reviewed part of a catalog. Never enumerate the directory."""
from collections import Counter
from hashlib import sha256
from typing import get_args

from sqlalchemy import func, select

from ..contracts.lineage_audit import IssueType
from ..contracts.open_catalog_http import LineageQuery
from ..contracts.open_health import (
    EvidenceQuery, HealthEvidence, HealthImpact, HealthIssue, HealthIssues, HealthPage, HealthSummary,
    Module, ModuleStats, SummaryQuery,
)
from ..db.lineage_audit_v1 import batch
from ..db.machine_health import open_audit_rows
from ..db.machine_catalog import MetricCatalogInvalid
from ..db.tables import asset_table
from ..security.machine_policy import MachineError
from .health_checks import evidence_fields, inspect_module
from .open_catalog_queries import table_grants, visible_tables
from .open_lineage_queries import read_lineage


PERMISSIONS = {
    "dwm": "asset:read", "indicator": "indicator:read", "report": "report:read",
    "apiAsset": "api_asset:read", "lineage": "lineage:read", "mapping": "field_mapping:read",
    "root": "root:read", "codeTable": "code_table:read", "upstream": "upstream:read", "push": "push:read",
}
MAX_AUDIT_FACTS = 256


def public_audit(read, grants, account, errors):
    """Only a pinned latest publication may attest to a reviewed, live table."""
    b = batch.c
    latest = select(b.batch_key).order_by(b.generated_at.desc(), b.batch_key.desc()).limit(1).scalar_subquery()
    header = read(select(
        b.batch_key,
        func.json_extract(b.header_json, "$.snapshot.state").label("state"),
        func.json_extract(b.header_json, "$.error").label("error"),
    ).where(b.batch_key == latest, b.catalog_visible == "Y", b.batch_key.in_([g.auditBatch for g in grants])))
    if not header or header[0]["error"] or header[0]["state"] != "ACTIVE":
        return {}
    key = header[0]["batch_key"]
    refs = {g.recordId: g.ref for g in grants if g.auditBatch == key}
    if not refs:
        return {}
    approved = table_grants([t for t in account.tables if t.assetId in refs])
    c = asset_table.c
    tables = read(select(c.asset_id, c.schema_name, c.table_name)
                  .select_from(visible_tables(approved))
                  .where(c.qualified_name == approved.c.qualified).limit(len(refs)))
    live = {}
    for row in tables:
        name = f"{row['schema_name']}.{row['table_name']}"
        if row["schema_name"]:
            live[row["asset_id"]] = name.upper()
    if not live:
        return {}
    rows = open_audit_rows(read, key, live, MAX_AUDIT_FACTS + 1)
    if len(rows) > MAX_AUDIT_FACTS:
        raise MachineError("BUDGET_EXCEEDED")
    counts = Counter()
    for row in rows:
        if row["issue_type"] not in get_args(IssueType):
            raise MachineError()
        pair = refs[row["asset_id"]], "AUDIT_OPEN_" + row["issue_type"]
        counts[pair] += 1
        if row["severe"]:
            errors.add(pair)
    results = {}
    for (ref, rule), count in counts.items():
        results.setdefault(ref, ([], False))[0].append((rule, count))
    return results


def _impact(read, account, issue, context, can_trace, alias_key):
    if not issue.assetId:
        return HealthImpact(coverage="unknown")
    if not can_trace or not any(r.assetId == issue.assetId for r in account.lineageRoots):
        return HealthImpact(coverage="unauthorized")
    try:
        graph = read_lineage(read, account, context["catalogId"], issue.assetId,
                             LineageQuery(direction="downstream", depth=1), alias_key)
    except MachineError as exc:
        if exc.code in ("NOT_FOUND", "AMBIGUOUS_BINDING"):
            return HealthImpact(coverage="unknown")
        raise
    downstream = {n.asset.assetId for n in graph.nodes} - {issue.assetId}
    return HealthImpact(
        coverage=graph.coverage, truncated=graph.truncated,
        downstreamCount=len(downstream) if graph.coverage != "unknown" else None,
        snapshotId=graph.snapshot.id if graph.snapshot else None,
    )


def _inspect(read, account, permissions, module, database, authority, retired):
    grants = [g for g in account.health if g.module == module]
    if not grants or PERMISSIONS[module] not in permissions:
        return ModuleStats(module=module, status="unauthorized", checked=None, affected=None,
                           issues=None, excluded=None, unknown=None), []
    errors = set()
    if module == "lineage":
        projection = public_audit(read, grants, account, errors)
    else:
        live = grants
        if module == "indicator":
            try:
                database.verify_metric_catalog(read, authority.directory, authority.catalog)
            except MetricCatalogInvalid:
                live = []
            else:
                live = [g for g in grants if g.key not in retired]
        projection = inspect_module(read, module, live, account) if live else {}
    issues = []
    unknown = checked = excluded = affected = 0
    for grant in grants:
        if grant.ref not in projection:
            unknown += 1
        elif projection[grant.ref] is None:
            excluded += 1
        else:
            rules, partial = projection[grant.ref]
            unknown += int(partial)
            checked += 1
            affected += bool(rules)
            for code, count in rules:
                issues.append(HealthIssue(
                    module=module, ref=grant.ref, ruleCode=code, count=count,
                    assetId=grant.recordId if module in ("dwm", "lineage") else None,
                    severity="error" if code == "DELETED_FIELD_REFERENCE" or (grant.ref, code) in errors
                    else "warning",
                ))
    status = "unknown" if not checked else ("partial" if unknown else "checked")
    return ModuleStats(module=module, status=status, checked=checked, affected=affected,
                       issues=len(issues), excluded=excluded, unknown=unknown), issues


def evidence_codes(issue):
    kind = "catalog_record"
    if issue.module == "lineage":
        kind = "public_audit"
    elif issue.ruleCode in ("FIELD_DESCRIPTION_GAPS", "DELETED_FIELD_REFERENCE"):
        kind = "approved_fields"
    missing = {
        "MISSING_OWNER": ["owner_name"],
        "MISSING_DESCRIPTION": ["table_desc" if issue.module == "dwm" else "system_desc"],
        "MISSING_LAYER": ["layer_code"],
        "MISSING_DOMAIN": ["domain_code"],
        "REPORT_LINK_MISSING": ["related_tables", "related_indicators"],
        "API_LINK_MISSING": ["api_relation"],
        "MAPPING_FIELDS_MISSING": ["mapping_fields"],
        "FIELD_MAPPING_GAPS": ["target_field_name"],
    }.get(issue.ruleCode)
    return kind, missing


def health_result(read, account, permissions, params, database, authority, binding, expiry):
    query = params["health"]
    context = dict(catalogId=authority.catalog, policyRevision=params["revision"])

    def inspect(module):
        return _inspect(read, account, permissions, module, database, authority, params["retired"])

    if isinstance(query, SummaryQuery):
        return HealthSummary(**context, modules=[inspect(module)[0] for module in get_args(Module)])
    stats, rows = inspect(query.module)
    if stats.status == "unauthorized":
        raise MachineError("SCOPE_DENIED", 403)
    rows.sort(key=lambda item: (item.ref, item.ruleCode))
    if isinstance(query, EvidenceQuery):
        issue = next((i for i in rows if i.ref == query.ref and i.ruleCode == query.ruleCode), None)
        if issue is None:
            raise MachineError("NOT_FOUND", 404)
        kind, missing = evidence_codes(issue)
        if missing is None:
            grant = next(g for g in account.health if (g.module, g.ref) == (issue.module, issue.ref))
            missing = evidence_fields(read, issue.module, grant, issue.ruleCode)
        return HealthEvidence(
            **context, moduleStatus=stats.status, evidenceKind=kind, issue=issue, missingFields=missing,
            relatedRuleCodes=[i.ruleCode for i in rows if i.ref == issue.ref and i != issue],
            impact=_impact(read, account, issue, context, params["trace"] and "lineage:read" in permissions,
                           params["alias_key"]),
        )
    # Bind to the visible projection as well as the principal and page size.
    # Changes in unauthorized rows cannot invalidate another account's page.
    digest = sha256(binding.encode())
    digest.update(stats.model_dump_json().encode())
    for item in rows:
        digest.update(item.model_dump_json().encode())
    signed = digest.hexdigest()
    after = authority.after(query.cursor, signed)
    if after:
        rows = [item for item in rows if (item.ref, item.ruleCode) > tuple(after)]
    items = rows[:query.limit]
    more = len(rows) > query.limit
    cursor = authority.cursor(signed, [items[-1].ref, items[-1].ruleCode], expiry) if more else None
    return HealthIssues(**context, moduleStatus=stats.status, items=items,
                        page=HealthPage(truncated=more, nextCursor=cursor))
