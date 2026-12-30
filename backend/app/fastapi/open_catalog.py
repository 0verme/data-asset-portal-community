"""Private machine HTTP adapter. The regular web composition never mounts these routes."""

import asyncio
import hashlib
import ipaddress
import json
import os
import re
import secrets
import threading
import time
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPBearer
from pydantic import ValidationError
from starlette.exceptions import HTTPException

from ..contracts.open_catalog import (
    Column,
    FieldRef,
    Hit,
    LINEAGE,
    METRIC,
    Matches,
    MetricDefinition,
    MetricRef,
    MetricSource,
    Page,
    Schema,
    Success,
    TableRef,
)
from ..contracts.open_catalog_http import (
    HealthEvidenceResponse, HealthIssuesResponse, HealthSummaryResponse,
    ErrorDetail,
    ErrorResponse,
    FieldsQuery,
    LineageErrorDetail,
    LineageErrorResponse,
    LineageQuery,
    LineageResponse,
    MetricQuery,
    MetricResponse,
    SchemaResponse,
    SearchQuery,
    SearchResponse,
    describe_lineage,
    describe_query,
    lineage_responses,
)
from ..contracts.open_governance import GOVERNANCE_SCOPES, GovernanceErrorDetail, GovernanceErrorResponse
from ..contracts.open_health import HEALTH, EvidenceQuery, IssuesQuery, SummaryQuery
from ..services.open_health_queries import health_result
from ..db.machine_catalog import MachineCatalog, authorize
from ..db.metric_identity import is_retired
from ..metric_ids import UUID_PATTERN
from ..security.machine_policy import Authority, MachineError, private_fd
from ..services.assets_service import assets_service
from ..services.open_lineage_queries import read_lineage
from ..services.open_metric_queries import read_definition, resolve_metric

from . import open_governance

HEALTH_QUERIES = {
    "/open/v1/health/summary": (SummaryQuery, HealthSummaryResponse, "get_health_summary"),
    "/open/v1/health/issues": (IssuesQuery, HealthIssuesResponse, "list_health_issues"),
    "/open/v1/health/evidence": (EvidenceQuery, HealthEvidenceResponse, "get_health_evidence"),
}

SEARCH = "catalog.search"
SCHEMA = "catalog.table.schema"
MAX_RESPONSE = 64 * 1024
MAX_CONCURRENT_REQUESTS = 8
REQUEST_TIMEOUT = 3


