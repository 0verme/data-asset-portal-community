"""Replay the R2 planner observations against Local retrieval without a model or HTTP."""

import argparse
import json
import time
from collections import Counter
from copy import copy
from datetime import datetime
from pathlib import Path

from backend.app.contracts.ai_ask import AiAskRequest
from backend.app.services.ai_ask_execution_service import AIAskExecutionService
from backend.app.services.ai_ask_service import AIAskService, assets_service, local_retrieval_provider, report_service
from backend.app.services.retrieval_provider import ModeAwareRetrievalProvider
from backend.app.services.search_provider import KeywordSearchProvider
from .catalog import COLLECTION, DATASET, GOLD_VERSIONS, identity, load_gold
from .fixtures import sqlite_catalog
from .scoring import count_match

PLANS = Path(__file__).with_name("r2-local-plans.json")
K = 10


def key(kind, asset_id, field_id=None):
    return "/".join(str(value) for value in (kind, asset_id, field_id) if value is not None)


class SearchTrace(KeywordSearchProvider):
    def __init__(self):
        super().__init__()
        self.calls = {}

    def search(self, query, **options):
        started = time.perf_counter()
        result = super().search(query, **options)
        ranks = {}
        for group in result["groups"]:
            kind = group["type"]
            if kind == "asset":
                ranks["table"] = [key("table", item["assetId"]) for item in group["items"]]
                ranks["field"] = [
                    key("field", item["assetId"], match["fieldId"])
                    for item in group["items"] for match in item["matchedFields"] if match.get("fieldId")
                ]
            elif kind in {"indicator", "report", "api"}:
                ranks[kind] = [key(kind, item["ref"]) for item in group["items"]]
        self.calls[query] = {
            "sqlGroupTotals": {g["type"]: g["count"] for g in result["groups"]},
            "keywordMs": round((time.perf_counter() - started) * 1000, 2),
            "scope": options["scope"], "rawRankByType": ranks, "expandedTerms": result.get("expandedTerms", []),
            "failedGroups": result.get("failedGroups", []),
        }
        return result


class RecordedPlanner:
    def __init__(self, record):
        self.record = record
        self.generation_calls = 0
        self.plan_calls = 0

    def is_enabled(self):
        return True

    def complete_json(self, *, user_payload, **kwargs):
        if "candidates" in user_payload:
            self.generation_calls += 1
            # Stop at the generation boundary. No gold identities guide retrieval or selection.
            return json.dumps({"questionType": "field_explanation", "claims": []})
        self.plan_calls += 1
        return json.dumps({k: v for k, v in self.record.items() if k != "requestId"})


class ReplayExecutor(AIAskExecutionService):
    def _verify_candidates(self, *args, **kwargs):
        result = super()._verify_candidates(*args, **kwargs)
        self.evidence = [c.model_dump(by_alias=True) for c in result[0]]
        self.edges = kwargs["edges"]
        return result

    def _candidate_batch(self, results, **kwargs):
        self.incoming = [key(r.asset_type, r.asset_id, r.field_id) for _, response, _ in results
                         if response.status in {"available", "degraded"} for r in response.recommendations]
        batch = super()._candidate_batch(results, **kwargs)
        self.batch = [key(r.asset_type, r.asset_id, r.field_id) for r in batch]
        return batch


