"""Use a single External candidate set to answer a named business registration question."""

from __future__ import annotations

import re

from ..contracts.ai_ask import AiAskCitation, AskTarget
from .ai_llm_provider import LLMProviderError
from .answer_evidence import AnswerScope, CatalogAccessRevoked, select_evidence
from .business_projection import Denied, _UNSAFE
from .business_search import authorized, discover
from .field_question import field_question
from .indicator_answer import IndicatorQuestion, inline_catalog_text

_LABELS = {
    "report": ("报表", "用途"), "api": ("API", "描述"),
    "root": ("词根", "释义"), "code_table": ("码值表", "说明"),
}
_MESSAGES = {
    "unauthorized": "当前主体未获准使用该业务资产分区。",
    "not_configured": "尚未配置该类型的独立授权与发布回执。",
    "unsupported_type": "当前数据源或外部服务不支持该类型。",
    "stale": "该业务索引或审批已失效，需要核验并重新发布。",
    "timeout": "外部候选检索超时，请稍后重试。",
    "unverified": "返回的候选与当前登记证据不一致，无法引用。",
    "unavailable": "业务检索服务暂不可用，请稍后重试。",
    "empty": "本次检索成功，但无返回候选，无法判断资产是否存在。",
    "insufficient_evidence": "无法确认唯一的登记或获准属性。请提供完整名称或编码，并单独询问一项登记。",
    "unsafe_query": "请仅提供业务名称、编码或描述，移除地址、参数和敏感信息后再试。",
    "clarification": "请选择要核对的登记。候选按检索顺序显示，尚未作为回答依据。",
    "available": "已核对授权范围、候选身份、来源版本和匹配证据。",
}


_DISCOVERY = {
    "report": r"(?:哪(?:个|份|一份)|什么)(?:报表|[日周月季年]报)|(?:报表|[日周月季年]报)(?:叫(?:什么|啥)|是哪(?:个|份))",
    "api": r"(?:哪(?:个|一个)|什么)(?:接口|API)|(?:接口|API)(?:叫(?:什么|啥)|是哪一个)",
}


def confirmed_indicator_code(code: str) -> IndicatorQuestion:
    """A confirmed type only identifies the subject. It grants no additional roles."""
    return IndicatorQuestion(code, frozenset({"identity"}), explicit=True)


def discovery_kind(query):
    """Recognize requests to choose an asset. Never pick one from its description."""
    text = re.sub(r"\s+", "", query)
    if re.search(r"字段|哪一?列|哪张表|数据表|指标|追溯|血缘|映射|词根|码值表", text):
        return None
    if re.search(r"报表|[日周月季年]报", text) and re.search("接口|API", text, re.I):
        return None
    return next((kind for kind, pattern in _DISCOVERY.items() if re.search(pattern, text, re.I)), None)


def business_kind(query):
    """A type must be explicit. Field names may contain the same word."""
    text = query.strip().removeprefix("请问").strip()
    for kind, (label, _) in _LABELS.items():
        if text.startswith(label) and len(text) > len(label):
            boundary = text[len(label)]
            if boundary.isspace() or boundary in '《“"`':
                # A parent table name may itself start with a type label.
                return None if field_question(query) else kind
    if field_question(query):
        return None
    if kind := discovery_kind(text):
        return kind
    # A named subject followed by an explicit type and one supported attribute.
    for kind, pattern in (("report", r"报表|[日周月季年]报"), ("api", r"接口|API")):
        if re.fullmatch(rf".+?(?:{pattern})\s*的?\s*(?:{_LABELS[kind][1]}|名称|编码)(?:是什么)?[？?。]?", text, re.I):
            if not re.search(r"指标|字段|哪张表|追溯|血缘|映射", text):
                return kind
    return None


