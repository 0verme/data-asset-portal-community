"""Single-turn metadata Q&A orchestration over the existing DAP RAG adapter."""

from __future__ import annotations

import re
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode


from ..authorization.core import AuthorizationSubject
from ..contracts.ai_llm_quota import AI_LLM_QUOTA_FAILURE_MESSAGES
from ..contracts.ai_ask import (
    AI_ASK_ANSWER_LIMIT,
    AiAskCandidate,
    AiAskCitation,
    AiAskProgressStep,
    AiAskRequest,
    AiAskResponse,
    AiMetadataCount,
    AiMetadataCountFilter,
    AiMetadataCountFilters,
)
from ..security.public_field_policy import redact_public_text
from .ai_metadata_count import (
    classify_count_query,
    resolve_metadata_count_intent,
    resolve_report_count_intent,
)
from .ai_llm_daily_quota import quota_scoped_ai_ask
from .ai_ask_business import business_kind
from .answer_evidence import (
    IDENTIFIER_ONLY, CatalogAccessRevoked, RegisteredEdges, answer_scope, needs_registered_edges, qualified_lookup, select_evidence,
    without_verified_codes,
)
from .indicator_answer import inline_catalog_text, literal_indicator_probe
from .ai_llm_provider import LLMProviderError, OpenAICompatibleLLMProvider
from .assets_service import AssetFilterCatalogChangedError

INSUFFICIENT_EVIDENCE_ANSWER = "当前目录检索没有找到足以回答问题的已验证资产。"
_GENERATION_UNAVAILABLE_ANSWER = "AI 问答暂不可用，未生成基于证据的回答；请稍后重试。"
_RETRIEVAL_UNAVAILABLE_ANSWER = "资产检索暂不可用，无法基于目录回答；请稍后重试。"
_RETRIEVAL_TIMEOUT_ANSWER = "资产检索超时，无法基于目录回答；请稍后重试。"
_MAX_CANDIDATES = 20
_MAX_ANSWER_LENGTH = 1800
_LIST_QUERY_PATTERNS = (
    re.compile(r"(?:有哪些|都有哪些|有些什么|列出|全部|所有).{0,20}(?:数据资产|数据表|表|字段|资产|报表|指标|API|接口)"),
    re.compile(r"有什么.{0,20}(?:数据资产|数据表|表|字段|资产|报表|指标|API|接口)"),
    re.compile(r"(?:数据资产|数据表|表|字段|资产|报表|指标|API|接口).{0,20}(?:有哪些|都有哪些|清单|列表|全部|所有)"),
    re.compile(
        r"\b(?:list|all)\b.{0,30}\b(?:tables?|fields?|assets?|reports?|indicators?|apis?)\b"
        r"|\b(?:what\s+are|which)\s+(?:all\s+)?(?:data\s+)?(?:tables|fields|assets|reports|indicators|apis)\b",
        re.IGNORECASE,
    ),
)

class AIAskCancelled(RuntimeError):
    """Raised when the browser disconnects while an ask is being processed."""


class _ProgressReporter:
    """Emit only real step transitions and measured durations."""

    def __init__(
        self,
        callback: Callable[[AiAskProgressStep], None] | None,
        cancel_event: threading.Event | None,
    ) -> None:
        self._callback = callback
        self._cancel_event = cancel_event
        self._active: tuple[str, float] | None = None
        self._intent: str | None = None

    def check_cancelled(self) -> None:
        if self._cancel_event is not None and self._cancel_event.is_set():
            raise AIAskCancelled("request_cancelled")

    def _emit(self, step_id: str, status: str, **values: Any) -> None:
        if self._callback is None:
            return
        if self._intent is not None:
            values.setdefault("intent", self._intent)
        try:
            self._callback(AiAskProgressStep(id=step_id, status=status, **values))
        except Exception:
            # Progress delivery must never change the existing answer contract.
            return

    def set_intent(self, intent: str) -> None:
        self._intent = intent
        active = self._active
        if active is not None:
            elapsed_ms = max(0.0, (time.monotonic() - active[1]) * 1000)
            # Refresh the current running step so the UI can distinguish a
            # directory COUNT from semantic retrieval without inventing a step.
            self._emit(active[0], "running", elapsedMs=elapsed_ms, intent=intent)

    def start(self, step_id: str) -> None:
        self.check_cancelled()
        self._emit(step_id, "pending")
        started = time.monotonic()
        self._active = (step_id, started)
        self._emit(step_id, "running")

    def complete(self, step_id: str, **values: Any) -> None:
        active = self._active
        elapsed_ms = (
            max(0.0, (time.monotonic() - active[1]) * 1000)
            if active is not None and active[0] == step_id
            else 0.0
        )
        self._emit(step_id, "completed", elapsedMs=elapsed_ms, **values)
        self._active = None

    def finish(self, response: AiAskResponse) -> None:
        failed = response.status in {"retrieval_unavailable", "generation_unavailable"}
        if self._active:
            if failed:
                self.fail(self._active[0])
            else:
                self.complete(self._active[0])
        if not failed:
            self.start("completed")
            self.complete("completed")

    def fail(self, step_id: str, error_code: str = "unavailable") -> None:
        active = self._active
        elapsed_ms = (
            max(0.0, (time.monotonic() - active[1]) * 1000)
            if active is not None and active[0] == step_id
            else 0.0
        )
        self._emit(
            step_id,
            "failed",
            elapsedMs=elapsed_ms,
            errorCode=error_code,
        )
        self._active = None