def replay_case(case, variant, gold, record):
    question = case["questions"][variant]
    planner = RecordedPlanner(record)
    trace = SearchTrace()
    local = copy(local_retrieval_provider)
    local._search_provider = trace
    mode = ModeAwareRetrievalProvider(local, None, lambda: {"retrievalMode": "local"})
    base = AIAskService(mode, planner, assets_service, report_service)
    executor = ReplayExecutor(base, assets_service)
    events = []
    result = executor.ask(AiAskRequest(query=question, topK=K), profile="internal", request_id="offline-replay",
                          event_callback=lambda event, frame: events.append((event, frame)))
    plan = next((f["data"] for e, f in events if e == "step_complete" and f["step_id"] == "planning"), {})
    starts = {f["step_id"]: datetime.fromisoformat(f["timestamp"]) for event, f in events if event == "step_start"}
    calls = []
    for event, frame in events:
        if event not in {"step_complete", "step_error"} or not frame["step_id"].startswith("search-"):
            continue
        data = frame["data"]
        query = data["query"]
        elapsed = datetime.fromisoformat(frame["timestamp"]) - starts[frame["step_id"]]
        calls.append({"query": query, "localMs": round(elapsed.total_seconds() * 1000, 2), "round": data["round"], **trace.calls.get(query, {"failedGroups": ["unavailable"], "rawRankByType": {}}),
                      "beforeDedup": [key(h["entityType"], h["assetId"], h.get("fieldId")) for h in data["hits"]],
                      "truncated": data.get("resultsTruncated", False)})
    calls.sort(key=lambda c: (c["round"], plan.get("queries", []).index(c["query"]) if c["round"] == 1 else 0))
    expected = {key(*identity(gold["assets"][name])) for name in case.get("assets", [])}
    raw = {v for c in calls for values in c["rawRankByType"].values() for v in values[:K]}
    evidence = {key(*identity(item)): item for item in getattr(executor, "evidence", [])}
    batch = getattr(executor, "batch", [])
    # Only required authoritative candidates may satisfy a content point.
    text = "\n".join(json.dumps(evidence[k], ensure_ascii=False) for k in sorted(expected & evidence.keys()))
    points = [any(word in text for word in group) for group in case.get("points", [])] if expected else []
    merge_time = next((datetime.fromisoformat(f["timestamp"]) for e, f in events
                       if e == "step_complete" and f["step_id"] == "merge"), None)
    retrieval_ms = (merge_time - starts["rag-round-1"]).total_seconds() * 1000 if merge_time else 0
    summary = {"retrievalMs": round(retrieval_ms, 2), "question": question, "requestId": record.get("requestId"), "plan": plan.get("queries", []),
               "queryType": plan.get("queryType"), "plannerCalls": planner.plan_calls, "calls": calls,
               "batch": batch, "evidence": list(evidence), "required": sorted(expected),
               "rawHitsAtK": sorted(expected & raw), "batchHits": sorted(expected.intersection(batch)),
               "evidenceHits": sorted(expected & evidence.keys()), "pointCoverage": points,
               "typeCounts": dict(Counter(item["assetType"] for item in evidence.values())),
               "elapsedMs": round(result.elapsed_ms, 2)}
    if expected:
        summary["pass"] = (len(calls) == len(trace.calls) <= 4 and expected <= evidence.keys()
                           and all(points) and not any(c["failedGroups"] for c in calls))
        if len(expected) > 1:
            report, indicator = (next((v for k, v in evidence.items() if k in expected and v["assetType"] == kind), {})
                                 for kind in ("report", "indicator"))
            field = next((v for k, v in evidence.items() if k in expected and v["assetType"] == "field"), {})
            summary["registeredEdges"] = bool(indicator and field and report and
                (report["assetId"], indicator["assetId"]) in executor.edges.report_indicators and
                (indicator["assetId"], field["assetId"], field["fieldId"]) in executor.edges.result_fields)
            summary["pass"] &= summary["registeredEdges"]
    else:
        count = result.metadata_count.model_dump(by_alias=True, exclude_none=True) if result.metadata_count else None
        summary.update(status=result.status, count=count)
        if "count" in case:
            summary["pass"] = (result.status == "metadata_count_answered" and not calls and planner.plan_calls == 0
                               and count_match(case["count"], result.metadata_count, result.answer))
        else:
            summary["pass"] = (result.status == case["status"] and not result.citations and not evidence and not count
                               and planner.generation_calls == 0)
    return summary


def replay(snapshot=None, dataset=DATASET):
    plans = json.loads(PLANS.read_text())
    with sqlite_catalog(snapshot):
        collections = None
        if snapshot is not None:
            from fastapi.testclient import TestClient
            from backend.app.fastapi_app import create_fastapi_app

            with TestClient(create_fastapi_app()) as client:
                collections = {}
                for kind, path in COLLECTION.items():
                    response = client.get(f"/api/{path}")
                    response.raise_for_status()
                    collections[kind] = response.json()["items"]
        gold, _, _ = load_gold(dataset, seed=collections)
        return {name: replay_case(case, i, gold, plans.get(name, {}))
                for case in gold["cases"] for i in range(len(case["questions"]))
                if (name := f"{case['id']}-{i + 1}") in plans or not case.get("assets")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, help="copy an existing SQLite snapshot read-only (default: fresh seed)")
    parser.add_argument("--gold-version", choices=GOLD_VERSIONS, default=DATASET.stem)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.catalog is None and args.gold_version != DATASET.stem:
        parser.error("A historical --gold-version requires the matching --catalog snapshot")
    rows = replay(args.catalog, DATASET.with_name(args.gold_version + ".json"))
    args.out.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n")
    for name, row in rows.items():
        print("PASS" if row["pass"] else "FAIL", name, row["plan"], row["evidenceHits"])
    raise SystemExit(int(not all(row["pass"] for row in rows.values())))
