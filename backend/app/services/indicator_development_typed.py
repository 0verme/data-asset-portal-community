"""Request-scoped bridge from approved DAP indicator discovery to development."""

from __future__ import annotations

from dataclasses import dataclass, replace

from ..db.facade import resolve_db_profile_name
from .indicator_development_search import Pool, _ROLE_LIMIT
from .indicator_retrieval import discovery_state
from .typed_indicator_search import IndicatorDiscovery, TypedIndicatorSearch, VerifiedIndicator


@dataclass
class TypedPool(Pool):
    status: str
    uncertain: bool
    state: str

    def resolve(self, *args, **kwargs):
        lookup = super().resolve(*args, **kwargs)
        if self.status == "partial":
            return replace(lookup, coverage="catalog_incomplete", details_complete=False)
        if self.failed:
            return replace(lookup, details_complete=False)
        # A healthy empty result, a missing comparison or an unreturned namesake
        # is not evidence of absence in the user's visible catalog.
        if lookup.coverage == "complete" and (self.uncertain or not lookup.candidate_ids):
            return replace(lookup, coverage="insufficient_evidence")
        return lookup


class TypedDevelopmentSearch:
    """One approved generation per request. Never enumerate the ordinary directory."""

    def __init__(self, authority: TypedIndicatorSearch, identity, check_cancelled, cancel_event):
        self.authority = authority
        self.identity = identity
        self.profile = resolve_db_profile_name()
        self.check = check_cancelled
        self.cancel_event = cancel_event
        self.facts: dict[str, VerifiedIndicator] = {}
        self.conflict = False

    def role(self, label, synonyms):
        # Query the target once, then each variable once, even for shared
        # formula branches. Do not turn LLM rewrites into extra HTTP requests.
        self.check()
        discovery: IndicatorDiscovery = self.authority.discover(
            label, identity=self.identity, profile=self.profile, cancel_event=self.cancel_event,
        )
        self.check()
        ids = []
        uncertain = False
        if discovery.status in {"ok", "truncated"}:
            for item in discovery.candidates[:_ROLE_LIMIT]:
                code = item.entity.code
                if self.facts.setdefault(code, item) != item:
                    # The user-facing citation key cannot represent two UUIDs.
                    self.conflict = True
                ids.append(code)
                uncertain |= item.same_name_ambiguous or not item.requirements_match
        return TypedPool(
            tuple(ids), (label,), label,
            discovery.status == "truncated" or len(discovery.candidates) > _ROLE_LIMIT,
            discovery.status in {"unsupported", "unavailable"},
            discovery.status, uncertain, discovery_state(discovery),
        )

    def read_detail(self, code):
        # Only DAP's verified projection is eligible. A lookup by code against
        # the unrestricted catalog could add unreviewed SQL, fields or sources.
        fact = self.facts[code].entity
        return {
            "id": fact.code, "name": fact.name, "status": "enabled",
            "meaning": fact.definition or "", "caliber": fact.businessScope or "",
            "caliberFormula": fact.formula or "",
            # The frozen projection does not certify an aggregation or semantic
            # state. The existing advice validator therefore requires review.
            "aggregation": None, "semanticState": "",
        }

    def evidence_is_current(self):
        self.check()
        if self.conflict:
            return False
        if not self.facts:
            return True
        try:
            current = self.profile == resolve_db_profile_name() and self.authority.revalidate(
                tuple(self.facts.values()), identity=self.identity, profile=self.profile,
                cancel_event=self.cancel_event,
            )
        except Exception:
            current = False
        self.check()
        return current

    def coverage_at_publication(self):
        # Complete index coverage still does not prove directory coverage.
        return "catalog_incomplete"
