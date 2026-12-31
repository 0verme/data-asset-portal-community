"""Read the deployment's private independent review record. Never create one."""

import hashlib
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from ..contracts.typed_indicator_search import decode_wire
from ..contracts.typed_indicator_snapshot import Digest, Wire
from ..security.machine_policy import MachineError, private_read


# These identifiers also have to be valid machine catalog labels.
_Label = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")]


class _Review(Wire):
    protocol: Literal["indicator-admission/1"]
    review: Digest
    profile: Literal["public_demo"]
    catalogId: _Label
    workloadId: _Label
    queryCertificate: Digest
    modelRevision: Digest


def read_review(directory: str | Path) -> dict[str, str]:
    """Validate operator-provisioned evidence, separate from asset or user grants."""
    try:
        root = Path(directory)
        if not root.is_absolute() or root.resolve(strict=True) != root:
            raise MachineError()
        raw = private_read(root / "reviewed-admission.json", 4096)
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


def verify_demo_projection(db: sqlite3.Connection, directory: Path, policy) -> None:
    """Check a private ReviewedProjection in a caller-held, enrolled SQLite snapshot.

    The registration is the independent authority for the *per-attribute*
    dependencies. Never infer them from SQL, formula syntax or a matching PK.
    Neither source grants nor those dependencies convey table search rights.
    """
    from .metric_identity import is_retired

    if not db.in_transaction:
        raise MachineError()
    items, sources, tables, fields = _demo_seed()
    grants = {g.metricId: g for g in policy.metrics}
    if len(items) != 16 or len(grants) != len(items):
        raise MachineError()
    actual = db.execute("""
        SELECT indicator_pk, indicator_id, indicator_name, meaning_desc, caliber_formula, caliber_desc
        FROM p_indicator_item WHERE is_deleted='N' AND status_code='enabled' ORDER BY indicator_pk
    """)
    if tuple(map(tuple, actual.fetchmany(len(items) + 1))) != items:
        raise MachineError()
    relations = db.execute("""
        SELECT source_pk, indicator_pk, source_asset_id, source_field_id
        FROM p_indicator_source WHERE is_deleted='N' ORDER BY source_pk
    """)
    if tuple(map(tuple, relations.fetchmany(len(sources) + 1))) != sources:
        raise MachineError()
    ledger = dict(db.execute("SELECT indicator_pk,metric_id FROM p_machine_metric_id "
                             "WHERE indicator_pk IS NOT NULL LIMIT ?", (len(items) + 1,)))
    if len(ledger) != len(items) or set(grants) != set(ledger.values()):
        raise MachineError()
    keys = ("code", "name", "meaning", "formula", "caliber")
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
