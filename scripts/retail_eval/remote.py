"""Same-origin Remote API transport. Only the question stream uses POST."""

import asyncio
import json
import time

import httpx

from backend.app.build_info import ProductVersion
from .catalog import COLLECTION, EvalError, detail_facts, detail_paths, digest, identity, project_catalog
from .scoring import new_sample, observe, parse_sse


async def read(client, method, path, *, media, payload=None, body=None):
    async with client.stream(method, path, json=payload) as result:
        if result.status_code != 200:
            raise EvalError(f"http_{result.status_code}")
        if result.headers.get("content-type", "").split(";")[0].lower() != media:
            raise EvalError("unexpected_content_type")
        if body is None:
            body = bytearray()
        async for chunk in result.aiter_bytes():
            if len(body) + len(chunk) > 2_000_000:
                raise EvalError("response_size_limit")
            body.extend(chunk)
    return body


async def get_json(client, path):
    return json.loads(await read(client, "GET", path, media="application/json"))


def failure_code(exc):
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return "timeout"
    if isinstance(exc, EvalError):
        return str(exc)
    if isinstance(exc, httpx.HTTPError):
        return "transport_error"
    return "invalid_payload"


OBSERVATION_ERRORS = (EvalError, httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError, AttributeError)


async def preflight(client, report, gold, catalog, facts, mode, sha):
    version = ProductVersion.model_validate(await get_json(client, "/api/version"))
    report["product"] = version.model_dump(include={"productVersion", "buildSha"})
    if not version.productVersion or not version.buildSha or (sha and version.buildSha != sha):
        raise EvalError("target_build_mismatch")
    configured = (await get_json(client, "/api/system/rag-search-config"))["data"]["retrievalMode"]
    report["observedMode"] = configured if configured in {"local", "external", "hybrid"} else "unknown"
    if configured != mode:
        raise EvalError("retrieval_mode_mismatch")
    if (await get_json(client, "/api/ai/status")).get("enabled") is not True:
        raise EvalError("ai_disabled")
    collections = {kind: (await get_json(client, f"/api/{path}"))["items"] for kind, path in COLLECTION.items()}
    actual = project_catalog(collections)
    report["observedCounts"] = {kind: len(rows) for kind, rows in actual.items()}
    for kind, rows in actual.items():
        if digest(rows) != digest(catalog[kind]):
            raise EvalError(f"catalog_drift_{kind}")
    for path, (kind, baseline) in facts.items():
        observed = detail_facts(kind, (await get_json(client, path))["data"])
        if digest(observed) != digest(baseline):
            raise EvalError(f"detail_drift_{kind}")
    report["verifiedSeedDigest"] = gold["seedDigest"]


async def verify_details(client, sample, response, gold, facts, probe_routes):
    assets = {identity(ref): ref for ref in gold["assets"].values()}
    for candidate in response.candidates:
        # Candidates and citations are sets in the public contract, not necessarily ordered.
        key = (candidate.asset_type, candidate.asset_id, candidate.field_id)
        ref = assets.get(key)
        if ref is None:
            continue  # Already recorded as an unexpected citation. Never follow an unknown URL.
        route, api = detail_paths(ref)
        result = dict(route=route, detailApi=api, catalog=False, routeHttp=None, browser="NOT RUN")
        sample["details"].append(result)
        kind, baseline = facts[api]
        item = (await get_json(client, api))["data"]
        expected_name = ref.get("name", ref["assetId"])
        bound = (candidate.name == expected_name and candidate.display_name == ref["displayName"]
                 and (kind != "table" or candidate.table_name == ref.get("parent", expected_name))
                 and (candidate.asset_type != "field" or candidate.field_name == expected_name))
        result["catalog"] = bound and digest(detail_facts(kind, item)) == digest(baseline)
        if not result["catalog"]:
            sample["failures"].append("detail_identity")
            for actual in sample["citations"]:
                if identity(actual) == key:
                    actual["correct"] = False
        if probe_routes:
            result["routeHttp"] = False
            await read(client, "GET", route, media="text/html")
            result["routeHttp"] = True


async def evaluate(client, case, question, repeat, gold, catalog, facts, k, timeout, probe_routes=True, mode=None):
    sample = new_sample(case, question, repeat, gold)
    start = time.monotonic()
    codes = {r[0] for kind in ("report", "api", "indicator") for r in catalog[kind]}
    wire = bytearray()
    try:
        async with asyncio.timeout(timeout):
            await read(client, "POST", "/api/ai/ask/stream", media="text/event-stream",
                       payload=dict(query=question, scope="all", topK=k), body=wire)
    except OBSERVATION_ERRORS as exc:
        code = failure_code(exc)
        sample["failures"].append(code)
        sample["timeout"] |= code == "timeout"
    sample["latencyMs"] = round((time.monotonic() - start) * 1000, 2)
    try:
        response = observe(sample, parse_sse(wire), case, gold, codes, k)
    except OBSERVATION_ERRORS as exc:
        sample["failures"].append(failure_code(exc))
        return sample
    sources = {c.retrieval_source for c in response.candidates} if response else set()
    sample["citationSources"] = sorted(sources)
    if mode in {"local", "external"} and sources - {mode}:
        sample["failures"].append("citation_source_mode_mismatch")
    if response and response.citations:
        try:
            async with asyncio.timeout(timeout):
                await verify_details(client, sample, response, gold, facts, probe_routes)
        except OBSERVATION_ERRORS as exc:
            sample["failures"].append("detail_" + failure_code(exc))
    return sample
