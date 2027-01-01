"""Verify one explicit deployment binding and the complete synthetic catalog."""

import hashlib
import os
from collections import defaultdict
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from ..contracts.open_catalog import MAX_METRIC_SOURCES
from ..contracts.typed_indicator_search import decode_wire
from ..contracts.typed_indicator_snapshot import Digest, Wire
from ..security.machine_policy import MachineError, private_read


# These identifiers also have to be valid machine catalog labels.
_Label = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")]


class _Deployment(Wire):
    protocol: Literal["indicator-admission/1"]
    profile: Literal["public_demo"]
    catalogId: _Label
    workloadId: _Label
    queryCertificate: Digest
    modelRevision: Digest


class _Review(_Deployment):
    review: Digest


class DemoAdmission(_Deployment):
    mode: Literal["public-demo/1"]
    decisionRef: _Label
    buildCertificate: Digest
    serviceUrl: Annotated[str, Field(min_length=1, max_length=2048)]


DEMO_FILE = "demo-admission.json"
LEGACY_FILE = "reviewed-admission.json"
ATTRIBUTES = ("code", "name", "meaning", "formula", "caliber")


def read_review(directory: str | Path) -> dict[str, str]:
    """Validate operator-provisioned evidence, separate from asset or user grants."""
    try:
        root = Path(directory)
        if not root.is_absolute() or root.resolve(strict=True) != root:
            raise MachineError()
        if os.path.lexists(root / DEMO_FILE):
            if os.path.lexists(root / LEGACY_FILE):
                raise MachineError()
            demo = DemoAdmission.model_validate(decode_wire(private_read(root / DEMO_FILE, 4096)))
            if demo.buildCertificate == demo.queryCertificate:
                raise MachineError()
            return demo.wire()
        raw = private_read(root / LEGACY_FILE, 4096)
        return _Review.model_validate(decode_wire(raw)).wire()
    except (OSError, ValueError, TypeError, RuntimeError):
        raise MachineError() from None


@lru_cache(maxsize=1)
def _demo_seed():
    """Only the release's public fixture is cached. No DB, policy or subject state."""
    from demo.seed_loader import community_seed_plan

    seed = community_seed_plan()

    def columns(table, *names):
        spec = seed[table]
        indices = [spec["columns"].index(name) for name in names]
        return tuple(sorted(tuple(row[i] for i in indices) for row in spec["rows"]))

    return (
        columns("p_indicator_item", "indicator_pk", "indicator_id", "indicator_name",
                "meaning_desc", "caliber_formula", "caliber_desc"),
        columns("p_indicator_source", "source_pk", "indicator_pk", "source_asset_id", "source_field_id"),
        columns("p_asset_table", "asset_id", "table_name", "schema_name", "source_key", "asset_type", "external_id"),
        columns("p_asset_field", "field_id", "asset_id", "field_name"),
    )


def verify_demo_rows(db: sqlite3.Connection):
    """Check bounded, approved columns before enrollment and in every live view."""
    if not db.in_transaction:
        raise MachineError()
    items, sources, tables, fields = _demo_seed()
    # Every demo metric needs a registered source. Reuse the aggregate grant
    # budget, including multi-source metrics, regardless of the seed size.
    if not items or not sources or len(items) > len(sources) or len(sources) > MAX_METRIC_SOURCES:
        raise MachineError("SNAPSHOT_LIMIT")
    actual = db.execute("""
        SELECT indicator_pk, indicator_id, indicator_name, meaning_desc, caliber_formula, caliber_desc
        FROM p_indicator_item WHERE is_deleted='N' AND status_code='enabled' ORDER BY indicator_pk
    """)
    if tuple(map(tuple, actual.fetchmany(len(items) + 1))) != items:
        raise MachineError("DEMO_DATA_CHANGED")
    relations = db.execute("""
        SELECT source_pk, indicator_pk, source_asset_id, source_field_id
        FROM p_indicator_source WHERE is_deleted='N' ORDER BY source_pk
    """)
    if tuple(map(tuple, relations.fetchmany(len(sources) + 1))) != sources:
        raise MachineError("DEMO_SOURCE_CHANGED")
    return items, sources, tables, fields


@lru_cache(maxsize=1)
def _dependencies():
    from demo.seed_loader import DATASETS_DIR

    return decode_wire((DATASETS_DIR.parent / "indicator-dependencies.json").read_bytes())


