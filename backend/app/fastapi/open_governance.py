"""Opt-in machine routes. Parse the bounded body only inside authenticated quota."""

import asyncio
import json
import re
import time
from contextlib import contextmanager
from datetime import datetime, timezone

from fastapi import Request
from starlette.requests import ClientDisconnect

from ..contracts.open_governance import (
    RESULTS, SUBMIT, TODOS, GovernanceErrorResponse, GovernanceResponse,
    ReportSubmission, ResultsQuery, TodoSubmission,
)
from ..db.metric_identity import is_retired
from ..security.machine_policy import MachineError

POSTS = {
    "/open/v1/health/reports": (SUBMIT, ReportSubmission, "submit_health_report"),
    "/open/v1/health/todos": (TODOS, TodoSubmission, "submit_health_todos"),
}
MAX_BODY = 12 * 1024


def upload_size(headers):
    lengths = headers.getlist("content-length")
    if (len(lengths) != 1 or not re.fullmatch("[1-9][0-9]{0,4}", lengths[0])
            or headers.getlist("content-type") != ["application/json"]
            or "content-encoding" in headers or "transfer-encoding" in headers
            or int(lengths[0]) > MAX_BODY):
        raise MachineError("INVALID_ARGUMENT", 422)
    return int(lengths[0])


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate key")
    return data


async def _parameters(request, scope, deadline):
    try:
        if scope == RESULTS:
            args = _unique(request.query_params.multi_items())
            if not re.fullmatch("[1-9][0-9]{0,15}", args.get("policyRevision", "")):
                raise ValueError
            args["policyRevision"] = int(args["policyRevision"])
            return ResultsQuery.model_validate(args)

        expected = request.scope["dap_upload"]
        data = bytearray()
        async with asyncio.timeout(deadline - time.monotonic()):
            async for part in request.stream():
                if len(data) + len(part) > expected:
                    raise ValueError
                data.extend(part)
        request.scope["dap_upload"] = 0
        if len(data) != expected:
            raise ValueError
        body = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
        return POSTS[request.scope["path"]][1].model_validate(body)
    except (TimeoutError, ClientDisconnect):
        raise MachineError("BUDGET_EXCEEDED") from None
    except (ValueError, RecursionError):
        raise MachineError("INVALID_ARGUMENT", 422) from None


async def handle(request, authority, database, scope, token, account, credential, revision, digest,
                 stop, deadline, record):
    from ..services.machine_governance import govern

    query = await _parameters(request, scope, deadline)
    if query.policyRevision != revision:
        raise MachineError("CURSOR_STALE", 409)

    writing = scope != RESULTS and not query.dryRun

    def release():
        _, current = authority.authenticate(token)
        authority.require_scope(current, scope)
        if authority.revision != revision:
            raise MachineError("SCOPE_DENIED", 403)
        if any(is_retired(authority.directory, key) for key in check.metrics):
            raise MachineError("SCOPE_DENIED", 403)
        if time.monotonic() >= deadline:
            raise MachineError("BUDGET_EXCEEDED")

    @contextmanager
    def check():
        # Keep synchronous audit and disk I/O off the event loop. Once the
        # lock is held, activation cannot acknowledge revocation until COMMIT.
        if writing:
            record("commit_check", 0)
        with authority.commit_guard:
            authority.verify_file(digest)
            release()
            if stop.is_set() or time.monotonic() >= check.deadline:
                raise MachineError("BUDGET_EXCEEDED")
            yield

    check.deadline = request.scope["dap_start"] + 2
    check.stop = stop
    check.metrics = ()

    def work():
        # WAL readers keep an old snapshot during fsync. Read the current role,
        # live assets and task state only after the durable admission record.
        if not writing:
            record("release_check", 0)
        release()
        authority.verify_file(digest)
        data = govern(database, authority, account, credential, query, check)
        response = GovernanceResponse(ok=True, schemaVersion="1.0", observedAt=datetime.now(timezone.utc).isoformat(),
                                      data=data)
        authority.verify_file(digest)
        return response.model_dump_json().encode()

    body = await asyncio.to_thread(work)
    release()
    return body, release


def register(app, reads, auth):
    errors = {status: {"model": GovernanceErrorResponse} for status in (401, 403, 404, 409, 422, 429, 503)}

    async def submit(request: Request):
        return await reads.call(request, POSTS[request.scope["path"]][0])

    for path, (scope, model, name) in POSTS.items():
        schema = model.model_json_schema()
        if model is ReportSubmission:
            schema["properties"]["checks"]["items"] = schema.pop("$defs")["Check"]
        body = {"required": True, "content": {"application/json": {"schema": schema}}}
        app.post(path, operation_id=name, dependencies=auth, responses=errors, response_model=GovernanceResponse,
                 openapi_extra={"x-required-scope": scope, "requestBody": body})(submit)

    params = [{"name": key, "in": "query", "required": True, "schema": value}
              for key, value in ResultsQuery.model_json_schema()["properties"].items()]

    @app.get("/open/v1/health/results", operation_id="get_health_results", dependencies=auth,
             responses=errors, response_model=GovernanceResponse,
             openapi_extra={"x-required-scope": RESULTS, "parameters": params})
    async def results(request: Request):
        return await reads.call(request, RESULTS)