class AIAskService:
    """Retrieve, authorize, generate, and bind every citation to DAP stable IDs."""

    def __init__(
        self,
        rag_service: Any,
        llm_provider: Any,
        assets_service: Any | None = None,
        reports_service: Any | None = None,
    ) -> None:
        self._rag_service = rag_service
        self._llm_provider = llm_provider
        self._assets_service = assets_service
        self._reports_service = reports_service

    def _question_retrieval(self, profile: str, subject: AuthorizationSubject | None, cancel_event=None) -> QuestionRetrieval:
        if isinstance(self._rag_service, ModeAwareRetrievalProvider):
            return self._rag_service.for_question(profile, subject, cancel_event)
        return QuestionRetrieval(None, profile, subject, self._rag_service)

    def enabled(self, retrieval: QuestionRetrieval | None = None) -> bool:
        try:
            if not self._llm_provider.is_enabled():
                return False
            if retrieval is None:
                return self._rag_service.is_configured()
            return retrieval.provider.is_configured()
        except Exception:
            return False

    @staticmethod
    def _is_asset_list_query(query: str, *, verified=()) -> bool:
        def matches(text):
            normalized = " ".join(str(text or "").split())
            return any(pattern.search(normalized) for pattern in _LIST_QUERY_PATTERNS)

        return matches(query) or (bool(verified) and matches(without_verified_codes(query, verified)))

    @staticmethod
    def _candidate(item: Any) -> AiAskCandidate:
        if item.asset_type == "field":
            parent = item.related_table
            if parent is None or parent.asset_id != item.asset_id:
                raise ValueError("field candidate parent does not match")
            return AiAskCandidate(
                assetId=item.asset_id,
                fieldId=item.field_id,
                assetType="field",
                name=item.name,
                displayName=item.display_name or item.name,
                description=item.description,
                tableName=parent.name,
                tableDisplayName=parent.display_name or parent.name,
                tableDescription=parent.description,
                fieldName=item.name,
                fieldDisplayName=item.display_name or item.name,
                fieldDescription=item.description,
                domain=item.domain,
                layer=item.layer,
                source="dap_catalog",
                retrievalSource=item.retrieval_source,
                matchEvidence=item.match_evidence,
                matchReason="检索候选字段、父表和稳定 ID 已由当前 DAP 目录校验。",
            )
        if item.asset_type == "table" and item.field_id is None:
            return AiAskCandidate(
                assetId=item.asset_id,
                assetType="table",
                name=item.name,
                displayName=item.display_name or item.name,
                description=item.description,
                tableName=item.name,
                tableDisplayName=item.display_name or item.name,
                tableDescription=item.description,
                domain=item.domain,
                layer=item.layer,
                source="dap_catalog",
                retrievalSource=item.retrieval_source,
                matchEvidence=item.match_evidence,
                matchReason="检索候选表和稳定 ID 已由当前 DAP 目录校验。",
            )
        if item.asset_type in {"report", "indicator", "api"} and item.field_id is None:
            candidate = AiAskCandidate(
                assetId=item.asset_id,
                assetType=item.asset_type,
                name=item.name,
                displayName=item.display_name or item.name,
                description=item.description,
                domain=item.domain,
                layer=item.layer,
                source="dap_catalog",
                retrievalSource=item.retrieval_source,
                matchEvidence=item.match_evidence,
                matchReason=f"检索候选{item.asset_type}及其类型化稳定 ID 已由当前 DAP 目录核实。",
            )
            candidate._detail_clipped = item._detail_clipped
            return candidate
        raise ValueError("unsupported candidate identity")

    @staticmethod
    def _render_grouped_claims(
        selected: list[AiAskCandidate],
        *,
        include_descriptions: bool,
    ) -> tuple[list[str], bool]:
        descriptions_complete = True

        def text(value: str | None, limit: int, *, description: bool = False) -> str:
            nonlocal descriptions_complete
            # Fold line breaks for the summary, but keep spaces within a code or rule.
            normalized = " ".join(line.strip() for line in (value or "").splitlines() if line.strip())
            if len(normalized) > limit:
                if description:
                    descriptions_complete = False
                normalized = normalized[:limit - 1] + "…"
            return inline_catalog_text(normalized)

        lines: list[str] = []
        type_labels = {"report": "报表", "indicator": "指标", "api": "API"}
        for candidate in selected:
            if candidate.asset_type in {"table", "field"}:
                continue
            display = text(candidate.display_name or candidate.name, 256)
            stable_id = text(str(candidate.asset_id), 128)
            label = display if display == stable_id else f"{display}（{stable_id}）"
            line = f"- {type_labels[candidate.asset_type]}：{label}"
            if candidate.domain:
                line += f"；主题域/所属范围：{text(candidate.domain, 256)}"
            if candidate.description:
                line += f"；目录信息：{text(candidate.description, 700, description=True)}"
            lines.append(line)

        groups: OrderedDict[int, dict[str, Any]] = OrderedDict()
        for candidate in selected:
            if candidate.asset_type not in {"table", "field"}:
                continue
            group = groups.setdefault(
                candidate.asset_id,
                {
                    "table_name": candidate.table_name,
                    "table_display_name": candidate.table_display_name,
                    "fields": [],
                },
            )
            if candidate.asset_type == "table":
                group["table_description"] = candidate.table_description
                continue
            group["fields"].append(candidate)

        for group in groups.values():
            table_name = text(group["table_name"], 256)
            table_display = text(group["table_display_name"], 256)
            label = table_name if table_display == table_name else f"{table_display}（{table_name}）"
            lines.append(f"- 数据表：{label}")
            if include_descriptions and "table_description" in group:
                description = text(group["table_description"], 400, description=True)
                if description:
                    lines.append(f"  表描述：{description}")
            for candidate in group["fields"]:
                field_name = text(candidate.field_name, 256)
                field_display = text(candidate.field_display_name, 256)
                field_label = field_name if field_display == field_name else f"{field_display}（{field_name}）"
                line = f"  字段：{field_label}"
                if include_descriptions:
                    description = text(candidate.field_description, 400, description=True)
                    if description:
                        line += f"；目录描述：{description}"
                    elif not candidate.field_description:
                        line += "；目录未登记字段描述，不能据此进一步确认业务含义"
                lines.append(line)
        return lines, descriptions_complete

    @classmethod
    def _render_answer(
        cls,
        selected: list[tuple[AiAskCandidate, str]],
        *,
        question_type: str,
        is_list_query: bool,
        retrieval_degraded: bool,
        scope=None,
        answer_limit: int = _MAX_ANSWER_LENGTH,
    ) -> tuple[str, bool]:
        if scope and scope.indicator_answer:
            selected_ids = {(c.asset_type, c.asset_id, c.field_id) for c, role in selected if role == "direct"}
            return scope.indicator_answer.render(selected_ids, scope.gap, answer_limit)
        direct = [candidate for candidate, role in selected if role == "direct"]
        related = [candidate for candidate, role in selected if role == "related"]
        list_answer = is_list_query or question_type == "asset_list"

        has_field_evidence = any(candidate.asset_type == "field" for candidate, _ in selected)
        if question_type == "field_explanation" and has_field_evidence:
            opening = "根据当前 DAP 目录元数据，字段信息如下："
        elif list_answer:
            opening = "本次检索确认的部分资产（表字段按所属表归组）："
        elif direct:
            opening = "根据当前 DAP 目录，以下资产可直接支持回答："
        else:
            opening = "目前仅找到相关目录线索，尚不足以直接确认："

        notes: list[str] = [scope.gap] if scope and scope.gap else []
        if list_answer:
            notes.append("以上仅为本次有界检索确认的部分资产，不代表完整清单。")
        if retrieval_degraded:
            notes.append("检索存在部分降级，结果可能不完整。")
        if not direct:
            notes.append("相关线索不能直接证明问题所问的资产或业务含义。")

        summary_limit = _MAX_ANSWER_LENGTH - 100 - sum(len(note) + 1 for note in notes)
        lines = [opening]
        if scope and scope.relation:
            lines.append(scope.relation)
        direct_lines, descriptions_complete = cls._render_grouped_claims(
            direct,
            include_descriptions=question_type == "field_explanation" or bool(
                scope and (scope.needs_description or scope.intent in {"location", "trace"})
            ),
        )
        location_only = scope and scope.intent == "location" and not scope.needs_description
        if location_only and len("\n".join([*lines, *direct_lines])) > min(summary_limit, answer_limit):
            # Keep requested identities ahead of optional table and field descriptions.
            direct_lines, _ = cls._render_grouped_claims(direct, include_descriptions=False)
        lines.extend(direct_lines)
        direct_end = len(lines)
        if related:
            lines.append("以下为相关线索，不作为直接结论：")
            related_lines, _ = cls._render_grouped_claims(related, include_descriptions=False)
            lines.extend(related_lines)

        rendered: list[str] = []
        summary_truncated = False
        for line in lines:
            if len("\n".join([*rendered, line])) > summary_limit:
                summary_truncated = True
                break
            rendered.append(line)
        if summary_truncated:
            notes.append("摘要受长度限制；其余已校验引用请查看下方资产卡片。")
        answer = "\n".join([*rendered, *notes])[:answer_limit]
        if scope and (scope.needs_description or location_only):
            # Repeated descriptions cannot prove that every direct claim made it into the summary.
            direct_fit = len(rendered) >= direct_end and len("\n".join(lines[:direct_end])) <= answer_limit
            return answer, direct_fit and (location_only or descriptions_complete)
        return answer, True

    @staticmethod
    def _provider_reason(error: LLMProviderError) -> str:
        reason_code = error.reason_code
        if reason_code not in {
            "llm_timeout",
            "llm_busy",
            "llm_unavailable",
            "llm_quota_unavailable",
            "llm_daily_quota_exceeded",
            "llm_not_configured",
            "ai_disabled",
            "invalid_model_output",
        }:
            return "llm_unavailable"
        return "llm_not_configured" if reason_code == "llm_not_configured" else reason_code

    @staticmethod
    def _response(
        *,
        status: str,
        answer: str,
        retrieval_status: str,
        generation_status: str,
        reason_code: str | None,
        started: float,
        candidates: list[AiAskCandidate] | None = None,
        citations: list[AiAskCitation] | None = None,
        results_truncated: bool = False,
        metadata_count: AiMetadataCount | None = None,
    ) -> AiAskResponse:
        return AiAskResponse(
            status=status,
            answer=answer,
            candidates=candidates or [],
            citations=citations or [],
            metadataCount=metadata_count,
            retrievalStatus=retrieval_status,
            generationStatus=generation_status,
            resultsTruncated=results_truncated,
            reasonCode=reason_code,
            elapsedMs=max(0.0, (time.monotonic() - started) * 1000),
        )

    @quota_scoped_ai_ask
    def ask(
        self,
        request: AiAskRequest,
        *,
        profile: str,
        subject: AuthorizationSubject | None = None,
        progress_callback: Callable[[AiAskProgressStep], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> AiAskResponse:
        started = time.monotonic()
        progress = _ProgressReporter(progress_callback, cancel_event)

        def respond(
            *,
            status: str,
            answer: str,
            retrieval_status: str,
            generation_status: str,
            reason_code: str | None,
            candidates: list[AiAskCandidate] | None = None,
            citations: list[AiAskCitation] | None = None,
            results_truncated: bool = False,
            metadata_count: AiMetadataCount | None = None,
            completed: bool = False,
        ) -> AiAskResponse:
            response = self._response(
                status=status,
                answer=answer,
                retrieval_status=retrieval_status,
                generation_status=generation_status,
                reason_code=reason_code,
                started=started,
                candidates=candidates,
                citations=citations,
                results_truncated=results_truncated,
                metadata_count=metadata_count,
            )
            if completed:
                # Publish a count only after its evidence and the entire response validate.
                count = response.metadata_count
                if count is not None:
                    progress.check_cancelled()
                    if count.metric == "report_count":
                        progress.complete("counting", reportCount=count.value)
                    else:
                        progress.complete("counting", tableCount=count.value)
                progress.start("completed")
                progress.complete("completed")
            return response

        progress.start("analyzing")
        try:
            query = request.query.strip()
            is_list_query = self._is_asset_list_query(query)
            count_intent = classify_count_query(query)
            if not query:
                progress.fail("analyzing", "invalid_response")
                return respond(
                    status="generation_unavailable",
                    answer=_GENERATION_UNAVAILABLE_ANSWER,
                    retrieval_status="not_run",
                    generation_status="unavailable",
                    reason_code="llm_unavailable",
                )
        except Exception:
            progress.fail("analyzing", "unavailable")
            return respond(
                status="generation_unavailable",
                answer=_GENERATION_UNAVAILABLE_ANSWER,
                retrieval_status="not_run",
                generation_status="unavailable",
                reason_code="llm_unavailable",
            )
        if count_intent is not None:
            progress.set_intent(count_intent)
        progress.complete("analyzing")
        if count_intent == "ambiguous_count":
            return self._metadata_count_ambiguous(
                respond=respond,
                answer="问题同时涉及数据表和报表资产，无法确定统计对象；请分开询问其中一种资产。",
            )
        if count_intent == "metadata_count":
            return self._answer_metadata_count(
                query,
                profile=profile,
                started=started,
                progress=progress,
                respond=respond,
            )
        if count_intent == "report_count":
            return self._answer_report_count(
                query,
                profile=profile,
                started=started,
                progress=progress,
                respond=respond,
            )

        try:
            retrieval_plan = self._question_retrieval(profile, subject, cancel_event)
        except Exception:
            return respond(status="retrieval_unavailable", answer=_RETRIEVAL_UNAVAILABLE_ANSWER,
                           retrieval_status="unavailable", generation_status="not_run", reason_code="retrieval_unavailable")
        if retrieval_plan.external_block_reason:
            return respond(status="retrieval_unavailable", answer=_RETRIEVAL_UNAVAILABLE_ANSWER,
                           retrieval_status="unavailable", generation_status="not_run", reason_code="retrieval_unavailable")
        if (retrieval_plan.require_index_proof
                or (retrieval_plan.mode == "local" and (not IDENTIFIER_ONLY.fullmatch(query) or qualified_lookup(query)))
                or (retrieval_plan.mode == "external" and (business_kind(query) or needs_registered_edges(query)))):
            from .ai_ask_execution_service import AIAskExecutionService

            executor = AIAskExecutionService(self, self._assets_service)
            return executor.ask(
                request, profile=profile, subject=subject, request_id=uuid.uuid4().hex, retrieval=retrieval_plan,
                cancel_event=cancel_event, progress=progress,
            )
        def revoked():
            return retrieval_plan.access_check is not None and not retrieval_plan.access_check()

        def access_denied():
            return respond(status="retrieval_unavailable", answer=_RETRIEVAL_UNAVAILABLE_ANSWER,
                           retrieval_status="unavailable", generation_status="not_run", reason_code="retrieval_unavailable")

        if revoked():
            return access_denied()
        if not self.enabled(retrieval_plan):
            return respond(
                status="generation_unavailable",
                answer=_GENERATION_UNAVAILABLE_ANSWER,
                retrieval_status="not_run",
                generation_status="disabled",
                reason_code="ai_disabled",
            )

        progress.start("retrieving")
        try:
            retrieval_options = (
                {"cancel_event": cancel_event}
                if cancel_event is not None
                else {}
            )
            provider = retrieval_plan.provider
            if retrieval_plan.mode == "local" and isinstance(provider, LocalSearchProvider) and literal_indicator_probe(query):
                retrieval_options["probe_indicator"] = True
            retrieval = provider.recommend(
                query,
                profile=profile,
                top_k=(
                    _MAX_CANDIDATES
                    if is_list_query and request.top_k == 10
                    else request.top_k
                ),
                **retrieval_options,
            )
            progress.check_cancelled()
        except AIAskCancelled:
            raise
        except Exception:
            if cancel_event is not None and cancel_event.is_set():
                raise AIAskCancelled("request_cancelled") from None
            progress.fail("retrieving", "unavailable")
            return respond(
                status="retrieval_unavailable",
                answer=_RETRIEVAL_UNAVAILABLE_ANSWER,
                retrieval_status="unavailable",
                generation_status="not_run",
                reason_code="retrieval_unavailable",
            )

        if retrieval.status in {"disabled", "unavailable"}:
            retrieval_reason = retrieval.reason_code
            error_code = (
                "disabled" if retrieval.status == "disabled"
                else "timeout" if retrieval_reason == "timeout"
                else "invalid_response" if retrieval_reason == "invalid_response"
                else "unavailable"
            )
            progress.fail("retrieving", error_code)
            reason = (
                "retrieval_disabled" if retrieval.status == "disabled"
                else "retrieval_timeout" if retrieval_reason == "timeout"
                else "retrieval_unavailable"
            )
            return respond(
                status="retrieval_unavailable",
                answer=(
                    _RETRIEVAL_TIMEOUT_ANSWER
                    if reason == "retrieval_timeout"
                    else _RETRIEVAL_UNAVAILABLE_ANSWER
                ),
                retrieval_status="unavailable",
                generation_status="not_run",
                reason_code=reason,
            )
        if retrieval.status not in {"available", "degraded"}:
            progress.fail("retrieving", "invalid_response")
            return respond(
                status="retrieval_unavailable",
                answer=_RETRIEVAL_UNAVAILABLE_ANSWER,
                retrieval_status="unavailable",
                generation_status="not_run",
                reason_code="retrieval_unavailable",
            )
        progress.complete("retrieving")

        retrieval_status = retrieval.status
        progress.start("counting")
        try:
            recommendations = list(retrieval.recommendations)
            table_ids = {
                item.asset_id for item in recommendations if item.asset_type == "table"
            }
            field_ids = {
                (item.asset_id, item.field_id)
                for item in recommendations
                if item.asset_type == "field" and item.field_id is not None
            }
            table_count = len(table_ids)
            field_count = len(field_ids)
        except Exception:
            progress.fail("counting", "invalid_response")
            return respond(
                status="retrieval_unavailable",
                answer=_RETRIEVAL_UNAVAILABLE_ANSWER,
                retrieval_status="unavailable",
                generation_status="not_run",
                reason_code="retrieval_unavailable",
            )
        progress.complete(
            "counting",
            tableCount=table_count,
            fieldCount=field_count,
        )

        progress.start("organizing")
        try:
            candidates = [self._candidate(item) for item in recommendations]
            lookup = retrieval._exact_indicators
            if lookup and len(lookup.codes) == 1 and isinstance(provider, LocalSearchProvider):
                code = lookup.codes[0]
                # Identifiers on the legacy JSON/progress path retain its
                # original stages, with the same fresh indicator identity check.
                detail = provider.verify_candidate_detail("indicator", code, profile=profile)
                candidates = [candidate for candidate in candidates
                              if candidate.asset_type != "indicator" or candidate.asset_id != code]
                if detail is not None and detail.asset_id == code:
                    candidates.append(self._candidate(detail))
            # Only selection and rendering can use the verified names. The
            # retrieval query and its candidate budget are already fixed.
            is_list_query = self._is_asset_list_query(query, verified=candidates)
            scope = answer_scope(query, candidates, RegisteredEdges(), is_list=is_list_query, indicator_matches=lookup)
        except Exception:
            progress.fail("organizing", "invalid_response")
            return respond(
                status="retrieval_unavailable",
                answer=_RETRIEVAL_UNAVAILABLE_ANSWER,
                retrieval_status="unavailable",
                generation_status="not_run",
                reason_code="retrieval_unavailable",
            )
        progress.complete("organizing")

        if revoked():
            return access_denied()
        if not scope.allowed:
            if not candidates and retrieval_status == "degraded":
                return respond(
                    status="retrieval_unavailable",
                    answer=_RETRIEVAL_UNAVAILABLE_ANSWER,
                    retrieval_status="unavailable",
                    generation_status="not_run",
                    reason_code="retrieval_degraded_without_evidence",
                )
            return respond(
                status="insufficient_evidence",
                answer=scope.gap or INSUFFICIENT_EVIDENCE_ANSWER,
                retrieval_status=retrieval_status,
                generation_status="not_run",
                reason_code="insufficient_evidence",
                completed=True,
            )

        progress.start("generating")
        try:
            generated, selected, selection_error = select_evidence(
                self._llm_provider, query, request.scope, scope, cancel_event=cancel_event,
                access_check=retrieval_plan.access_check, retrievals=(retrieval,),
            )
            if selection_error:
                progress.fail("generating", selection_error)
                return respond(status="generation_unavailable", answer=_GENERATION_UNAVAILABLE_ANSWER,
                               retrieval_status=retrieval_status, generation_status="unavailable",
                               reason_code=selection_error)
        except CatalogAccessRevoked:
            return access_denied()
        except LLMProviderError as error:
            if error.reason_code == "cancelled" or (
                cancel_event is not None and cancel_event.is_set()
            ):
                raise AIAskCancelled("request_cancelled") from None
            reason_code = self._provider_reason(error)
            progress.fail(
                "generating",
                "timeout" if reason_code == "llm_timeout"
                else "disabled" if reason_code in {"ai_disabled", "llm_not_configured"}
                else "invalid_model_output" if reason_code == "invalid_model_output"
                else "unavailable",
            )
            generation_status = (
                "disabled"
                if reason_code in {"ai_disabled", "llm_not_configured"}
                else "unavailable"
            )
            return respond(
                status="generation_unavailable",
                answer=AI_LLM_QUOTA_FAILURE_MESSAGES.get(
                    reason_code, _GENERATION_UNAVAILABLE_ANSWER
                ),
                retrieval_status=retrieval_status,
                generation_status=generation_status,
                reason_code=reason_code,
            )
        except Exception:
            if cancel_event is not None and cancel_event.is_set():
                raise AIAskCancelled("request_cancelled") from None
            progress.fail("generating", "unavailable")
            return respond(
                status="generation_unavailable",
                answer=_GENERATION_UNAVAILABLE_ANSWER,
                retrieval_status=retrieval_status,
                generation_status="unavailable",
                reason_code="llm_unavailable",
            )

        if revoked():
            return access_denied()
        if not selected:
            progress.complete("generating")
            return respond(
                status="insufficient_evidence",
                answer=scope.gap or INSUFFICIENT_EVIDENCE_ANSWER,
                retrieval_status=retrieval_status,
                generation_status="completed",
                reason_code="insufficient_evidence",
                completed=True,
            )

        selected_candidates = [
            candidate.model_copy(update={"relevance": relevance})
            for candidate, relevance in selected
        ]
        citations = [
            AiAskCitation(
                assetId=candidate.asset_id,
                assetType=candidate.asset_type,
                fieldId=candidate.field_id,
                source="dap_catalog",
            )
            for candidate, _relevance in selected
        ]
        progress.complete("generating")

        list_answer = is_list_query or (scope.indicator_answer is None and generated.question_type == "asset_list")
        has_direct = any(relevance == "direct" for _, relevance in selected)
        is_partial = (
            list_answer
            or retrieval_status == "degraded"
            or bool(getattr(retrieval, "results_truncated", False))
            or bool(scope.gap) or not has_direct
        )
        answer, covers_requested_facts = self._render_answer(
            selected,
            question_type=generated.question_type,
            is_list_query=is_list_query,
            retrieval_degraded=retrieval_status == "degraded",
            scope=scope,
        )
        is_partial = is_partial or not covers_requested_facts
        return respond(
            status="partial_answer" if is_partial else "answered",
            answer=answer,
            retrieval_status=retrieval_status,
            generation_status="completed",
            reason_code="partial_results" if is_partial else None,
            candidates=selected_candidates,
            citations=citations,
            results_truncated=(
                list_answer
                or retrieval_status == "degraded"
                or bool(getattr(retrieval, "results_truncated", False))
            ),
            completed=True,
        )


    @staticmethod
    def _metadata_count_unavailable(*, respond):
        return respond(
            status="metadata_count_unavailable",
            answer="当前 DAP 目录统计暂不可用，未将检索候选数当作总数；请稍后重试。",
            retrieval_status="not_run",
            generation_status="not_run",
            reason_code="metadata_count_unavailable",
        )

    @staticmethod
    def _metadata_count_ambiguous(*, respond, answer=None):
        return respond(
            status="ambiguous_scope",
            answer=answer or "无法从当前 DAP 目录唯一确认统计范围，请明确主题域或数据分层后重试。",
            retrieval_status="not_run",
            generation_status="not_run",
            reason_code="ambiguous_scope",
        )

    @staticmethod
    def _count_source_link(domain, layer, profile, catalog) -> str | None:
        filters = {}
        if domain is not None:
            visible_name = " ".join(
                redact_public_text(domain.display_name, profile=profile).split()
            )
            # Never put the original label in a link if the projection changed it.
            filters["domain"] = (
                visible_name if visible_name == domain.display_name else domain.code
            )
        if layer is not None:
            filters["layer"] = layer.code
        suffix = f"?{urlencode(filters)}" if filters else ""
        if len(f"/data-warehouse{suffix}") > 2048 and domain is not None:
            filters["domain"] = domain.code
            suffix = f"?{urlencode(filters)}"
        # The list resolves names before codes. A fallback code can therefore
        # select a different domain even though the question was unambiguous.
        if domain is not None and filters["domain"] == domain.code and any(
            row["name"] == domain.code and row["code"] != domain.code for row in catalog["domains"]
        ):
            return None
        return f"/data-warehouse{suffix}"

    @staticmethod
    def _render_metadata_count_answer(value, domain, layer, source_link, profile):
        domain_name = (
            " ".join(redact_public_text(domain.display_name, profile=profile).split())
            if domain is not None else ""
        )
        layer_name = (
            " ".join(redact_public_text(layer.display_name, profile=profile).split())
            if layer is not None else ""
        )
        if domain is not None and layer is not None:
            scope = f"{domain_name}主题域、{layer_name}"
        elif domain is not None:
            scope = f"{domain_name}主题域"
        elif layer is not None:
            scope = layer_name
        else:
            scope = "当前 DAP 目录"
        lines = [f"当前 DAP 目录中，{scope}共有 {value} 张数据表。"]
        filters = []
        if domain is not None:
            filters.append(f"主题域={domain_name}")
        if layer is not None:
            filters.append(f"数据分层={layer.code}（{layer_name}）")
        if filters:
            lines.append(f"统计口径：{'；'.join(filters)}。")
        lines.append("数据来源：DAP 数据资产目录。")
        text = "\n".join(lines)
        linked = f"{text}\n查看筛选后的完整资产清单：{source_link}"
        # The browser counts UTF-16 units. The full URL is always in metadataCount.sourceLink.
        return linked if len(linked.encode("utf-16-le")) // 2 <= AI_ASK_ANSWER_LIMIT else text

    @staticmethod
    def _render_report_count_answer(value, source_link):
        return "\n".join((
            f"当前 DAP 报表资产目录共有 {value} 个报表资产。",
            "统计范围：全部未删除的报表资产。",
            "数据来源：DAP 报表资产目录。",
            f"查看完整报表资产列表：{source_link}",
        ))

    def _answer_metadata_count(self, query, *, profile, started, progress, respond):
        if self._assets_service is None:
            return self._metadata_count_unavailable(respond=respond)
        counting_started = False
        try:
            progress.check_cancelled()
            catalog = self._assets_service.get_asset_count_filter_catalog()
            intent = resolve_metadata_count_intent(query, catalog)
            if intent is None:
                return self._metadata_count_ambiguous(respond=respond)
            source_link = self._count_source_link(intent.domain, intent.layer, profile, catalog)
            if source_link is None:
                return self._metadata_count_unavailable(respond=respond)
            progress.check_cancelled()
            progress.start("counting")
            counting_started = True
            value = self._assets_service.count_asset_tables(
                domain_code=intent.domain.code if intent.domain else None,
                domain_name=intent.domain.display_name if intent.domain else None,
                layer_code=intent.layer.code if intent.layer else None,
                layer_name=intent.layer.display_name if intent.layer else None,
            )
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                progress.fail("counting", "invalid_response")
                return self._metadata_count_unavailable(respond=respond)
            progress.check_cancelled()
        except AIAskCancelled:
            raise
        except AssetFilterCatalogChangedError:
            if counting_started:
                progress.fail("counting", "invalid_response")
            return self._metadata_count_ambiguous(respond=respond)
        except Exception:
            if counting_started:
                progress.fail("counting", "unavailable")
            return self._metadata_count_unavailable(respond=respond)

        def evidence_filter(dimension):
            if dimension is None:
                return None
            visible_name = " ".join(
                redact_public_text(dimension.display_name, profile=profile).split()
            ) or dimension.code
            return AiMetadataCountFilter(
                code=dimension.code,
                displayName=visible_name,
                matchedAs=dimension.matched_as,
                inferred=dimension.inferred,
            )

        try:
            metadata_count = AiMetadataCount(
                metric="table_count",
                value=value,
                filters=AiMetadataCountFilters(
                    domain=evidence_filter(intent.domain),
                    layer=evidence_filter(intent.layer),
                ),
                source="dap_catalog",
                complete=True,
                catalogProfile=profile if profile in {"internal", "strict", "disabled"} else "strict",
                sourceLink=source_link,
            )
            answer = self._render_metadata_count_answer(
                value, intent.domain, intent.layer, source_link, profile
            )
            return respond(
                status="metadata_count_answered",
                answer=answer,
                retrieval_status="not_run",
                generation_status="not_run",
                reason_code=None,
                metadata_count=metadata_count,
                completed=True,
            )
        except AIAskCancelled:
            raise
        except Exception:
            progress.fail("counting", "invalid_response")
            return self._metadata_count_unavailable(respond=respond)

    def _answer_report_count(self, query, *, profile, started, progress, respond):
        if self._reports_service is None:
            return self._metadata_count_unavailable(respond=respond)
        if not resolve_report_count_intent(query):
            return self._metadata_count_ambiguous(
                respond=respond,
                answer="当前报表资产统计仅支持全量范围；检测到未支持的筛选条件，未执行 COUNT。",
            )
        try:
            progress.check_cancelled()
            progress.start("counting")
            value = self._reports_service.count_reports()
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                progress.fail("counting", "invalid_response")
                return self._metadata_count_unavailable(respond=respond)
            progress.check_cancelled()
        except AIAskCancelled:
            raise
        except Exception:
            progress.fail("counting", "unavailable")
            return self._metadata_count_unavailable(respond=respond)

        try:
            metadata_count = AiMetadataCount(
                metric="report_count",
                value=value,
                filters=AiMetadataCountFilters(domain=None, layer=None),
                source="dap_catalog",
                complete=True,
                catalogProfile=profile if profile in {"internal", "strict", "disabled"} else "strict",
                sourceLink="/report-assets",
            )
            answer = self._render_report_count_answer(value, metadata_count.source_link)
            return respond(
                status="metadata_count_answered",
                answer=answer,
                retrieval_status="not_run",
                generation_status="not_run",
                reason_code=None,
                metadata_count=metadata_count,
                completed=True,
            )
        except AIAskCancelled:
            raise
        except Exception:
            progress.fail("counting", "invalid_response")
            return self._metadata_count_unavailable(respond=respond)


# The global runtime composes the mode-aware adapter with the existing DAP
# search/metadata services. Local calls the in-process SearchProvider; External
# keeps the established HTTP-only RAG implementation and contract.
from .rag_index_verification import current_catalog_access
from .rag_search_service import rag_search_service
from .search_provider import search_provider
from .system_management_service import system_management_service
from .retrieval_provider import LocalSearchProvider, ModeAwareRetrievalProvider, QuestionRetrieval
from .assets_service import assets_service
from .report_service import report_service
from .indicator_service import indicator_service
from .api_asset_service import api_asset_service
from ..fastapi.public_catalog import (
    project_public_catalog_value,
    redact_public_api_asset,
    redact_public_report,
)

local_retrieval_provider = LocalSearchProvider(
    search_provider=search_provider,
    candidate_catalog_loader=rag_search_service.load_candidate_catalog,
    parent_field_ids_loader=assets_service.get_rag_parent_field_ids,
    exact_parent_rows_loader=assets_service.get_rag_exact_parent_rows,
    indicator_catalog=indicator_service,
    detail_loaders={
        "report": report_service.get_report_detail,
        "indicator": indicator_service.get_indicator_detail,
        "api": api_asset_service.get_asset,
    },
    detail_projectors={
        "report": lambda value, profile: redact_public_report(value, profile=profile),
        "indicator": lambda value, profile: project_public_catalog_value(value, profile=profile),
        "api": lambda value, profile: redact_public_api_asset(value, profile=profile),
    },
)
ai_retrieval_provider = ModeAwareRetrievalProvider(
    local_provider=local_retrieval_provider,
    external_provider=rag_search_service,
    config_getter=system_management_service.get_rag_search_config,
    access_checker=current_catalog_access,
)
ai_ask_service = AIAskService(
    rag_service=ai_retrieval_provider,
    llm_provider=OpenAICompatibleLLMProvider(),
    assets_service=assets_service,
    reports_service=report_service,
)
