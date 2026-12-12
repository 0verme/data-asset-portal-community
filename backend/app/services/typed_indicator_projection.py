"""Opt-in, locally reviewed indicator export; never accepts machine read credentials."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from threading import Event
from time import monotonic

from pydantic import Field, model_validator
from sqlalchemy import select

from ..authorization.core import AuthorizationService, AuthorizationSubject
from ..authorization.repository import _enabled
from ..contracts.catalog_snapshot import canonical_bytes, content_hash
from ..contracts.open_catalog import Account, Label, MetricGrant, TableGrant, Wire
from ..contracts.open_catalog_types import Digest
from ..contracts.typed_indicator_snapshot import Entity, PROJECTION_VERSION, Ref, ref_key
from ..db.machine_catalog import MachineCatalog, MetricCatalogInvalid
from ..db.metric_identity import is_retired
from ..db.tables import admin_user, indicator_item, rbac_permission, rbac_role, rbac_role_permission
from ..security.machine_policy import MachineError, private_read
from ..security.public_field_policy import redact_public_text
from .catalog_snapshot_service import SnapshotError, _SUSPECT_TEXT
from .open_metric_queries import read_definition, resolve_metric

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


class _ViewAuthorizationRepository:
    """Read the authoritative RBAC tables on the enrolled catalog connection."""

    def __init__(self, read):
        self.read = read

    def get_subject(self, identity):
        user, role = admin_user.c, rbac_role.c
        rows = self.read(select(user.username, user.role, user.status, role.enabled).select_from(
            admin_user.outerjoin(rbac_role, role.role_code == user.role)
        ).where(user.username == identity.user).limit(1))
        if not rows:
            return None
        row = rows[0]
        return AuthorizationSubject(username=row["username"], role_code=row["role"],
                                    user_enabled=_enabled(row["status"]), role_enabled=_enabled(row["enabled"]))

    def get_permissions(self, role_code):
        mapping = rbac_role_permission.c
        return [row["permission_code"] for row in self.read(
            select(mapping.permission_code).select_from(rbac_role_permission.join(
                rbac_permission, rbac_permission.c.permission_code == mapping.permission_code,
            )).where(mapping.role_code == role_code)
        )]


def _authorized_subject(read, identity):
    service = AuthorizationService(_ViewAuthorizationRepository(read))
    decision = service.authenticate(identity)
    if not decision.authenticated:
        raise SnapshotError("SNAPSHOT_AUTH_REQUIRED")
    permissions = service.get_permissions(identity, authentication=decision)
    if not decision.allowed or not {"metadata:read", "indicator:read", "asset:read"}.issubset(permissions):
        raise SnapshotError("SNAPSHOT_FORBIDDEN")
    return {"subject": asdict(decision.subject), "permissions": permissions}


@dataclass(frozen=True)
class IndicatorObservation:
    entity: Entity
    # Only current, reviewed source relations. Zero denotes a table-only source.
    sources: tuple[tuple[int, int], ...]
    # DAP-only binding, never added to the external projection or search wire.
    source_tables: tuple[tuple[int, str], ...] = ()


def policy_binding(policy, subject):
    scope = content_hash([PROJECTION_VERSION, policy.catalogId, policy.scopeKey])
    revision = hmac.new(bytes.fromhex(policy.scopeKey), canonical_bytes([
        PROJECTION_VERSION, subject, policy.model_dump(mode="json", exclude={"scopeKey"}),
    ]), hashlib.sha256).hexdigest()
    return scope, revision


class TypedIndicatorProjection:
    def __init__(self, config, *, catalog_id, policy_file):
        self.database = MachineCatalog(config)
        self.configured_path = Path(config["database"]).expanduser()
        self.configured_identity_dir = Path(config["metric_identity_dir"]).expanduser()
        self.identity_dir = self.configured_identity_dir.resolve(strict=True)
        self._identity_location = self._directory_identity()
        self.catalog_id = catalog_id
        self.policy_file = policy_file

    def _directory_identity(self):
        info = self.identity_dir.stat()
        return info.st_dev, info.st_ino

    def _verify_location(self):
        try:
            if (self.configured_path.resolve(strict=True) == self.database.path
                    and self.database.file_identity() == self.database.identity
                    and self.configured_identity_dir.resolve(strict=True) == self.identity_dir
                    and self._directory_identity() == self._identity_location):
                return
        except (FileNotFoundError, NotADirectoryError):
            pass
        raise SnapshotError("SNAPSHOT_POLICY_CHANGED")

    def subject(self, identity, timeout, *, cancel_event=None):
        self._verify_location()
        with self.database.view(monotonic() + timeout, cancel_event or Event()) as read:
            return _authorized_subject(read, identity)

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

    def _retired(self, metric_id):
        try:
            return is_retired(self.identity_dir, metric_id)
        except MachineError:
            raise SnapshotError("SNAPSHOT_POLICY_CHANGED") from None

    def _entity(self, read, grant, tables):
        if self._retired(grant.metricId):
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
            "ref": Ref(catalogId=self.catalog_id, entityType="indicator", entityId=grant.metricId).wire(),
            "parentRef": None, "lifecycle": "active",
            **{wire: values[key] for key, wire in _FIELDS.items()},
        }
        entity = Entity.model_validate(dict(projected, sourceVersion=content_hash(projected)))
        # read_definition checked the live table name, field and registered
        # relation for every reviewed source. No arbitrary lookup by metric code.
        source_ids = {asset for asset, _ in sources}
        source_tables = tuple((t.assetId, t.name) for t in tables if t.assetId in source_ids
                              and _attribute_is_safe("name", t.name))
        return IndicatorObservation(entity, tuple(sources), source_tables), None

    def capture(self, policy, **options):
        observations, coverage = self.capture_with_sources(policy, **options)
        return [item.entity for item in observations], coverage

    def capture_with_sources(self, policy, *, issuer, subject, timeout, max_documents, max_bytes, cancel_event=None):
        observations, gaps, bytes_used = [], set(), 0
        deadline = monotonic() + timeout
        try:
            self._verify_location()
            with self.database.view(deadline, cancel_event or Event()) as read:
                if _authorized_subject(read, issuer) != subject:
                    raise SnapshotError("SNAPSHOT_POLICY_CHANGED")
                self.database.verify_metric_catalog(read, self.identity_dir, self.catalog_id)
                for grant in policy.metrics:
                    observation, gap = self._entity(read, grant, policy.tables)
                    if gap:
                        gaps.add(gap)
                        continue
                    bytes_used += len(canonical_bytes(observation.entity.wire()))
                    if len(observations) >= max_documents or bytes_used > max_bytes:
                        raise SnapshotError("SNAPSHOT_LIMIT")
                    observations.append(observation)
                # Retirement files fence even a concurrent rollback. Check again
                # after using the fixed SQL view, without consulting hidden rows.
                self.database.verify_metric_catalog(read, self.identity_dir, self.catalog_id)
                if any(self._retired(item.entity.ref.entityId) for item in observations):
                    raise SnapshotError("SNAPSHOT_POLICY_CHANGED")
            self._verify_location()
        except MetricCatalogInvalid:
            raise SnapshotError("SNAPSHOT_POLICY_CHANGED") from None
        except MachineError:
            code = "CAPTURE_TIMEOUT" if monotonic() >= deadline else "SNAPSHOT_UNAVAILABLE"
            raise SnapshotError(code) from None
        if "unknown" in gaps:
            coverage = "unknown"
        elif gaps:
            coverage = "partial"
        else:
            coverage = "complete" if observations else "empty"
        return sorted(observations, key=lambda item: ref_key(item.entity.ref)), coverage
