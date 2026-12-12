"""One signed External Ask lookup. Only reviewed DAP facts can become evidence."""

from __future__ import annotations

from ..application.identity import Identity
from ..contracts.ai_ask import AiAskCandidate
from ..contracts.catalog_candidate import IndicatorRegistration
from ..contracts.rag_search import RagRecommendation, RagRecommendationsResponse
from ..db.facade import resolve_db_profile_name
from .indicator_answer import indicator_target
from .typed_indicator_search import EvidenceRequirements, TypedIndicatorSearch, VerifiedIndicator


class TypedAskIndicator:
    """Request-local adapter for a named metric, never a general search fallback."""

    @classmethod
    def for_question(cls, factory, profile, subject, retrieval, question, request):
        if (factory is None or retrieval.mode != "external" or retrieval.external_block_reason
                or profile != "internal" or retrieval.profile != profile or retrieval.subject != subject
                or subject is None or not subject.role_code or not subject.user_enabled or not subject.role_enabled
                or not request or not request.explicit):
            return None
        identity = Identity(user=subject.username, role=subject.role_code)
        authority = factory()
        if authority is None:
            raise ValueError("missing_indicator_authority")
        if not authority.enrolled_for(identity):
            return None
        return cls(authority, identity, question, request)

    def __init__(self, authority: TypedIndicatorSearch, identity, question, request):
        self.authority = authority
        self.identity = identity
        self.profile = resolve_db_profile_name()
        self.question = question
        self.request = request
        self.fact: VerifiedIndicator | None = None
        self.status = "unavailable"

    def plan(self):
        # One literal from the original question, no planner or retry queries.
        return {
            "queryType": "natural_language", "planningMode": "named_indicator", "fallbackReason": None,
            "keyConcepts": [self.request.subject], "queries": [self.request.subject], "supplementalQuery": None,
        }

    def recommend(self, query, *, profile, top_k, cancel_event, search_id, execution_callback):
        result = self.authority.discover(
            query, identity=self.identity, profile=self.profile, cancel_event=cancel_event,
            requirements=EvidenceRequirements(literal_subject=query), external_only=True,
            on_dispatch=lambda: execution_callback("start", {"query": query}),
        )
        self.status = result.status
        if result.status not in {"ok", "truncated"}:
            # Coverage errors are not a healthy no-hit. Report only safe categories.
            reason = {"stale": "index_content_stale", "generation_conflict": "index_generation_conflict",
                      "incomplete": "index_coverage_incomplete", "timeout": "timeout"}.get(
                result.reason_code, "service_unavailable",
            )
            return RagRecommendationsResponse(query=query, status="unavailable", count=0, reasonCode=reason)

        # requirements_match was checked against ALL approved entities by DAP.
        # A literal mentioned in prose, a namesake or an unreturned UUID cannot
        # promote another Top-K candidate into the requested registration.
        facts = [item for item in result.candidates[:top_k] if item.requirements_match]
        recommendations = []
        matches = None
        if len(facts) == 1:
            item, = facts
            entity = item.entity
            matches = indicator_target(self.question, [(entity.code, entity.name)])
            if matches and matches.codes == (entity.code,) and matches.subject.casefold() == query.casefold():
                self.fact = item
                recommendations.append(RagRecommendation(
                    assetType="indicator", assetId=entity.code, name=entity.code, displayName=entity.name,
                ))
        truncated = result.status == "truncated" or len(result.candidates) > top_k
        response = RagRecommendationsResponse(
            query=query, status="degraded" if truncated else "available",
            resultsTruncated=truncated, reasonCode="results_truncated" if truncated else None,
            recommendations=recommendations, count=len(recommendations),
        )
        response._exact_indicators = matches
        return response

    def current(self, cancel_event):
        return self.fact is not None and self.profile == resolve_db_profile_name() and self.authority.revalidate(
            (self.fact,), identity=self.identity, profile=self.profile, cancel_event=cancel_event, external_only=True,
        )

    def evidence(self, edges):
        # No detail-by-code reread: that could widen the reviewed projection.
        fact = self.fact
        if fact is None:
            raise ValueError("missing_indicator_evidence")
        entity = fact.entity
        metric = AiAskCandidate(
            assetType="indicator", assetId=entity.code, name=entity.code, displayName=entity.name,
            description=(entity.definition or "")[:2000], matchReason="已核实授权投影中的指标身份和登记事实。",
        )
        candidates = [metric]
        table_id = None
        # A source relation is neither a result-field binding nor proof of
        # which fields an expression uses. Keep ambiguous sources as gaps.
        if ("source" in self.request.roles and len(fact.source_tables) == 1
                and len({asset for asset, _ in fact.sources}) == 1):
            (table_id, name), = fact.source_tables
            candidates.append(AiAskCandidate(
                assetType="table", assetId=table_id, tableName=name, matchReason="已按登记关系核实来源表。",
            ))
            edges.source_tables.add((entity.code, table_id))
        metric._indicator_registration = IndicatorRegistration(
            definition=entity.definition or "", formula=entity.formula or "",
            caliber=entity.businessScope or "", source_table=table_id,
        )
        return candidates
