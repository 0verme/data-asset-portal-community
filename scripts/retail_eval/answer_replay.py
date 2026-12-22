"""Offline R2 answer replay. Inject only the planner/selector at the model boundary."""
import argparse
import asyncio
import json
import re
from copy import copy
from pathlib import Path

import httpx

from backend.app.fastapi_app import create_fastapi_app
from backend.app.services.ai_ask_service import AIAskService, assets_service, local_retrieval_provider, report_service
from backend.app.services.retrieval_provider import ModeAwareRetrievalProvider
from .catalog import COLLECTION, DATASET, GOLD_VERSIONS, catalog_identities, identity, load_gold
from .fixtures import sqlite_catalog
from .local_recall import K, PLANS, ReplayExecutor, SearchTrace, key
from .remote import get_json, read, verify_details
from .scoring import new_sample, observe, parse_sse

BASELINE = Path(__file__).with_name("fixtures") / "r2-local-recall-baseline.json"
DUAL = "请在全渠道销售汇总日表 DWS_TRADE_SALES_STAT_1D 中，对比净销售额 sales_amount 与销售总额 gross_sales_amount。请分别引用这两个字段，说明它们的区别。"


class RecordedSelector:
    def __init__(self, plans):
        self.plans = plans
        self.chosen = []

    def is_enabled(self):
        return True

    def complete_json(self, *, user_payload, **kwargs):
        query = user_payload["query"]
        if "candidates" not in user_payload:
            return json.dumps(self.plans.get(query, {"queryType": "complex", "keyConcepts": [], "queries": [query], "supplementalQuery": None}))
        candidates = user_payload["candidates"]
        required = set(user_payload["requiredKeys"])
        self.chosen = [c for c in candidates if c["candidateKey"] in required] if required else candidates[:1]
        return json.dumps({"questionType": "field_explanation", "claims": [
            {"candidateKey": c["candidateKey"], "relevance": "direct"} for c in self.chosen]})


def semantic_checks(case, body, refs, expected, allowed, edges):
    text = re.sub(r"\s+", "", body).casefold()
    checks = {"targets": expected <= refs <= allowed,
              "points": all(any(term.casefold() in text for term in terms) for terms in case.get("points", [])),
              "noContradiction": all(term.casefold() not in text for term in case.get("forbidden", []))}
    if case["id"] == "gmv-caliber":
        checks.update(
            grossFormula="sum(gross_sales_amount)" in text and "sum(sales_amount)" not in text,
            paidContrast=bool(re.search(r"sales_amount.{0,20}(?:优惠后|扣除优惠后).{0,8}实付", text)),
            cancelled=bool(re.search(r"(?:不含|剔除|排除)(?:已)?取消", text)),
            refunds=bool(re.search(r"退款.{0,15}(?:另计|另行|单独)", text))
                    and not bool(re.search(r"退款.{0,8}(?:计入gmv|直接扣减)", text)),
        )
    if case["id"] == "daily-gmv-lineage":
        checks["registeredEdges"] = (("RPT_RETAIL_DAILY", "ORD00001") in edges.report_indicators
                                     and ("ORD00001", 22, 180) in edges.result_fields
                                     and "登记使用指标 ORD00001" in body and "绑定的结果字段为" in body)
    return checks


async def replay_answers(snapshot=None, dataset=DATASET):
    baseline = json.loads(BASELINE.read_text())
    recorded = json.loads(PLANS.read_text())
    selector = RecordedSelector({})
    rows = {}
    with sqlite_catalog(snapshot):
        trace = SearchTrace()
        local = copy(local_retrieval_provider)
        local._search_provider = trace
        mode = ModeAwareRetrievalProvider(local, None, lambda: {"retrievalMode": "local"})
        base = AIAskService(mode, selector, assets_service, report_service)
        executor = ReplayExecutor(base, assets_service)
        app = create_fastapi_app(ai_ask_service_instance=base, ai_ask_execution_service_instance=executor)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://replay.test") as client:
            collections = None if snapshot is None else {
                kind: (await get_json(client, f"/api/{path}"))["items"] for kind, path in COLLECTION.items()
            }
            gold, catalog, facts = load_gold(dataset, seed=collections)
            selector.plans = {
                question: {k: v for k, v in recorded[name].items() if k != "requestId"}
                for case in gold["cases"] for i, question in enumerate(case["questions"], 1)
                if (name := f"{case['id']}-{i}") in recorded
            }
            for case in gold["cases"]:
                expected = {identity(gold["assets"][k]) for k in case.get("assets", [])}
                allowed = expected | {identity(gold["assets"][k]) for k in case.get("allowed", [])}
                for i, question in enumerate(case["questions"], start=1):
                    name = f"{case['id']}-{i}"
                    trace.calls.clear()
                    selector.chosen = []
                    executor.evidence, executor.batch = [], []
                    wire = await read(client, "POST", "/api/ai/ask/stream", media="text/event-stream",
                                      payload={"query": question, "topK": K})
                    sample = new_sample(case, question, 1, gold)
                    result = observe(sample, parse_sse(wire), case, gold, catalog_identities(catalog), K)
                    await verify_details(client, sample, result, gold, facts, False)
                    refs = {identity(c) for c in sample["citations"]}
                    row = {"status": result.status, "citations": sorted(key(*r) for r in refs), "answer": result.answer,
                           "frozenFailures": sample["failures"], "terminalComplete": sample["terminalComplete"]}
                    if expected:
                        semantic_allowed = allowed | ({("field", 22, 179)} if case["id"] == "gmv-caliber" and i == 1 else set())
                        semantic_required = (expected | {("field", 22, 179), ("field", 22, 180)}
                                             if case["id"] == "gmv-caliber" and i == 1 else expected)
                        required = {key(*r) for r in expected}
                        raw = {v for c in trace.calls.values() for vs in c["rawRankByType"].values() for v in vs[:K]}
                        verified = {key(*identity(v)) for v in executor.evidence}
                        chosen = {(c["assetType"], c["tableName"], c["name"]) for c in selector.chosen}
                        bound = {identity(c) for c in executor.evidence if (c["assetType"], c["tableName"], c["name"]) in chosen}
                        row.update(rawHits=sorted(required & raw), batchHits=sorted(required.intersection(executor.batch)),
                                   authoritativeHits=sorted(required & verified), required=sorted(required),
                                   selectionCorrect=semantic_required <= bound <= semantic_allowed,
                                   finalCitationsCorrect=semantic_required <= refs <= semantic_allowed,
                                   semantic=semantic_checks(case, result.answer, refs, semantic_required, semantic_allowed, executor.edges))
                        if name in baseline:
                            row["handoffIdentitiesMatch"] = verified == set(baseline[name]["evidence"])
                    rows[name] = row
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--gold-version", choices=GOLD_VERSIONS, default=DATASET.stem)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.catalog is None and args.gold_version != DATASET.stem:
        parser.error("A historical --gold-version requires the matching --catalog snapshot")
    rows = asyncio.run(replay_answers(args.catalog, DATASET.with_name(args.gold_version + ".json")))
    args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    for name, row in rows.items():
        print(name, row["status"], row["frozenFailures"], row.get("semantic", {}))
    raise SystemExit(int(any(
        not row["terminalComplete"] or not row.get("handoffIdentitiesMatch", True)
        or (not row.get("selectionCorrect", True) or not row.get("finalCitationsCorrect", True))
        or not all(row.get("semantic", {}).values())
        or ("semantic" not in row and row["frozenFailures"])
        for row in rows.values()
    )))
