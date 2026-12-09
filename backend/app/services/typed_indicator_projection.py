"""Opt-in, locally reviewed indicator export; never accepts machine read credentials."""

from __future__ import annotations

import json
import re
from pathlib import Path
from threading import Event
from time import monotonic

from pydantic import Field, model_validator
from sqlalchemy import select

from ..contracts.open_catalog import Account, Label, MetricGrant, TableGrant, Wire
from ..contracts.open_catalog_types import Digest
from ..contracts.typed_indicator_snapshot import Entity, Ref, ref_key
from ..db.machine_catalog import MachineCatalog
from ..db.metric_identity import is_retired
from ..db.tables import indicator_item
from ..security.machine_policy import MachineError, private_read
from ..security.public_field_policy import redact_public_text
from .catalog_snapshot_service import SnapshotError, _SUSPECT_TEXT
from .open_metric_queries import read_definition, resolve_metric
from ..contracts.catalog_snapshot import canonical_bytes, content_hash

_FIELDS = {"code": "code", "name": "name", "meaning": "definition", "formula": "formula", "caliber": "businessScope"}
_SQL = re.compile(
    r"\b(?:select|insert|update|delete|merge|create|alter|drop|grant|truncate|exec(?:ute)?|pragma)\b|--|/\*|;",
    re.IGNORECASE,
)
_SQL_TEXT = re.compile(
    r"\bselect\b[\s\S]*\bfrom\b|\b(?:insert\s+into|update\s+\S+\s+set|delete\s+from|"
    r"(?:create|alter|drop|truncate)\s+table)\b", re.IGNORECASE,
)


class ReviewedProjection(Wire):
    """Private operator registration, not a public request/response DTO."""

    catalogId: Label
    workloadId: Label
    scopeKey: Digest = Field(repr=False)
    revision: int = Field(ge=1, le=9007199254740991)
    tables: list[TableGrant] = Field(max_length=128)
    metrics: list[MetricGrant] = Field(max_length=64)

    @model_validator(mode="after")
    def reviewed_grants(self):
        # Reuse the authority's duplicate, dependency and aggregate grant bounds.
        Account(subject=self.workloadId, role="typed-export", tables=self.tables, metrics=self.metrics, tokens=[])
        if any(grant.attributes.keys() - _FIELDS.keys() for grant in self.metrics):
            raise ValueError("unsupported typed export attribute")
        return self


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _attribute_is_safe(key, value):
    return (not _SUSPECT_TEXT.search(value) and redact_public_text(value, profile="strict") == value
            and not _SQL_TEXT.search(value) and not (key == "formula" and _SQL.search(value)))


class TypedIndicatorProjection:
    def __init__(self, config, *, catalog_id, policy_file):
        self.database = MachineCatalog(config)
        self.identity_dir = Path(config["metric_identity_dir"]).expanduser().resolve(strict=True)
        self.catalog_id = catalog_id
        self.policy_file = policy_file

    def policy(self, workload_id):
        try:
            raw = private_read(self.policy_file, 1024 * 1024)
            document = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
            content_hash(document)  # Reject non-scalar Unicode and non-finite numbers.
            policy = ReviewedProjection.model_validate(document)
        except FileNotFoundError:
            raise SnapshotError("SNAPSHOT_FORBIDDEN") from None
        except Exception:
            raise SnapshotError("SNAPSHOT_UNAVAILABLE") from None
        if (policy.catalogId, policy.workloadId) != (self.catalog_id, workload_id):
            raise SnapshotError("SNAPSHOT_FORBIDDEN")
        return policy

    def _entity(self, read, grant, tables):
        if is_retired(self.identity_dir, grant.metricId):
            return None, "partial"
        try:
            pk = resolve_metric(read, grant.metricId)
        except MachineError as error:
            if error.status == 404:
                return None, "unknown"
            raise
        status, = read(select(indicator_item.c.status_code).where(indicator_item.c.indicator_pk == pk))
        if status["status_code"] != "enabled":
            return None, "partial"
        values, sources = read_definition(read, pk, grant, tables, (0, 0), len(grant.sources))
        if (not values["code"] or not values["name"]
                or any(values[key] is None or not _attribute_is_safe(key, values[key]) for key in grant.attributes)
                or set(sources) != {source.key() for source in grant.sources}):
            return None, "partial"
        projected = {
            "ref": Ref(catalogId=self.catalog_id, entityId=grant.metricId).wire(),
            "parentRef": None, "lifecycle": "active",
            **{wire: values[key] for key, wire in _FIELDS.items()},
        }
        return Entity.model_validate(dict(projected, sourceVersion=content_hash(projected))), None

    def capture(self, policy, *, timeout, max_documents, max_bytes):
        entities, gaps, bytes_used = [], set(), 0
        deadline = monotonic() + timeout
        try:
            with self.database.view(deadline, Event()) as read:
                self.database.verify_metric_catalog(read, self.identity_dir, self.catalog_id)
                for grant in policy.metrics:
                    entity, gap = self._entity(read, grant, policy.tables)
                    if gap:
                        gaps.add(gap)
                        continue
                    bytes_used += len(canonical_bytes(entity.wire()))
                    if len(entities) >= max_documents or bytes_used > max_bytes:
                        raise SnapshotError("SNAPSHOT_LIMIT")
                    entities.append(entity)
                # Retirement files fence even a concurrent rollback. Check again
                # after using the fixed SQL view, without consulting hidden rows.
                self.database.verify_metric_catalog(read, self.identity_dir, self.catalog_id)
                if any(is_retired(self.identity_dir, item.ref.entityId) for item in entities):
                    raise SnapshotError("SNAPSHOT_POLICY_CHANGED")
        except MachineError as error:
            code = "CAPTURE_TIMEOUT" if monotonic() >= deadline else "SNAPSHOT_UNAVAILABLE"
            raise SnapshotError(code) from None
        if "unknown" in gaps:
            coverage = "unknown"
        elif gaps:
            coverage = "partial"
        else:
            coverage = "complete" if entities else "empty"
        return sorted(entities, key=lambda item: ref_key(item.ref)), coverage
