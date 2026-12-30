"""Explicit, single-type External Ask admission and DAP-owned business evidence."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import Field

from ..application import Identity
from ..contracts.ai_ask import AiAskCandidate
from ..contracts.catalog_snapshot import content_hash
from ..contracts.rag_search import RagSearchConfig
from ..contracts.typed_business import KINDS, Publication, Wire
from ..db.facade import get_db_profile, resolve_db_profile_name
from ..security.machine_policy import private_dir, private_read
from ..settings import get_business_search_dir
from .ai_credentials import matches_rag_token
from .business_projection import Denied, Facts, capture, control, retire
from .rag_index_verification import current_catalog_access
from .rag_search_http_client import RagHttpClientError, RagSearchHttpClient


class Approval(Wire):
    profile: str = Field(min_length=1, max_length=128)
    serviceUrl: str = Field(min_length=1, max_length=2048)
    publication: Publication


def _config():
    from .system_management_service import system_management_service

    return RagSearchConfig.model_validate(system_management_service.get_rag_search_config())


def _token(directory):
    token = private_read(directory / "service.token", 514).decode("ascii").strip()
    if (not 32 <= len(token) <= 512 or matches_rag_token(token)
            or any(not "!" <= c <= "~" for c in token)):
        raise Denied("not_configured")
    return token


@dataclass(frozen=True)
class Evidence:
    directory: Path
    key: str
    approval: Approval
    config: RagSearchConfig
    facts: Facts
    token: str = field(repr=False)

    def candidate(self, item):
        # Bind the locator to the original identity, approved scope and source version.
        # A renamed or re-created entity cannot take over an earlier citation.
        locator = "b1." + item.ref.entityId + "." + content_hash([
            item.ref.wire(), item.sourceVersion, self.facts.binding["scopeId"],
            self.facts.binding["policyRevision"],
        ])
        return AiAskCandidate(
            assetId=locator, assetType=item.ref.entityType, name=item.code, displayName=item.name,
            description=item.summary or "", matchReason="已核对获准目录中的稳定身份、版本和匹配证据。",
        )


def _authority(kind, profile, subject, cancel_event):
    if (profile != "internal" or not subject or not subject.role_code
            or not subject.user_enabled or not subject.role_enabled
            or not current_catalog_access(profile, subject)):
        raise Denied("unauthorized")
    db_profile = resolve_db_profile_name()
    db = get_db_profile(db_profile)
    if db["type"] != "sqlite" or db.get("database") == ":memory:":
        raise Denied("unsupported_type")
    root = get_business_search_dir()
    if not root or not db.get("metric_identity_dir"):
        raise Denied("not_configured")
    if kind not in KINDS:
        raise Denied("unsupported_type")
    private_dir(Path(root))
    directory = Path(root) / kind
    approval, key = control(directory, "approval", Approval)
    receipt = approval.publication
    binding = receipt.binding
    if (approval.profile != db_profile or binding.workloadId != subject.username
            or binding.entityType != kind):
        raise Denied("unauthorized")
    config = _config()
    # Check the stored choice again, independently of the table/field plan.
    # A retired Hybrid row cannot enable a new business type during migration.
    if not config.enabled or config.retrieval_mode not in (None, "external"):
        raise Denied("not_configured")
    if not binding.live() or config.service_url != approval.serviceUrl:
        retire(directory, key)
        raise Denied("stale")
    token = _token(directory)
    identity = Identity(user=subject.username, role=subject.role_code)
    facts = capture(db_profile, directory, identity, kind, catalog=binding.catalogId, cancel_event=cancel_event)
    if not facts.matches(receipt):
        retire(directory, key)
        raise Denied("stale")
    return Evidence(directory, key, approval, config, facts, token)


def authorized(kind, profile, subject, cancel_event=None, *, previous=None):
    if cancel_event and cancel_event.is_set():
        raise Denied("unavailable")
    try:
        current = _authority(kind, profile, subject, cancel_event)
    except Denied:
        raise
    except FileNotFoundError:
        raise Denied("not_configured") from None
    except Exception:
        raise Denied("unavailable") from None
    if previous is not None and current != previous:
        raise Denied("stale")
    return current


def discover(kind, query, limit, evidence, cancel_event, before_send):
    receipt = evidence.approval.publication
    limit = min(evidence.config.top_k, limit)
    try:
        with closing(RagSearchHttpClient()) as transport:
            result = transport.search_business(
                evidence.config, token=evidence.token, kind=kind, query=query,
                generation=receipt.indexGeneration, limit=limit, cancel_event=cancel_event,
                on_request_start=before_send,
            )
        return result.verify(receipt, evidence.facts.items, limit), result.truncated
    except RagHttpClientError as exc:
        if exc.reason_code in {"stale", "generation_conflict", "forbidden", "unauthorized"}:
            retire(evidence.directory, evidence.key)
        raise Denied({
            "unsupported_version": "unsupported_type", "unsupported_type": "unsupported_type",
            "missing": "not_configured", "unauthorized": "unauthorized", "forbidden": "unauthorized",
            "generation_conflict": "stale", "stale": "stale", "timeout": "timeout",
        }.get(exc.reason_code, "unavailable")) from None
    except ValueError:
        raise Denied("unverified") from None


def resolve_evidence(kind, locator, profile, subject):
    """Resolve a history link from the current approval, never through a mutable code."""
    evidence = authorized(kind, profile, subject)
    for item in evidence.facts.items:
        candidate = evidence.candidate(item)
        if candidate.asset_id == locator:
            return candidate.model_copy(update={"relevance": "direct"})
    raise Denied("stale")