def _target(kind, query, evidence, returned):
    """Check an explicit identity against the entire authorized set, including outside Top K."""
    label, attribute = _LABELS[kind]
    # These are the only facts the approved projection can establish. Never
    # answer relationship, parameter or source questions from a summary.
    text = query.strip().rstrip("。?？").strip()
    text = text.removeprefix("请问").strip()
    prefixed = text.startswith(label) and text[len(label):len(label) + 1] in ' \t\n《“"`'
    name = text.removeprefix(label).strip() if prefixed else text
    # Root uses its registration labels only when checking a returned fact.
    columns = "缩写|中文含义|" if kind == "root" else ""
    match = re.fullmatch(rf"(.+?)\s*(?:的?\s*({columns}{attribute}|编码|名称))?(?:是什么)?", name)
    if not match:
        return None, None
    literal, role = match.groups()
    if kind == "root":
        role = {"缩写": "编码", "中文含义": "名称"}.get(role, role)
    literal = literal.strip()
    if (literal[:1], literal[-1:]) in {("《", "》"), ("“", "”"), ('"', '"'), ("`", "`")}:
        literal = literal[1:-1]
    literals = {literal}
    if not prefixed and kind in ("api", "report"):
        # The type word can be part of the registered name. Check both readings for collisions.
        suffix = r"(?:接口|API)$" if kind == "api" else r"报表$"
        literals.add(re.sub(suffix, "", literal, flags=re.I).strip())
    matches = [item for item in evidence.facts.items if item.name in literals or any(
        value.isascii() and value.casefold() == item.code.casefold() for value in literals
    )]
    if len(matches) != 1 or matches[0] not in returned:
        return None, None
    item = matches[0]
    if role == attribute and not item.summary:
        return None, None
    return item, role


