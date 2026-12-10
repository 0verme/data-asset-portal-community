"""Opt-in DAP authority for the external indicator branch; no Local fallback."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Callable, Literal

from ..application.identity import Identity
from ..contracts.catalog_snapshot import content_hash
from ..contracts.rag_search import RagSearchConfig
from ..contracts.typed_indicator_search import Publication, chunk_parts, verifies_chunks
from ..contracts.typed_indicator_snapshot import Entity, data_revision, ref_key
from ..db.facade import get_db_profile
from .catalog_snapshot_service import SnapshotError
from .rag_search_http_client import RagHttpClientError, RagSearchHttpClient
from .typed_indicator_projection import TypedIndicatorProjection, policy_binding

# The producer limits its reviewed policy to 64 metrics; fail closed on overflow.
_MAX_METRICS = 64
_MAX_BYTES = 32 * 1024 * 1024
_CAPTURE_TIMEOUT = 10.0


@dataclass(frozen=True)
class EvidenceRequirements:
    """Optional exact assertions from the caller, never inferred from remote rank/text."""

    business_scope: str | None = None
    formula: str | None = None
    source: tuple[int, int] | None = None  # (table id, field id or 0 for table only)


@dataclass(frozen=True)
class VerifiedIndicator:
    entity: Entity
    sources: tuple[tuple[int, int], ...]
    same_name_ambiguous: bool
    requirements_match: bool


@dataclass(frozen=True)
class IndicatorDiscovery:
    status: Literal["ok", "truncated", "partial", "unsupported", "unavailable"]
    reason_code: str | None = None
    candidates: tuple[VerifiedIndicator, ...] = ()
    # Even ok + no candidates is not an exact absence or completeness claim.


class TypedIndicatorSearch:
    """Use an out-of-band approved receipt and the producer's reviewed authority.

    All constructor inputs are from trusted DAP composition. `identity` and
    `profile` at the call site must come from the authenticated DAP context,
    not from request parameters. This is not a portal route or a new default.
    """

    def __init__(
        self, *, profile: str, catalog_id: str, workload_id: str, policy_file: Path,
        publication: dict | None, config: RagSearchConfig, token_getter: Callable[[], str],
        http_client: RagSearchHttpClient,
    ):
        self._profile = profile
        self._workload_id = workload_id  # From the local producer enrollment, never from HTTP.
        self._config = config.model_copy()
        self._token_getter = token_getter
        self._http = http_client
        self._publication = None
        self._setup_failure = IndicatorDiscovery("unavailable", "missing")
        # An observed stale receipt is never retried by this instance, even
        # if the catalog rolls back. Reapproval requires trusted recomposition.
        self._fenced = Event()
        if publication is None:
            return
        try:
            receipt = Publication.model_validate(publication)
            if (receipt.binding.catalogId, receipt.binding.workloadId) != (catalog_id, workload_id):
                raise ValueError("wrong enrollment")
            if receipt.coverageByType.indicator not in {"complete", "empty"}:
                self._setup_failure = self._coverage_failure(receipt.coverageByType.indicator)
                return
            db_config = get_db_profile(profile)
            self._projection = TypedIndicatorProjection(db_config, catalog_id=catalog_id, policy_file=policy_file)
            self._database_config = content_hash(db_config)
        except Exception:
            self._setup_failure = IndicatorDiscovery("unavailable", "unverified")
            return
        self._publication = receipt

    @staticmethod
    def _coverage_failure(coverage):
        if coverage == "partial":
            return IndicatorDiscovery("partial", "incomplete")
        if coverage == "unsupported":
            return IndicatorDiscovery("unsupported", "unsupported_type")
        return IndicatorDiscovery("unavailable", "unverified")

    def _stale(self):
        self._fenced.set()
        raise RagHttpClientError("stale")

    def _check_fence(self, cancel_event):
        if self._fenced.is_set():
            raise RagHttpClientError("stale")
        if cancel_event is not None and cancel_event.is_set():
            raise RagHttpClientError("cancelled")

    def _reviewed_policy(self):
        try:
            return self._projection.policy(self._workload_id)
        except SnapshotError:
            # A missing or unreadable/invalid local approval is not a transient
            # peer failure. Restoring the file cannot reapprove this receipt.
            self._fenced.set()
            raise

    def _observe(self, identity, receipt, cancel_event):
        self._check_fence(cancel_event)
        db_config = content_hash(get_db_profile(self._profile))
        if db_config != self._database_config:
            self._stale()
        projection = self._projection
        binding = receipt.binding
        subject = projection.subject(identity, _CAPTURE_TIMEOUT)
        policy = self._reviewed_policy()
        if policy_binding(policy, subject) != (binding.scopeId, binding.policyRevision):
            self._stale()
        observations, coverage = projection.capture_with_sources(
            policy, issuer=identity, subject=subject, max_documents=_MAX_METRICS,
            max_bytes=_MAX_BYTES, timeout=_CAPTURE_TIMEOUT,
        )
        if (subject != projection.subject(identity, _CAPTURE_TIMEOUT)
                or policy != self._reviewed_policy()
                or db_config != content_hash(get_db_profile(self._profile))):
            self._stale()
        if coverage not in {"complete", "empty"}:
            self._fenced.set()
            return self._coverage_failure(coverage)
        entities = [item.entity for item in observations]
        if (coverage != receipt.coverageByType.indicator
                or data_revision(binding.wire(), coverage, entities) != binding.dataRevision
                or len(entities) != receipt.entityCount
                or sum(len(chunk_parts(entity)) for entity in entities) != receipt.chunkCount):
            self._stale()
        self._check_fence(cancel_event)
        return observations

    def discover(
        self, query: str, *, identity: Identity | None, profile: str,
        requirements: EvidenceRequirements = EvidenceRequirements(), cancel_event: Event | None = None,
    ) -> IndicatorDiscovery:
        if not self._config.enabled or self._config.retrieval_mode == "local":
            return IndicatorDiscovery("unsupported", "disabled")
        # This producer signs one exact DB subject, not a role equivalence class.
        # Anonymous callers and other users (even with the same role) cannot use
        # its enrollment. Do not fence the receipt for their denied attempts.
        if profile != self._profile or identity is None or identity.user != self._workload_id:
            return IndicatorDiscovery("unavailable", "forbidden")
        receipt = self._publication
        if receipt is None:
            return self._setup_failure
        try:
            token = self._token_getter()
            if not token:
                return IndicatorDiscovery("unavailable", "service_auth_not_configured")
            # Verify the *whole* projection before sending the query, not just
            # membership of hits after ranking. No local candidate discovery.
            before = self._observe(identity, receipt, cancel_event)
            if isinstance(before, IndicatorDiscovery):
                return before
            remote = self._http.search_indicators(
                self._config, token=token, query=query, expected_generation=receipt.indexGeneration,
                cancel_event=cancel_event,
            )
            if (remote.coverageByType.indicator != receipt.coverageByType.indicator
                    or len(remote.results) > receipt.entityCount):
                raise RagHttpClientError("invalid_response")
            # Fresh DAP view after the remote response, including non-hit rows
            # (revocation/drift anywhere invalidates the ranking partition).
            current = self._observe(identity, receipt, cancel_event)
            if isinstance(current, IndicatorDiscovery):
                return current
            by_ref = {ref_key(item.entity.ref): item for item in current}
            names = Counter(item.entity.name.strip().casefold() for item in current)
            verified = []
            for hit in remote.results:
                item = by_ref.get(ref_key(hit.ref))
                if (item is None or item.entity.sourceVersion != hit.sourceVersion
                        or not verifies_chunks(hit, item.entity, receipt.templateVersion)):
                    raise RagHttpClientError("invalid_response")
                entity = item.entity
                verified.append(VerifiedIndicator(
                    entity=entity, sources=item.sources,
                    same_name_ambiguous=names[entity.name.strip().casefold()] > 1,
                    requirements_match=(
                        (requirements.business_scope is None or entity.businessScope == requirements.business_scope)
                        and (requirements.formula is None or entity.formula == requirements.formula)
                        and (requirements.source is None or requirements.source in item.sources)
                    ),
                ))
            self._check_fence(cancel_event)
            return IndicatorDiscovery("truncated" if remote.truncated else "ok", candidates=tuple(verified))
        except RagHttpClientError as error:
            reason = error.reason_code
            if reason in {"stale", "generation_conflict"}:
                self._fenced.set()
            if reason in {"unsupported_version", "unsupported_type"}:
                return IndicatorDiscovery("unsupported", reason)
            if reason == "incomplete":
                return IndicatorDiscovery("partial", reason)
            return IndicatorDiscovery("unavailable", reason)
        except SnapshotError as error:
            if error.code in {"SNAPSHOT_AUTH_REQUIRED", "SNAPSHOT_FORBIDDEN", "SNAPSHOT_POLICY_CHANGED"}:
                self._fenced.set()
                return IndicatorDiscovery("unavailable", "stale")
            if error.code == "CAPTURE_TIMEOUT":
                return IndicatorDiscovery("unavailable", "timeout")
            return IndicatorDiscovery("unavailable", "unverified")
        except Exception:
            return IndicatorDiscovery("unavailable", "unverified")
