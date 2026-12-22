"""Opt-in DAP authority for the external indicator branch; no Local fallback."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from threading import BoundedSemaphore, Event
from typing import Callable, Literal

from ..application.identity import Identity
from ..contracts.catalog_snapshot import content_hash
from ..contracts.rag_search import RagSearchConfig, resolve_retrieval_mode
from ..contracts.typed_indicator_search import Publication, chunk_parts, verifies_chunks
from ..contracts.typed_indicator_snapshot import Entity, data_revision, ref_key
from ..db.facade import get_db_profile
from .catalog_snapshot_service import SnapshotError
from .rag_search_http_client import RagHttpClientError, RagSearchHttpClient
from .typed_indicator_projection import MAX_TYPED_METRICS, TypedIndicatorProjection, policy_binding, registration_read

_MAX_BYTES = 32 * 1024 * 1024
_CAPTURE_TIMEOUT = 10.0


@dataclass(frozen=True)
class EvidenceRequirements:
    """Optional exact assertions from the caller, never inferred from remote rank/text."""

    business_scope: str | None = None
    formula: str | None = None
    source: tuple[int, int] | None = None  # (table id, field id or 0 for table only)
    literal_subject: str | None = None  # exact and unique across approved names and codes


@dataclass(frozen=True)
class VerifiedIndicator:
    entity: Entity
    sources: tuple[tuple[int, int], ...]
    same_name_ambiguous: bool
    requirements_match: bool
    source_tables: tuple[tuple[int, str], ...] = ()
    formula_source: tuple[int, int, str] | None = None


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
        publication: dict | None, config_getter: Callable[[], RagSearchConfig], token_getter: Callable[[], str],
        http_client: RagSearchHttpClient, fence=None,
    ):
        self._profile = profile
        self._workload_id = workload_id  # From the local producer enrollment, never from HTTP.
        self._config_getter = config_getter
        self._capacity = BoundedSemaphore(4)
        self._token_getter = token_getter
        self._http = http_client
        self._publication = None
        self._setup_failure = IndicatorDiscovery("unavailable", "missing")
        # An observed stale receipt is never retried by this instance, even
        # if the catalog rolls back. Reapproval requires trusted recomposition.
        self._fenced = fence if fence is not None else Event()
        if publication is None:
            return
        try:
            self._approved_url = RagSearchConfig.model_validate(config_getter()).service_url.rstrip("/")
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

    def _checked_db_profile(self):
        try:
            revision = content_hash(get_db_profile(self._profile))
        except KeyError:
            self._stale()
        if revision != self._database_config:
            self._stale()

    def enrolled_for(self, identity: Identity | None) -> bool:
        return identity is not None and identity.user == self._workload_id

    @registration_read()
    def check_enrollment(self, identity):
        """Check the signed subject and both local approvals before any planning or dispatch."""
        if not self.enrolled_for(identity):
            return IndicatorDiscovery("unavailable", "forbidden")
        if self._publication is None:
            return self._setup_failure
        try:
            self._check_fence(None)
            self._checked_db_profile()
            subject = self._projection.subject(identity, _CAPTURE_TIMEOUT)
            binding = self._publication.binding
            if policy_binding(self._reviewed_policy(), subject) != (binding.scopeId, binding.policyRevision):
                self._stale()
            self._check_fence(None)
        except SnapshotError as error:
            if error.code in {"SNAPSHOT_AUTH_REQUIRED", "SNAPSHOT_FORBIDDEN", "SNAPSHOT_POLICY_CHANGED"}:
                self._fenced.set()
                return IndicatorDiscovery("unavailable", "forbidden")
            return IndicatorDiscovery("unavailable", "unverified")
        except RagHttpClientError as error:
            return IndicatorDiscovery("unavailable", error.reason_code)
        return None

    def _current_config(self, external_only=False):
        config = RagSearchConfig.model_validate(self._config_getter())
        if (not config.enabled or config.retrieval_mode == "local"
                or external_only and resolve_retrieval_mode(config) != "external"):
            raise RagHttpClientError("disabled")
        if not self._approved_url or config.service_url.rstrip("/") != self._approved_url:
            self._stale()
        return config

    @registration_read()
    def _observe(self, identity, receipt, cancel_event):
        self._check_fence(cancel_event)
        self._checked_db_profile()
        projection = self._projection
        binding = receipt.binding
        subject = projection.subject(identity, _CAPTURE_TIMEOUT, cancel_event=cancel_event)
        policy = self._reviewed_policy()
        if policy_binding(policy, subject) != (binding.scopeId, binding.policyRevision):
            self._stale()
        observations, coverage = projection.capture_with_sources(
            policy, issuer=identity, subject=subject, max_documents=MAX_TYPED_METRICS,
            max_bytes=_MAX_BYTES, timeout=_CAPTURE_TIMEOUT, cancel_event=cancel_event,
        )
        if (subject != projection.subject(identity, _CAPTURE_TIMEOUT, cancel_event=cancel_event)
                or policy != self._reviewed_policy()):
            self._stale()
        self._checked_db_profile()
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

    def revalidate(
        self, candidates: tuple[VerifiedIndicator, ...], *, identity: Identity | None,
        profile: str, cancel_event: Event | None = None, external_only: bool = False,
    ) -> bool:
        """Refresh the DAP authorization and exact facts after a slow model call.

        Do not send another search or ask a peer to certify its own evidence.
        A code used for a portal citation must still resolve to one approved
        stable identity, including when other entities did not make Top-K.
        """
        receipt = self._publication
        if (not candidates or profile != self._profile or identity is None
                or identity.user != self._workload_id or receipt is None
                or not self._capacity.acquire(blocking=False)):
            return False
        try:
            self._check_fence(cancel_event)
            self._current_config(external_only)
            if not self._token_getter():
                return False
            current = self._observe(identity, receipt, cancel_event)
            if isinstance(current, IndicatorDiscovery):
                return False
            by_code = {item.entity.code: item for item in current}
            if len(by_code) != len(current):
                return False
            for fact in candidates:
                row = by_code.get(fact.entity.code)
                if (row is None or row.entity != fact.entity or row.sources != fact.sources
                        or row.source_tables != fact.source_tables or row.formula_source != fact.formula_source):
                    return False
            self._current_config(external_only)
            self._check_fence(cancel_event)
            return True
        except SnapshotError as error:
            if error.code in {"SNAPSHOT_AUTH_REQUIRED", "SNAPSHOT_FORBIDDEN", "SNAPSHOT_POLICY_CHANGED"}:
                self._fenced.set()
            return False
        except RagHttpClientError as error:
            if error.reason_code == "stale":
                self._fenced.set()
            return False
        except Exception:
            return False
        finally:
            self._capacity.release()

    def discover(
        self, query: str, *, identity: Identity | None, profile: str,
        requirements: EvidenceRequirements = EvidenceRequirements(), cancel_event: Event | None = None,
        external_only: bool = False, on_dispatch: Callable[[], None] | None = None,
    ) -> IndicatorDiscovery:
        # This producer signs one exact DB subject, not a role equivalence class.
        # Anonymous callers and other users (even with the same role) cannot use
        # its enrollment. Do not fence the receipt for their denied attempts.
        if profile != self._profile or identity is None or identity.user != self._workload_id:
            return IndicatorDiscovery("unavailable", "forbidden")
        receipt = self._publication
        if receipt is None:
            return self._setup_failure
        if not self._capacity.acquire(blocking=False):
            return IndicatorDiscovery("unavailable", "busy")
        try:
            self._check_fence(cancel_event)
            self._current_config(external_only)
            token = self._token_getter()
            if not token:
                return IndicatorDiscovery("unavailable", "service_auth_not_configured")
            # Verify the *whole* projection before sending the query, not just
            # membership of hits after ranking. No local candidate discovery.
            before = self._observe(identity, receipt, cancel_event)
            if isinstance(before, IndicatorDiscovery):
                return before
            config = self._current_config(external_only)
            self._check_fence(cancel_event)
            if on_dispatch is not None:
                on_dispatch()
            remote = self._http.search_indicators(
                config, token=token, query=query, expected_generation=receipt.indexGeneration,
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
            literal = requirements.literal_subject
            matches = [item for item in current if literal is not None and literal.casefold() in {
                item.entity.name.strip().casefold(), item.entity.code.strip().casefold(),
            }]
            verified = []
            for hit in remote.results:
                item = by_ref.get(ref_key(hit.ref))
                if (item is None or item.entity.sourceVersion != hit.sourceVersion
                        or not verifies_chunks(hit, item.entity, receipt.templateVersion)):
                    raise RagHttpClientError("invalid_response")
                entity = item.entity
                verified.append(VerifiedIndicator(
                    entity=entity, sources=item.sources, source_tables=item.source_tables,
                    formula_source=item.formula_source,
                    same_name_ambiguous=names[entity.name.strip().casefold()] > 1,
                    requirements_match=(
                        (literal is None or matches == [item])
                        and (requirements.business_scope is None or entity.businessScope == requirements.business_scope)
                        and (requirements.formula is None or entity.formula == requirements.formula)
                        and (requirements.source is None or requirements.source in item.sources)
                    ),
                ))
            self._current_config(external_only)
            self._check_fence(cancel_event)
            return IndicatorDiscovery("truncated" if remote.truncated else "ok", candidates=tuple(verified))
        except RagHttpClientError as error:
            reason = error.reason_code
            if reason in {"stale", "generation_conflict", "unauthorized", "forbidden"}:
                self._fenced.set()
            if reason in {"disabled", "unsupported_version", "unsupported_type"}:
                return IndicatorDiscovery("unsupported", reason)
            if reason == "incomplete":
                return IndicatorDiscovery("partial", reason)
            return IndicatorDiscovery("unavailable", reason)
        except SnapshotError as error:
            if error.code in {"SNAPSHOT_AUTH_REQUIRED", "SNAPSHOT_FORBIDDEN", "SNAPSHOT_POLICY_CHANGED"}:
                self._fenced.set()
                return IndicatorDiscovery("unavailable", "stale")
            if cancel_event is not None and cancel_event.is_set():
                return IndicatorDiscovery("unavailable", "cancelled")
            if error.code == "CAPTURE_TIMEOUT":
                return IndicatorDiscovery("unavailable", "timeout")
            return IndicatorDiscovery("unavailable", "unverified")
        except Exception:
            return IndicatorDiscovery("unavailable", "cancelled" if cancel_event and cancel_event.is_set() else "unverified")
        finally:
            self._capacity.release()
