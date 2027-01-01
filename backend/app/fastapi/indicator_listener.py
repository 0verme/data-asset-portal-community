"""Admission side channel. Mounted only on the certificate-pinned listener."""
from __future__ import annotations

import time
from pathlib import Path

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from ..contracts.typed_indicator_search import Publication, decode_wire
from ..db.reviewed_admission import read_review
from ..services import indicator_admission as control

BASE = "/api/assets/snapshots/indicator-"
VERIFY = BASE + "publications/verify"
CHALLENGE = BASE + "admission"
PUBLISH = BASE + "publications"


def install(app, service, policy, fingerprint):
    root = control.directory()
    review = read_review(root)
    pin = bytes.fromhex(review["queryCertificate"])
    builder = bytes.fromhex(review["buildCertificate"]) if "buildCertificate" in review else None
    if (builder is not None and builder in (fingerprint, pin)):
        raise ValueError("distinct client certificates required")
    if (pin == fingerprint or Path(policy) != root / "projection.json"
            or review["workloadId"] != service.workload_id or review["catalogId"] != service.projection.catalog_id):
        raise ValueError("invalid admission binding")

    def respond(path, body, headers, query_peer):
        if read_review(root) != review:
            raise control.Denied()
        if query_peer:
            if path == PUBLISH or "x-dap-workload" in headers:
                raise control.Denied()
        elif path == CHALLENGE or headers.getlist("x-dap-workload") != [service.workload_id]:
            raise control.Denied()
        data = decode_wire(body)
        if path == PUBLISH:
            tokens = headers.getlist("authorization")
            if (set(data) != {"protocol", "publication"} or data["protocol"] != control.PROTOCOL
                    or len(tokens) != 1 or not tokens[0].startswith("Bearer ")
                    or "x-dap-snapshot-instance" not in headers):
                raise control.Denied()
            return control.accept(service, Publication.model_validate(data["publication"]), tokens[0][7:])
        if "authorization" in headers or "x-dap-snapshot-instance" in headers:
            raise control.Denied()
        if path == VERIFY:
            if data != control.publication_status(read_only=query_peer):
                raise control.Stale()
            return data
        return control.challenge(control.Challenge.model_validate(data))

    @app.post(CHALLENGE)
    @app.post(PUBLISH)
    @app.post(VERIFY)
    async def handle(request: Request):
        try:
            headers = request.headers
            length = headers.getlist("content-length")
            if (request.scope["query_string"] or "transfer-encoding" in headers
                    or headers.getlist("content-type") != ["application/json"]
                    or headers.getlist("accept") != ["application/json"]
                    or len(length) != 1 or not 0 < int(length[0]) <= 32768):
                raise control.Denied()
            body = await request.body()
            if len(body) != int(length[0]):
                raise control.Denied()
            peer, deadline = request.scope["state"]["dap.snapshot.verified_peer"]
            if deadline <= time.time():
                raise control.Denied()
            result = await run_in_threadpool(respond, request.scope["path"], body, headers, peer == pin)
            return JSONResponse(result)
        except control.Stale:
            return JSONResponse({}, status_code=409)
        except (control.Denied, ValueError, TypeError):
            return JSONResponse({}, status_code=403)
        except FileNotFoundError:
            return JSONResponse({}, status_code=409)
        except Exception:
            return JSONResponse({}, status_code=503)

    return pin, builder, review
