"""Small mTLS-only projection and one-use confirmation. No public portal registration."""

import secrets
from datetime import UTC, datetime, timedelta
from threading import Lock
from time import monotonic

from fastapi import Request
from fastapi.responses import JSONResponse

from ..contracts.catalog_snapshot import canonical_bytes
from ..contracts.typed_business import Binding, PROTOCOL
from ..services.business_projection import Denied, capture


def _error(code):
    status = {"invalid_request": 400, "unauthorized": 403, "stale": 409, "unsupported_type": 422,
              "busy": 429}.get(code, 503)
    return JSONResponse({"kind": "error", "protocol": PROTOCOL, "code": code}, status_code=status)


def register_business(app, directory, issuer, profile, catalog, ttl):
    active = {}
    lock = Lock()

    def transfer(request, entity_type, confirm):
        headers = request.headers
        grant = headers.getlist("x-dap-grant")
        if (request.scope["query_string"] or "transfer-encoding" in headers or "authorization" in headers
                or headers.getlist("content-length") not in ([], ["0"])
                or confirm and (len(grant) != 1 or len(headers.getlist("x-dap-snapshot-instance")) != 1)
                or not confirm and grant):
            return _error("invalid_request")
        if entity_type not in {"report"}:
            return _error("unsupported_type")
        with lock:
            for key in list(active):
                binding, deadline = active[key]
                if not binding.live() or monotonic() >= deadline:
                    del active[key]
            if confirm:
                previous = active.pop((entity_type, grant[0]), None)
                if previous is None:
                    return _error("stale")
            try:
                facts = capture(profile, directory / entity_type, issuer, entity_type, catalog=catalog)
            except Exception as exc:
                for key in list(active):
                    if key[0] == entity_type:
                        del active[key]
                return _error(exc.reason if isinstance(exc, Denied) else "unavailable")
            for key in list(active):
                observed = active[key][0].wire()
                if key[0] == entity_type and any(observed[k] != v for k, v in facts.binding.items()):
                    del active[key]
            fields = dict(protocol=PROTOCOL, entityCount=len(facts.items), coverageByType=facts.coverage)
            if confirm:
                binding, deadline = previous
                if (not binding.live() or monotonic() >= deadline
                        or any(binding.wire()[k] != v for k, v in facts.binding.items())):
                    return _error("stale")
                return JSONResponse(dict(fields, kind="confirmation", binding=binding.wire()))
            if len(active) >= 4:
                return _error("busy")
            issued = datetime.now(UTC).replace(microsecond=0)
            binding = Binding(**facts.binding, grantId=secrets.token_hex(16),
                              issuedAt=issued.strftime("%Y-%m-%dT%H:%M:%SZ"),
                              expiresAt=(issued + timedelta(seconds=ttl)).strftime("%Y-%m-%dT%H:%M:%SZ"))
            payload = dict(fields, kind="projection", binding=binding.wire(), items=[e.wire() for e in facts.items])
            if len(canonical_bytes(payload)) > 1024 * 1024:
                return _error("incomplete")
            active[entity_type, binding.grantId] = binding, monotonic() + ttl
            return JSONResponse(payload, status_code=201)

    @app.post("/api/v2/knowledge/{entity_type}")
    def issue(request: Request, entity_type: str):
        return transfer(request, entity_type, False)

    @app.post("/api/v2/knowledge/{entity_type}/confirm")
    def confirm(request: Request, entity_type: str):
        return transfer(request, entity_type, True)
