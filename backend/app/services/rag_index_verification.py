"""Request-scoped comparison with the authenticated RAG Lab v1 runtime status."""

from __future__ import annotations

import re
import stat
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from ..application import Identity
from ..authorization.core import AuthorizationService
from ..authorization.repository import DatabaseAuthorizationRepository
from ..contracts.catalog_snapshot import PROJECTION_VERSION, SnapshotBinding
from ..db.catalog_capture import CatalogCaptureLimit, CatalogCaptureTimeout, CatalogCaptureUnsupported, postgres_pin
from ..db.facade import get_db_profile, resolve_db_profile_name
from ..settings import get_index_source, get_public_catalog_profile
from .catalog_snapshot_service import CatalogSnapshotService, SnapshotError
from .rag_search_http_client import RagHttpClientError

Count = Annotated[int, Field(strict=True, ge=0)]
_capture_slots = BoundedSemaphore(2)


class _Kinds(BaseModel):
    table: Count
    field: Count


class _Coverage(BaseModel):
    status: Literal["complete", "partial", "empty"]
    source: _Kinds
    indexed: _Kinds
    difference: Count
    indexedDocumentCount: Count
    zeroFieldTables: Count
    skippedZeroFieldTables: Count


class _Source(BaseModel):
    binding: SnapshotBinding
    manifestHash: str = Field(pattern=r"^[0-9a-f]{64}$")
    documentCount: Count
    coverage: _Coverage
    verifiedAt: AwareDatetime
    capturedAt: AwareDatetime


class _Counts(BaseModel):
    documents: Count
    vectors: Count
    tables: Count
    fields: Count


class _Embedding(BaseModel):
    backend: Literal["bge", "hashing"]
    model_id: str = Field(min_length=1, max_length=256)
    fingerprint: str = Field(min_length=1, max_length=128)
    dimension: int = Field(strict=True, gt=0)


class _PublishedIndex(BaseModel):
    indexGeneration: str = Field(pattern=r"^gen-[0-9a-f]{24}$")
    source: _Source
    indexedCounts: _Counts
    embedding: _Embedding
    lastVerifiedAt: AwareDatetime
    builtAt: AwareDatetime | None = None
    comparedBinding: SnapshotBinding | None = None

    def coverage_complete(self):
        coverage = self.source.coverage
        counts = self.indexedCounts
        n = self.source.documentCount
        return (coverage.status == ("complete" if n else "empty")
                and coverage.indexed == coverage.source
                and coverage.difference == coverage.skippedZeroFieldTables == 0
                and coverage.zeroFieldTables <= counts.tables
                and counts.tables == coverage.indexed.table and counts.fields == coverage.indexed.field
                and n == counts.documents == counts.vectors == coverage.indexedDocumentCount
                and n == counts.tables + counts.fields)


@dataclass(frozen=True)
class IndexDecision:
    reason: str | None
    details: dict = field(default_factory=dict)
    generation: str | None = None
    recheck: Callable[[], None] | None = field(default=None, repr=False)


def current_catalog_access(profile, subject) -> bool:
    """Local fallback uses ordinary catalog access independently of workload export rights."""
    if profile == "disabled":
        return False
    if subject is None or subject.role_code is None:
        return profile == get_public_catalog_profile()
    if profile != "internal":
        return False
    try:
        authorization = AuthorizationService(DatabaseAuthorizationRepository())
        return authorization.has_permission(Identity(role="", user=subject.username), "asset:read")
    except Exception:
        return False


def _database_identity(assets):
    # Reset/replacement may preserve numeric IDs and even the entire manifest.
    # The file identity fences this in-flight question, never proves its content.
    profile = resolve_db_profile_name()
    db = get_db_profile(profile)
    if assets._db.profile() != profile:
        raise RagHttpClientError("index_review_required")
    if db["type"] == "postgres":
        # Every authority and row read in current_projection verifies the live pin.
        # In addition, an in-flight question may not switch to another approved pin.
        try:
            return profile, postgres_pin(db)
        except CatalogCaptureUnsupported:
            raise RagHttpClientError("index_review_required") from None
    if db["type"] != "sqlite" or db["database"] == ":memory:":
        raise RagHttpClientError("index_review_required")
    path = Path(db["database"]).expanduser().resolve(strict=True)
    file = path.stat()
    if not stat.S_ISREG(file.st_mode) or not file.st_ino:
        raise RagHttpClientError("index_review_required")
    return profile, path, file.st_dev, file.st_ino


def _check_catalog(service, index, issuer, identity, profile):
    if not _capture_slots.acquire(blocking=False):
        raise RagHttpClientError("busy")
    try:
        binding, tables, fields = service.current_projection(issuer=issuer, identity=identity, profile=profile)
        source = index.source.binding
        if source.scopeId != binding["scopeId"] or source.policyRevision != binding["policyRevision"]:
            raise RagHttpClientError("scope_policy_mismatch")
        if (source.dataRevision != binding["dataRevision"] or index.indexedCounts.tables != tables
                or index.indexedCounts.fields != fields):
            raise RagHttpClientError("index_content_stale")
    except SnapshotError as exc:
        if exc.code in {"SNAPSHOT_AUTH_REQUIRED", "SNAPSHOT_FORBIDDEN", "SNAPSHOT_POLICY_CHANGED"}:
            raise RagHttpClientError("scope_policy_mismatch") from None
        raise RagHttpClientError("index_review_required") from None
    except (CatalogCaptureLimit, CatalogCaptureTimeout, CatalogCaptureUnsupported):
        raise RagHttpClientError("index_review_required") from None
    finally:
        _capture_slots.release()


