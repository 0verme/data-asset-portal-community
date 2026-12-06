"""Private HTTP read adapter. The regular web composition never mounts these routes."""

import asyncio
import hashlib
import ipaddress
import json
import os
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
    Matches,
    Page,
    Schema,
    Success,
    TableRef,
)
from ..contracts.open_catalog_http import (
    ErrorDetail,
    ErrorResponse,
    FieldsQuery,
    SchemaResponse,
    SearchQuery,
    SearchResponse,
    describe_query,
)
from ..db.machine_catalog import MachineCatalog, authorize
from ..security.machine_policy import Authority, MachineError, private_fd
from ..services.assets_service import assets_service

SEARCH = "catalog.search"
SCHEMA = "catalog.table.schema"
MAX_RESPONSE = 64 * 1024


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
        if balance < 1 or active >= 2 or self.total >= 8 or len(window) >= 30:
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


def audit(directory, request_id, scope, subject, code, size):
    event = dict(
        time=int(time.time()),
        requestId=request_id,
        operation=scope,
        subject=subject,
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
    body = ErrorResponse(
        requestId=request_id, error=ErrorDetail(code=error.code, retryable=error.status in (429, 503))
    )
    return JSONResponse(body.model_dump(), status_code=error.status, headers=headers)


def integer(value, upper):
    if (
        not value
        or not value.isascii()
        or not value.isdecimal()
        or len(value) > 16
        or not 1 <= int(value) <= upper
    ):
        raise MachineError("INVALID_ARGUMENT", 422)
    return int(value)


def parameters(request, scope):
    pairs = request.query_params.multi_items()
    allowed = {"q", "domain", "assetType", "limit"} if scope == SEARCH else {"cursor", "limit"}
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
    else:
        params["limit"] = integer(params.get("limit", "25"), 50)
    try:
        parsed = (
            (SearchQuery if scope == SEARCH else FieldsQuery)
            .model_validate(params)
            .model_dump(exclude_none=True)
        )
    except ValidationError:
        raise MachineError("INVALID_ARGUMENT", 422) from None
    if scope == SCHEMA:
        parsed["assetId"] = integer(request.path_params["assetId"], 9007199254740991)
    return parsed


class Reads:
    def __init__(self, authority, database):
        self.authority = authority
        self.database = database
        self.quota = Quota()
        self.pending = set()

    def result(self, read, account, scope, params, binding):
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
                nextCursor=self.authority.cursor(binding, fields[-1].ref.fieldId) if more else None,
            ),
        )

    def prepare(self, account, scope, params, binding, deadline, stopped):
        with self.database.view(deadline, stopped) as read:
            authorize(read, account)
            result = self.result(read, account, scope, params, binding)
        observed = datetime.now(timezone.utc).isoformat()
        while True:
            body = Success(observedAt=observed, data=result).model_dump_json().encode()
            if len(body) <= MAX_RESPONSE:
                return body
            if isinstance(result, Schema) and len(result.fields) > 1:
                result.fields.pop()
                result.page = Page(
                    truncated=True, nextCursor=self.authority.cursor(binding, result.fields[-1].ref.fieldId)
                )
            elif isinstance(result, Matches) and len(result.items) > 1:
                result.items.pop()
                result.truncated = True
                result.coverage = "top_k"
            else:
                raise MachineError("BUDGET_EXCEEDED")

    async def call(self, request, scope):
        rid = secrets.token_hex(12)
        if len(self.pending) >= 8:
            return failure(MachineError("RATE_LIMITED", 429), rid)
        stop = threading.Event()
        task = asyncio.create_task(self.admitted(request, scope, rid, stop))
        # A blocked audit sink retains its admission slot until the I/O actually
        # returns. Late workers cannot send a response or begin another DB read.
        self.pending.add(task)
        task.add_done_callback(self.pending.discard)
        try:
            while not task.done():
                remaining = request.scope["dap_start"] + 3 - time.monotonic()
                if remaining <= 0 or await request.is_disconnected():
                    return failure(MachineError("BUDGET_EXCEEDED"), rid)
                await asyncio.wait({task}, timeout=min(0.02, remaining))
            return task.result()
        finally:
            stop.set()

    async def admitted(self, request, scope, rid, stop):
        subject = None
        try:
            # The launcher binds loopback and disables proxy headers; trust the socket peer.
            if not request.client or not ipaddress.ip_address(request.client.host).is_loopback:
                raise MachineError("SCOPE_DENIED", 403)
            headers = request.headers.getlist("authorization")
            if len(headers) != 1 or "cookie" in request.headers or "origin" in request.headers:
                raise MachineError("UNAUTHENTICATED", 401)
            scheme, _, token = headers[0].partition(" ")
            if scheme.lower() != "bearer":
                raise MachineError("UNAUTHENTICATED", 401)
            account, _ = self.authority.authenticate(token, scope)
            revision = self.authority.revision
            subject = account.subject
            with self.quota.acquire(subject):
                if (
                    len(request.scope["raw_path"]) + len(request.scope["query_string"]) > 4096
                    or request.headers.get("content-length", "0") != "0"
                    or "transfer-encoding" in request.headers
                ):
                    raise MachineError("INVALID_ARGUMENT", 422)
                params = parameters(request, scope)
                binding = hashlib.sha256(
                    json.dumps(
                        [
                            self.authority.catalog,
                            subject,
                            revision,
                            scope,
                            params.get("assetId"),
                            params["limit"],
                        ]
                    ).encode()
                ).hexdigest()
                start = request.scope["dap_start"]
                deadline = start + 2
                digest = self.authority.digest

                def work():
                    self.authority.verify_file(digest)
                    body = self.prepare(account, scope, params, binding, deadline, stop)
                    audit(self.authority.directory, rid, scope, subject, "release_check", len(body))
                    with self.database.view(deadline, stop) as read:
                        authorize(read, account)
                    self.authority.verify_file(digest)
                    return body

                body = await asyncio.to_thread(work)
                self.authority.authenticate(token, scope)
                if revision != self.authority.revision:
                    raise MachineError("SCOPE_DENIED", 403)
                if stop.is_set() or time.monotonic() >= start + 3:
                    raise MachineError("BUDGET_EXCEEDED")
                return Response(body, media_type="application/json", headers={"Cache-Control": "no-store"})
        except MachineError as exc:
            error = exc
        except Exception:
            error = MachineError()
        try:
            await asyncio.to_thread(audit, self.authority.directory, rid, scope, subject, error.code, 0)
        except Exception:
            error = MachineError()
        return failure(error, rid)


def create_open_catalog(authority: Authority, database: MachineCatalog, lifespan):
    reads = Reads(authority, database)
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False, lifespan=lifespan)

    @app.middleware("http")
    async def start_request(request, call_next):
        request.scope["dap_start"] = time.monotonic()
        return await call_next(request)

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
        openapi_extra=describe_query(SearchQuery),
    )
    async def search(request: Request):
        return await reads.call(request, SEARCH)

    @app.get(
        "/open/v1/tables/{assetId}/schema",
        operation_id="get_table_schema",
        response_model=SchemaResponse,
        dependencies=auth,
        responses=errors,
        openapi_extra=describe_query(FieldsQuery),
    )
    async def schema(assetId: str, request: Request):
        return await reads.call(request, SCHEMA)

    return app
