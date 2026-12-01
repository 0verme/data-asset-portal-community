"""Evaluate observed wire evidence. The final candidate list contains only cited assets."""

import codecs
import json
import re
from urllib.parse import parse_qsl, urlsplit

from pydantic import ValidationError

from backend.app.contracts.ai_ask import AiAskResponse
from backend.app.services.ai_ask_execution_service import done_status_for_result
from .catalog import EvalError, digest, identity

EVENTS = {"step_start", "step_complete", "step_error", "answer", "done", "keep_alive"}


def parse_sse(raw):
    """Dispatch only blank-line-terminated SSE records; tolerate comments and CRLF."""
    event, lines = "", []
    for encoded in raw.removeprefix(codecs.BOM_UTF8).splitlines():
        line = encoded.decode("utf-8")
        if not line:
            if lines:
                if event not in EVENTS:
                    raise EvalError("unknown_event")
                yield event, json.loads("\n".join(lines))
            event, lines = "", []
        else:
            key, _, value = line.partition(":")
            if key == "event":
                event = value.removeprefix(" ")
            elif key == "data":
                lines.append(value.removeprefix(" "))
    if lines or event:
        raise EvalError("truncated_event")


def safe_ref(ref, catalog_ids):
    kind = ref.get("assetType", ref.get("entityType"))
    key = ref.get("assetId")
    fid = ref.get("fieldId")
    if kind not in {"table", "field", "indicator", "report", "api"}:
        raise EvalError("invalid_identity")
    if kind in {"table", "field"}:
        if type(key) is not int or key <= 0:
            raise EvalError("invalid_identity")
    elif not isinstance(key, str) or not key:
        raise EvalError("invalid_identity")
    elif (kind, key, None) not in catalog_ids:
        key = "redacted-" + digest(key)[:12]
    if (kind == "field" and (type(fid) is not int or fid < 1)) or (kind != "field" and fid is not None):
        raise EvalError("invalid_identity")
    return {"assetType": kind, "assetId": key, **({"fieldId": fid} if fid is not None else {})}


def ranked_hits(raw_hits, catalog_ids):
    hits = []
    ranks = set()
    for hit in raw_hits:
        rank = hit["rank"]
        if type(rank) is not int or rank <= 0 or rank in ranks:
            raise EvalError("invalid_candidate_rank")
        ranks.add(rank)
        ref = safe_ref(hit, catalog_ids)
        hits.append(dict(rank=rank, catalogVerified=identity(ref) in catalog_ids, **ref))
    return sorted(hits, key=lambda h: h["rank"])


def expected(case):
    return case.get("status", "metadata_count_answered" if "count" in case else "answered")


def new_sample(case, question, repeat, gold):
    return dict(case=case["id"], question=question, repeat=repeat, expectedStatus=expected(case),
                expectedAssets=[gold["assets"][k] for k in case.get("assets", [])],
                expectedCount=case.get("count"), status=None, reason=None, citations=[], searches=[],
                points=[], details=[], events=[], done=None, terminalComplete=False, failures=[], timeout=False)


def count_match(spec, count, answer):
    if count is None:
        return False
    filters = {k: v.code for k, v in (("domain", count.filters.domain), ("layer", count.filters.layer)) if v}
    route = urlsplit(count.source_link)
    query = parse_qsl(route.query, keep_blank_values=True)
    expected_query = {k: v.display_name if k == "domain" else v.code
                      for k, v in (("domain", count.filters.domain), ("layer", count.filters.layer)) if v}
    report = spec["metric"] == "report_count"
    numbers = re.findall(r"(\d+)\s*(?:张|个|份)\s*(?:数据表|表|报表)", answer)
    return (count.metric == spec["metric"] and count.value == spec["value"] and filters == spec["filters"]
            and numbers == [str(count.value)] and not route.netloc and not route.fragment
            and route.path == ("/report-assets" if report else "/data-warehouse")
            and sorted(query) == sorted(expected_query.items()))


