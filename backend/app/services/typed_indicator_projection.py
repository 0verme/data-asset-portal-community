"""Opt-in, locally reviewed indicator export; never accepts machine read credentials."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from threading import Event
from time import monotonic

from pydantic import Field, model_validator
from sqlalchemy import column, select, table

from ..authorization.core import AuthorizationService, AuthorizationSubject
from ..authorization.repository import _enabled
from ..contracts.catalog_snapshot import canonical_bytes, content_hash
from ..contracts.open_catalog import Account, Label, MetricGrant, TableGrant, Wire
from ..contracts.open_catalog_types import Digest
from ..contracts.typed_indicator_snapshot import Entity, PROJECTION_VERSION, Ref, ref_key
from ..db.catalog_capture import missing_catalog_identities
from ..db.machine_catalog import MachineCatalog, MetricCatalogInvalid
from ..db.metric_identity import is_retired
from ..db.tables import admin_user, indicator_item, rbac_permission, rbac_role, rbac_role_permission
from ..security.machine_policy import MachineError, private_read
from ..security.public_field_policy import redact_public_text
from .catalog_snapshot_service import SnapshotError, _SUSPECT_TEXT
from .open_metric_queries import approved_attributes, attribute_columns, source_page, table_refs

# Limits apply only to the opt-in typed policy. Account and the machine API
# continue to enforce their own per-principal limits.
MAX_TYPED_METRICS = 10_000
MAX_TYPED_BYTES = 8 * 1024 * 1024
MAX_TYPED_DEPENDENCIES = 16_384
_BATCH_SIZE = 128
_IDENTITIES = table("p_machine_metric_id", column("metric_id"), column("indicator_pk"))


_FIELDS = {"code": "code", "name": "name", "meaning": "definition", "formula": "formula", "caliber": "businessScope"}
_SQL = re.compile(
    r"\b(?:select|insert|update|delete|merge|create|alter|drop|grant|truncate|exec(?:ute)?|pragma)\b|--|/\*|;",
    re.IGNORECASE,
)
_SQL_TEXT = re.compile(
    r"\bselect\b[\s\S]*\bfrom\b|\b(?:insert\s+into|update\s+\S+\s+set|delete\s+from|"
    r"(?:create|alter|drop|truncate)\s+table)\b", re.IGNORECASE,
)


class _TypedGrants(Account):
    """Inherit all duplicate, source, ownership and table checks except the metric count."""

    metrics: list[MetricGrant] = Field(max_length=MAX_TYPED_METRICS)


class ReviewedProjection(Wire):
    """Private operator registration, not a public request/response DTO."""

    catalogId: Label
    workloadId: Label
    scopeKey: Digest = Field(repr=False)
    revision: int = Field(ge=1, le=9007199254740991)
    tables: list[TableGrant] = Field(max_length=128)
    metrics: list[MetricGrant] = Field(max_length=MAX_TYPED_METRICS)

    @model_validator(mode="after")
    def reviewed_grants(self):
        # Reuse the authority's duplicate, dependency and aggregate grant bounds.
        _TypedGrants(subject=self.workloadId, role="typed-export", tables=self.tables, metrics=self.metrics, tokens=[])
        if any(grant.attributes.keys() - _FIELDS.keys() for grant in self.metrics):
            raise ValueError("unsupported typed export attribute")
        if sum(len(a.dependencies) for g in self.metrics for a in g.attributes.values()) > MAX_TYPED_DEPENDENCIES:
            raise ValueError("too many typed attribute dependencies")
        return self


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _decode_registration(raw):
    document = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
    content_hash(document)  # Reject non-scalar Unicode and non-finite numbers.
    return ReviewedProjection.model_validate(document)


class _RegistrationReader:
    """Parse and serialize a matching private file only once within one operation."""

    def __init__(self):
        self.raw = self.rules = self.serialized = None

    def read(self, raw):
        if raw != self.raw:
            rules = _decode_registration(raw)
            self.raw, self.rules, self.serialized = raw, rules, None
        return self.rules

    def document(self, policy):
        if policy is not self.rules:
            return canonical_bytes(policy.model_dump(mode="json", exclude={"scopeKey"}))
        if self.serialized is None:
            self.serialized = canonical_bytes(policy.model_dump(mode="json", exclude={"scopeKey"}))
        return self.serialized


_reader = ContextVar("typed_registration_reader", default=None)


@contextmanager
def registration_read():
    # Always reopen the file and compare ALL bytes. The decoded object is
    # private to this operation. Do not cache subjects, HMACs or live rows.
    token = _reader.set(_RegistrationReader())
    try:
        yield
    finally:
        _reader.reset(token)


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


def source_identities(grants):
    ids = set()
    for grant in grants:
        dependencies = (dep for approval in grant.attributes.values() for dep in approval.dependencies)
        for source in (*grant.sources, *dependencies):
            ids.add((source.assetId, None))
            ids.add((source.assetId, source.fieldId))
    return frozenset(ids)


def _authorized_subject(read, identity, workload_authority=None):
    service = AuthorizationService(_ViewAuthorizationRepository(read))
    decision = service.authenticate(identity)
    if not decision.authenticated:
        if workload_authority:
            workload_authority.observe(None)
        raise SnapshotError("SNAPSHOT_AUTH_REQUIRED")
    permissions = service.get_permissions(identity, authentication=decision)
    subject = {"subject": asdict(decision.subject), "permissions": permissions}
    if workload_authority:
        workload_authority.observe(subject)
    if not decision.allowed or not {"metadata:read", "indicator:read", "asset:read"}.issubset(permissions):
        raise SnapshotError("SNAPSHOT_FORBIDDEN")
    return subject


@dataclass(frozen=True)
class IndicatorObservation:
    entity: Entity
    # Only current, reviewed source relations. Zero denotes a table-only source.
    sources: tuple[tuple[int, int], ...]
    # DAP-only binding, never added to the external projection or search wire.
    source_tables: tuple[tuple[int, str], ...] = ()
    # A single reviewed formula dependency that is also a live source field.
    # This alone does not establish how the expression uses the field.
    formula_source: tuple[int, int, str] | None = None


def policy_binding(policy, subject):
    scope = content_hash([PROJECTION_VERSION, policy.catalogId, policy.scopeKey])
    # Feed the same canonical [version, current subject, registration] JSON
    # to HMAC without rebuilding the large last element at every fence.
    reader = _reader.get() or _RegistrationReader()
    mac = hmac.new(bytes.fromhex(policy.scopeKey), digestmod=hashlib.sha256)
    mac.update(canonical_bytes([PROJECTION_VERSION, subject])[:-1])
    mac.update(b",")
    mac.update(reader.document(policy))
    mac.update(b"]")
    return scope, mac.hexdigest()


class TypedIndicatorProjection:
    def __init__(self, config, *, catalog_id, policy_file, workload_authority=None):
        self._workload_authority = workload_authority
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
            return _authorized_subject(read, identity, self._workload_authority)

    def policy(self, workload_id):
        try:
            raw = private_read(self.policy_file, MAX_TYPED_BYTES)
            reader = _reader.get()
            policy = reader.read(raw) if reader else _decode_registration(raw)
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

    def _observations(self, read, policy):
        # Only group UUIDs with exactly the same approved attributes. A union
        # of columns across grants would read text outside the reviewed scope.
        groups = defaultdict(list)
        for grant in policy.metrics:
            if self._retired(grant.metricId):
                yield None, "partial"
            else:
                groups[tuple(sorted(grant.attributes))].append(grant)

        # Formula and scope text often repeat across dimensions. Memoize only the
        # pure text check for this read view, never a grant or live relation.
        text_safe = lru_cache(maxsize=2048)(_attribute_is_safe)
        refs = table_refs(policy.tables)
        ledger, item = _IDENTITIES.c, indicator_item.c
        for keys, grants in groups.items():
            # Resolve only live identities, then select bounded text only for
            # enabled rows. Both reads use the same fixed SQLite snapshot.
            columns = attribute_columns(keys)
            for offset in range(0, len(grants), _BATCH_SIZE):
                batch = grants[offset:offset + _BATCH_SIZE]
                identities = read(
                    select(ledger.metric_id, item.indicator_pk, item.status_code)
                    .select_from(_IDENTITIES.join(indicator_item, ledger.indicator_pk == item.indicator_pk))
                    .where(ledger.metric_id.in_([g.metricId for g in batch]), item.is_deleted == "N")
                )
                by_id = {r["metric_id"]: r for r in identities}
                enabled = [r["indicator_pk"] for r in identities if r["status_code"] == "enabled"]
                values = {r["indicator_pk"]: r for r in read(
                    select(item.indicator_pk, *columns).where(item.indicator_pk.in_(enabled))
                )} if enabled else {}
                for grant in batch:
                    identity = by_id.get(grant.metricId)
                    if identity is None:
                        yield None, "unknown"
                    elif identity["status_code"] != "enabled":
                        yield None, "partial"
                    else:
                        row = values[identity["indicator_pk"]]
                        yield self._entity(read, grant, policy.tables, refs, row, text_safe)

    def _entity(self, read, grant, tables, refs, row, text_safe):
        values = approved_attributes(read, row, grant, refs)
        sources = source_page(read, row["indicator_pk"], grant, refs, (0, 0), len(grant.sources))
        if (not values["code"] or not values["name"]
                or set(sources) != {source.key() for source in grant.sources}):
            return None, "partial"
        for key in grant.attributes:
            safe = text_safe if key in ("formula", "caliber") else _attribute_is_safe
            if values[key] is None or not safe(key, values[key]):
                return None, "partial"
        projected = {
            "ref": Ref(catalogId=self.catalog_id, entityType="indicator", entityId=grant.metricId).wire(),
            "parentRef": None, "lifecycle": "active",
            **{wire: values[key] for key, wire in _FIELDS.items()},
        }
        entity = Entity.model_validate(dict(projected, sourceVersion=content_hash(projected)))
        # source_page checked the live table name, field and registered
        # relation for every reviewed source. No arbitrary lookup by metric code.
        source_ids = {asset for asset, _ in sources}
        source_tables = tuple((t.assetId, t.name) for t in tables if t.assetId in source_ids
                              and _attribute_is_safe("name", t.name))
        formula_source = None
        approval = grant.attributes.get("formula")
        if approval and len(sources) == 1 and [dep.key() for dep in approval.dependencies] == sources:
            (asset, field), = sources
            name = refs[(asset, field)][1]
            if field and name and _attribute_is_safe("name", name):
                formula_source = asset, field, name
        return IndicatorObservation(entity, tuple(sources), source_tables, formula_source), None

    def capture(self, policy, **options):
        observations, coverage = self.capture_with_sources(policy, **options)
        return [item.entity for item in observations], coverage

    def capture_with_sources(self, policy, *, issuer, subject, timeout, max_documents, max_bytes, cancel_event=None):
        observations, gaps, bytes_used = [], set(), 0
        deadline = monotonic() + timeout
        try:
            self._verify_location()
            with self.database.view(deadline, cancel_event or Event()) as read:
                if _authorized_subject(read, issuer, self._workload_authority) != subject:
                    raise SnapshotError("SNAPSHOT_POLICY_CHANGED")
                self.database.verify_metric_catalog(read, self.identity_dir, self.catalog_id)
                for observation, gap in self._observations(read, policy):
                    if gap:
                        gaps.add(gap)
                        continue
                    bytes_used += len(canonical_bytes(observation.entity.wire()))
                    if len(observations) >= max_documents or bytes_used > max_bytes:
                        raise SnapshotError("SNAPSHOT_LIMIT")
                    observations.append(observation)
                if gaps and self._workload_authority:
                    # A partial result alone may be a changed approval or name.
                    # Only a missing identity in this same view affects v1.
                    missing = missing_catalog_identities(read, source_identities(policy.metrics))
                    if missing:
                        self._workload_authority.retire(lambda ids: not ids.isdisjoint(missing))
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
