"""Request-scoped bridge from approved DAP indicator discovery to development."""

from __future__ import annotations

from dataclasses import dataclass, replace

from ..db.facade import resolve_db_profile_name
from .indicator_development import clipped_qualification, registration_pair
from .indicator_development_search import Pool, _ROLE_LIMIT
from .indicator_retrieval import discovery_state
from .typed_indicator_search import EvidenceRequirements, IndicatorDiscovery, TypedIndicatorSearch, VerifiedIndicator


@dataclass
class TypedPool(Pool):
    status: str
    uncertain: bool
    state: str
    verified_literal: str | None

    def resolve(self, *args, **kwargs):
        lookup = super().resolve(*args, **kwargs)
        if self.status == "partial":
            return replace(lookup, coverage="catalog_incomplete", details_complete=False, query_failed=True)
        if self.failed:
            return replace(lookup, details_complete=False)
        if registration_pair(self.label) and self.verified_literal is None:
            # A comparison cannot disambiguate an unverified user-supplied identity.
            return replace(lookup, candidate_ids=(), formula_parent_ids=(), coverage="insufficient_evidence")
        lookup = replace(lookup, verified_literal=self.verified_literal)
        # The published index may not have returned every namesake.
        if lookup.coverage == "complete" and self.uncertain:
            return replace(lookup, coverage="insufficient_evidence")
        return lookup


class TypedDevelopmentSearch:
    """One approved generation per request. Never enumerate the ordinary directory."""

    def __init__(self, authority: TypedIndicatorSearch, identity, check_cancelled, cancel_event, query: str):
        self.query = query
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
        # Keep the full query on the wire. DAP verifies the code against the
        # entire approved projection and the name against that same returned hit.
        pair = registration_pair(label)
        intact = pair is None or not clipped_qualification(self.query, label, qualified=True)
        discovery: IndicatorDiscovery = self.authority.discover(
            label, identity=self.identity, profile=self.profile, cancel_event=self.cancel_event,
            requirements=EvidenceRequirements(literal_subject=pair[1] if pair else label),
        )
        self.check()
        ids = []
        literal = None
        uncertain = False
        if discovery.status in {"ok", "truncated"}:
            for item in discovery.candidates[:_ROLE_LIMIT]:
                code = item.entity.code
                if (intact and item.requirements_match
                        and (pair is None or pair == (item.entity.name.rstrip(), code))):
                    literal = code
                # Literal binding is role-specific. Only compare registration facts across pools.
                fact = replace(item, requirements_match=False)
                if self.facts.setdefault(code, fact) != fact:
                    # The user-facing citation key cannot represent two UUIDs.
                    self.conflict = True
                ids.append(code)
                uncertain |= item.same_name_ambiguous
        return TypedPool(
            tuple(ids), label,
            discovery.status == "truncated" or len(discovery.candidates) > _ROLE_LIMIT,
            discovery.status in {"unsupported", "unavailable", "partial"},
            discovery.status, uncertain, discovery_state(discovery, sufficient=literal is not None), literal,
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
