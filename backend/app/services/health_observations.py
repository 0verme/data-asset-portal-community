"""Verify requested evidence against the live P2a projection inside the transaction."""

from hashlib import sha256
import json
from typing import get_args

from sqlalchemy import select

from ..contracts.open_catalog import LINEAGE
from ..contracts.open_health import HealthImpact, Module
from ..db.health_assets import load_assets
from ..db.health_identity import identity, stored, verify_metrics
from ..db.health_reports_v1 import binding
from ..db.metric_identity import is_retired
from ..db.tables import asset_table
from ..security.machine_policy import MachineError
from .health_checks import evidence_fields_batch, has_evidence_fields
from .open_health_queries import PERMISSIONS, _impact, _inspect, evidence_codes


def digest(*parts):
    return sha256(json.dumps(parts, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def denied():
    return MachineError("SCOPE_DENIED", 403)


def resolve(read, account, catalog, permissions, ids):
    grants = {g.bindingId: g for g in account.health if g.bindingId and PERMISSIONS[g.module] in permissions}
    if not ids or not set(ids) <= grants.keys():
        raise denied()
    rows = read(select(binding).where(binding.c.binding_id.in_(list(ids)),
                                     binding.c.catalog_id == catalog, binding.c.active == "Y"))
    for row in rows:
        if identity(grants[row["binding_id"]]) != stored(row):
            raise denied()
    table_ids = {grants[key].recordId for key in ids if grants[key].module in ("dwm", "lineage")}
    pins = {t.assetId: t.qualifiedName for t in account.tables if t.assetId in table_ids and t.qualifiedName}
    if pins:
        t = asset_table.c
        live = read(select(t.asset_id, t.qualified_name).where(t.asset_id.in_(pins.keys())))
        if {r["asset_id"]: r["qualified_name"] for r in live} != pins:
            raise denied()
    assets = load_assets(read, rows)
    if set(assets) != set(ids):
        raise denied()
    return {key: grants[key] for key in ids}, assets


def ensure_metrics(directory, grants):
    if any(is_retired(directory, g.key) for g in grants if g.module == "indicator"):
        raise denied()


class Observations:
    """One inspection per represented module, one optional graph root per report."""

    def __init__(self, read, database, authority, account, permissions, grants, credential):
        self.grants = grants
        self.catalog = authority.catalog
        self.context = account.model_copy(update={"health": list(grants.values())})
        self.trace = LINEAGE in credential.scopes and "lineage:read" in permissions
        self.alias_key = authority.policy.lineageAliasKey
        self.read = read
        self.stats = {}
        self.issues = {}
        self.impacts = {}
        self.fields = {}
        metrics = [g for g in grants.values() if g.module == "indicator"]
        if metrics:
            verify_metrics(database, read, authority.directory, self.catalog, metrics)
        by_ref = {(g.module, g.ref): key for key, g in grants.items()}
        for module in get_args(Module):
            if not any(g.module == module for g in grants.values()):
                self.stats[module] = dict(module=module, status="not_checked", checked=None, affected=None,
                                          issues=None, excluded=None, unknown=None, sampled=0)
                continue
            stats, rows = _inspect(read, self.context, permissions, module, database, authority, frozenset())
            if stats.status == "unauthorized":
                raise denied()
            self.stats[module] = dict(**stats.model_dump(), sampled=0)
            for issue in rows:
                key = by_ref[(module, issue.ref)]
                self.issues[key, issue.ruleCode] = issue

    def _scope_digest(self, key, rule):
        # These checks depend on child approvals. Compare identity sets, not
        # aliases, ordering or an unrelated policy revision.
        grant = self.grants[key]
        tables = {t.assetId: t for t in self.context.tables}
        if rule == "FIELD_DESCRIPTION_GAPS":
            table = tables[grant.recordId]
            return digest(table.qualifiedName, sorted((f.fieldId, f.name) for f in table.fields))
        if rule == "DELETED_FIELD_REFERENCE":
            metric = next(m for m in self.context.metrics if m.metricId == grant.key)
            names = {f.fieldId: f.name for t in tables.values() for f in t.fields}
            return digest(sorted((s.key(), tables[s.assetId].name, tables[s.assetId].qualifiedName,
                                  names.get(s.fieldId)) for s in metric.sources))
        return None

    def recheck(self, key, rule, prior=None):
        if (key, rule) in self.issues:
            return "observed"
        stats = self.stats[self.grants[key].module]
        if not rule or stats["status"] != "checked" or stats["excluded"]:
            return "unknown"
        if prior and self._scope_digest(key, rule) != json.loads(prior["evidence_json"]).get("scopeDigest"):
            return "unknown"
        return "not_observed"

    def coverage(self):
        modules = list(self.stats.values())
        severity = "unknown" if any(m["status"] != "checked" for m in modules) else "none"
        if self.issues:
            severity = "error" if any(i.severity == "error" for i in self.issues.values()) else "warning"
        return dict(modules=modules, checkedCount=sum(m["checked"] or 0 for m in modules),
                    issueCount=len(self.issues), severity=severity)

    def _details(self, issue):
        kind, missing = evidence_codes(issue)
        module = issue.module
        if missing is None and has_evidence_fields(module, issue.ruleCode):
            if module not in self.fields:
                selected = [g for g in self.grants.values() if g.module == module]
                self.fields[module] = evidence_fields_batch(self.read, module, selected)
            target = next(g for g in self.grants.values() if (g.module, g.ref) == (module, issue.ref))
            missing = self.fields[module][target.recordId]
        impact = HealthImpact(coverage="unknown")
        if issue.assetId:
            if not self.trace:
                impact = HealthImpact(coverage="unauthorized")
            elif not self.impacts:
                self.impacts[issue.assetId] = _impact(
                    self.read, self.context, issue, {"catalogId": self.catalog}, True, self.alias_key)
            impact = self.impacts.get(issue.assetId, impact)
        self.stats[module]["sampled"] += 1
        return dict(severity=issue.severity, count=issue.count, missingFields=missing or [],
                    evidenceKind=kind, impact=impact.model_dump())

    def observation(self, key, check):
        grant = self.grants[key]
        rule = check.ruleCode
        if rule:
            issue = self.issues.get((key, rule))
            if not issue:
                raise MachineError("NOT_FOUND", 404)
            data = self._details(issue)
            data["scopeDigest"] = self._scope_digest(key, rule)
        else:
            data = dict(severity=None, count=0, missingFields=[], evidenceKind="summary",
                        impact=HealthImpact(coverage="unknown").model_dump())
        return dict(binding_id=key, rule_code=rule, recommendation=check.recommendation,
                    evidence_json=json.dumps(data),
                    finding_key=digest(self.catalog, grant.module, key, rule) if rule else None)
