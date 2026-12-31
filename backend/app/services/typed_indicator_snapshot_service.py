"""Typed snapshot leases and online confirmation, independent of any consumer."""

import json

from ..contracts.catalog_snapshot import canonical_bytes, content_hash
from ..contracts.typed_indicator_snapshot import (
    Binding, MAX_PAGE_SIZE, Manifest, Page, PROJECTION_VERSION, SNAPSHOT_PREFIX, data_revision,
)
from ..db.facade import get_db_profile
from .catalog_snapshot_service import CatalogSnapshotService, SnapshotError, _exclusive_capture
from .typed_indicator_projection import policy_binding, registration_read, source_identities


class TypedIndicatorSnapshotService(CatalogSnapshotService):
    """Separate lease store; only the dedicated channel composes this service."""

    _max_page_size = MAX_PAGE_SIZE
    managed = False

    def __init__(self, assets, authorization, *, projection, workload_id, config, **options):
        super().__init__(assets, authorization, catalog_id=projection.catalog_id, **options)
        self.projection = projection
        self.workload_id = workload_id
        self._database_config = content_hash(config)
        self._authorization_epoch = 0

    def _lease_ids(self, documents, fence):
        if not self._workload_authority:
            return frozenset()
        _, rules, _ = fence
        issued = {json.loads(item)["ref"]["entityId"] for item in documents}
        return source_identities(grant for grant in rules.metrics if grant.metricId in issued)

    def _current_authorization(self, issuer, identity):
        if identity is None or identity.user != self.workload_id or issuer.user != self.workload_id:
            raise SnapshotError("SNAPSHOT_FORBIDDEN")
        with self._store_lock:
            epoch = self._authorization_epoch
        try:
            if content_hash(get_db_profile(self.assets._db.profile())) != self._database_config:
                raise SnapshotError("SNAPSHOT_POLICY_CHANGED")
            subject = self.projection.subject(issuer, self.capture_timeout)
            rules = self.projection.policy(self.workload_id)
            scope, revision = policy_binding(rules, subject)
        except SnapshotError:
            self._invalidate_all()
            raise
        except Exception:
            self._invalidate_all()
            raise SnapshotError("SNAPSHOT_UNAVAILABLE") from None
        with self._store_lock:
            if epoch != self._authorization_epoch:
                raise SnapshotError("SNAPSHOT_POLICY_CHANGED")
            # This check runs before issuance capacity admission. A valid but
            # changed policy is an observation even if no new lease is issued.
            for snapshot_id, other in list(self._snapshots.items()):
                if (other.binding["scopeId"], other.binding["policyRevision"]) != (scope, revision):
                    self.revoke(snapshot_id)
        return scope, revision, (subject, rules, epoch)

    def _invalidate_all(self):
        # The listener serves a single registered typed workload. An authority
        # failure also fences in-flight captures that have not stored a lease.
        with self._store_lock:
            self._authorization_epoch += 1
            self._snapshots.clear()

    def _scope(self, profile):
        return profile

    def _prepare_lease(self, issuer, identity, authorization, deadline, *, freeze=True):
        scope_id, revision, (subject, rules, _) = authorization
        remaining = deadline - self._clock()
        if remaining <= 0:
            raise SnapshotError("CAPTURE_TIMEOUT")
        try:
            entities, coverage = self.projection.capture(
                rules, issuer=issuer, subject=subject, timeout=remaining,
                max_documents=self.max_documents, max_bytes=self.max_bytes,
            )
        except Exception:
            self._invalidate_all()
            raise
        if self._current_authorization(issuer, identity) != authorization:
            self._invalidate_all()
            raise SnapshotError("SNAPSHOT_POLICY_CHANGED")
        if self._clock() >= deadline:
            self._invalidate_all()
            raise SnapshotError("CAPTURE_TIMEOUT")
        binding = {
            "catalogId": self.catalog_id, "scopeId": scope_id, "policyRevision": revision,
            "projectionVersion": PROJECTION_VERSION, "entityTypes": ["indicator"],
        }
        binding["dataRevision"] = data_revision(binding, coverage, entities)
        # Successful captures also observe changed policy/content. Do not leave
        # another grant able to confirm after the old projection reappears.
        with self._store_lock:
            for snapshot_id, other in list(self._snapshots.items()):
                if any(other.binding[key] != value for key, value in binding.items()):
                    self.revoke(snapshot_id)
        # The projection already enforced the byte budget and validated each
        # document. A fresh comparison needs its binding, not a second copy.
        documents = tuple(canonical_bytes(entity.wire()) for entity in entities) if freeze else ()
        return binding, documents, coverage

    def _snapshot_id(self):
        return SNAPSHOT_PREFIX + super()._snapshot_id()

    def _bind_lease(self, binding, snapshot_id, workload_id):
        if workload_id != self.workload_id:
            raise SnapshotError("SNAPSHOT_FORBIDDEN")
        return Binding.model_validate(dict(
            binding, snapshotId=snapshot_id, workloadId=workload_id, purpose="snapshot-read",
        )).wire()

    @registration_read()
    def issue(self, **options):
        # An incomplete, zero-item projection has no legal page in the frozen
        # contract. Never turn it into the terminal page of an empty projection.
        lease = super().issue(**options)
        with self._store_lock:
            snapshot = self._snapshots.get(lease.binding["snapshotId"])
            if snapshot is None or self._expired(snapshot):
                raise SnapshotError("SNAPSHOT_EXPIRED")
            if not snapshot.documents and snapshot.coverage != "empty":
                self.revoke(lease.binding["snapshotId"])
                raise SnapshotError("SNAPSHOT_UNAVAILABLE" if snapshot.coverage == "unknown"
                                    else "SNAPSHOT_CONTENT_REJECTED")
        return lease

    def _invalidate_generation(self, snapshot, *, data_only=False):
        keys = ("scopeId", "policyRevision", "dataRevision") if data_only else ("scopeId", "policyRevision")
        with self._store_lock:
            for snapshot_id, other in list(self._snapshots.items()):
                if all(other.binding[key] == snapshot.binding[key] for key in keys):
                    self.revoke(snapshot_id)

    def _invalidate_authorization(self, snapshot):
        self._invalidate_generation(snapshot)

    def _check_current_content(self, snapshot, credentials):
        if self.managed:
            from .indicator_admission import check_export
            check_export(snapshot.binding["snapshotId"])
        try:
            authorization = self._current_authorization(snapshot.issuer, snapshot.identity)
            binding, _, _ = self._prepare_lease(
                snapshot.issuer, snapshot.identity, authorization, self._clock() + self.capture_timeout, freeze=False,
            )
        except SnapshotError:
            self._invalidate_generation(snapshot)
            raise
        except Exception:
            self._invalidate_generation(snapshot)
            raise SnapshotError("SNAPSHOT_UNAVAILABLE") from None
        if any(snapshot.binding[key] != value for key, value in binding.items()):
            same_policy = all(snapshot.binding[key] == binding[key] for key in ("scopeId", "policyRevision"))
            self._invalidate_generation(snapshot, data_only=same_policy)
            raise SnapshotError("SNAPSHOT_POLICY_CHANGED")
        self._check(snapshot, **credentials)

    @staticmethod
    def _observation(snapshot):
        return dict(binding=snapshot.binding, observedAt=snapshot.captured_at, expiresAt=snapshot.expires_at)

    @registration_read()
    @_exclusive_capture
    def read_page(self, *, snapshot_id, cursor=None, page_size=None, **credentials):
        snapshot = self._lookup(snapshot_id, credentials)
        number = snapshot.delivered_pages[0]
        expected = None if number == 0 else snapshot.cursors[number - 1] if number <= len(snapshot.cursors) else None
        if (number > len(snapshot.cursors) or cursor != expected
                or page_size not in (None, snapshot.page_size)):
            raise SnapshotError("SNAPSHOT_CURSOR_INVALID")
        start = number * snapshot.page_size
        payload = Page(
            **self._observation(snapshot), pageNumber=number,
            items=[json.loads(raw) for raw in snapshot.documents[start:start + snapshot.page_size]],
            nextCursor=snapshot.cursors[number] if number < len(snapshot.cursors) else None,
        ).wire()
        self._check_current_content(snapshot, credentials)
        snapshot.delivered_pages[0] += 1
        return payload

    @registration_read()
    @_exclusive_capture
    def confirm_manifest(self, *, snapshot_id, **credentials):
        snapshot = self._lookup(snapshot_id, credentials)
        if snapshot.delivered_pages[0] != len(snapshot.cursors) + 1:
            raise SnapshotError("SNAPSHOT_CURSOR_INVALID")
        payload = Manifest(
            **self._observation(snapshot), entityCount=len(snapshot.documents),
            coverageByType={"indicator": snapshot.coverage},
        ).wire()
        self._check_current_content(snapshot, credentials)
        return payload
