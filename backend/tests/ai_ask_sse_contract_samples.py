"""Serialize offline scenarios through the production /api/ai/ask/stream route.

The planner, catalog rows and external HTTP transport are deterministic inputs.
The retrieval providers, executor, answer DTOs, terminal handling and SSE
framing are production code. Only volatile IDs, timestamps and timings are
normalized after receiving the HTTP response.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from unittest.mock import Mock, patch
from typing import Any

import httpx

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.fastapi.routers import ai_ask as router
from backend.app.services.ai_ask_execution_service import AIAskExecutionService
from backend.app.services.ai_ask_service import AIAskCancelled, AIAskService
from backend.app.services.rag_search_http_client import RagSearchHttpClient
from backend.app.services.rag_search_service import RagSearchService
from backend.app.services.retrieval_provider import LocalSearchProvider, ModeAwareRetrievalProvider

FIXED_TIMESTAMP = "2026-01-01T00:00:00.000Z"
FIXED_REQUEST_ID = "0123456789abcdef0123456789abcdef"

_TIMESTAMP_KEYS = frozenset({"timestamp", "startedAt", "finishedAt"})
_DURATION_KEYS = frozenset({"durationMs", "elapsedMs", "httpSearchMs", "catalogValidationMs"})

#: Authoritative DAP catalog used by the fake assets service.
CATALOG: list[dict[str, Any]] = [
    {
        "assetId": 7,
        "name": "DWS_LOAN_BALANCE",
        "cn": "贷款余额表",
        "desc": "按客户与账期汇总的贷款余额。",
        "domain": "信贷",
        "layer": "DWS",
        "fields": [
            {
                "assetId": 7,
                "fieldId": 11,
                "name": "BALANCE_AMT",
                "cn": "贷款余额",
                "description": "账期期末贷款余额。",
            },
            {
                "assetId": 7,
                "fieldId": 12,
                "name": "CUSTOMER_ID",
                "cn": "客户编号",
                "description": "客户唯一编号。",
            },
        ],
    },
    {
        "assetId": 8,
        "name": "DWD_LOAN_CONTRACT",
        "cn": "贷款合同表",
        "desc": "贷款合同主档。",
        "domain": "信贷",
        "layer": "DWD",
        "fields": [
            {
                "assetId": 8,
                "fieldId": 21,
                "name": "CONTRACT_NO",
                "cn": "合同编号",
                "description": "贷款合同编号。",
            },
        ],
    },
]


class _FakeAssetsService:
    """Minimal authoritative catalog reader with the real service surface."""

    def __init__(self, catalog: list[dict[str, Any]] | None = None) -> None:
        self.catalog = CATALOG if catalog is None else catalog
        self.calls: list[Any] = []

    def get_asset_tables(self) -> list[dict[str, Any]]:
        self.calls.append("get_asset_tables")
        return self.catalog

    def get_rag_candidate_catalog(
        self,
        asset_ids: list[int],
        field_ids_by_asset: dict[int, set[int]] | None = None,
    ) -> list[dict[str, Any]]:
        field_ids_by_asset = field_ids_by_asset or {}
        self.calls.append(("get_rag_candidate_catalog", list(asset_ids)))
        projected: list[dict[str, Any]] = []
        for item in self.catalog:
            if item["assetId"] not in asset_ids:
                continue
            entry = dict(item)
            entry["fields"] = [
                field
                for field in item.get("fields", [])
                if field.get("fieldId") in field_ids_by_asset.get(item["assetId"], set())
            ]
            projected.append(entry)
        return projected


class _FakeLlmProvider:
    """Structured planner + evidence-selection responses used by the real service."""

    def __init__(self, plan: dict[str, Any], answer: dict[str, Any]) -> None:
        self.plan = plan
        self.answer = answer
        self.calls: list[tuple[str, Any]] = []

    def is_enabled(self) -> bool:
        return True

    def complete_json(self, *, system_prompt, user_payload, cancel_event=None):
        self.calls.append((system_prompt, user_payload))
        if "检索查询规划器" in system_prompt:
            return json.dumps(self.plan, ensure_ascii=False)
        return json.dumps(self.answer, ensure_ascii=False)


class _OrderedRagService:
    """Serialize real RAG searches so the captured event order is deterministic."""

    def __init__(self, inner: RagSearchService, order: list[str]) -> None:
        self._inner = inner
        self._order = list(order)
        self._condition = threading.Condition()
        self._next = 0

    def is_configured(self) -> bool:
        return self._inner.is_configured()

    def recommend(self, query: str, **kwargs: Any):
        index = self._order.index(query)
        with self._condition:
            while self._next != index:
                self._condition.wait(timeout=30)
        try:
            return self._inner.recommend(query, **kwargs)
        finally:
            with self._condition:
                self._next += 1
                self._condition.notify_all()


def _search_hits(query: str, asset_ids: tuple[int, ...]) -> list[dict[str, Any]]:
    """Build RAG HTTP Search v1 hits for the requested authoritative assets."""
    if not asset_ids:
        return []
    candidates: list[dict[str, Any]] = [
        {"entityType": "table", "assetId": 7, "name": "REMOTE_TABLE_7"},
        {"entityType": "field", "assetId": 7, "fieldId": 11, "name": "REMOTE_FIELD_11"},
        {"entityType": "field", "assetId": 8, "fieldId": 21, "name": "REMOTE_FIELD_21"},
    ]
    hits: list[dict[str, Any]] = []
    rank = 0
    for candidate in candidates:
        if candidate["assetId"] not in asset_ids:
            continue
        rank += 1
        hits.append({
            **candidate,
            "retrievalChannels": ["vector", "bm25"] if rank == 1 else ["bm25"],
            "score": round(1.0 - rank / 10, 3),
            "evidence": [{
                "channel": "bm25",
                "rank": rank,
                "rawScore": round(1.0 - rank / 20, 3),
                "matchedTerms": [f"{query} 命中词{rank}"],
            }],
        })
    return hits


def _transport(hits_by_query: dict[str, tuple[int, ...]]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        query = body["query"]
        return httpx.Response(200, json={
            "status": "ok",
            "indexGeneration": "generation-1",
            "retrieval": {
                "requestedMode": "hybrid",
                "effectiveMode": "hybrid",
                "channelsUsed": ["vector", "bm25"],
                "degradationReason": None,
                "routeReason": None,
            },
            "results": _search_hits(query, hits_by_query.get(query, ())),
        })

    return httpx.MockTransport(handler)


_CONFIG = {
    "enabled": True,
    "serviceUrl": "https://rag.example.invalid",
    "strategy": "hybrid",
    "topK": 5,
    "timeoutMs": 2000,
}


def _collect_search_ids(events: list[tuple[str, dict[str, Any]]]) -> dict[str, str]:
    found: dict[str, str] = {}
    for _event, payload in events:
        step_id = payload.get("step_id")
        if isinstance(step_id, str):
            for prefix in ("search-", "catalog-"):
                if step_id.startswith(prefix):
                    candidate = step_id[len(prefix):]
                    if candidate and candidate not in found:
                        found[candidate] = f"searchid{len(found) + 1:04d}"
        data = payload.get("data")
        if isinstance(data, dict) and isinstance(data.get("searchId"), str):
            candidate = data["searchId"]
            if candidate not in found:
                found[candidate] = f"searchid{len(found) + 1:04d}"
    return found


def _normalize(key: str, value: Any, search_ids: dict[str, str]) -> Any:
    if key in _TIMESTAMP_KEYS and isinstance(value, str):
        return FIXED_TIMESTAMP
    if key in _DURATION_KEYS and isinstance(value, (int, float)) and not isinstance(value, bool):
        return 1.0
    if key == "request_id" and isinstance(value, str):
        return FIXED_REQUEST_ID
    if isinstance(value, str):
        for raw, placeholder in search_ids.items():
            value = value.replace(raw, placeholder)
        return value
    if isinstance(value, list):
        return [_normalize(key, item, search_ids) for item in value]
    if isinstance(value, dict):
        return {inner: _normalize(inner, item, search_ids) for inner, item in value.items()}
    return value


def capture_scenario(
    name: str,
    query: str,
    *,
    plan: dict[str, Any],
    answer: dict[str, Any],
    hits_by_query: dict[str, tuple[int, ...]],
    search_order: list[str],
) -> dict[str, Any]:
    """Run the real pipeline once and return a normalized contract sample."""
    client = httpx.Client(
        transport=_transport(hits_by_query),
        follow_redirects=False,
        trust_env=False,
    )
    assets = _FakeAssetsService()
    rag = RagSearchService(
        assets,
        lambda: _CONFIG,
        lambda: "test-server-token",
        http_client=RagSearchHttpClient(client=client),
    )
    llm = _FakeLlmProvider(plan, answer)
    ordered_rag = _OrderedRagService(rag, search_order)
    local = LocalSearchProvider(None, lambda ids, fields, **kw: assets.get_rag_candidate_catalog(ids, fields))
    retrieval = ModeAwareRetrievalProvider(local, ordered_rag, lambda: {**_CONFIG, "retrievalMode": "external"})
    base = AIAskService(retrieval, llm, assets_service=assets)
    try:
        return capture_stream(name, query, base, AIAskExecutionService(base, assets))
    finally:
        client.close()


def capture_stream(name, query, base, executor):
    app = FastAPI()
    router._register_ai_ask_routes(app, base, executor)
    app.dependency_overrides[router.require_public_catalog_access] = lambda: None
    app.dependency_overrides[router.get_request_context] = lambda: None
    app.dependency_overrides[router.get_authorization_service] = lambda: None
    with patch.object(router, "catalog_access_for_request", return_value=("strict", None)), TestClient(app) as client:
        response = client.post("/api/ai/ask/stream", json={"query": query})
        response.raise_for_status()
        # The compatibility endpoint has separate progress/result payloads.
        progress = None
        if name == "local_answered":
            progress = client.post("/api/ai/ask/progress", json={"query": query})
            progress.raise_for_status()
    normalized = normalize_sse(response)
    done = json.loads(normalized[-1]["data"])
    assert normalized[-1]["event"] == "done"
    answer = next((json.loads(frame["data"])["data"]["response"] for frame in normalized if frame["event"] == "answer"), {})
    return {
        "name": name,
        "query": query,
        "responseStatus": answer.get("status"),
        "doneReasonCode": done["data"].get("reasonCode"),
        **({"progressEvents": normalize_sse(progress)} if progress is not None else {}),
        "events": normalized,
    }


def normalize_sse(response: httpx.Response) -> list[dict[str, str]]:
    events = []
    for frame in response.text.strip().split("\n\n"):
        if frame.startswith(":"):  # SSE transport heartbeat
            continue
        event, data = frame.split("\n")
        assert event.startswith("event: ") and data.startswith("data: ")
        events.append((event[7:], json.loads(data[6:])))
    search_ids = _collect_search_ids(events)
    return [
        {
            "event": event,
            "data": json.dumps(
                _normalize("", payload, search_ids),
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        }
        for event, payload in events
    ]


#: `123` — an identifier-shaped question that legitimately finds no evidence.
INSUFFICIENT_EVIDENCE = {
    "plan": {
        "queryType": "natural_language",
        "keyConcepts": ["123"],
        "queries": ["123"],
        "supplementalQuery": None,
    },
    "answer": {"questionType": "field_explanation", "claims": []},
    "hits_by_query": {"123": ()},
    "search_order": ["123"],
}

#: `贷款余额在哪个表？` — multi-query RAG plus catalog verification and generation.
MULTI_QUERY_RAG = {
    "plan": {
        "queryType": "natural_language",
        "keyConcepts": ["贷款余额", "数据表"],
        "queries": ["贷款余额表", "贷款余额字段"],
        "supplementalQuery": "贷款余额汇总表",
    },
    "answer": {
        "questionType": "asset_location",
        "claims": [
            {"assetId": 7, "fieldId": 11, "relevance": "direct"},
            {"assetId": 8, "fieldId": 21, "relevance": "related"},
        ],
    },
    "hits_by_query": {
        "贷款余额表": (7, 8),
        "贷款余额字段": (7, 8),
        "贷款余额在哪个表？": (7, 8),
    },
    "search_order": ["贷款余额表", "贷款余额字段", "贷款余额在哪个表？"],
}


def capture_phase2(observation, mode):
    query = observation["request"]["query"]
    table = {"assetId": 31, "name": "DAP683_REDEMPTION_DAILY", "cn": "验收门店兑换核销日表", "fields": []}
    assets = _FakeAssetsService([table])
    groups = [{"type": "asset", "items": [{"assetId": 31}]}] if observation["citations"] else []
    search = Mock()
    search.search.return_value = {"groups": groups}
    local = LocalSearchProvider(search, lambda ids, fields, **kw: assets.get_rag_candidate_catalog(ids, fields))
    retrieval = ModeAwareRetrievalProvider(local, Mock(), lambda: {**_CONFIG, "retrievalMode": mode})
    llm = _FakeLlmProvider(
        {"queryType": "natural_language", "keyConcepts": [], "queries": [query], "supplementalQuery": "销售金额"},
        {"questionType": "asset_location", "claims": [{"assetId": 31, "relevance": "direct"}]},
    )
    base = AIAskService(retrieval, llm, assets_service=assets)
    executor = AIAskExecutionService(base, assets)
    if mode == "local" and not observation["citations"]:
        # This fixture replays the archived request's physical searches so its
        # ordered wire keys remain comparable across planner versions. The R2
        # recall suite separately runs today's planner against the real catalog.
        scheduled = {**llm.plan, "planningMode": "structured_llm", "fallbackReason": None}
        with patch.object(executor, "_plan_queries", return_value=scheduled):
            return capture_stream(f"{mode}_{observation['status']}", query, base, executor)
    return capture_stream(f"{mode}_{observation['status']}", query, base, executor)


def build_contract_samples() -> dict[str, Any]:
    """Return the full contract fixture payload."""
    evidence = Path(__file__).parent / "fixtures/ai_ask_phase2_observations.json"
    observations = json.loads(evidence.read_text(encoding="utf-8"))
    reports = Mock()
    reports.count_reports.return_value = 8
    count_service = AIAskService(Mock(), Mock(), reports_service=reports)
    cancelled = Mock()
    cancelled.ask.side_effect = AIAskCancelled("request_cancelled")
    return {
        "generatedBy": "backend/tests/test_ai_ask_sse_contract.py",
        "note": (
            "由真实 /api/ai/ask/stream 路由序列化；"
            "仅归一化时间戳、耗时与随机 searchId。请勿手改，"
            "运行 AI_ASK_SSE_FIXTURE_UPDATE=1 重新生成。"
        ),
        "scenarios": [
            capture_scenario("insufficient_evidence", "123", **INSUFFICIENT_EVIDENCE),
            capture_scenario("multi_query_rag", "贷款余额在哪个表？", **MULTI_QUERY_RAG),
            *(capture_phase2(record, "local") for record in observations),
            capture_phase2(next(record for record in observations if record["citations"]), "hybrid"),
            capture_stream("report_count", "报表资产总数是多少？", count_service, AIAskExecutionService(count_service, None)),
            capture_stream("cancelled", "取消问答", Mock(), cancelled),
        ],
    }