def demo_grants(db, identities, *, rows=None):
    """Resolve explicit release dependencies by qualified name, never by parsing formula text."""
    items, sources, tables, fields = rows or verify_demo_rows(db)
    declarations = _dependencies()
    names = {asset: name for asset, name, *_ in tables}
    refs = {f"{names[asset]}.{name}": (asset, field) for field, asset, name in fields}
    if (len(refs) != len(fields) or not isinstance(declarations, dict)
            or set(declarations) != {code for _, code, *_ in items} or len(declarations) != len(items)):
        raise MachineError("DEMO_DEPENDENCIES_INVALID")
    by_pk = defaultdict(list)
    for _, pk, asset, field in sources:
        by_pk[pk].append((asset, field))
    if set(by_pk) != set(identities) or len(identities) != len(items):
        raise MachineError("DEMO_IDENTITY_MISMATCH")
    used = set()

    def grant(ref):
        used.add(ref)
        return {"assetId": ref[0], "fieldId": ref[1]}

    metrics = []
    for pk, *values in items:
        declared = declarations[values[0]]
        if not isinstance(declared, dict) or set(declared) != set(ATTRIBUTES[2:]):
            raise MachineError("DEMO_DEPENDENCIES_INVALID")
        attributes = {}
        for key, value in zip(ATTRIBUTES, values, strict=True):
            deps = declared.get(key, [])
            if (not isinstance(deps, list) or (key in declared and not deps)
                    or any(not isinstance(dep, str) or dep not in refs for dep in deps)):
                raise MachineError("DEMO_DEPENDENCIES_INVALID")
            attributes[key] = dict(digest=hashlib.sha256(value.encode()).hexdigest(),
                                   dependencies=[grant(refs[dep]) for dep in deps])
        metrics.append(dict(metricId=identities[pk], attributes=attributes,
                            sources=[grant(ref) for ref in sorted(by_pk[pk])]))
    approved = defaultdict(list)
    for field, asset, name in fields:
        if (asset, field) in used:
            approved[asset].append(dict(fieldId=field, name=name))
    return dict(metrics=metrics, tables=[dict(assetId=asset, name=names[asset], fields=approved[asset])
                                         for asset in sorted(approved)])


class DemoContentChanged(MachineError):
    """The complete new release has the same identity and dependency scope."""


def grant_scope(policy):
    scope = policy.model_dump(mode="json", exclude={"revision"})
    for metric in scope["metrics"]:
        for attribute in metric["attributes"].values():
            del attribute["digest"]
    return scope


def verify_demo_projection(db: sqlite3.Connection, directory: Path, policy, *, standard=False) -> None:
    """Require exact registered sources and per-attribute dependencies in one enrolled view."""
    from .metric_identity import is_retired

    rows = verify_demo_rows(db)
    items, sources, tables, fields = rows
    grants = {g.metricId: g for g in policy.metrics}
    if len(grants) != len(items):
        raise MachineError()
    ledger = dict(db.execute("SELECT indicator_pk,metric_id FROM p_machine_metric_id "
                             "WHERE indicator_pk IS NOT NULL LIMIT ?", (len(items) + 1,)))
    if len(ledger) != len(items) or set(grants) != set(ledger.values()):
        raise MachineError()
    if standard:
        # A private policy file cannot add a dependency just because a table
        # happens to be readable. Only the release declaration is authoritative.
        expected = type(policy)(catalogId=policy.catalogId, workloadId=policy.workloadId,
                                scopeKey=policy.scopeKey, revision=policy.revision,
                                **demo_grants(db, ledger, rows=rows))
        if expected != policy:
            if grant_scope(expected) == grant_scope(policy):
                raise DemoContentChanged("DEMO_CONTENT_CHANGED")
            raise MachineError("DEMO_SCOPE_CHANGED")
    keys = ATTRIBUTES
    permitted = set()
    for pk, *values in items:
        uid = ledger.get(pk)
        if not uid or is_retired(directory, uid):
            raise MachineError()
        grant = grants[uid]
        registered = {(a, f) for _, source_pk, a, f in sources if source_pk == pk}
        if set(grant.attributes) != set(keys) or registered != {source.key() for source in grant.sources}:
            raise MachineError()
        permitted.update(registered)
        for key, value in zip(keys, values, strict=True):
            attribute = grant.attributes[key]
            if (hashlib.sha256(value.encode()).hexdigest() != attribute.digest
                    or bool(attribute.dependencies) != (key not in {"code", "name"})):
                raise MachineError()
            permitted.update(dep.key() for dep in attribute.dependencies)
    if ({t.assetId for t in policy.tables} != {a for a, _ in permitted}
            or {(t.assetId, f.fieldId) for t in policy.tables for f in t.fields} != permitted):
        raise MachineError()
    for table in policy.tables:
        row = db.execute("SELECT asset_id,table_name,schema_name,source_key,asset_type,external_id "
                         "FROM p_asset_table WHERE asset_id=? AND is_deleted='N'", (table.assetId,)).fetchone()
        if table.searchable or not row or row[1] != table.name or tuple(row) not in tables:
            raise MachineError()
        for field in table.fields:
            row = db.execute("SELECT field_id,asset_id,field_name FROM p_asset_field "
                             "WHERE field_id=? AND is_deleted='N'", (field.fieldId,)).fetchone()
            if (field.searchable or not row or tuple(row) != (field.fieldId, table.assetId, field.name)
                    or tuple(row) not in fields):
                raise MachineError()