def business_answer(service, kind, request, retrieval, subject, profile, events, progress,
                    cancel_event, started, request_id):
    active_step = None

    def respond(**kwargs):
        return service._response(started=started, **kwargs)

    def insufficient(state, *, reason="insufficient_evidence", generation="not_run", choices=None):
        data = {"status": state}
        if choices:
            data["choices"] = choices
        events.complete("business-evidence", _MESSAGES[state], data)
        return respond(status="insufficient_evidence", answer=_MESSAGES[state], reason_code=reason,
                       generation_status=generation, retrieval_status="not_run" if state == "unsafe_query" else "available")

    query = request.query.strip()
    choice = getattr(request, "target", None)
    locator = choice.locator if isinstance(choice, AskTarget) else None
    events.complete("planning", "按指定的业务资产类型核对登记。")
    events.start("business-evidence", "正在核对业务资产分区和当前权限。")
    if progress:
        progress.start("retrieving")
    try:
        if (retrieval.profile != profile or retrieval.subject != subject
                or retrieval.external_block_reason or retrieval.mode != "external"):
            raise Denied("unauthorized")
        evidence = authorized(kind, profile, subject, cancel_event)

        def recheck():
            nonlocal active_step
            if retrieval.access_check and not retrieval.access_check():
                raise Denied("unauthorized")
            authorized(kind, profile, subject, cancel_event, previous=evidence)
            # discover calls this first at the actual HTTP dispatch boundary.
            if active_step is None:
                active_step = "retrieving"
                events.start("retrieving", "已通过权限核对，正在检索所选业务分区。", {"requestCount": 1})
            return True

        if kind in ("api", "report") and _UNSAFE.search(query):
            return insufficient("unsafe_query")
        confirmed = None
        if locator:
            confirmed = next((row for row in evidence.facts.items if evidence.candidate(row).asset_id == locator), None)
            if confirmed is None:
                raise Denied("unverified")
        items, truncated = discover(kind, confirmed.code if confirmed else query, request.top_k,
                                    evidence, cancel_event, recheck)
        recheck()
        events.complete("retrieving", "业务检索完成。", {"resultCount": len(items), "truncated": truncated})
        active_step = "verified"
        if progress:
            progress.complete("retrieving")
        if not items:
            return insufficient("insufficient_evidence" if truncated else "empty")
        if confirmed:
            target, role = (confirmed if confirmed in items else None), None
        elif isinstance(choice, AskTarget):
            matches = [row for row in evidence.facts.items if row.code.casefold() == query.casefold()]
            target, role = (matches[0] if len(matches) == 1 and matches[0] in items else None), None
        elif discovery_kind(query) == kind:
            if choice != "offer":
                return insufficient("insufficient_evidence")
            choices = [
                {"kind": kind, "locator": evidence.candidate(row).asset_id, "code": row.code, "name": row.name}
                for row in items
            ]
            recheck()
            return insufficient("clarification", choices=choices)
        else:
            target, role = _target(kind, query, evidence, items)
        if target is None:
            return insufficient("insufficient_evidence")
        # Only the unique verified target may support this single-asset claim.
        # Other hits, including same-name registrations, do not belong in the model payload.
        eligible = [evidence.candidate(target)]
        # For a word root the registered Chinese meaning is the name column.
        # A separately approved definition is required only for the summary.
        intent = "registered_name" if kind == "root" and role == "名称" else "general"
        scope = AnswerScope(intent, eligible, eligible, single=True, required_types=frozenset({kind}))
        active_step = "generating"
        events.start("generating", "正在核对模型选证和登记依据。")
        if progress:
            progress.start("generating")
        _, selected, failure = select_evidence(
            service._llm_provider, query, request.scope, scope, cancel_event=cancel_event,
            access_check=recheck, request_id=request_id,
        )
        recheck()
        events.complete("generating", "模型选证结束。")
        active_step = "verified"
        if (failure or len(selected) != 1 or selected[0][1] != "direct" or scope.gap
                or selected[0][0] != evidence.candidate(target)):
            return insufficient("insufficient_evidence", reason=failure or "insufficient_evidence",
                                generation="completed")
        item = selected[0][0].model_copy(update={"relevance": "direct"})
        citation = AiAskCitation(assetType=kind, assetId=item.asset_id)
        label, attribute = _LABELS[kind]
        title = inline_catalog_text(item.display_name)
        code = inline_catalog_text(item.name)
        code_label = "缩写" if kind == "root" else "编码"
        answer = f"{label}「{title}」的登记{code_label}为 {code}。"
        if item.description and role not in {"编码", "名称"}:
            answer += f"\n\n登记{attribute}为{inline_catalog_text(item.description)}"
        events.complete("business-evidence", _MESSAGES["available"], {"status": "available"})
        if progress:
            progress.complete("generating")
        if confirmed:
            answer += "\n\n以上仅确认所选登记。具体业务条件是否满足，仍需在目录详情中核对。"
        return respond(status="partial_answer" if confirmed else "answered", answer=answer,
                       reason_code="partial_results" if confirmed else None, generation_status="completed",
                       retrieval_status="available", candidates=[item], citations=[citation],
                       results_truncated=truncated)
    except LLMProviderError as exc:
        events.error("generating", "未能完成模型选证。", {"errorCode": "unavailable"})
        events.error("business-evidence", "模型未能完成选证，未发布引用。", {"errorCode": "unavailable"})
        return respond(status="generation_unavailable", answer="模型未能完成选证，未发布引用。",
                       reason_code=service._provider_reason(exc), generation_status="unavailable",
                       retrieval_status="available")
    except (Denied, CatalogAccessRevoked) as exc:
        state = getattr(exc, "reason", "unauthorized")
        message = _MESSAGES.get(state, _MESSAGES["unavailable"])
        if active_step in ("retrieving", "generating"):
            events.error(active_step, "当前步骤未通过核验，未发布引用。", {"status": state})
        events.error("business-evidence", message, {"status": state})
        return respond(status="retrieval_unavailable", answer=message,
                       reason_code="retrieval_timeout" if state == "timeout" else "retrieval_unavailable",
                       generation_status="not_run", retrieval_status="unavailable")