class Quota:
    """Event-loop admission; each subject starts empty, including after restart."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.buckets = {}
        self.total = 0
        self.windows = {}
        self.boot = clock()

    @contextmanager
    def acquire(self, subject):
        now = self.clock()
        balance, at, active = self.buckets.get(subject, (0, self.boot, 0))
        balance = min(5, balance + max(0, now - at) * 0.5)
        window = self.windows.setdefault(subject, deque())
        while window and window[0] <= now - 60:
            window.popleft()
        if balance < 1 or active >= 2 or self.total >= MAX_CONCURRENT_REQUESTS or len(window) >= 30:
            raise MachineError("RATE_LIMITED", 429)
        self.buckets[subject] = (balance - 1, now, active + 1)
        window.append(now)
        self.total += 1
        try:
            yield
        finally:
            balance, at, active = self.buckets[subject]
            self.buckets[subject] = (balance, at, active - 1)
            self.total -= 1


def audit(directory, request_id, scope, subject, code, size, *, key_id, revision, started):
    event = dict(
        time=int(time.time()),
        requestId=request_id,
        operation=scope,
        subject=subject,
        keyId=key_id,
        policyRevision=revision,
        durationMs=int((time.monotonic() - started) * 1000),
        decision=code,
        bytes=size,
    )
    line = (json.dumps(event, separators=(",", ":")) + "\n").encode()
    with os.fdopen(
        private_fd(directory / "audit.jsonl", os.O_WRONLY | os.O_APPEND), "ab", buffering=0
    ) as log:
        if log.write(line) != len(line):
            raise MachineError()
        os.fsync(log.fileno())


def failure(error, request_id):
    headers = {"Cache-Control": "no-store"}
    if error.status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    if error.status == 429:
        headers["Retry-After"] = "2"
    response, detail = ErrorResponse, ErrorDetail
    if error.code in {"SNAPSHOT_CHANGED", "AMBIGUOUS_BINDING", "UNSUPPORTED_LEVEL"}:
        response, detail = LineageErrorResponse, LineageErrorDetail
    if error.code == "IDEMPOTENCY_CONFLICT":
        response, detail = GovernanceErrorResponse, GovernanceErrorDetail
    body = response(requestId=request_id, error=detail(code=error.code, retryable=error.status in (429, 503)))
    return JSONResponse(body.model_dump(), status_code=error.status, headers=headers)


def integer(value, upper, *, lower=1):
    if (
        not value
        or not value.isascii()
        or not value.isdecimal()
        or len(value) > 16
        or not lower <= int(value) <= upper
    ):
        raise MachineError("INVALID_ARGUMENT", 422)
    return int(value)


def parameters(request, scope):
    pairs = request.query_params.multi_items()
    if scope == HEALTH:
        params = dict(pairs)
        if len(params) != len(pairs):
            raise MachineError("INVALID_ARGUMENT", 422)
        if "limit" in params:
            params["limit"] = integer(params["limit"], 20)
        query = HEALTH_QUERIES[request.scope["route"].path][0]
        try:
            return {"health": query.model_validate(params)}
        except ValidationError:
            raise MachineError("INVALID_ARGUMENT", 422) from None
    allowed = {
        SEARCH: {"q", "domain", "assetType", "limit"},
        LINEAGE: {"direction", "depth", "maxNodes", "snapshotId", "level"},
        METRIC: {"cursor", "limit"},
        SCHEMA: {"cursor", "limit"},
    }[scope]
    params = dict(pairs)
    if len(params) != len(pairs) or params.keys() - allowed:
        raise MachineError("INVALID_ARGUMENT", 422)
    if scope == SEARCH:
        if params.get("assetType", "table") != "table":
            raise MachineError("UNSUPPORTED_FILTER", 422)
        for key in ("q", "domain"):
            if key in params:
                params[key] = params[key].strip()
                if not 1 <= len(params[key]) <= 80:
                    raise MachineError("INVALID_ARGUMENT", 422)
        if not (params.get("q") or params.get("domain")):
            raise MachineError("INVALID_ARGUMENT", 422)
        params["limit"] = integer(params.get("limit", "10"), 20)
    elif scope == LINEAGE:
        params["depth"] = integer(params.get("depth", "1"), 2, lower=0)
        params["maxNodes"] = integer(params.get("maxNodes", "15"), 25)
    elif scope == METRIC:
        params["limit"] = integer(params.get("limit", "10"), 20)
    else:
        params["limit"] = integer(params.get("limit", "25"), 50)
    if scope == LINEAGE:
        try:
            query = LineageQuery.model_validate(params)
        except ValidationError:
            raise MachineError("INVALID_ARGUMENT", 422) from None
        if query.level == "field":
            raise MachineError("UNSUPPORTED_LEVEL", 422)
        return {"assetId": integer(request.path_params["assetId"], 9007199254740991), "lineage": query}
    try:
        parsed = (
            {SEARCH: SearchQuery, METRIC: MetricQuery, SCHEMA: FieldsQuery}[scope]
            .model_validate(params)
            .model_dump(exclude_none=True)
        )
    except ValidationError:
        raise MachineError("INVALID_ARGUMENT", 422) from None
    if scope == SCHEMA:
        parsed["assetId"] = integer(request.path_params["assetId"], 9007199254740991)
    if scope == METRIC:
        metric_id = request.path_params["metricId"]
        if not re.fullmatch(UUID_PATTERN, metric_id):
            raise MachineError("INVALID_ARGUMENT", 422)
        parsed["metricId"] = metric_id
    return parsed


class CheckedResponse(Response):
    """Final event-loop check immediately before handing the first bytes to the transport."""

    def __init__(self, body, check, request_id):
        super().__init__(body, media_type="application/json", headers={"Cache-Control": "no-store"})
        self.check = check
        self.request_id = request_id

    async def __call__(self, scope, receive, send):
        try:
            self.check()
        except MachineError as exc:
            await failure(exc, self.request_id)(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


class RequestBudget:
    def __init__(self, app, *, governance=False):
        self.app = app
        self.governance = governance

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            scope["dap_start"] = time.monotonic()
            query = scope["query_string"]
            headers = Request(scope).headers
            try:
                if len(scope["raw_path"]) + bool(query) + len(query) > 4096 or "transfer-encoding" in headers:
                    raise MachineError("INVALID_ARGUMENT", 422)
                if self.governance and scope["method"] == "POST" and scope["path"] in open_governance.POSTS:
                    if query or scope["raw_path"] != scope["path"].encode():
                        raise MachineError("INVALID_ARGUMENT", 422)
                    scope["dap_upload"] = open_governance.upload_size(headers)
                elif headers.getlist("content-length") not in ([], ["0"]):
                    raise MachineError("INVALID_ARGUMENT", 422)
            except MachineError as exc:
                await failure(exc, secrets.token_hex(12))(scope, receive, send)
                return
        await self.app(scope, receive, send)


class Reads:
    def __init__(self, authority, database, *, inherited_unix=False):
        self.inherited_unix = inherited_unix
        self.authority = authority
        self.database = database
        self.quota = Quota()
        self.pending = set()

    def result(self, read, account, scope, params, binding, cursor_expiry):
        limit = params["limit"]
        catalog = self.authority.catalog
        if scope == SEARCH:
            q, domain = params.get("q"), params.get("domain")
            rows = assets_service.search_granted_tables(read, account.tables, q, domain, limit)
            more = len(rows) > limit
            kind = "keyword_and_domain" if q and domain else ("keyword" if q else "domain")
            return Matches(
                items=[
                    Hit(
                        ref=TableRef(catalogId=catalog, assetId=row["asset_id"]),
                        label=row["table_name"],
                        matchKind=kind,
                    )
                    for row in rows[:limit]
                ],
                truncated=more,
                coverage="top_k" if more else "complete_for_query",
            )
        asset = params["assetId"]
        after = self.authority.after(params.get("cursor"), binding)
        table, rows = assets_service.get_granted_schema_page(read, account.tables, asset, after, limit)
        if table is None:
            raise MachineError("NOT_FOUND", 404)
        more = len(rows) > limit
        fields = [
            Column(
                ref=FieldRef(catalogId=catalog, assetId=asset, fieldId=r["field_id"]),
                name=r["field_name"],
                dataType=r["data_type"],
            )
            for r in rows[:limit]
        ]
        return Schema(
            ref=TableRef(catalogId=catalog, assetId=asset),
            name=table["table_name"],
            qualifiedName=table["qualified"],
            fields=fields,
            page=Page(
                truncated=more,
                nextCursor=self.authority.cursor(binding, fields[-1].ref.fieldId, cursor_expiry)
                if more
                else None,
            ),
        )

    def metric(self, read, grant, tables, params, binding, expiry):
        catalog = self.authority.catalog
        if is_retired(self.authority.directory, grant.metricId):
            raise MachineError("NOT_FOUND", 404)
        pk = resolve_metric(read, grant.metricId)
        anchor = self.authority.after(params.get("cursor"), binding)
        after = tuple(anchor) if anchor else (0, 0)
        limit = params["limit"]
        attributes, keys = read_definition(read, pk, grant, tables, after, limit)
        sources = [
            MetricSource(
                table=TableRef(catalogId=catalog, assetId=asset_id),
                field=FieldRef(catalogId=catalog, assetId=asset_id, fieldId=field_id) if field_id else None,
            )
            for asset_id, field_id in keys[:limit]
        ]
        return MetricDefinition(
            ref=MetricRef(catalogId=catalog, metricId=grant.metricId),
            **attributes,
            sources=sources,
            referenceState="verified" if sources else "unknown",
            page=self.metric_page(binding, sources, len(keys) > limit, expiry),
        )

    def metric_page(self, binding, sources, more, expiry):
        cursor = self.authority.cursor(binding, sources[-1].key(), expiry) if more else None
        return Page(truncated=more, nextCursor=cursor)

    def prepare(self, account, scope, params, binding, deadline, stopped, observed, cursor_expiry):
        with self.database.view(deadline, stopped) as read:
            if scope == HEALTH:
                permissions = authorize(read, account)
                result = health_result(read, account, permissions, params, self.database,
                                       self.authority, binding, cursor_expiry)
            elif scope == METRIC:
                permissions = authorize(read, account, "indicator:read")
                grant = next((item for item in account.metrics if item.metricId == params["metricId"]), None)
                if grant is None:
                    raise MachineError("NOT_FOUND", 404)
                self.database.verify_metric_catalog(read, self.authority.directory, self.authority.catalog)
                tables = account.tables if "asset:read" in permissions else []
                result = self.metric(read, grant, tables, params, binding, cursor_expiry)
            elif scope == LINEAGE:
                permissions = authorize(read, account, "lineage:read")
                if "asset:read" not in permissions:
                    raise MachineError("SCOPE_DENIED", 403)
                result = read_lineage(
                    read, account, self.authority.catalog, params["assetId"], params["lineage"], params["alias_key"]
                )
            else:
                authorize(read, account)
                result = self.result(read, account, scope, params, binding, cursor_expiry)
        while True:
            body = Success(observedAt=observed, data=result).model_dump_json(by_alias=True).encode()
            if len(body) <= MAX_RESPONSE:
                return body
            if isinstance(result, Schema) and len(result.fields) > 1:
                result.fields.pop()
                result.page = Page(
                    truncated=True,
                    nextCursor=self.authority.cursor(binding, result.fields[-1].ref.fieldId, cursor_expiry),
                )
            elif isinstance(result, MetricDefinition) and len(result.sources) > 1:
                result.sources.pop()
                result.page = self.metric_page(binding, result.sources, True, cursor_expiry)
            elif isinstance(result, Matches) and len(result.items) > 1:
                result.items.pop()
                result.truncated = True
                result.coverage = "top_k"
            else:
                raise MachineError("BUDGET_EXCEEDED")

    async def call(self, request, scope):
        rid = secrets.token_hex(12)
        if len(self.pending) >= MAX_CONCURRENT_REQUESTS:
            return failure(MachineError("RATE_LIMITED", 429), rid)
        stop = threading.Event()
        task = asyncio.create_task(self.admitted(request, scope, rid, stop))
        # A response can time out before its worker returns. Keep global admission until then.
        self.pending.add(task)
        task.add_done_callback(self.pending.discard)
        try:
            while not task.done():
                remaining = request.scope["dap_start"] + REQUEST_TIMEOUT - time.monotonic()
                # is_disconnected consumes ASGI messages, including pending request data.
                if remaining <= 0 or (not request.scope.get("dap_upload") and await request.is_disconnected()):
                    return failure(MachineError("BUDGET_EXCEEDED"), rid)
                await asyncio.wait({task}, timeout=min(0.02, remaining))
            return task.result()
        finally:
            stop.set()

    async def admitted(self, request, scope, rid, stop):
        try:
            # The launcher binds loopback and disables proxy headers; trust the socket peer.
            local = (self.inherited_unix if request.client is None
                     else ipaddress.ip_address(request.client.host).is_loopback)
            if not local or (scope in GOVERNANCE_SCOPES and request.client is not None):
                raise MachineError("SCOPE_DENIED", 403)
            headers = request.headers.getlist("authorization")
            if len(headers) != 1 or "cookie" in request.headers or "origin" in request.headers:
                raise MachineError("UNAUTHENTICATED", 401)
            scheme, _, token = headers[0].partition(" ")
            if scheme.lower() != "bearer":
                raise MachineError("UNAUTHENTICATED", 401)
            account, credential = self.authority.authenticate(token)
            with self.quota.acquire(account.subject):
                return await self.read_and_audit(request, scope, rid, stop, token, account, credential)
        except MachineError as error:
            return failure(error, rid)
        except Exception:
            return failure(MachineError(), rid)

    async def read_and_audit(self, request, scope, rid, stop, token, account, credential):
        start = request.scope["dap_start"]
        deadline = start + REQUEST_TIMEOUT
        revision = self.authority.revision
        digest = self.authority.digest

        def check_budget():
            if stop.is_set() or time.monotonic() >= deadline:
                raise MachineError("BUDGET_EXCEEDED")

        def record(code, size):
            check_budget()
            audit(
                self.authority.directory,
                rid,
                scope,
                account.subject,
                code,
                size,
                key_id=credential.keyId,
                revision=revision,
                started=start,
            )

        try:
            check_budget()
            self.authority.require_scope(credential, scope)
            if scope in GOVERNANCE_SCOPES:
                body, release = await open_governance.handle(
                    request, self.authority, self.database, scope, token, account, credential,
                    revision, digest, stop, deadline, record,
                )
                return CheckedResponse(body, release, rid)
            params = parameters(request, scope)
            binding = None
            if scope == HEALTH:
                query = params["health"]
                params.update(revision=revision, trace=LINEAGE in credential.scopes,
                              alias_key=self.authority.policy.lineageAliasKey)
                if isinstance(query, IssuesQuery):
                    binding = hashlib.sha256(json.dumps([
                        self.authority.catalog, account.subject, credential.keyId, revision,
                        HEALTH, query.module, query.limit,
                    ]).encode()).hexdigest()
            elif scope == LINEAGE:
                params["alias_key"] = self.authority.policy.lineageAliasKey
            else:
                binding = hashlib.sha256(
                    json.dumps(
                        [
                            self.authority.catalog,
                            account.subject,
                            revision,
                            scope,
                            params.get("assetId") if scope != METRIC else [params["metricId"], "source-key-v1"],
                            params["limit"],
                        ]
                    ).encode()
                ).hexdigest()

            def retired_metrics():
                if scope != HEALTH or getattr(params["health"], "module", "indicator") != "indicator":
                    return frozenset()
                return frozenset(g.key for g in account.health if g.module == "indicator"
                                 and is_retired(self.authority.directory, g.key))

            def work():
                check_budget()
                self.authority.verify_file(digest)
                if scope == HEALTH:
                    params["retired"] = retired_metrics()
                observation = datetime.now(timezone.utc).isoformat()
                snapshot_args = (
                    account,
                    scope,
                    params,
                    binding,
                    start + 2,
                    stop,
                    observation,
                    int(start) + 120,
                )
                body = self.prepare(*snapshot_args)
                record("release_check", len(body))
                # Recheck role, rows, ownership and approved attribute values after durable audit.
                if self.prepare(*snapshot_args) != body:
                    raise MachineError()
                check_budget()
                self.authority.verify_file(digest)
                return body

            body = await asyncio.to_thread(work)

            def release():
                _, current = self.authority.authenticate(token)
                self.authority.require_scope(current, scope)
                if revision != self.authority.revision:
                    raise MachineError("SCOPE_DENIED", 403)
                if scope == METRIC and is_retired(self.authority.directory, params["metricId"]):
                    raise MachineError("NOT_FOUND", 404)
                if scope == HEALTH and retired_metrics() != params["retired"]:
                    raise MachineError()
                if time.monotonic() >= deadline:
                    raise MachineError("BUDGET_EXCEEDED")

            release()
            return CheckedResponse(body, release, rid)
        except MachineError as exc:
            error = exc
        except Exception:
            error = MachineError()
        try:
            # Keep the subject admission until any outstanding audit I/O has returned.
            check_budget()
            await asyncio.to_thread(record, error.code, 0)
        except MachineError as exc:
            error = exc
        except Exception:
            error = MachineError()
        return failure(error, rid)


def create_open_catalog(authority: Authority, database: MachineCatalog, lifespan, *, inherited_unix=False,
                        enable_governance_writes=False):
    if enable_governance_writes and not inherited_unix:
        raise ValueError("governance requires a Unix listener")
    reads = Reads(authority, database, inherited_unix=inherited_unix)
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False, lifespan=lifespan)

    app.add_middleware(RequestBudget, governance=enable_governance_writes)

    @app.exception_handler(HTTPException)
    async def unknown_route(request, exc):
        return failure(MachineError("NOT_FOUND", 404), secrets.token_hex(12))

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        return failure(MachineError("INVALID_ARGUMENT", 422), secrets.token_hex(12))

    # Auth is adjudicated by Reads before query parsing. The non-raising dependency
    # also describes the required HTTP security scheme in offline OpenAPI.
    auth = [Depends(HTTPBearer(auto_error=False, scheme_name="MachineBearer"))]
    errors = {status: {"model": ErrorResponse} for status in (401, 403, 404, 409, 422, 429, 503)}

    @app.get(
        "/open/v1/assets/search",
        operation_id="search_assets",
        response_model=SearchResponse,
        dependencies=auth,
        responses=errors,
        openapi_extra={**describe_query(SearchQuery), "x-required-scope": SEARCH},
    )
    async def search(request: Request):
        return await reads.call(request, SEARCH)

    @app.get(
        "/open/v1/tables/{assetId}/schema",
        operation_id="get_table_schema",
        response_model=SchemaResponse,
        dependencies=auth,
        responses=errors,
        openapi_extra={**describe_query(FieldsQuery), "x-required-scope": SCHEMA},
    )
    async def schema(assetId: str, request: Request):
        return await reads.call(request, SCHEMA)

    @app.get(
        "/open/v1/metrics/{metricId}/definition",
        operation_id="get_metric_definition",
        response_model=MetricResponse,
        dependencies=auth,
        responses=errors,
        openapi_extra={
            "parameters": [
                {"in": "path", "name": "metricId", "required": True,
                 "schema": {"type": "string", "format": "uuid", "pattern": UUID_PATTERN}},
                *describe_query(MetricQuery)["parameters"],
            ],
            "x-required-scope": METRIC,
        },
    )
    async def metric(request: Request):
        return await reads.call(request, METRIC)

    @app.get(
        "/open/v1/tables/{assetId}/lineage",
        # Preserve the exported v1 names for clients generated from main.
        operation_id="getTableLineage",
        response_model=LineageResponse,
        dependencies=[Depends(HTTPBearer(auto_error=False, scheme_name="machineBearer"))],
        responses=lineage_responses(),
        openapi_extra=describe_lineage(),
    )
    async def lineage(request: Request):
        return await reads.call(request, LINEAGE)

    async def health(request: Request):
        return await reads.call(request, HEALTH)

    for path, (query, response, operation) in HEALTH_QUERIES.items():
        parameters = describe_query(query)["parameters"]
        for parameter in parameters:
            parameter["required"] = query.model_fields[parameter["name"]].is_required()
            if parameter["name"] == "cursor":
                parameter["schema"] = parameter["schema"]["anyOf"][0]
        app.get(path, operation_id=operation, response_model=response, dependencies=auth, responses=errors,
                openapi_extra={"parameters": parameters, "x-required-scope": HEALTH})(health)
    if enable_governance_writes:
        open_governance.register(app, reads, auth)
    return app