def observe(sample, frames, case, gold, catalog_ids, k):
    """Preserve observations even when the stream or the business answer fails."""
    req = None
    names, steps = [], set()
    response = terminal = None
    required = {identity(ref) for ref in sample["expectedAssets"]}
    allowed = required | {identity(gold["assets"][key]) for key in case.get("allowed", [])}
    failure = sample["failures"].append
    for name, envelope in frames:
        rid, step = envelope["request_id"], envelope["step_id"]
        data = envelope.get("data") or {}
        if not isinstance(rid, str) or not rid or (req is not None and rid != req):
            raise EvalError("mixed_request")
        req = rid
        if name == "keep_alive" and terminal is None:
            continue
        if terminal is not None or (response is not None and name != "done"):
            raise EvalError("event_after_terminal")
        names.append(name)
        # Dynamic search IDs and messages can carry server data. Store only stage families.
        family = step.split("-")[0]
        safe_stage = family if family in {"search", "rag", "asset", "field", "catalog", "metadata",
                                          "planning", "merge", "generating", "verification", "answer", "done"} else "other"
        sample["events"].append(f"{name}/{safe_stage}")
        if name == "step_error" and data.get("errorCode") in {"timeout", "retrieval_timeout", "llm_timeout"}:
            sample["timeout"] = True
        if name.startswith("step_"):
            steps.add(step)
        if name == "step_complete" and step.startswith("search-") and data.get("hits"):
            hits = ranked_hits(data["hits"], catalog_ids)
            if any(not hit["catalogVerified"] for hit in hits):
                failure("stale_search_hit")
            observed = {identity(hit) for hit in hits if hit["catalogVerified"] and hit["rank"] <= k}
            sample["searches"].append(dict(hits=hits, recalled=len(required & observed), relevant=len(required)))
        if name == "answer":
            if step != "answer":
                raise EvalError("invalid_answer_event")
            wire = data["response"]
            for item in wire["citations"]:
                ref = safe_ref(item, catalog_ids)
                ref["goldMatch"] = identity(ref) in allowed and item.get("source") == "dap_catalog"
                ref["correct"] = False
                sample["citations"].append(ref)
            try:
                response = AiAskResponse.model_validate(wire, strict=True)
            except ValidationError:
                raise EvalError("invalid_answer_contract") from None
            sample.update(status=response.status, reason=response.reason_code, retrieval=response.retrieval_status,
                          generation=response.generation_status, answerDigest=digest(response.answer))
            refs = {identity(ref) for ref in sample["citations"]}
            if not required <= refs:
                for ref in sample["citations"]:
                    if identity(ref) not in required:
                        ref["goldMatch"] = False
            if not required <= refs or not all(c["goldMatch"] for c in sample["citations"]):
                failure("citation_mismatch")
            if response.status != expected(case):
                failure("answer_status")
            normalized = re.sub(r"\s+", "", response.answer).casefold()
            for terms in case.get("points", []):
                matched = next((t for t in terms if t.casefold() in normalized), None)
                sample["points"].append(dict(accepted=terms, matched=matched))
            if any(not p["matched"] for p in sample["points"]):
                failure("missing_point")
            if any(term.casefold() in normalized for term in case.get("forbidden", [])):
                failure("contradictory_caliber")
            if expected(case) in {"insufficient_evidence", "ambiguous_scope"}:
                if re.search(r"\d+\s*(?:张|份|个)(?:数据表|报表|表)", normalized):
                    failure("unsupported_count")
                if expected(case) == "insufficient_evidence" and response.retrieval_status != "available":
                    failure("unhealthy_retrieval")
            if "count" in case:
                count = response.metadata_count
                sample["countCorrect"] = count_match(case["count"], count, response.answer)
                sample["actualCount"] = None if count is None else dict(
                    metric=count.metric, value=count.value,
                    filters={key: (f.code if f.code in {"DWS", "TRADE", "DWM", "DWD"} else "other")
                             for key, f in (("domain", count.filters.domain), ("layer", count.filters.layer)) if f})
                if not sample["countCorrect"]:
                    failure("count_mismatch")
            sample["timeout"] |= response.reason_code in {"llm_timeout", "retrieval_timeout"}
        elif name == "done":
            if step != "done":
                raise EvalError("invalid_done_event")
            terminal = data
            sample["done"] = data.get("status") if data.get("status") in {"completed", "failed", "cancelled"} else None

    cancelled = sample["done"] == "cancelled" and response is None
    if (not terminal or type(terminal.get("stepCount")) is not int or terminal["stepCount"] != len(steps)
            or not (cancelled or (response and names[-2:] == ["answer", "done"]
                                  and sample["done"] == done_status_for_result(response)
                                  and terminal.get("reasonCode") == response.reason_code))):
        failure("incomplete_terminal")
    else:
        sample["terminalComplete"] = True
    if cancelled:
        failure("cancelled")
    return response