def verify_index(assets, load_status, profile, subject) -> IndexDecision:
    """Only this question's immutable generation and subject may authorize its POSTs."""
    details = {}
    try:
        if profile == "disabled" or (subject is not None and (
            not subject.role_code or not subject.user_enabled or not subject.role_enabled or profile != "internal"
        )):
            return IndexDecision("scope_policy_mismatch")
        status = load_status()
        if status.get("contractVersion") != "rag-index-status/v1":
            return IndexDecision("index_source_unverified")
        generation = status.get("indexGeneration")
        if isinstance(generation, str) and re.fullmatch(r"gen-[0-9a-f]{24}", generation):
            details["indexGeneration"] = generation
        if status.get("errorCode") == "MODEL_MISMATCH":
            return IndexDecision("model_mismatch", details)
        source = status.get("source")
        if not isinstance(source, dict) or not isinstance(source.get("binding"), dict):
            reason = "index_not_ready" if status.get("serviceStatus") == "unavailable" else "index_source_unverified"
            return IndexDecision(reason, details)
        if source["binding"].get("projectionVersion") != PROJECTION_VERSION:
            return IndexDecision("scope_policy_mismatch")
        index = _PublishedIndex.model_validate(status)
        binding = index.source.binding
        coverage = index.source.coverage
        details = {
            "indexGeneration": index.indexGeneration, "sourceRevision": binding.dataRevision,
            "published": status.get("releaseState") == "published",
            **({"builtAt": index.builtAt.isoformat()} if index.builtAt else {}),
            "indexedTables": coverage.indexed.table, "sourceTables": coverage.source.table,
            "indexedFields": coverage.indexed.field, "sourceFields": coverage.source.field,
            "modelBackend": index.embedding.backend, "modelDimension": index.embedding.dimension,
        }
        catalog_id, workload_id = get_index_source()
        if not catalog_id or not workload_id:
            return IndexDecision("index_source_unverified", details)
        database = _database_identity(assets)
        if binding.catalogId != catalog_id or binding.workloadId != workload_id:
            return IndexDecision("scope_policy_mismatch", details)
        if status.get("consistency") == "content_stale":
            return IndexDecision("index_content_stale", details)
        if status.get("consistency") == "scope_policy_mismatch":
            return IndexDecision("scope_policy_mismatch", details)
        if (status.get("serviceStatus") != "ready" or status.get("errorCode", True) is not None
                or status.get("releaseState") != "published" or status.get("consistency") != "consistent"):
            return IndexDecision("index_review_required", details)
        if binding.dataRevision != index.source.manifestHash:
            return IndexDecision("index_source_unverified", details)
        if not index.coverage_complete():
            return IndexDecision("index_coverage_incomplete", details)
        embedding = index.embedding
        if embedding.backend == "hashing":
            model_ok = embedding.model_id == "hashing-feature-v1" and embedding.fingerprint == "hashing:feature-v1"
        else:
            model_ok = (embedding.model_id == "BAAI/bge-small-zh-v1.5" and embedding.dimension == 512
                        and re.fullmatch(r"sha256:[0-9a-f]{64}", embedding.fingerprint))
        if not model_ok:
            return IndexDecision("model_mismatch", details)
        details["modelId"] = embedding.model_id
        details["modelVerified"] = True
        if index.comparedBinding:
            compared = index.comparedBinding
            if (compared.catalogId, compared.scopeId, compared.projectionVersion, compared.policyRevision,
                compared.workloadId) != (binding.catalogId, binding.scopeId, binding.projectionVersion,
                                         binding.policyRevision, binding.workloadId):
                return IndexDecision("scope_policy_mismatch", details)
            if compared.dataRevision != binding.dataRevision:
                return IndexDecision("index_content_stale", details)

        service = CatalogSnapshotService(
            assets, AuthorizationService(DatabaseAuthorizationRepository()), catalog_id=catalog_id,
            max_documents=2048, max_bytes=4 * 1024 * 1024, capture_timeout=1.5,
        )
        issuer = Identity(role="", user=workload_id)
        identity = Identity(role="", user=subject.username) if subject else None

        def recheck():
            if get_index_source() != (catalog_id, workload_id):
                raise RagHttpClientError("scope_policy_mismatch")
            if _database_identity(assets) != database:
                raise RagHttpClientError("index_review_required")
            _check_catalog(service, index, issuer, identity, profile)
            if _database_identity(assets) != database:
                raise RagHttpClientError("index_review_required")

        recheck()
        details["verifiedAt"] = datetime.now(UTC).isoformat(timespec="seconds")
        return IndexDecision(None, details, index.indexGeneration, recheck)
    except RagHttpClientError as exc:
        return IndexDecision(exc.reason_code, details)
    except ValidationError:
        return IndexDecision("index_source_unverified", details)
    except Exception:
        return IndexDecision("index_review_required", details)
